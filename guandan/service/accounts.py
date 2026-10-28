"""Invite-only accounts; authentication sessions are managed by Flask-Login."""
import hashlib
import secrets
import time
import re
import uuid
import threading

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

_HASH_SLOTS=threading.BoundedSemaphore(2)

def password_hash(password):
    with _HASH_SLOTS:
        return generate_password_hash(password,method='scrypt:16384:8:1')


def digest(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


class User(UserMixin):
    def __init__(self, row):
        self.id = row['id']
        self.name = row['name']
        self.role = row['role']
        self.active = bool(row['active'])
        self.auth_version = row['auth_version']

    @property
    def is_active(self):
        return self.active

    def get_id(self):
        return f'{self.id}:{self.auth_version}'

    def public(self):
        return dict(id=self.id, name=self.name, role=self.role)


def load_user(store, session_id):
    uid, _, version = session_id.partition(':')
    row = store.one('SELECT * FROM users WHERE id=? AND active=1', (uid,))
    if row and str(row['auth_version']) == version:
        return User(row)


def invite(store, creator=None, role='user', lifetime=7 * 86400):
    if role not in ('admin', 'user'):
        raise ValueError('无效角色')
    token = secrets.token_urlsafe(32)
    with store.connect(write=True) as db:
        db.execute('INSERT INTO invites VALUES (?,?,?,?,?)',
                   (digest(token), role, time.time() + lifetime, None, creator))
    return token


def validate_password(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 200:
        raise ValueError('密码须为 12–200 个字符')


def redeem(store, token, name, password):
    if not isinstance(name, str) or not re.fullmatch(r'[\w\-]{2,32}', name):
        raise ValueError('用户名须为 2–32 个字母、汉字、数字、下划线或连字符')
    validate_password(password)
    # Do expensive password hashing before acquiring the SQLite write lock.
    hashed = password_hash(password)
    uid = uuid.uuid4().hex
    with store.connect(write=True) as db:
        inv = db.execute('SELECT * FROM invites WHERE digest=?', (digest(token),)).fetchone()
        if not inv or inv['used_by'] or inv['expires'] < time.time():
            raise ValueError('邀请无效、已使用或已过期')
        if db.execute('SELECT 1 FROM users WHERE name=?', (name,)).fetchone():
            raise ValueError('用户名已被使用')
        db.execute('INSERT INTO users(id,name,password,role,created) VALUES (?,?,?,?,?)',
                   (uid, name, hashed, inv['role'], time.time()))
        db.execute('UPDATE invites SET used_by=? WHERE digest=?', (uid, digest(token)))
    return User(store.one('SELECT * FROM users WHERE id=?', (uid,)))


def authenticate(store, name, password):
    if not isinstance(name, str) or not isinstance(password, str) or len(password) > 200:
        return None
    row = store.one('SELECT * FROM users WHERE name=? AND active=1', (name,))
    # Fixed hash also consumes hashing time when an account does not exist.
    expected = row['password'] if row else _DUMMY_HASH
    with _HASH_SLOTS:
        valid=check_password_hash(expected,password)
    if valid and row:
        return User(row)


_DUMMY_HASH = generate_password_hash(secrets.token_hex(24), method='scrypt:16384:8:1')


def update_account(store, uid, *, active=None, password=None):
    if password is not None:
        validate_password(password)
        password = password_hash(password)
    with store.connect(write=True) as db:
        row = db.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
        if row is None:
            raise ValueError('账号不存在')
        if active is False and row['role'] == 'admin' and row['active']:
            if db.execute("SELECT count(*) FROM users WHERE active=1 AND role='admin'").fetchone()[0] <= 1:
                raise ValueError('不能停用最后一个管理员')
        db.execute('UPDATE users SET active=?,password=?,auth_version=auth_version+1 WHERE id=?',
                   (row['active'] if active is None else int(active), password or row['password'], uid))
        if active is False:
            db.execute("UPDATE tasks SET status='cancelled',ended=?,error='account_disabled' "
                       "WHERE owner=? AND status IN ('queued','running')",(time.time(),uid))

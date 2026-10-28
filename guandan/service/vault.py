"""Owner-bound encrypted keys. The master key never belongs in the database."""
import json
import os
import time
import uuid
from pathlib import Path
from cryptography.fernet import Fernet, MultiFernet
from .storage import dumps


class Vault:
    def __init__(self, key_file):
        self.path = Path(key_file)
        # Explicit initialization only; losing a key must never generate a new one.
        keys = self.path.read_text(encoding='ascii').strip().splitlines()
        self.cipher = MultiFernet([Fernet(k.encode()) for k in keys])

    @staticmethod
    def initialize(path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(Fernet.generate_key() + b'\n')
            stream.flush()
            os.fsync(stream.fileno())

    def put(self, store, uid, profile, key):
        if not isinstance(key, str) or not 8 <= len(key) <= 4096 or any(c.isspace() for c in key):
            raise ValueError('API Key 格式无效')
        blob = self.cipher.encrypt(dumps(dict(owner=uid, profile=profile, key=key)).encode()).decode()
        with store.connect(write=True) as db:
            db.execute('INSERT OR REPLACE INTO credentials VALUES (?,?,?,?,?)',
                       (uid, profile, blob, uuid.uuid4().hex, time.time()))

    def get(self, store, uid, profile):
        row = store.one('SELECT * FROM credentials WHERE user_id=? AND profile=?', (uid, profile))
        if row is None:
            raise ValueError('请先保存此服务的个人 Key')
        item = json.loads(self.cipher.decrypt(row['ciphertext'].encode()))
        if item['owner'] != uid or item['profile'] != profile:
            raise ValueError('凭证归属校验失败')
        return item['key'], row['revision']

    def revoke(self, store, uid, profile):
        with store.connect(write=True) as db:
            db.execute('DELETE FROM credentials WHERE user_id=? AND profile=?', (uid, profile))

    def rotate_database(self, store):
        # Caller first supplies [new key, old keys] and backs them up separately.
        with store.connect(write=True) as db:
            for row in db.execute('SELECT * FROM credentials').fetchall():
                blob = self.cipher.rotate(row['ciphertext'].encode()).decode()
                db.execute('UPDATE credentials SET ciphertext=? WHERE user_id=? AND profile=?',
                           (blob, row['user_id'], row['profile']))

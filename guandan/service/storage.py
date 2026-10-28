"""Versioned application store, separate from research history and local config."""
import contextlib
import json
import sqlite3
import threading
import time
from pathlib import Path

from .migrations import SCHEMA_VERSION, migrate
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('admin','user')), active INTEGER NOT NULL DEFAULT 1,
 auth_version INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS invites(
 digest TEXT PRIMARY KEY, role TEXT NOT NULL, expires REAL NOT NULL,
 used_by TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS preferences(user_id TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS credentials(
 user_id TEXT NOT NULL, profile TEXT NOT NULL, ciphertext TEXT NOT NULL,
 revision TEXT NOT NULL, updated REAL NOT NULL, PRIMARY KEY(user_id,profile));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rooms(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, invite_digest TEXT NOT NULL,
 revision INTEGER NOT NULL, status TEXT NOT NULL, state TEXT NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS commands(
 room_id TEXT NOT NULL, command_id TEXT NOT NULL, owner TEXT NOT NULL,
 fingerprint TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(room_id, command_id));
CREATE TABLE IF NOT EXISTS tasks(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, room_id TEXT, revision INTEGER,
 kind TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
 started REAL, ended REAL, result TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS calls(
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL, room_id TEXT, task_id TEXT,
 day TEXT NOT NULL, source TEXT NOT NULL, profile TEXT NOT NULL, model TEXT NOT NULL,
 status TEXT NOT NULL, started REAL NOT NULL, ended REAL, usage TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS calls_daily ON calls(day,source,user_id);
CREATE INDEX IF NOT EXISTS tasks_owner ON tasks(owner,created);
CREATE INDEX IF NOT EXISTS rooms_status ON rooms(status);
"""


class Store:
    def __init__(self, path):
        self._local = threading.local()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            migrate(db, SCHEMA)

    @contextlib.contextmanager
    def connect(self, write=False):
        active = getattr(self._local, 'connection', None)
        if active is not None:
            if write and not self._local.write:
                raise RuntimeError('Cannot promote a read transaction')
            yield active
            return
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        try:
            self._local.connection = db
            self._local.write = write
            self._local.callbacks = []
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
                for callback in self._local.callbacks:
                    callback()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            self._local.connection = None
            self._local.callbacks = []
            db.close()

    def after_commit(self, callback):
        if getattr(self._local, 'connection', None) is not None:
            self._local.callbacks.append(callback)
        else:
            callback()

    def one(self, sql, args=()):
        with self.connect() as db:
            row = db.execute(sql, args).fetchone()
            return dict(row) if row else None

    def all(self, sql, args=()):
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def setting(self, key, default=None):
        row = self.one('SELECT value FROM settings WHERE key=?', (key,))
        return json.loads(row['value']) if row else default

    def set_setting(self, key, value):
        with self.connect(write=True) as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (key, dumps(value)))

    def interrupt_pending(self):
        # Restart never replays external calls or queued actions.
        with self.connect(write=True) as db:
            db.execute("UPDATE tasks SET status='interrupted',error='restart_interrupted',ended=? "
                       "WHERE status IN ('queued','running')",(time.time(),))
            db.execute("UPDATE calls SET status='interrupted',ended=? WHERE status='started'",(time.time(),))


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

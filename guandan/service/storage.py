"""Versioned application store, separate from research history and local config."""
import contextlib
import json
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1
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
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError('Application database is newer than this release')
            db.executescript(SCHEMA)
            db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')

    @contextlib.contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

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
            db.execute("UPDATE tasks SET status='interrupted',error='服务重启，任务未重试' "
                       "WHERE status IN ('queued','running')")
            db.execute("UPDATE calls SET status='interrupted' WHERE status='started'")


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

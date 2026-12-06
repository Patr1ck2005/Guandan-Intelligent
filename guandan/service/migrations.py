"""Ordered, transactional application migrations. Never repair by discarding data."""
import json
import time

SCHEMA_VERSION = 4


def migrate(db, initial_schema):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError('Application database is newer than this release')
    if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
        raise RuntimeError('Application database integrity check failed')
    db.execute('BEGIN IMMEDIATE')
    try:
        if version == 0:
            for statement in initial_schema.split(';'):
                if statement.strip():
                    db.execute(statement)
            version = 1
        if version == 1:
            # Validate every persisted match before claiming this migration.
            from .match import Match
            for row in db.execute('SELECT state FROM rooms'):
                Match.load(json.loads(row[0])['match'])
            db.execute('ALTER TABLE tasks ADD COLUMN metadata TEXT')
            db.execute('ALTER TABLE tasks ADD COLUMN queue_ms REAL NOT NULL DEFAULT 0')
            db.execute('ALTER TABLE tasks ADD COLUMN compute_ms REAL NOT NULL DEFAULT 0')
            db.execute('ALTER TABLE tasks ADD COLUMN result_expired INTEGER NOT NULL DEFAULT 0')
            db.execute('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied REAL NOT NULL)')
            db.execute('INSERT INTO schema_migrations VALUES (2,?)',(time.time(),))
            version = 2
        if version == 2:
            db.execute('ALTER TABLE tasks ADD COLUMN network_ms REAL NOT NULL DEFAULT 0')
            db.execute('ALTER TABLE tasks ADD COLUMN commit_ms REAL NOT NULL DEFAULT 0')
            db.execute('ALTER TABLE calls ADD COLUMN configuration TEXT')
            db.execute('INSERT INTO schema_migrations VALUES (3,?)',(time.time(),))
            version = 3
        if version == 3:
            db.execute("""CREATE TABLE replay_rounds(
                room_id TEXT NOT NULL, round_number INTEGER NOT NULL, rules_version TEXT NOT NULL,
                format INTEGER NOT NULL, checkpoint TEXT NOT NULL, events TEXT NOT NULL DEFAULT '[]',
                completed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(room_id,round_number))""")
            db.execute('INSERT INTO schema_migrations VALUES (4,?)',(time.time(),))
            version = 4
        db.execute(f'PRAGMA user_version={version}')
        db.commit()
    except BaseException:
        db.rollback()
        raise

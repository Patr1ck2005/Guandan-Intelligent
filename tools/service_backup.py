"""Operator backup/restore verification. Database and master keys stay separate."""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from guandan.service.storage import Store,SCHEMA_VERSION
from guandan.service.vault import Vault

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data',required=True);p.add_argument('--backup',required=True);p.add_argument('--keys',required=True)
    args=p.parse_args();source=Path(args.data).resolve();backup=Path(args.backup).resolve();keys=Path(args.keys).resolve()
    if backup==keys or backup in keys.parents or keys in backup.parents:
        raise SystemExit('Database and private key backups must be separate directories')
    backup.mkdir(parents=True,exist_ok=False);keys.mkdir(parents=True,exist_ok=False)
    os.chmod(backup,0o700);os.chmod(keys,0o700)
    for name in ('app.sqlite','history.sqlite'):
        if (source/name).exists():
            with sqlite3.connect(source/name) as a,sqlite3.connect(backup/name) as b:a.backup(b)
            os.chmod(backup/name,0o600)
    for name in ('master.key','session.key'):
        shutil.copyfile(source/'private'/name,keys/name);os.chmod(keys/name,0o600)
    # Restore into an independent verification directory, never over a live database.
    restore=backup/'restore-verification';restore.mkdir()
    shutil.copyfile(backup/'app.sqlite',restore/'app.sqlite')
    store=Store(restore/'app.sqlite');vault=Vault(keys/'master.key')
    checked=0
    for row in store.all('SELECT user_id,profile FROM credentials'):
        vault.get(store,row['user_id'],row['profile']);checked+=1
    with store.connect() as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    receipt=dict(database_integrity='ok',restored_credentials=checked,schema=SCHEMA_VERSION,
                 database_sha256=hashlib.sha256((backup/'app.sqlite').read_bytes()).hexdigest(),
                 key_backup_separate=True)
    (backup/'receipt.json').write_text(json.dumps(receipt,indent=2))
    print(json.dumps(receipt))

if __name__=='__main__':main()

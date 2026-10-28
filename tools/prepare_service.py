"""Idempotent Project Hub preparation; never replace missing established keys."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from guandan.service.storage import Store
from guandan.ai.llm.config import public_config


def main():
    root=Path(os.environ.get('GUANDAN_SERVICE_DIR',ROOT/'instance/service')).resolve()
    if not (root/'app.sqlite').exists():
        subprocess.run([sys.executable,'-m','guandan.service.manage','init','--data',str(root)],cwd=ROOT,check=True)
    elif not (root/'private/master.key').exists() or not (root/'private/session.key').exists():
        raise SystemExit('Existing service keys are missing; restore the private backup before starting.')
    store=Store(root/'app.sqlite')
    if store.setting('admin_default_config') is None:
        saved=ROOT/'config.json'
        config=public_config(json.loads(saved.read_text(encoding='utf-8'))) if saved.exists() else {}
        store.set_setting('admin_default_config',config)
    history=root/'history.sqlite'
    source=ROOT/'data/eval_history.db'
    if not history.exists() and source.exists():
        with sqlite3.connect('file:'+source.as_posix()+'?mode=ro',uri=True) as original,sqlite3.connect(history) as destination:
            original.backup(destination)
        print('Imported a separate copy of research history for administrative use.')


if __name__=='__main__':
    main()

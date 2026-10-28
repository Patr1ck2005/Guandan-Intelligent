import json
import sqlite3

import pytest

from guandan.service.storage import Store
from tools import prepare_frontend_dev, prepare_service


def test_frontend_directory_stays_empty_of_operator_data_after_managed_prepare(tmp_path,monkeypatch):
    directory=tmp_path/'frontend'
    prepare_frontend_dev.prepare(directory)
    original=tmp_path/'operator';original.mkdir()
    # Invalid input makes any accidental import fail visibly.
    (original/'config.json').write_text('DO NOT READ')
    (original/'data').mkdir()
    (original/'data/eval_history.db').write_bytes(b'DO NOT IMPORT')
    monkeypatch.setattr(prepare_service,'ROOT',original)
    monkeypatch.setenv('GUANDAN_SERVICE_DIR',str(directory))
    prepare_service.main()
    store=Store(directory/'app.sqlite')
    assert store.setting('admin_default_config')=={}
    assert store.one('SELECT COUNT(*) AS n FROM credentials')['n']==0
    assert store.one('SELECT COUNT(*) AS n FROM users')['n']==4
    with sqlite3.connect(directory/'history.sqlite') as history:
        assert history.execute('SELECT COUNT(*) FROM runs').fetchone()[0]==0
    profiles=store.setting('profiles')
    assert all(profile['api_key_env'].startswith('GUANDAN_FRONTEND_DEV_') for profile in profiles.values())
    people=json.loads((directory/'private/development-accounts.json').read_text())
    assert len(people)==4 and sum(person['role']=='admin' for person in people)==1
    key=(directory/'private/master.key').read_bytes()
    with pytest.raises(SystemExit):
        prepare_frontend_dev.prepare(directory)
    assert (directory/'private/master.key').read_bytes()==key

"""Create disposable frontend accounts in a NEW, isolated application directory.

No production files, provider credentials, invitations or research history are read.
Use the generated directory as GUANDAN_SERVICE_DIR in the development checkout's
Project Hub configuration; the managed port stays 8766.
"""
import argparse
import json
from pathlib import Path
import secrets
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def prepare(directory):
    from guandan.service.storage import Store
    from guandan.service.vault import Vault
    from guandan.service import accounts
    directory=directory.resolve()
    if directory.exists():
        raise SystemExit('Refusing an existing directory: choose a fresh development data path.')
    directory.mkdir(parents=True)
    private=directory/'private'
    Vault.initialize(private/'master.key')
    (private/'session.key').write_text(secrets.token_hex(32),encoding='utf-8')
    store=Store(directory/'app.sqlite');people=[]
    for number in range(4):
        name='dev-admin' if number==0 else 'dev-player-'+str(number)
        password=secrets.token_urlsafe(24)
        user=accounts.redeem(store,accounts.invite(store,role='admin' if number==0 else 'user'),name,password)
        people.append(dict(name=name,password=password,role=user.role))
    (private/'development-accounts.json').write_text(json.dumps(people,indent=2),encoding='utf-8')
    print(json.dumps(dict(data=str(directory),accounts=4,credentials=str(private/'development-accounts.json'),
                         provider_keys=0,production_data_imported=False)))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--data',type=Path,required=True)
    prepare(parser.parse_args().data)

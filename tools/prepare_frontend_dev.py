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


def prepare(directory, count=4):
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
    # A later managed start must not import the operator's root config/history.
    store.set_setting('admin_default_config',{})
    from guandan.eval.store import HistoryDatabase
    history=HistoryDatabase(directory/'history.sqlite')
    history.connect()
    history.close()
    # Keep a useful model menu, but never inherit the operator's funding env.
    store.set_setting('profiles',{
        'bai':dict(label='B.AI (development)',provider='bai',api_base_url='https://api.b.ai/v1',
                   api_key_env='GUANDAN_FRONTEND_DEV_BAI_KEY',models=['deepseek-v4.1-flash']),
        'deepseek':dict(label='DeepSeek (development)',provider='deepseek',api_base_url='https://api.deepseek.com/v1',
                       api_key_env='GUANDAN_FRONTEND_DEV_DEEPSEEK_KEY',models=['deepseek-reasoner','deepseek-chat'])})
    for number in range(count):
        name='dev-admin' if number==0 else 'dev-player-'+str(number)
        password=secrets.token_urlsafe(24)
        user=accounts.redeem(store,accounts.invite(store,role='admin' if number==0 else 'user'),name,password)
        people.append(dict(name=name,password=password,role=user.role))
    (private/'development-accounts.json').write_text(json.dumps(people,indent=2),encoding='utf-8')
    print(json.dumps(dict(data=str(directory),accounts=count,credentials=str(private/'development-accounts.json'),
                         provider_keys=0,production_data_imported=False)))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--accounts',type=int,choices=range(4,21),default=4)
    args=parser.parse_args()
    prepare(args.data,args.accounts)

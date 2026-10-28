"""Private operator CLI: initialize and invite without public bootstrap routes."""
import argparse
import os
import secrets
from pathlib import Path
from .storage import Store
from .vault import Vault
from .accounts import invite


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['init','invite','rotate-database'])
    parser.add_argument('--data',default=os.environ.get('GUANDAN_SERVICE_DIR','instance/service'))
    parser.add_argument('--role',choices=['user','admin'],default='user')
    args = parser.parse_args()
    root = Path(args.data).resolve()
    store = Store(root/'app.sqlite')
    if args.command == 'init':
        if store.one('SELECT id FROM users LIMIT 1'):
            raise SystemExit('Already initialized: use invite')
        if not (root/'private/master.key').exists():
            Vault.initialize(root/'private/master.key')
        if not (root/'private/session.key').exists():
            fd = os.open(root/'private/session.key',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as stream:
                stream.write(secrets.token_hex(32))
        token = invite(store,role='admin')
    elif args.command == 'rotate-database':
        Vault(root/'private/master.key').rotate_database(store)
        print('Ciphertext rotation complete; verify recovery before retiring old keys.')
        return
    else:
        token = invite(store,role=args.role)
    receipt = root/'private'/('admin-invite.txt' if args.command=='init' else 'latest-invite.txt')
    receipt.parent.mkdir(parents=True,exist_ok=True)
    fd = os.open(receipt,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as stream:
        stream.write(token+'\n')
    print(f'Invite saved privately: {receipt}. Redeem once at /login within 7 days.')


if __name__ == '__main__':
    main()

"""Verify the schema-4 legacy UI rollback through the same managed preview."""
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

import httpx

from verify_public_service import Client, new_table, save

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8766'


def main():
    relative = sys.argv[1] if len(sys.argv)>1 else 'instance/product-preview'
    if not re.fullmatch(r'instance/product-[a-z0-9-]+',relative):
        raise SystemExit('An isolated product preview data directory is required.')
    directory = ROOT/relative
    user = json.loads((directory/'private/development-accounts.json').read_text(encoding='utf-8'))[0]
    result = {'status':'running','checks':[]}
    rid = None
    client = None

    def hub(*options):
        command = [sys.executable,str(ROOT/'tools/product_preview.py'),*options,'--data',relative]
        subprocess.run(command,cwd=ROOT,check=True,timeout=110)

    try:
        hub('restart')
        client = Client(BASE,versioned=True)
        client.login(user)
        rid = new_table(client,ai='blind',autoplay=False)
        deadline = time.monotonic()+20
        while True:
            before = client.call('/api/rooms/'+rid)
            if before['game']['current_player']==before['seat'] and not before['thinking']:
                break
            if time.monotonic()>=deadline:
                raise TimeoutError('Bot did not reach the human turn')
            time.sleep(.2)
        cmd = dict(action='auto',enabled=False,state_revision=before['state_revision'],command_id=uuid.uuid4().hex)
        receipt = client.call('/api/rooms/'+rid+'/commands',cmd)
        tid = client.call('/api/eval/match',dict(a={'id':'blind'},b={'id':'blind'},n_games=20,max_workers=1))['task_id']
        assert client.call('/api/tasks/'+tid)['status'] in ('queued','running')

        hub('restart','--legacy')
        assert '/product-assets/' not in httpx.get(BASE+'/login',timeout=10).text
        assert httpx.get(BASE+'/health',timeout=10).json()['schema']==4
        paused = client.call('/api/rooms/'+rid)
        assert paused['pause_reason']=='restart' and paused['game']==before['game']
        assert client.call('/api/rooms/'+rid+'/commands',cmd)==receipt
        assert client.call('/api/tasks/'+tid)['status']=='interrupted'
        result['checks'].extend(['same schema in legacy mode','session and committed game restored',
                                 'duplicate receipt preserved','pending evaluation interrupted'])

        hub('restart')
        assert '/product-assets/' in httpx.get(BASE+'/login',timeout=10).text
        assert client.call('/api/rooms/'+rid)['game']==before['game']
        result['checks'].append('product UI restored without changing data')
        result['status'] = 'passed'
    except Exception as exc:
        result.update(status='failed',error=type(exc).__name__+': '+str(exc))
        raise
    finally:
        if rid and client:
            try:
                client.command(rid,'close')
            except (RuntimeError,httpx.HTTPError):
                pass
        save(directory/'recovery.json',result)


if __name__=='__main__':
    main()

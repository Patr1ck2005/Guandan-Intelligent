"""Exercise real Project Hub stop/start using an acceptance-owned local table."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.verify_public_service import Client,new_table


def main():
    receipt={'status':'running','checks':[]}
    output=ROOT/'data/public_service/backend-v2-recovery.json'
    users=json.loads((ROOT/'instance/service/private/qa-browser-users.json').read_text(encoding='utf-8'))
    client=Client('http://127.0.0.1:8766');client.login(users[0]);rid=None
    def hub(action):
        command=[sys.executable,'D:/Dev/Projects/Personal/project-hub/service_cli.py','guandan',action,'--no-browser']
        result=subprocess.run(command,capture_output=True,timeout=100,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        result.check_returncode()
    try:
        rid=new_table(client,'blind',autoplay=False)
        state=client.call('/api/rooms/'+rid)
        command=dict(action='auto',enabled=False,state_revision=state['state_revision'],command_id=uuid.uuid4().hex)
        original=client.call('/api/rooms/'+rid+'/commands',command)
        tid=client.call('/api/eval/match',dict(a={'id':'mc','time_limit_ms':1000},b={'id':'mc','time_limit_ms':1000},n_games=20,max_workers=1))['job_id']
        assert client.call('/api/tasks/'+tid)['status'] in ('queued','running')
        hub('stop')
        with sqlite3.connect('file:'+str(ROOT/'instance/service/app.sqlite').replace('\\','/')+'?mode=ro',uri=True) as db:
            saved=json.loads(db.execute('SELECT state FROM rooms WHERE id=?',(rid,)).fetchone()[0])
        hub('start')
        # Cookie and CSRF survive: the session signing key was not regenerated.
        restored=client.call('/api/rooms/'+rid)
        assert restored['status']=='paused' and restored['pause_reason']=='restart'
        task=client.call('/api/tasks/'+tid)
        assert task['status']=='interrupted' and task['error']=='restart_interrupted',task['status']
        with sqlite3.connect('file:'+str(ROOT/'instance/service/app.sqlite').replace('\\','/')+'?mode=ro',uri=True) as db:
            current=json.loads(db.execute('SELECT state FROM rooms WHERE id=?',(rid,)).fetchone()[0])
        assert current['match']==saved['match']
        assert client.call('/api/rooms/'+rid+'/commands',command)==original
        assert client.call('/api/rooms/'+rid)['state_revision']==restored['state_revision']
        receipt.update(status='passed',room_id=rid,task_id=tid,checks=[
            'Project Hub stopped and started the owned 8766 service',
            'committed match restored exactly; table paused for explicit resume',
            'unfinished evaluation marked interrupted without replay',
            'session and CSRF preserved; duplicate command returned original receipt without action'])
    except Exception as exc:
        receipt.update(status='failed',error=type(exc).__name__+': '+str(exc));raise
    finally:
        hub('start')
        if rid:
            client.command(rid,'close')
        output.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':
    main()

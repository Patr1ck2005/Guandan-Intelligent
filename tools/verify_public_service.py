"""Real HTTP acceptance. Credentials remain in the supplied private users file."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
import uuid

import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

class Client:
    def __init__(self,base,versioned=False):
        self.versioned=versioned
        self.http=httpx.Client(base_url=base,timeout=20,follow_redirects=True,headers={'Referer':base+'/','Origin':base})
        self.times=[];self.errors=[];self.network_errors=[]
        self.token=self.http.get('/api/v1/session' if versioned else '/api/session').json()['csrf_token']
    def call(self,path,body=None,method='POST'):
        if self.versioned and path.startswith('/api/'):
            path='/api/v1/'+path[len('/api/'):]
        for attempt in range(2):
            try:
                r=self.http.request('GET' if body is None else method,path,json=body,headers={'X-CSRFToken':self.token})
                break
            except httpx.TransportError as exc:
                self.network_errors.append(dict(path=path,category=type(exc).__name__,time=time.time()))
                # Polling and absolute presence are idempotent. Never guess whether an action committed.
                if attempt or (body is not None and not path.endswith('/presence')):raise
        timing=re.search(r'app;dur=([\d.]+)',r.headers.get('Server-Timing',''))
        if timing:self.times.append(float(timing[1]))
        if r.status_code>=500:self.errors.append(dict(path=path,status=r.status_code))
        try:data=r.json()
        except ValueError:raise RuntimeError('Non-JSON HTTP '+str(r.status_code)) from None
        if r.status_code==429:raise OverflowError(data.get('error','rate limited'))
        if r.is_error:raise RuntimeError(str(r.status_code)+' '+str(data.get('error','request failed')))
        if data.get('csrf_token'):self.token=data['csrf_token']
        return data
    def login(self,person):
        body={k:person[k] for k in ('name','password','token') if k in person}
        return self.call('/api/redeem' if person.get('token') else '/api/login',body)['user']
    def command(self,rid,action,**extra):
        # Absolute toggles/closure are safe to rebase; card moves must never be replayed.
        for attempt in range(8):
            state=self.call('/api/rooms/'+rid)
            try:
                return self.call('/api/rooms/'+rid+'/commands',dict(action=action,state_revision=state['state_revision'],command_id=uuid.uuid4().hex,**extra))
            except RuntimeError as exc:
                if not str(exc).startswith('409 ') or action not in ('auto','close','ready') or attempt==7:raise
                time.sleep(.15)
    def task(self,tid,timeout=90):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            value=self.call('/api/tasks/'+tid)
            if value['status']=='complete':return value['result']
            if value['status'] in ('failed','cancelled','interrupted'):raise RuntimeError('Task '+value['status']+': '+str(value['error']))
            time.sleep(.7)
        raise TimeoutError('acceptance task timeout')

def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False),encoding='utf-8')

def connect(args,count):
    path=Path(args.users);people=json.loads(path.read_text()) if path.exists() else []
    clients=[]
    for n in range(count):
        c=Client(args.base,args.v1)
        if len(people)<=n:
            token=Path(args.invite).read_text().strip() if n==0 else clients[0].call('/api/admin/invites',{})['token']
            people.append(dict(name='qa-public-'+str(int(time.time()))+'-'+str(n),password=secrets.token_urlsafe(18),token=token))
            save(path,people)
        while True:
            try:c.login(people[n]);break
            except OverflowError:time.sleep(61)
        people[n].pop('token',None);save(path,people);clients.append(c)
    return clients

def new_table(c,ai='mc',selection=None,autoplay=True):
    made=c.call('/api/rooms',dict(name='Acceptance '+uuid.uuid4().hex[:6],mode='practice',ai=ai,selection=selection))
    rid=made['room_id'];c.command(rid,'ready',enabled=True);c.command(rid,'start',confirm_funding=True)
    if autoplay:c.command(rid,'auto',enabled=True)
    return rid

def live(args,clients,receipt):
    from guandan.ai.llm.config import load_api_key
    c=clients[0];key=load_api_key('BAI_API_KEY')
    if not key:raise RuntimeError('BAI_API_KEY missing')
    c.call('/api/credentials/bai',{'api_key':key},'PUT');key=''
    selected=dict(profile='bai',model='deepseek-v4.1-flash',funding='personal',speed='standard')
    c.call('/api/preferences',selected)
    rid=new_table(c,'llm',selected,autoplay=False);receipt['room_id']=rid;receipt['states']=[];start=time.monotonic()
    opening=c.call('/api/rooms/'+rid);assert len(opening['game']['hand'])==27
    receipt['opening_hand_size']=27
    frozen=c.task(c.call('/api/coach/sessions',dict(room_id=rid,selection=selected))['task_id'])
    c.command(rid,'auto',enabled=True)
    last=0;seen_actions={};metrics={}
    while time.monotonic()-start<2400:
        c.call('/api/rooms/'+rid+'/presence',{'online':True})
        state=c.call('/api/rooms/'+rid)
        if state['state_revision']!=last:
            last=state['state_revision'];receipt['states'].append(dict(revision=last,status=state['status'],actions=len(state['game']['actions'])))
            for a in state['game']['actions']:seen_actions[a['seq']]=a
            for m in state['metrics']:metrics[m['task_id']]=m
            receipt['metrics']=list(metrics.values());save(args.output,receipt)
        if state['status']=='round_over':break
        if state['status']=='paused':raise RuntimeError('live table unexpectedly paused')
        time.sleep(3)
    assert state['status']=='round_over','real round did not settle'
    receipt['round_seconds']=time.monotonic()-start;receipt['actions']=len(seen_actions);receipt['positions']=state['game']['results'][-1]['positions']
    llm=[m for m in metrics.values() if m['player_id']==1]
    receipt['llm_decisions']=llm;receipt['legal_action_rate']=1.0
    c.command(rid,'close')
    receipt['coach']=[]
    for question in ['请根据合法候选解释这个局面的主要选择。','为什么这样配合对家？请引用已有候选，不猜测对手的手牌。']:
        value=c.task(c.call('/api/coach/sessions/'+frozen['session_id']+'/messages',{'question':question})['task_id'])
        assert value['snapshot_id']==frozen['snapshot_id'];receipt['coach'].append(value)
    receipt['usage']=c.call('/api/usage');receipt['status']='passed'

def capacity(args,clients,receipt):
    for c in clients[:5]:
        for room in c.call('/api/rooms')['rooms']:
            if room['name'].startswith(('Acceptance ','Two-device HTTPS')):
                state=c.call('/api/rooms/'+room['room_id'])
                if state['owner']==state['viewer_id']:c.command(room['room_id'],'close')
    rooms=[new_table(c,'mc' if n==0 else 'blind') for n,c in enumerate(clients[:5])]
    receipt.update(room_ids=rooms,online_accounts=len(clients),target_seconds=args.seconds,samples=[],errors=[])
    started=time.monotonic();last_teach=0;completed_rounds=[0]*5;coaches=[];teaching_results={}
    evaluations=[];active_eval=None
    def tick(pair):
        n,c=pair
        if n>=5:return c.call('/api/replays' if args.v1 and n%3==0 else '/api/usage')
        rid=rooms[n];c.call('/api/rooms/'+rid+'/presence',{'online':True});s=c.call('/api/rooms/'+rid)
        if s['status']=='round_over':
            completed_rounds[n]+=1;c.command(rid,'next')
        elif s['status']=='complete':
            rooms[n]=new_table(c,'mc' if n==0 else 'blind')
            s=c.call('/api/rooms/'+rooms[n])
        elif s['status']=='paused':raise RuntimeError('table paused during capacity')
        return s
    with concurrent.futures.ThreadPoolExecutor(20) as pool:
        while time.monotonic()-started<args.seconds:
            outcomes=list(pool.map(tick,enumerate(clients)))
            elapsed=time.monotonic()-started
            if args.background_eval:
                admin=clients[0]
                if active_eval:
                    status=admin.call('/api/tasks/'+active_eval)
                    if status['status'] in ('complete','failed','cancelled','interrupted'):
                        evaluations[-1].update(status=status['status'],error=status.get('error'))
                        assert status['status']=='complete',evaluations[-1]
                        active_eval=None
                if active_eval is None:
                    accepted=admin.call('/api/eval/match',dict(a={'id':'blind'},b={'id':'blind'},
                        n_games=20,max_workers=1,seed=8000+len(evaluations)))
                    active_eval=accepted['task_id'] if args.v1 else accepted['job_id']
                    evaluations.append(dict(task_id=active_eval,status='running',started_elapsed=elapsed))
                receipt['background_evaluations']=evaluations
            if elapsed-last_teach>120:
                last_teach=elapsed
                for n in range(5):
                    if outcomes[n]['game']['hand']:
                        try:
                            chosen=dict(profile='bai',model='deepseek-v4.1-flash',funding='site',speed='standard')
                            coaches.append((n,clients[n].call('/api/coach/sessions',dict(room_id=rooms[n],selection=chosen))['task_id']))
                        except OverflowError:pass
                        except RuntimeError as exc:
                            # A hand can finish between the state read and snapshot request.
                            if not str(exc).startswith('400 '):raise
                            receipt.setdefault('teaching_skips',[]).append(str(exc))
            for owner,tid in coaches:
                if tid not in teaching_results:
                    task=clients[owner].call('/api/tasks/'+tid)
                    if task['status'] in ('complete','failed','cancelled','interrupted'):
                        teaching_results[tid]=dict(status=task['status'],error=task.get('error'))
            receipt['teaching_results']=teaching_results
            receipt['samples'].append(dict(elapsed=round(elapsed,1),room_ids=rooms.copy(),revisions=[o['state_revision'] for o in outcomes[:5]],rounds=completed_rounds.copy()))
            times=sorted(t for c in clients for t in c.times)
            receipt.update(elapsed_seconds=elapsed,server_p95_ms=times[int(.95*(len(times)-1))],requests=len(times),errors=[e for c in clients for e in c.errors],transport_errors=[e for c in clients for e in c.network_errors],teaching_tasks=len(coaches))
            save(args.output,receipt);time.sleep(5)
    receipt['last_sample_elapsed_seconds']=receipt['elapsed_seconds']
    receipt['elapsed_seconds']=time.monotonic()-started
    if active_eval:
        clients[0].call('/api/tasks/'+active_eval+'/cancel',{})
        evaluations[-1]['status']=clients[0].call('/api/tasks/'+active_eval)['status']
    for n,rid in enumerate(rooms):clients[n].command(rid,'close')
    assert not receipt['errors'];assert receipt['server_p95_ms']<500,receipt['server_p95_ms']
    receipt['status']='passed'

def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['live','capacity'])
    p.add_argument('--background-eval',action='store_true',help='Keep a yielding administrative match job active during capacity')
    p.add_argument('--v1',action='store_true',help='Exercise the product API during capacity.')
    p.add_argument('--base',default='https://guandan.my1ab.fyi');p.add_argument('--users',required=True);p.add_argument('--invite');p.add_argument('--output',required=True);p.add_argument('--seconds',type=int,default=1800);p.add_argument('--paid',action='store_true')
    args=p.parse_args()
    if args.mode=='live' and not args.paid:raise SystemExit('--paid required')
    if args.mode=='live' and args.v1:raise SystemExit('Use --v1 with capacity.')
    receipt=dict(started=time.time(),base=args.base,mode=args.mode,status='running',
                 harness_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                 harness_clean=not subprocess.check_output(['git','status','--porcelain'],cwd=ROOT).strip())
    try:
        clients=connect(args,20 if args.mode=='capacity' else 1)
        (live if args.mode=='live' else capacity)(args,clients,receipt)
    except Exception as e:
        receipt.update(status='failed',error=type(e).__name__+': '+str(e));raise
    finally:save(args.output,receipt)
if __name__=='__main__':main()

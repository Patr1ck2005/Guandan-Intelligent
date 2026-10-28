import copy
import json
import sqlite3
import threading
import time
import uuid

import pytest

from tests.test_service_auth import public_app, sign_in
from tests.test_service_foundation import foundation
from tests.test_service_analysis import wait
from guandan.ai.player_view import PlayerView, ResearchView
from guandan.match import Match
from guandan.service.jobs import Jobs
from guandan.service.storage import Store, SCHEMA


def test_player_view_retains_no_hidden_state_and_is_detached():
    match=Match();match.deal([0],seed=23)
    before=PlayerView(match.state,0,match.log)
    assert not hasattr(before,'_state') and not hasattr(before,'research_state')
    other=copy.deepcopy(match.state)
    hands=list(other.hands);hands[1],hands[3]=hands[3],hands[1];other.hands=tuple(hands)
    after=PlayerView(other,0,match.log)
    from guandan.projections import public_snapshot
    assert public_snapshot(before)==public_snapshot(after)
    assert before.simulation_state()==after.simulation_state()
    assert all(not h for p,h in enumerate(before.simulation_state().hands) if p!=0)
    match.state.table.pass_count+=1
    assert before.table.pass_count==0
    research=ResearchView(other,0)
    assert research.research_state.hands==other.hands


def test_live_view_refuses_perfect_information_model():
    from guandan.ai.models.informed_scorer import InformedScorer
    match=Match();match.deal([0],seed=1)
    with pytest.raises((AttributeError,ValueError)):
        InformedScorer().analyze(match.view(0))


def test_v1_auth_strict_commands_and_legacy_shared_state(public_app):
    anonymous=public_app.test_client()
    assert anonymous.get('/api/v1/session').status_code==200
    assert anonymous.get('/api/v1/rooms').json['error']['code']=='unauthenticated'
    client,headers=sign_in(public_app)
    assert client.get('/api/v1/admin/users').status_code==403
    created=client.post('/api/v1/rooms',json={'mode':'practice'},headers=headers)
    assert created.status_code==201,created.json
    rid=created.json['room_id']
    state=client.get('/api/v1/rooms/'+rid)
    assert state.status_code==200,state.json
    body=dict(command_id=uuid.uuid4().hex,state_revision=state.json['state_revision'],action='ready',enabled=True)
    assert client.post('/api/v1/rooms/'+rid+'/commands',json=body).status_code==400
    bad=dict(body,enabled='false')
    assert client.post('/api/v1/rooms/'+rid+'/commands',json=bad,headers=headers).status_code==400
    first=client.post('/api/v1/rooms/'+rid+'/commands',json=body,headers=headers)
    assert first.status_code==200,first.json
    assert client.post('/api/v1/rooms/'+rid+'/commands',json=body,headers=headers).json==first.json
    assert client.get('/api/rooms/'+rid).json['state_revision']==first.json['state_revision']
    spec=client.get('/api/v1/openapi.json').json
    assert spec['openapi'].startswith('3.1.')
    assert spec['paths']['/rooms/{rid}/commands']['post']['requestBody']
    assert 'api_key' not in client.get('/api/v1/catalog').json['llm_profiles']['bai']


def test_cpu_batch_does_not_own_dispatcher_between_units(foundation,monkeypatch):
    store,_,_=foundation;jobs=Jobs(store)
    first=threading.Event();release=threading.Event();interactive=threading.Event()
    monkeypatch.setattr(jobs,'_process',lambda fn,*args,**kw:fn(*args))
    def batch(tid):
        jobs.process(lambda:1,task=tid)
        first.set();release.wait(3)
        jobs.process(lambda:2,task=tid)
        return {'done':True}
    try:
        jobs.submit('admin','cpu',batch,priority=2)
        assert first.wait(2)
        tid=jobs.submit('player','cpu',lambda tid: {'answer':jobs.process(lambda:interactive.set() or 3,task=tid)})
        assert interactive.wait(2)
    finally:
        release.set();jobs.close()


def test_cancelled_coach_never_changes_history_and_message_retry_is_idempotent(public_app,monkeypatch):
    from guandan.ai.llm.client import DeepSeekAPIClient
    client,headers=sign_in(public_app)
    uid=client.get('/api/session').json['user']['id']
    rooms=public_app.extensions['service_rooms'];store=public_app.extensions['service_store']
    from guandan.service.accounts import User
    rid=rooms.create(User(store.one('SELECT * FROM users WHERE id=?',(uid,))),{'mode':'practice'})['room_id']
    rooms.rooms[rid]['match'].deal([0],seed=2)
    chosen=dict(profile='bai',model='deepseek-v4.1-flash',funding='personal')
    public_app.extensions['service_vault'].put(store,uid,'bai','test-secret-key')
    sent=client.post('/api/v1/coach/sessions',json={'room_id':rid,'selection':chosen},headers=headers)
    result=wait(client,sent.json['task_id']);assert result['status']=='complete',result
    sid=result['result']['session_id'];coaching=public_app.extensions['service_coaching']
    entered=threading.Event();release=threading.Event()
    def reply(self,messages,tracker):
        entered.set();release.wait(3)
        return {'content':'{"answer":"late answer","candidate_ids":[]}','model':'mock'}
    monkeypatch.setattr(DeepSeekAPIClient,'chat',reply)
    body=dict(question='why?',message_id=uuid.uuid4().hex,session_revision=0)
    route='/api/v1/coach/sessions/'+sid+'/messages'
    response=client.post(route,json=body,headers=headers)
    assert response.status_code==202,response.json
    tid=response.json['task_id']
    assert entered.wait(2)
    assert client.post(route,json=body,headers=headers).json==response.json
    client.post('/api/v1/tasks/'+tid+'/cancel',json={},headers=headers)
    release.set()
    jobs=public_app.extensions['service_jobs']
    for _ in range(200):
        if tid not in jobs.pending:break
        time.sleep(.01)
    assert coaching.sessions[sid]['revision']==0
    assert len(coaching.sessions[sid]['coach'].messages)==1
    value=client.get('/api/v1/tasks/'+tid)
    assert value.status_code==200,value.json
    assert value.json['status']=='cancelled' and value.json['result'] is None


def test_migration_is_transactional_and_snapshot_version_is_separate(tmp_path):
    path=tmp_path/'old.sqlite'
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA);db.execute('PRAGMA user_version=1')
        db.execute('INSERT INTO rooms VALUES (?,?,?,?,?,?,?)',('x','u','d',1,'active','{"match":{}}',0))
    with pytest.raises((ValueError,KeyError)):
        Store(path)
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==1
        assert 'metadata' not in [r[1] for r in db.execute('PRAGMA table_info(tasks)')]
        match=Match();match.deal([0],seed=3)
        db.execute('UPDATE rooms SET state=?',(json.dumps({'match':match.dump()}),))
    Store(path)
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==3
    assert match.dump()['snapshot_version']==1
    with pytest.raises(ValueError):Match.load(dict(match.dump(),snapshot_version=999))


def test_shared_simulator_and_match_transition_equivalence():
    from guandan.arena.simulator import Simulator
    from guandan.service.compute import fallback
    from guandan.state_utils import clone_state
    for seed in range(4):
        match=Match();match.deal([0],seed=seed)
        sim=Simulator.from_custom({p:[c.id for c in h] for p,h in enumerate(match.state.hands)},[],0,match.state.current_player)
        for _ in range(500):
            if match.state.round_over:break
            pid=match.state.current_player;cards=fallback(match.view(pid))
            match.act(pid,cards)
            assert sim.apply_play(pid,cards)==''
            for name in ('hands','current_player','finished_positions','trick_number','round_over'):
                assert getattr(sim.state,name)==getattr(match.state,name),(seed,name)
            assert sim.state.table==match.state.table
        assert match.state.round_over

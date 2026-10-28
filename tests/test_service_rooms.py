import copy
import json
import time
import uuid

import pytest

from tests.test_service_auth import public_app, sign_in
from guandan.service.match import Match
from guandan.service.compute import fallback
from guandan.service.rooms import Rooms


def command(client,headers,rid,action,**extra):
    state=client.get('/api/rooms/'+rid).json
    body=dict(action=action,state_revision=state['state_revision'],command_id=uuid.uuid4().hex,**extra)
    return client.post('/api/rooms/'+rid+'/commands',json=body,headers=headers),body


def test_four_users_seats_idempotency_restart_and_private_views(public_app):
    people=[sign_in(public_app,'player'+str(i)) for i in range(4)]
    first,h=people[0]
    made=first.post('/api/rooms',json={'mode':'friends','ai':'blind'},headers=h).json
    rid=made['room_id']
    for i,(client,headers) in enumerate(people):
        if i:
            assert client.get('/api/rooms/'+rid).status_code==404
            assert client.post('/api/rooms/join',json={'token':made['invite']},headers=headers).status_code==200
            assert command(client,headers,rid,'seat',seat=i)[0].status_code==200
        assert command(client,headers,rid,'ready')[0].status_code==200
    assert command(first,h,rid,'start')[0].status_code==200
    snapshots=[c.get('/api/rooms/'+rid).json for c,_ in people]
    hands=[{c['id'] for c in s['game']['hand']} for s in snapshots]
    assert all(len(hand)==27 for hand in hands)
    assert len(set.union(*hands))==108
    assert all(s['game']['player_id']==i for i,s in enumerate(snapshots))
    service=public_app.extensions['service_rooms'];room=service.rooms[rid]
    pid=room['match'].state.current_player;client,headers=people[pid]
    ids=fallback(room['match'].view(pid))
    response,body=command(client,headers,rid,'play',card_ids=ids)
    assert response.status_code==200,response.json
    assert client.post('/api/rooms/'+rid+'/commands',json=body,headers=headers).json==response.json
    assert len(service.rooms[rid]['match'].log)==1
    body['command_id']=uuid.uuid4().hex
    assert client.post('/api/rooms/'+rid+'/commands',json=body,headers=headers).status_code==409
    stored=copy.deepcopy(service.rooms[rid]['match'].dump())
    restored=Rooms(service.store,service.jobs,service.vault,run=False)
    assert restored.rooms[rid]['match'].dump()==stored
    assert restored.rooms[rid]['status']=='paused'
    assert restored.rooms[rid]['pause_reason']=='restart'


def test_round_serialization_tribute_and_settlement():
    match=Match();match.deal([0,1,2,3],seed=7)
    for _ in range(300):
        pid=match.state.current_player
        match.act(pid,fallback(match.view(pid)))
        match=Match.load(json.loads(json.dumps(match.dump())))
        if match.state.round_over:
            break
    assert match.state.round_over
    assert len(match.results)==1
    match.deal([0,1,2,3],seed=11)
    assert match.state.round_number==2
    for exchange in list(match.pending):
        pid=exchange['receiver']
        legal=match.public(pid)['pending_returns'][0]['legal_ids']
        match.return_card(pid,legal[0])
    assert not match.pending
    assert all(len(hand)==27 for hand in match.state.hands)
    assert len({c.id for hand in match.state.hands for c in hand})==108
    assert all(e['returned'] for e in match.tribute[-1]['exchanges'])


def test_hidden_hand_replacement_preserves_model_input():
    from guandan.ai.llm.context import snapshot_text
    match=Match();match.deal([],seed=15)
    before=snapshot_text(match.view(2))
    hands=list(match.state.hands)
    hands[0],hands[1]=hands[1],hands[0]
    match.state.hands=tuple(hands)
    assert snapshot_text(match.view(2))==before


def test_all_offline_pauses_without_scheduling(public_app):
    client,headers=sign_in(public_app)
    rid=client.post('/api/rooms',json={'mode':'practice','ai':'blind'},headers=headers).json['room_id']
    command(client,headers,rid,'ready');command(client,headers,rid,'start')
    rooms=public_app.extensions['service_rooms']
    rooms.seen.clear();rooms.tick()
    assert rooms.rooms[rid]['status']=='paused'
    assert not rooms.pending
    client.post('/api/rooms/'+rid+'/presence',json={'online':True},headers=headers)
    assert rooms.rooms[rid]['status']=='active'


def test_sixth_active_table_is_rejected(public_app):
    client,headers=sign_in(public_app)
    for _ in range(5):
        assert client.post('/api/rooms',json={'mode':'practice'},headers=headers).status_code==201
    assert client.post('/api/rooms',json={'mode':'practice'},headers=headers).status_code==429


def test_all_offline_cancels_pending_model_before_paid_send(public_app):
    import threading
    from guandan.service.billing import Call, QuotaError
    client,headers=sign_in(public_app)
    rid=client.post('/api/rooms',json={'mode':'practice'},headers=headers).json['room_id']
    command(client,headers,rid,'ready');command(client,headers,rid,'start')
    rooms=public_app.extensions['service_rooms'];jobs=public_app.extensions['service_jobs']
    owner=rooms.rooms[rid]['owner'];entered=threading.Event();release=threading.Event();done=threading.Event()
    prevented=[]
    def work(tid):
        entered.set();release.wait(3)
        try:
            call=Call(rooms.store,owner,dict(funding='site',profile='bai'),'test',rid,tid)
            call.begin(type('Config',(),{'model':'deepseek-v4.1-flash'})())
        except QuotaError:prevented.append(True)
        finally:done.set()
        return {}
    tid=jobs.submit(owner,'llm',work,room=rid);rooms.pending[rid]=tid
    try:
        assert entered.wait(1)
        rooms.seen.clear();rooms.tick()
        assert rooms.rooms[rid]['status']=='paused'
        assert jobs.get(owner,tid)['status']=='cancelled'
        release.set();assert done.wait(1)
        assert prevented and rooms.store.one('SELECT count(*) n FROM calls')['n']==0
    finally:release.set()


def test_closed_table_cancels_owned_work_and_remains_recoverable(public_app):
    import threading
    client,headers=sign_in(public_app)
    rid=client.post('/api/rooms',json={'mode':'practice'},headers=headers).json['room_id']
    rooms=public_app.extensions['service_rooms'];jobs=public_app.extensions['service_jobs']
    owner=rooms.rooms[rid]['owner'];entered=threading.Event();release=threading.Event()
    def work(tid):entered.set();release.wait(3);return {}
    tid=jobs.submit(owner,'cpu',work,room=rid);rooms.pending[rid]=tid
    try:
        assert entered.wait(1)
        assert command(client,headers,rid,'close')[0].status_code==200
        assert rid not in rooms.rooms and rid not in rooms.pending
        assert jobs.get(owner,tid)['status']=='cancelled'
        assert client.get('/api/rooms/'+rid).json['status']=='closed'
    finally:release.set()

"""Cross-layer acceptance of state, fairness, cancellation and wire contracts."""
import copy
import json
import random
import threading
import time
import uuid
from dataclasses import asdict
import pytest

from tests.test_service_auth import public_app,sign_in
from tests.test_service_foundation import foundation
from tests.test_service_analysis import wait


def test_offline_game_and_persistent_match_keep_three_rounds_equal():
    from guandan.game import Game
    from guandan.match import Match
    from guandan.service.compute import fallback
    from guandan.card import Card
    from guandan.transitions import settle_round
    class Agent:
        def choose_play(self,view):return [Card.from_id(i) for i in fallback(view)]
    offline=Game([Agent() for _ in range(4)],agent_timeout_ms=0,rng=random.Random(107))
    match=Match();rng=random.Random(107);hint=None
    for number in range(3):
        match.deal([],rng=rng)
        result=offline._play_round(hint)
        for action in offline.action_log:
            assert match.state.current_player==action.player
            assert match.state.trick_number==action.trick_id
            match.act(action.player,[c.id for c in action.cards])
        assert match.state.hands==offline.state.hands
        assert match.state.table==offline.state.table
        assert match.results[-1]==asdict(result)
        assert match.state.round_over and offline.state.round_over
        if number:
            assert match.tribute[-1]['exchanges']==offline.tribute_records[-1]['exchanges']
            assert match.tribute[-1]['anti_tribute']==offline.tribute_records[-1]['anti_tribute']
        _,offline.team_levels,_=settle_round(offline.state,offline.team_levels)
        offline.round_results.append(result);hint=result.positions[0]
        assert match.levels==offline.team_levels


def test_fixed_sampler_mc_does_not_depend_on_real_hidden_assignment():
    from guandan.eval.common import _build_view,_make_arena_agent
    from guandan.arena.scenarios import ALL_SCENARIOS
    from guandan.ai.player_view import PlayerView
    research=_build_view(ALL_SCENARIOS[0]);state=research.research_state
    other=copy.deepcopy(state);hands=list(other.hands);hands[1],hands[3]=hands[3],hands[1]
    # Permute cards within an opponent-size partition so all public sizes match.
    pool=list(state.hands[1]+state.hands[2]+state.hands[3]);pool.reverse();offset=0
    for pid in (1,2,3):
        n=len(state.hands[pid]);hands[pid]=tuple(pool[offset:offset+n]);offset+=n
    other.hands=tuple(hands)
    signatures=[]
    for value in (state,other):
        view=PlayerView(value,0)
        random.seed(71)
        agent,_=_make_arena_agent(dict(id='mc',num_samples=2,time_limit_ms=10000,inner='fast',top_n=2))
        result=agent.analyze(view)
        signatures.append((result.choice.card_ids if result.choice else [],
            [(c.card_ids,c.win_rate) for c in result.candidates]))
    assert signatures[0]==signatures[1]


def test_saved_defaults_apply_to_new_tables_only(foundation):
    from guandan.service.jobs import Jobs
    from guandan.service.rooms import Rooms
    store,vault,user=foundation;jobs=Jobs(store);rooms=Rooms(store,jobs,vault,run=False)
    try:
        a=rooms.create(user,dict(ai='blind'))['room_id']
        store.set_setting('admin_default_config',{'decider':{'model_params':{'blind':{'tempo_weight':4.5}}}})
        b=rooms.create(user,dict(ai='blind'))['room_id']
        assert rooms.rooms[b]['execution_config']['decider']['model_params']['blind']['tempo_weight']==4.5
        assert rooms.rooms[a]['execution_config']!=rooms.rooms[b]['execution_config']
    finally:rooms.close();jobs.close()


def test_commit_wins_cancellation_and_expiry_keeps_receipts(foundation):
    from guandan.service.jobs import Jobs
    store,_,user=foundation;jobs=Jobs(store);entered=threading.Event();release=threading.Event()
    def commit(value,tid):
        entered.set();assert release.wait(3)
        store.set_setting('committed',True)
        return value
    try:
        tid=jobs.submit(user.id,'cpu',lambda tid:{'done':True},callback=commit)
        assert entered.wait(2)
        cancel=threading.Thread(target=jobs.cancel,args=(user.id,tid));cancel.start()
        release.set();cancel.join(3)
        assert not cancel.is_alive()
        assert jobs.get(user.id,tid)['status']=='complete' and store.setting('committed')
        jobs.expire(time.time()+90000)
        item=jobs.get(user.id,tid)
        assert item['status']=='complete' and item['result_expired'] and item['result'] is None
    finally:release.set();jobs.close()


def test_account_disable_fences_running_work(foundation):
    from guandan.service.jobs import Jobs
    from guandan.service.accounts import update_account
    store,_,user=foundation;jobs=Jobs(store);entered=threading.Event();release=threading.Event();commits=[]
    try:
        def work(tid):entered.set();release.wait(3);return {'done':True}
        tid=jobs.submit(user.id,'cpu',work,callback=lambda r,t:commits.append(t))
        assert entered.wait(2);update_account(store,user.id,active=False);release.set()
        jobs.close()
        assert jobs.get(user.id,tid)['status']=='cancelled' and not commits
    finally:release.set();jobs.close()


def test_every_v1_route_and_reference_is_documented(public_app):
    import re
    spec=public_app.extensions['api_contract']
    for rule in public_app.url_map.iter_rules():
        if not rule.rule.startswith('/api/v1/'):continue
        path=re.sub(r'<(?:\w+:)?(\w+)>',r'{\1}',rule.rule[len('/api/v1'):])
        for method in rule.methods-{'HEAD','OPTIONS'}:
            assert method.lower() in spec['paths'][path],(path,method)
    def walk(value):
        if isinstance(value,dict):
            if '$ref' in value:
                node=spec
                for key in value['$ref'].removeprefix('#/').split('/'):node=node[key]
            for child in value.values():walk(child)
        elif isinstance(value,list):
            for child in value:walk(child)
    walk(spec)


def test_v1_primary_flows_return_typed_results(public_app,monkeypatch):
    client,h=sign_in(public_app,role='admin');api='/api/v1'
    for route in ('/catalog','/llm/profiles','/usage','/credentials','/preferences','/admin/users','/admin/profiles',
        '/arena/models','/arena/scenarios','/eval/scenarios','/eval/history','/eval/benchmark/summary','/eval/regression/latest','/eval/tuner/best'):
        response=client.get(api+route);assert response.status_code==200,(route,response.json)
    assert client.get(api+'/eval/history?limit=nope').status_code==400
    rid=client.post(api+'/rooms',json={'ai':'blind'},headers=h).json['room_id']
    for action in ('ready','start'):
        rev=client.get(api+'/rooms/'+rid).json['state_revision']
        response=client.post(api+'/rooms/'+rid+'/commands',json=dict(command_id=uuid.uuid4().hex,
            state_revision=rev,action=action,**({'enabled':True} if action=='ready' else {})),headers=h)
        assert response.status_code==200,response.json
    sent=client.post(api+'/rooms/'+rid+'/analyze',json={'kind':'blind'},headers=h)
    result=wait(client,sent.json['task_id']);assert result['status']=='complete',result
    typed=client.get(api+'/tasks/'+sent.json['task_id']);assert typed.status_code==200,typed.json
    assert typed.json['result']['type']=='analysis'
    scenario=client.get(api+'/arena/scenarios').json['scenarios'][0]['id']
    for route in (f'/arena/scenarios/{scenario}',f'/arena/scenarios/{scenario}/perspectives'):
        response=client.get(api+route);assert response.status_code==200,response.json
    sim=client.post(api+'/arena/sim/init',json={'scenario_id':scenario},headers=h)
    assert sim.status_code==200,sim.json
    sent=client.post(api+'/arena/sim/analyze',json={'sim_id':sim.json['sim_id'],'models':[{'id':'blind'}]},headers=h)
    result=wait(client,sent.json['task_id']);assert result['status']=='complete',result
    typed=client.get(api+'/tasks/'+sent.json['task_id']);assert typed.status_code==200,typed.json
    assert typed.json['result']['type']=='arena_analysis'


def test_actual_llm_admission_is_two_and_cancelled_waiter_is_not_charged(foundation):
    import httpx
    from guandan.service import accounts
    from guandan.service.jobs import Jobs
    from guandan.service.billing import funded_call
    from guandan.ai.llm.transport import ChatCompletionsClient
    store,vault,user=foundation
    users=[user]+[accounts.redeem(store,accounts.invite(store),'payer'+str(i),'long-test-password') for i in range(2)]
    for u in users:vault.put(store,u.id,'bai','test-admission-key')
    jobs=Jobs(store);lock=threading.Lock();started=[];release=threading.Event()
    selection=dict(profile='bai',model='deepseek-v4.1-flash',funding='personal')
    def handler(request):
        with lock:started.append(1)
        assert release.wait(5)
        return httpx.Response(200,json={'model':'mock','choices':[{'message':{'content':'ready'},'finish_reason':'stop'}]})
    def run(uid,tid):
        with funded_call(store,vault,uid,selection,task=tid) as cfg:
            cfg.stream=False
            return ChatCompletionsClient(cfg,transport=httpx.MockTransport(handler)).chat([{'role':'user','content':'test'}])
    try:
        tids=[jobs.submit(u.id,'llm',lambda tid,uid=u.id:run(uid,tid)) for u in users]
        for _ in range(100):
            if len(started)==2:break
            time.sleep(.01)
        assert len(started)==2
        waiting=next(t for t in tids if not store.one('SELECT id FROM calls WHERE task_id=?',(t,)))
        owner=store.one('SELECT owner FROM tasks WHERE id=?',(waiting,))['owner']
        assert jobs.cancel(owner,waiting)
        release.set()
        for _ in range(200):
            if not jobs.pending:break
            time.sleep(.01)
        assert len(started)==2 and store.one('SELECT count(*) n FROM calls')['n']==2
        assert jobs.get(owner,waiting)['status']=='cancelled'
    finally:release.set();jobs.close()


def test_independent_resource_bindings_need_no_environment_switch(tmp_path):
    from guandan.runtime import RuntimeResources
    from guandan.eval.store import store_run,list_runs
    from guandan.ai.llm.cache import get_response_cache as get_cache
    a=RuntimeResources(tmp_path/'a');b=RuntimeResources(tmp_path/'b')
    try:
        with a.bind():
            rid=store_run('benchmark',{},dict(summary=[]))
            assert rid and len(list_runs())==1
            assert get_cache() is a.cache
        with b.bind():
            assert list_runs()==[] and get_cache() is b.cache
        with a.bind():assert len(list_runs())==1
    finally:a.close();b.close()


def test_callback_failure_rolls_back_domain_and_task_together(foundation):
    from guandan.service.jobs import Jobs
    store,_,user=foundation;jobs=Jobs(store)
    def commit(value,tid):
        store.set_setting('must_not_commit',True)
        raise OSError('forced failure')
    try:
        tid=jobs.submit(user.id,'cpu',lambda tid:{'done':True},callback=commit)
        for _ in range(100):
            if tid not in jobs.pending:break
            time.sleep(.01)
        assert jobs.get(user.id,tid)['status']=='failed'
        assert store.setting('must_not_commit') is None
    finally:jobs.close()


def test_room_creation_cannot_invert_commit_database_lock(foundation,monkeypatch):
    from guandan.service.jobs import Jobs
    from guandan.service.rooms import Rooms
    store,vault,user=foundation;jobs=Jobs(store);rooms=Rooms(store,jobs,vault,run=False)
    entered=threading.Event();failures=[]
    original=rooms._save
    def save(*args,**kwargs):
        entered.set()
        return original(*args,**kwargs)
    monkeypatch.setattr(rooms,'_save',save)
    def create():
        try:rooms.create(user,{'ai':'blind'})
        except Exception as exc:failures.append(type(exc).__name__)
    thread=threading.Thread(target=create)
    try:
        with store.connect(write=True):
            thread.start();assert entered.wait(1)
            started=time.monotonic()
            # Same order as a task callback: DB owned, then look up its room.
            with rooms._lock_for('existing-room'):
                assert time.monotonic()-started<.5
        thread.join(2)
        assert not thread.is_alive() and failures==[]
    finally:
        thread.join(6);rooms.close();jobs.close()


def test_completed_llm_task_admits_followup_before_diagnostics_end(foundation,monkeypatch):
    from guandan.service.jobs import Jobs
    from guandan.service import diagnostics
    store,_,user=foundation;jobs=Jobs(store)
    entered=threading.Event();release=threading.Event()
    def emit(*args,**kwargs):
        entered.set();release.wait(2)
    monkeypatch.setattr(diagnostics,'emit',emit)
    try:
        first=jobs.submit(user.id,'llm',lambda tid:{'answer':'done'})
        assert entered.wait(1) and jobs.get(user.id,first)['status']=='complete'
        second=jobs.submit(user.id,'llm',lambda tid:{'answer':'follow-up'})
        assert second!=first
    finally:
        release.set();jobs.close()

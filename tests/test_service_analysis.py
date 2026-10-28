import time
import uuid
import pytest
from tests.test_service_auth import public_app,sign_in
from tests.test_service_rooms import command


def wait(client,tid,path='/api/tasks/'):
    for _ in range(150):
        response=client.get(path+tid)
        value=response.json
        if value['status'] in ('complete','failed','done','error','interrupted','cancelled'):
            return value
        time.sleep(.1)
    pytest.fail('task did not finish')


def test_private_arena_and_queued_analysis(public_app):
    a,ha=sign_in(public_app,'alice');b,hb=sign_in(public_app,'bob')
    scenarios=a.get('/api/arena/scenarios').json['scenarios']
    r=a.post('/api/arena/sim/init',json={'scenario_id':scenarios[0]['id']},headers=ha)
    sid=r.json['sim_id']
    assert b.post('/api/arena/sim/state',json={'sim_id':sid},headers=hb).status_code==404
    response=a.post('/api/arena/sim/analyze',json={'sim_id':sid,'models':[{'id':'blind'}]},headers=ha)
    assert response.status_code==202,response.json
    tid=response.json['task_id']
    assert b.get('/api/tasks/'+tid).status_code==404
    assert b.post('/api/tasks/'+tid+'/cancel',json={},headers=hb).status_code==404
    result=wait(a,tid)
    assert result['status']=='complete',result
    assert result['result']['results'][0]['candidates']


def test_teaching_snapshot_is_frozen_and_no_game_action(public_app,monkeypatch):
    from guandan.ai.llm.transport import ChatCompletionsClient
    a,ha=sign_in(public_app,'alice');b,hb=sign_in(public_app,'bob')
    chosen=dict(profile='bai',model='deepseek-v4.1-flash',funding='personal')
    a.put('/api/credentials/bai',json={'api_key':'mock-api-key-for-coach'},headers=ha)
    rid=a.post('/api/rooms',json={'mode':'practice'},headers=ha).json['room_id']
    command(a,ha,rid,'ready');command(a,ha,rid,'start')
    rev=a.get('/api/rooms/'+rid).json['state_revision']
    made=a.post('/api/coach/sessions',json={'room_id':rid,'selection':chosen},headers=ha)
    creation=wait(a,made.json['task_id'])
    assert creation['status']=='complete',creation
    sid=creation['result']['session_id'];snapshot=creation['result']['snapshot_id']
    captured=[]
    async def fake(self,messages,tracker):
        captured.append(messages[0]['content'])
        return dict(content='{"answer":"这是固定局面的解释","candidate_ids":[]}',usage={'total_tokens':7},model='deepseek-v4.1-flash',finish_reason='stop')
    monkeypatch.setattr(ChatCompletionsClient,'_chat',fake)
    assert b.get('/api/coach/sessions/'+sid).status_code==404
    assert b.post('/api/coach/sessions/'+sid+'/messages',json={'question':'leak'},headers=hb).status_code==404
    for question in ('分析一下','为什么？'):
        sent=a.post('/api/coach/sessions/'+sid+'/messages',json={'question':question},headers=ha)
        result=wait(a,sent.json['task_id'])
        assert result['status']=='complete',result
        assert result['result']['snapshot_id']==snapshot
    assert captured[0]==captured[1]
    assert a.get('/api/rooms/'+rid).json['state_revision']==rev
    command(a,ha,rid,'auto',enabled=True)
    assert a.get('/api/coach/sessions/'+sid).json['stale']
    store=public_app.extensions['service_store']
    assert store.one('SELECT count(*) n FROM calls')['n']==2


def test_eval_admin_job_and_history(public_app):
    a,ha=sign_in(public_app,'admin','admin')
    response=a.post('/api/eval/benchmark',json={'models':[{'id':'blind'}],'max_scenarios':1},headers=ha)
    assert response.status_code==200,response.json
    tid=response.json['job_id'];value=wait(a,tid,'/api/eval/jobs/')
    assert value['status']=='done',value
    assert value['run_id']
    assert a.get('/api/eval/history/'+str(value['run_id'])).status_code==200
    other,hb=sign_in(public_app,'other-admin','admin')
    assert other.get('/api/eval/jobs/'+tid).status_code==404
    assert other.post('/api/eval/jobs/'+tid+'/cancel',json={},headers=hb).status_code==404

"""Versioned response contracts across teaching, settings and research flows."""
import json
import copy
import time
import uuid
import httpx

from tests.test_service_auth import public_app,sign_in
from tests.test_service_foundation import foundation


def completed(client,tid):
    deadline=time.monotonic()+20
    while time.monotonic()<deadline:
        response=client.get('/api/v1/tasks/'+tid)
        assert response.status_code==200,response.json
        task=response.json
        if task['status'] not in ('queued','running'):
            assert task['status']=='complete',task
            return task['result']
        time.sleep(.02)
    raise AssertionError('Versioned task did not finish')


def test_coach_answers_and_followups_keep_typed_snapshot_and_billing(public_app,monkeypatch):
    from guandan.ai.llm import transport
    client,headers=sign_in(public_app)
    uid=client.get('/api/v1/session').json['user']['id']
    store=public_app.extensions['service_store']
    key='test-private-coaching-credential'
    assert client.put('/api/v1/credentials/bai',json={'api_key':key},headers=headers).status_code==200
    scenario=client.get('/api/v1/arena/scenarios').json['scenarios'][0]['id']
    sim=client.post('/api/v1/arena/sim/init',json={'scenario_id':scenario},headers=headers).json
    chosen=dict(profile='bai',model='deepseek-v4.1-flash',funding='personal')
    made=client.post('/api/v1/coach/sessions',json=dict(source='arena',sim_id=sim['sim_id'],selection=chosen,perspective=0),headers=headers)
    assert made.status_code==202,made.json
    frozen=completed(client,made.json['task_id'])['value']
    sent=[];original_client=httpx.AsyncClient
    def provider(request):
        sent.append(json.loads(request.content))
        text=json.dumps(dict(answer='Synthetic explanation of this frozen position.',candidate_ids=[]))
        events=[dict(model='mock-coach',choices=[dict(delta={'content':text},finish_reason=None)],usage={'total_tokens':12}),
                dict(choices=[dict(delta={},finish_reason='stop')])]
        payload=''.join('data: '+json.dumps(event)+'\n\n' for event in events)+'data: [DONE]\n\n'
        return httpx.Response(200,content=payload,headers={'Content-Type':'text/event-stream'})
    monkeypatch.setattr(transport.httpx,'AsyncClient',lambda **kw:original_client(**dict(kw,transport=httpx.MockTransport(provider))))
    for revision in range(2):
        body=dict(question='Explain.' if revision==0 else 'Why?',message_id=uuid.uuid4().hex,session_revision=revision)
        route='/api/v1/coach/sessions/'+frozen['session_id']+'/messages'
        response=client.post(route,json=body,headers=headers)
        assert response.status_code==202,response.json
        result=completed(client,response.json['task_id'])
        assert result['type']=='coach_answer'
        assert result['value']['snapshot_id']==frozen['snapshot_id']
        assert result['value']['session_revision']==revision+1
        assert result['value']['model']=='mock-coach'
        assert client.post(route,json=body,headers=headers).json==response.json
    assert len(sent)==2 and len(sent[1]['messages'])==len(sent[0]['messages'])+2
    assert store.one('SELECT count(*) n FROM calls WHERE user_id=?',(uid,))['n']==2
    assert key not in json.dumps(client.get('/api/v1/usage').json)
    assert key not in json.dumps(store.all('SELECT * FROM calls'))
    status=client.get('/api/v1/coach/sessions/'+frozen['session_id']).json
    assert status['session_revision']==2
    assert client.get('/api/v1/usage').status_code==200


def test_typed_admin_benchmark_history_and_exports(public_app):
    client,headers=sign_in(public_app,role='admin')
    for route in ('/admin/users','/admin/profiles','/eval/scenarios','/eval/regression/latest','/eval/tuner/best'):
        response=client.get('/api/v1'+route)
        assert response.status_code==200,(route,response.json)
    made=client.post('/api/v1/eval/benchmark',json=dict(models=[{'id':'blind'}],max_scenarios=1),headers=headers)
    assert made.status_code==202,made.json
    result=completed(client,made.json['task_id'])
    assert result['type']=='evaluation'
    rid=result['value']['run_id']
    for route in ('/eval/history','/eval/history/'+str(rid),'/eval/benchmark/summary','/eval/export/'+str(rid)):
        response=client.get('/api/v1'+route)
        assert response.status_code==200,(route,response.json)
    for format,mime in [('csv','text/csv'),('html','text/html')]:
        response=client.get('/api/v1/eval/export/'+str(rid)+'?format='+format)
        assert response.status_code==200 and response.mimetype==mime
    response=client.post('/api/v1/tasks/'+made.json['task_id']+'/cancel',json={},headers=headers)
    assert response.json=={'ok':True,'status':'complete'}


def test_profile_change_while_waiting_does_not_charge(foundation):
    from guandan.service.billing import Call,profiles,QuotaError
    from guandan.ai.llm.config import LLMConfig
    import pytest
    store,vault,user=foundation
    chosen=dict(profile='bai',model='deepseek-v4.1-flash',funding='site')
    call=Call(store,user.id,chosen,'test')
    values=copy.deepcopy(profiles(store));values['bai']=dict(values['bai'],api_base_url='https://changed.example/v1')
    store.set_setting('profiles',values)
    with pytest.raises(QuotaError):call.begin(LLMConfig(provider='bai',api_key='unused'))
    assert store.one('SELECT count(*) n FROM calls')['n']==0



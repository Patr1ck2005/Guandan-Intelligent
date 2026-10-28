"""Export the executable API contract and synthetic fixtures without a live account."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def export(destination):
    from guandan.service.web import create_app
    from guandan.service.vault import Vault
    from guandan.service import contracts as c
    from guandan.ai.llm.coach import CoachSession
    from guandan.ai.llm.config import LLMConfig
    from guandan.service.catalog import catalog
    from guandan.eval.store import CURRENT_RULES_VERSION
    work=Path(tempfile.mkdtemp(prefix='guandan-contract-'))
    Vault.initialize(work/'master.key')
    app=create_app(dict(TESTING=True,SECRET_KEY='synthetic-contract-only',SERVICE_DB=str(work/'app.sqlite'),
        MASTER_KEY_FILE=str(work/'master.key'),SCHEDULER=False))
    examples={}
    def add(name,model,value):
        examples[name]={'schema':model.__name__,'value':model.model_validate(value).model_dump(by_alias=True,exclude_unset=True)}
    try:
        spec=app.extensions['api_contract']
        add('session',c.Session,dict(user=dict(id='demo-user',name='示例玩家',role='user'),csrf_token='synthetic-csrf-not-valid'))
        rooms=app.extensions['service_rooms']
        rid=rooms.create(SimpleNamespace(id='demo-user',name='示例玩家'),dict(ai='blind'))['room_id']
        item=rooms.rooms[rid];item['match'].deal([0],seed=47);item['status']='active';item['turn_started']=0
        value=rooms.view(rid,'demo-user');value.update(room_id='demo-room',turn_deadline=120.0)
        add('room',c.Room,value)
        coach=CoachSession(item['match'].view(0),LLMConfig(provider='bai',api_key='synthetic-unused'))
        frozen=dict(coach.describe(),session_id='demo-session',source='room',room_id='demo-room',
                    state_revision=1,session_revision=0,task_id='demo-task')
        add('coach_snapshot',c.CoachSnapshot,frozen)
        answer=dict(source='room',room_id='demo-room',state_revision=1,session_id='demo-session',
            snapshot_id=frozen['snapshot_id'],session_revision=1,answer='这是供界面开发的合成解释，请结合候选及规则事实展示。',
            candidate_ids=[0] if frozen['evidence'] else [],explanation_kind='generated_explanation',model='synthetic',
            provider='fixture',usage={},elapsed_ms=1250.0,cost_usd=None,stale=True,task_id='demo-task')
        add('coach_answer',c.CoachAnswer,answer)
        for status in ('queued','running','complete','failed','cancelled','interrupted'):
            add('task_'+status,c.Task,dict(task_id='demo-task',status=status,kind='llm',room_id='demo-room',
                state_revision=1,created_at=0.0,started_at=None if status=='queued' else 1.0,
                ended_at=None if status in ('queued','running') else 3.0,queued_ms=1000.0,compute_ms=0.0,
                network_ms=1250.0,commit_ms=2.0,result=dict(type='coach_answer',value=answer) if status=='complete' else None,
                error='timeout' if status=='failed' else 'restart_interrupted' if status=='interrupted' else None,
                metadata=dict(operation='coach_answer',rules_version=CURRENT_RULES_VERSION),result_expired=False))
        add('command',c.Command,dict(command_id='demo-command',state_revision=1,action='play',card_ids=[value['game']['hand'][0]['id']]))
        add('error',c.Error,dict(error=dict(code='state_conflict',message='局面已更新，请核对后重新操作',request_id='demo-request',fields=[])))
        # Schema examples are checked by the same Pydantic models as live responses.
        for example in examples.values():
            if example['schema'] in spec['components']['schemas']:
                spec['components']['schemas'][example['schema']].setdefault('examples',[]).append(example['value'])
        destination.mkdir(parents=True,exist_ok=True)
        (destination/'openapi.json').write_text(json.dumps(spec,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (destination/'examples.json').write_text(json.dumps(dict(provenance='Synthetic offline fixtures, seed 47; never production data or runtime acceptance.',examples=examples),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        (destination/'algorithms.json').write_text(json.dumps(catalog(),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        routes=[dict(path=r.rule,methods=sorted(r.methods-{'HEAD','OPTIONS'}),endpoint=r.endpoint,
                     compatibility=r.rule.startswith('/api/') and not r.rule.startswith('/api/v1/'))
                for r in app.url_map.iter_rules()]
        (destination/'routes.json').write_text(json.dumps(routes,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(dict(paths=len(spec['paths']),schemas=len(spec['components']['schemas']),examples=len(examples),destination=str(destination))))
    finally:app.extensions['service_close']()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/'contracts')
    export(parser.parse_args().output)

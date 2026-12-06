"""Reuse personal scenario simulators with owned resources and queued analysis."""
import copy
import hashlib
import json
import math
import threading
import time
import uuid

from flask import jsonify, request, render_template
from flask_login import current_user
from ..arena.simulator import Simulator
from ..arena.scenarios import ALL_SCENARIOS, get_scenario_by_id
from ..eval.common import _make_arena_agent, _build_view, _rank_signature, _cards_json
from ..arena.serialization import _serialize_analyze_result
from ..ai.player_view import PlayerView, ResearchView
from .billing import validate_selection, funded_call, profiles
from .configuration import task_metadata
from .rooms import NotFound, Conflict


def validate_models(store,uid,entries):
    if not isinstance(entries,list) or not 1<=len(entries)<=4:
        raise ValueError('每次请选择 1–4 个模型')
    result=[]
    for entry in entries:
        entry={'id':entry} if isinstance(entry,str) else copy.deepcopy(entry)
        if not isinstance(entry,dict) or entry.get('id') not in ('blind','mc','ismcts','llm','informed','round','exact'):
            raise ValueError('未知模型')
        if entry['id']=='llm':
            if entry.get('params') is not None and not isinstance(entry['params'],dict):
                raise ValueError('模型参数须为对象')
            flat={**entry,**(entry.get('params') or {})}
            if any(k in flat for k in ('api_key','api_base_url','api_key_env','provider','authorization')):
                raise ValueError('公共服务只接受服务配置引用，不接受地址或密钥环境变量')
            selected={k:flat[k] for k in ('profile','model','funding','speed') if k in flat}
            if not selected:
                row=store.one('SELECT value FROM preferences WHERE user_id=?',(uid,))
                selected=json.loads(row['value']) if row else None
            chosen=validate_selection(store,selected)
            revision=hashlib.sha256(json.dumps(profiles(store)[chosen['profile']],sort_keys=True).encode()).hexdigest()[:16]
            result.append(dict(id='llm',label=str(entry.get('label','LLM'))[:80],profile_revision=revision,**chosen))
        else:
            from .catalog import normalize
            defaults=store.setting('admin_default_config',{}).get('decider',{}).get('model_params',{}).get(entry['id'],{})
            result.append(normalize(entry,defaults))
    return result


def cpu_analysis(view,entry):
    if isinstance(view,ResearchView) and entry['id'] not in ('informed','exact'):
        view=view.fair_view()
    agent,name=_make_arena_agent(entry)
    if agent is None:
        raise ValueError('模型无法创建')
    start=time.monotonic()
    result=agent.analyze(view)
    return _serialize_analyze_result(result,view.level,entry['id'],entry.get('label') or name,
                                            (time.monotonic()-start)*1000)


class Arena:
    def __init__(self,store,jobs,vault):
        self.store,self.jobs,self.vault=store,jobs,vault
        self.sims={};self.lock=threading.RLock()

    def get(self,uid,sid):
        item=self.sims.get(sid)
        if not item or item['owner']!=uid or (time.monotonic()-item['seen']>1800 and not self._busy(item)):
            raise NotFound('模拟器不存在或已过期')
        item['seen']=time.monotonic()
        return item

    def _busy(self,item):
        item['tasks']={tid for tid in item.get('tasks',()) if tid in self.jobs.pending}
        return bool(item['tasks'])

    def state(self,item):
        return dict(item['sim'].get_state(),sim_id=item['id'],state_revision=item['revision'])

    def snapshot(self,uid,body):
        with self.lock:
            item=self.get(uid,body.get('sim_id'))
            if body.get('state_revision') not in (None,item['revision']):
                raise Conflict('模拟局面已更新，请重新选择分析')
            pid=body.get('perspective',item['sim'].state.current_player)
            if type(pid) is not int or pid not in range(4):
                raise ValueError('视角须为 0–3')
            return copy.deepcopy(ResearchView(item['sim'].state,pid,item['sim'].action_log)),dict(
                source='arena',sim_id=item['id'],perspective=pid,state_revision=item['revision'])

    def analyze(self,uid,entries,views,meta,benchmark=False):
        entries=validate_models(self.store,uid,entries)
        is_llm=any(e['id']=='llm' for e in entries)
        def work(tid):
            output=[]
            for view,extra in views:
                for entry in entries:
                    if entry['id']=='llm':
                        from ..ai.llm.agent import LLMAgent
                        selected={k:entry[k] for k in ('profile','model','funding','speed')}
                        with funded_call(self.store,self.vault,uid,selected,task=tid) as cfg:
                            result=LLMAgent(cfg).analyze(view.fair_view() if isinstance(view,ResearchView) else view)
                            value=_serialize_analyze_result(result,view.level,'llm',entry['label'],0)
                    else:
                        value=self.jobs.process(cpu_analysis,view,entry,task=tid)
                    if benchmark:
                        choice=value.get('choice') or {}
                        scenario=get_scenario_by_id(extra['scenario_id'])
                        correct=value['pass_chosen'] if scenario.expected_pass else bool(scenario.expected_play and _rank_signature(choice.get('card_ids',[]))==_rank_signature(scenario.expected_play))
                        value.update(model=value['model_id'],correct=correct,choice_type=choice.get('combo_type','NONE'),chosen_cards=choice.get('cards',[]),elapsed_ms=value['metrics']['elapsed_ms'])
                    output.append(dict(value,**extra))
            summary=[]
            if benchmark:
                for name in dict.fromkeys(r['model_name'] for r in output):
                    rows=[r for r in output if r['model_name']==name];n=len(rows);correct=sum(r['correct'] for r in rows)
                    summary.append(dict(model=rows[0]['model'],model_name=name,total=n,correct=correct,accuracy=round(100*correct/n,1),avg_ms=round(sum(r['elapsed_ms'] for r in rows)/n,1)))
            return dict(meta,results=output,summary=summary,task_id=tid)
        with self.lock:
            tid=self.jobs.submit(uid,'llm' if is_llm else 'cpu',work,revision=meta.get('state_revision'),metadata=task_metadata('arena_analysis',entries))
            if meta.get('sim_id') in self.sims:
                self.sims[meta['sim_id']].setdefault('tasks',set()).add(tid)
            return tid


    def initialize(self,uid,body,custom=False):
        if custom:
            hands=body.get('hands',{});table=body.get('table') or [];level=body.get('level',2)
            tp=body.get('table_player',0);cp=body.get('current_player',0)
            if not isinstance(hands,dict) or type(level) is not int or not 2<=level<=14 or type(tp) is not int or tp not in range(4) or type(cp) is not int or cp not in range(4):
                raise ValueError('手牌、级别或座位参数无效')
            normalized={p:hands.get(str(p),[]) for p in range(4)}
            groups=list(normalized.values())+[table]
            if any(not isinstance(g,list) or any(type(i) is not int or i not in range(108) for i in g) for g in groups):
                raise ValueError('牌编号无效')
            flat=[i for g in groups for i in g]
            if len(set(flat))!=len(flat):
                raise ValueError('牌不能重复分配')
            sim=Simulator.from_custom(normalized,table,tp,cp,level)
        else:
            scenario=get_scenario_by_id(body.get('scenario_id'))
            if not scenario:
                raise NotFound('场景不存在')
            sim=Simulator(scenario)
        with self.lock:
            for sid in [sid for sid,i in self.sims.items() if time.monotonic()-i['seen']>1800 and not self._busy(i)]:
                self.sims.pop(sid)
            owned=[sid for sid,i in self.sims.items() if i['owner']==uid]
            if len(owned)>=6:
                inactive=[sid for sid in owned if not self._busy(self.sims[sid])]
                if not inactive:
                    raise ValueError('模拟器均有进行中的任务，请稍后再创建')
                self.sims.pop(min(inactive,key=lambda sid:self.sims[sid]['seen']))
            sid=uuid.uuid4().hex
            item=dict(id=sid,owner=uid,sim=sim,revision=1,seen=time.monotonic(),commands={})
            self.sims[sid]=item
            return self.state(item)

    def read(self,uid,sid):
        with self.lock:
            return self.state(self.get(uid,sid))

    def step(self,uid,body):
        with self.lock:
            item=self.get(uid,body.get('sim_id'));cid=body.get('command_id')
            if not isinstance(cid,str) or not 8<=len(cid)<=80:
                raise ValueError('动作需要幂等 ID')
            fingerprint=json.dumps(body,sort_keys=True)
            if cid in item['commands']:
                prior=item['commands'][cid]
                if prior[0]!=fingerprint:
                    raise Conflict('动作 ID 冲突')
                return prior[1]
            if body.get('state_revision')!=item['revision']:
                raise Conflict('模拟局面已变化')
            sim=item['sim'];pid=body.get('player_id',sim.state.current_player)
            if type(pid) is not int or pid not in range(4):
                raise ValueError('座位无效')
            cards=body.get('card_ids',[])
            if not isinstance(cards,list) or any(type(i) is not int for i in cards) or len(set(cards))!=len(cards):
                raise ValueError('牌编号无效或重复')
            error=sim.apply_pass(pid) if body.get('pass') else sim.apply_play(pid,cards)
            if error:
                raise ValueError(error)
            item['revision']+=1;item['seen']=time.monotonic()
            value=self.state(item);item['commands'][cid]=(fingerprint,value)
            # A simulator's action count is bounded by a single round.
            return value


def install(app):
    arena=Arena(app.extensions['service_store'],app.extensions['service_jobs'],app.extensions['service_vault'])
    app.extensions['service_arena']=arena
    from .arena_queries import install as install_queries
    install_queries(app)

    @app.get('/arena')
    def arena_page():
        return render_template('arena.html')

    def init(custom=False):
        return jsonify(arena.initialize(current_user.id,request.get_json() or {},custom))

    def state():
        return jsonify(arena.read(current_user.id,(request.get_json() or {}).get('sim_id')))

    def step():
        return jsonify(arena.step(current_user.id,request.get_json() or {}))

    def analyze_sim():
        body=request.get_json() or {};uid=current_user.id
        view,source=arena.snapshot(uid,body)
        tid=arena.analyze(uid,body.get('models'),[(view,{})],dict(source,current_player=view.current_player))
        return jsonify(task_id=tid),202

    def analyze_scenario():
        body=request.get_json() or {};scenario=get_scenario_by_id(body.get('scenario_id'))
        pid=body.get('perspective',0)
        if scenario is None or type(pid) is not int or pid not in range(4):
            raise ValueError('场景或视角无效')
        view=_build_view(scenario,perspective=pid)
        meta=dict(perspective=pid,scenario=dict(id=scenario.id,name=scenario.name,category=scenario.category,
              description=scenario.description,level=scenario.level,hand=_cards_json(scenario.hand,scenario.level),
              table=_cards_json(scenario.table or [],scenario.level),table_player=scenario.table_player,
              expected_play=scenario.expected_play,expected_pass=scenario.expected_pass,reasoning=scenario.reasoning))
        return jsonify(task_id=arena.analyze(current_user.id,body.get('models'),[(view,{})],meta)),202

    def benchmark():
        # The administrative Eval Lab provides persistent batch comparisons.
        body=request.get_json() or {}
        scenarios=[s for s in ALL_SCENARIOS if not body.get('category') or s.category==body['category']]
        if not scenarios:
            raise ValueError('当前类别无场景')
        views=[(_build_view(s),dict(scenario_id=s.id,scenario_name=s.name,category=s.category)) for s in scenarios]
        return jsonify(task_id=arena.analyze(current_user.id,body.get('models'),views,{},benchmark=True)),202

    for name,fn in dict(sim_init=lambda:init(False),sim_init_custom=lambda:init(True),sim_state=state,
                        sim_step=step,sim_analyze=analyze_sim,analyze_scenario=analyze_scenario,benchmark=benchmark).items():
        paths={'sim_init':'/api/arena/sim/init','sim_init_custom':'/api/arena/sim/init_custom',
               'sim_state':'/api/arena/sim/state','sim_step':'/api/arena/sim/step',
               'sim_analyze':'/api/arena/sim/analyze','analyze_scenario':'/api/arena/analyze/scenario',
               'benchmark':'/api/arena/benchmark'}
        app.add_url_rule(paths[name],'arena_api.'+name,fn,methods=['POST'])

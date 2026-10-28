"""Administrative evaluation uses the same owned, bounded work service."""
import copy
import json
import math
import threading
import time
from dataclasses import asdict

from flask import request, jsonify, render_template
from flask_login import current_user

from .arena_service import validate_models
from .billing import funded_call
from .compute import fallback, legal_choice
from .configuration import task_metadata
from .rooms import NotFound
from ..card import Card
from ..ai.models.interface import AnalyzeResult, CandidateResult
from ..eval.common import _make_arena_agent
from ..eval.scenario_bank import get_bank, scenario_json
from ..eval.benchmark import run_scenario_benchmark
from ..eval import selfplay


def cpu_agent(view,profile,analysis):
    from ..ai.player_view import ResearchView
    if isinstance(view,ResearchView) and profile['id'] not in ('informed','exact'):
        view=view.fair_view()
    agent,name=_make_arena_agent(profile) if analysis else (selfplay.build_player_agent(profile),profile['id'])
    if analysis:
        return asdict(agent.analyze(view))
    try:
        cards=agent.choose_play(view)
        if not legal_choice(view,cards):
            return fallback(view)
        return [c.id for c in cards]
    except Exception:
        return fallback(view)


class ProxyAgent:
    """Retain choose_play/AnalyzeResult contracts; credentials resolve per call."""
    def __init__(self,service,uid,tid,profile):
        self.service,self.uid,self.tid,self.profile=service,uid,tid,profile
        self.last_decision=None
        self.decisions=[]
        self.name=profile.get('label',profile['id'])

    def analyze(self,view):
        svc=self.service
        if self.profile['id']=='llm':
            from ..ai.llm.agent import LLMAgent
            selected={k:self.profile[k] for k in ('profile','model','funding','speed')}
            with funded_call(svc.store,svc.vault,self.uid,selected,task=self.tid) as cfg:
                agent=LLMAgent(cfg);result=agent.analyze(view)
                self.last_decision=agent.last_decision;self.decisions.append(self.last_decision)
                return result
        raw=svc.jobs.process(cpu_agent,view,self.profile,True,task=self.tid)
        raw['candidates']=[CandidateResult(**c) for c in raw['candidates']]
        raw['choice']=CandidateResult(**raw['choice']) if raw['choice'] else None
        return AnalyzeResult(**raw)

    def choose_play(self,view):
        if self.profile['id']=='llm':
            result=self.analyze(view)
            ids=result.choice.card_ids if result.choice else []
        else:
            ids=self.service.jobs.process(cpu_agent,view,self.profile,False,task=self.tid)
        cards=[Card.from_id(i) for i in ids]
        if not legal_choice(view,cards):
            cards=[Card.from_id(i) for i in fallback(view)]
        return cards

    def usage_summary(self):
        return dict(decisions=self.decisions,total=len(self.decisions),
                    tokens=sum(d.get('tokens',0) for d in self.decisions),
                    fallbacks=sum(bool(d.get('fallback')) for d in self.decisions),cost_usd=None)


class Evaluation:
    def __init__(self,store,jobs,vault):
        self.store,self.jobs,self.vault=store,jobs,vault
        self.progress={};self.lock=threading.Lock()

    def launch(self,uid,kind,body):
        with self.lock:
            for tid in list(self.progress):
                row=self.jobs.get(uid,tid)
                if row and row['ended'] and time.time()-row['ended']>600:
                    self.progress.pop(tid,None)
        if body.get('max_workers',1)!=1:
            raise ValueError('公共服务的 CPU 工作进程数固定为 1，请将 workers 设为 1')
        profiles=validate_models(self.store,uid,[body.get('a'),body.get('b')] if kind=='match' else body.get('models',[])) if kind in ('match','benchmark','round_robin') else []
        if kind=='round_robin' and len(profiles)<2:
            raise ValueError('循环赛至少两个模型')
        if kind in ('match','round_robin'):
            games=body.get('n_games',1)
            if type(games) is not int or not 1<=games<=20:
                raise ValueError('每次公共评测支持 1–20 场完整对战')
        scenarios=None
        if kind=='benchmark':
            scenarios=get_bank().filter(category=body.get('category'),source=body.get('source'),difficulty=body.get('difficulty'))
            maximum=int(body.get('max_scenarios',0))
            if maximum>0:
                scenarios=scenarios[:maximum]
            if not scenarios:
                raise ValueError('当前筛选无场景')
        if kind=='generate':
            body={k:body.get(k,d) for k,d in dict(n=10,level=2,max_cards=4,seed=0,time_limit_ms=1000).items()}
            if any(type(v) is not int for v in body.values()) or not 1<=body['n']<=50 or not 2<=body['level']<=14 or not 1<=body['max_cards']<=8 or not 100<=body['time_limit_ms']<=5000:
                raise ValueError('生成范围：1–50 题、1–8 张、100–5000ms')
        if kind=='tuner':
            body=dict(max_candidates=int(body.get('max_candidates',12)),games_per_candidate=int(body.get('games_per_candidate',8)),
                      max_seconds=float(body.get('max_seconds',600)),max_workers=1,base_seed=int(body.get('seed',7000)))
            if not 1<=body['max_candidates']<=60 or not 1<=body['games_per_candidate']<=60 or not 30<=body['max_seconds']<=1200:
                raise ValueError('调参预算超出服务范围（最长 1200 秒）')
        if kind=='regression':
            body=dict(match_n_games=int(body.get('match_n_games',3)),seed=int(body.get('seed',4242)))
            if not 1<=body['match_n_games']<=10:
                raise ValueError('回归对战场数须为 1–10')
        normalized=copy.deepcopy(body)
        if profiles:
            if kind=='match':
                normalized.update(a=profiles[0],b=profiles[1])
            else:
                normalized['models']=profiles
        is_llm=any(p['id']=='llm' for p in profiles)
        generated=[]
        def work(tid):
            def check(done=0,total=1,message='计算中'):
                row=self.jobs.get(uid,tid)
                if row['status']!='running':
                    raise selfplay.JobInterrupted('cancelled')
                with self.lock:
                    self.progress[tid]=dict(progress=done/max(1,total),message=message,detail=self.progress.get(tid,{}).get('detail',{}))
            def live(detail):
                with self.lock:
                    self.progress.setdefault(tid,{})['detail']=detail
            factory=lambda p:ProxyAgent(self,uid,tid,p)
            if kind=='benchmark':
                result=run_scenario_benchmark(scenarios,profiles,progress_cb=check,live_cb=live,
                                                      agent_factory=lambda p:(factory(p),p.get('label',p['id'])))
            elif kind=='match':
                result=selfplay.run_match(profiles[0],profiles[1],n_games=games,base_seed=int(body.get('seed',0)),
                    max_workers=1,progress_cb=check,live_cb=live,agent_factory=factory).to_dict()
            elif kind=='round_robin':
                result=selfplay.run_round_robin(profiles,n_games=games,base_seed=int(body.get('seed',0)),
                    max_workers=1,progress_cb=check,live_cb=live,agent_factory=factory)
            elif kind=='regression':
                from ..eval.regression import run_regression_suite
                result=run_regression_suite(progress_cb=check,live_cb=live,agent_factory=factory,
                    match_n_games=body['match_n_games'],base_seed=body['seed'])
            elif kind=='tuner':
                from ..eval.tuner import TunerBudget,run_tuner
                result=run_tuner(TunerBudget(**body),progress_cb=check,live_cb=live,
                    cancel_check=lambda:not self.jobs.is_running(tid),agent_factory=factory)
            elif kind=='generate':
                from ..eval.scenario_bank import generate_synthetic_scenarios
                generated.extend(generate_synthetic_scenarios(n=body['n'],level=body['level'],
                    max_cards_per_player=body['max_cards'],seed=body['seed'],time_limit_ms=body['time_limit_ms'],
                    progress_cb=check,live_cb=live,solver_factory=lambda **kw:factory(dict(id='exact',**kw))))
                result=dict(generated=len(generated),scenarios=[scenario_json(s) for s in generated])
            check(1,1,'完成')
            return result
        def save(result,tid):
            from ..eval.store import store_run
            run_id=store_run(kind,normalized,result,seed=normalized.get('seed'),notes='public service; owner='+uid)
            if run_id is None:
                raise RuntimeError('Evaluation persistence failed')
            if kind=='generate':
                get_bank().add(generated)
            return dict(result=result,run_id=run_id)
        tid=self.jobs.submit(uid,'llm' if is_llm else 'cpu',work,callback=save,priority=2,metadata=task_metadata('evaluation',dict(kind=kind,**normalized)))
        return tid


def install(app):
    service=Evaluation(app.extensions['service_store'],app.extensions['service_jobs'],app.extensions['service_vault'])
    app.extensions['service_eval']=service
    from .eval_queries import install as install_queries
    install_queries(app)

    @app.get('/eval')
    def eval_page():
        return render_template('eval.html')

    def launch(kind):
        return jsonify(job_id=service.launch(current_user.id,kind,request.get_json() or {}))

    for endpoint,kind in [('generate_scenarios','generate'),('benchmark','benchmark'),('match','match'),
                           ('round_robin','round_robin'),('run_regression','regression'),('tuner','tuner')]:
        path='/api/eval/'+('scenarios/generate' if kind=='generate' else kind)
        app.add_url_rule(path,'eval_api.'+endpoint,lambda kind=kind:launch(kind),methods=['POST'])

    def status(job_id):
        task=service.jobs.get(current_user.id,job_id)
        if not task:
            raise NotFound('任务不存在')
        terminal=task['status'] in ('complete','failed','cancelled','interrupted')
        detail=service.progress.get(job_id,{})
        value=dict(status={'complete':'done','failed':'error','interrupted':'error'}.get(task['status'],'running' if task['status']=='queued' else task['status']),
                   progress=1 if task['status']=='complete' else detail.get('progress',0),
                   message='排队等待' if task['status']=='queued' else detail.get('message',task['status']),
                   result=(task['result'] or {}).get('result'),run_id=(task['result'] or {}).get('run_id'),
                   error=task['error'],detail=detail.get('detail',{}),queued_ms=task['queued_ms'],
                   started_at=task['started'] or task['created'],finished_at=task['ended'])
        return jsonify(value)

    def cancel(job_id):
        if not service.jobs.cancel(current_user.id,job_id):
            raise NotFound('任务不存在')
        return jsonify(cancelled=True)

    def apply_weights():
        from ..eval.tuner import SEARCH_SPACE
        from ..eval.store import get_run
        body=request.get_json() or {};weights=body.get('weights')
        if body.get('run_id'):
            run=get_run(body['run_id'])
            if not run or run['kind']!='tuner':
                raise ValueError('请选择调参结果')
            weights=weights or (run.get('summary') or {}).get('best',{}).get('weights')
        if not isinstance(weights,dict) or not weights or set(weights)-set(SEARCH_SPACE):
            raise ValueError('权重字段无效')
        clean={}
        for key,value in weights.items():
            value=float(value);lo,hi=SEARCH_SPACE[key]
            if not math.isfinite(value) or not lo<=value<=hi:
                raise ValueError('权重超出搜索范围')
            clean[key]=value
        cfg=service.store.setting('admin_default_config',{})
        before=cfg.setdefault('decider',{}).setdefault('model_params',{}).setdefault('blind',{}).copy()
        cfg['decider']['model_params']['blind'].update(clean)
        cfg.setdefault('inner_model',{}).setdefault('model_params',{}).setdefault('blind',{}).update(clean)
        service.store.set_setting('admin_default_config',cfg)
        return jsonify(applied=True,diff={k:{'from':before.get(k),'to':v} for k,v in clean.items()},
                       note='已保存为管理员默认配置；个人模型选择与正在运行的牌桌不变')

    app.add_url_rule('/api/eval/jobs/<job_id>','eval_api.job_status',status)
    app.add_url_rule('/api/eval/jobs/<job_id>/cancel','eval_api.cancel_job',cancel,methods=['POST'])
    app.add_url_rule('/api/eval/tuner/apply','eval_api.tuner_apply',apply_weights,methods=['POST'])

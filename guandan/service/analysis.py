"""Interactive analysis independent of HTTP and browser sessions."""
from dataclasses import asdict
from .billing import funded_call,validate_selection
from .compute import analyze
from .configuration import execution_config,task_metadata
from .rooms import Conflict


class AnalysisService:
    def __init__(self,store,jobs,vault,rooms,arena):
        self.store,self.jobs,self.vault=store,jobs,vault
        self.rooms,self.arena=rooms,arena

    def source_view(self,body,uid,*,check_revision=False):
        source=body.get('source','room')
        if source=='room':
            rid=body.get('room_id')
            view,revision=self.rooms.snapshot(rid,uid)
            if check_revision and body.get('state_revision') not in (None, revision):
                raise Conflict('局面已更新，请重新选择分析')
            return view,dict(source='room',room_id=rid,state_revision=revision)
        if source=='arena':
            # Teaching accepts only the player's public projection, including
            # when the source is an explicitly full-information simulator.
            view,source=self.arena.snapshot(uid,body)
            if check_revision and body.get('state_revision') not in (None, source['state_revision']):
                raise Conflict('模拟局面已更新，请重新选择分析')
            return view.fair_view(),source
        raise ValueError('未知局面来源')

    def launch(self,uid,rid,body):
        view,source=self.source_view(dict(body,source='room',room_id=rid),uid,check_revision=True)
        revision=source['state_revision']
        kind=body.get('kind','mc')
        if kind not in ('llm','mc','blind'):
            raise ValueError('未知分析模型')
        choice=validate_selection(self.store,body.get('selection')) if kind=='llm' else None
        configuration=execution_config(self.store)
        def work(tid):
            if kind=='llm':
                from ..ai.llm.agent import LLMAgent
                with funded_call(self.store,self.vault,uid,choice,rid,tid) as cfg:
                    value=asdict(LLMAgent(cfg).analyze(view))
            else:
                value=self.jobs.process(analyze,view,kind,configuration,task=tid)
            return dict(value,room_id=rid,state_revision=revision,task_id=tid)
        tid=self.jobs.submit(uid,'llm' if kind=='llm' else 'cpu',work,room=rid,revision=revision,
            metadata=task_metadata('analysis',dict(algorithm=kind,parameters=configuration,selection=choice)))
        return dict(task_id=tid,room_id=rid,state_revision=revision)

"""Owned, short-lived coaching. Inference is speculative until task commit."""
import copy
import hashlib
import threading
import time
import uuid

from .rooms import NotFound, Conflict
from .storage import dumps
from .billing import validate_selection, funded_call
from .compute import prepare_coach
from .configuration import task_metadata
from ..ai.llm.coach import CoachSession
from ..ai.llm.client import DeepSeekAPIClient


class Coaching:
    def __init__(self, store, jobs, vault, source_view):
        self.store, self.jobs, self.vault = store, jobs, vault
        self.source_view = source_view
        self.lock = threading.RLock()
        self.sessions = {}

    def get(self, uid, sid):
        item = self.sessions.get(sid)
        if not item or item['owner'] != uid or (time.monotonic()-item['seen'] > 1800 and not self.active(item)):
            raise NotFound('教学会话不存在或已过期')
        return item

    def active(self,item):
        return any(response['task_id'] in self.jobs.pending for _,response in item['commands'].values())

    def create(self, uid, body):
        chosen = validate_selection(self.store, body.get('selection'))
        view, source = self.source_view(body, uid, check_revision=True)
        if not view.my_hand:
            raise ValueError('你已出完手牌，请在下一局分析')
        def work(tid):
            return self.jobs.process(prepare_coach, view, task=tid)
        def commit(prepared, tid):
            coach = CoachSession.from_prepared(prepared)
            now=time.monotonic()
            expired=[sid for sid,item in self.sessions.items() if now-item['seen']>1800 and not self.active(item)]
            owned=[sid for sid,item in self.sessions.items() if item['owner']==uid and sid not in expired]
            removable=[sid for sid in owned if not self.active(self.sessions[sid])]
            while len(owned)>=4:
                if not removable:
                    from .jobs import BusyError
                    raise BusyError('教学会话均有进行中的任务')
                sid=removable.pop(0);owned.remove(sid);expired.append(sid)
            def publish():
                for sid in expired:
                    self.sessions.pop(sid,None)
                self.sessions[coach.id] = dict(owner=uid,coach=coach,selection=chosen,
                    source=source,seen=now,revision=0,commands={})
            self.store.after_commit(publish)
            return dict(coach.describe(),**source,task_id=tid,session_revision=0)
        tid=self.jobs.submit(uid,'cpu',work,room=source.get('room_id'),
                             revision=source.get('state_revision'),callback=commit,commit_lock=self.lock,metadata=task_metadata('coach_snapshot',chosen))
        return dict(task_id=tid)

    def message(self, uid, sid, body):
        question=body.get('question')
        if not isinstance(question,str) or not question.strip() or len(question)>4000:
            raise ValueError('问题须为 1–4000 字符')
        cid=body.get('message_id') or uuid.uuid4().hex
        if not isinstance(cid,str) or not 8<=len(cid)<=80:
            raise ValueError('消息需要幂等 ID')
        fingerprint=hashlib.sha256(dumps(body).encode()).hexdigest()
        with self.lock:
            item=self.get(uid,sid)
            if cid in item['commands']:
                old=item['commands'][cid]
                if old[0]!=fingerprint:
                    raise Conflict('消息 ID 已用于其他内容')
                return old[1]
            expected=body.get('session_revision',item['revision'])
            if expected!=item['revision']:
                raise Conflict('教学会话已更新，请刷新后重试')
            original=item['coach'];chosen=copy.deepcopy(item['selection']);source=copy.deepcopy(item['source'])
            # Never let a discarded network response mutate shared history.
            draft=CoachSession.from_prepared(copy.deepcopy(original.prepared()))
            draft.id=original.id
            item['seen']=time.monotonic()
            def work(tid):
                with funded_call(self.store,self.vault,uid,chosen,source.get('room_id'),tid) as cfg:
                    draft.config=cfg;draft.client=DeepSeekAPIClient(cfg)
                    result=draft.ask(question)
                result['stale']=self.stale(source,uid)
                return dict(result,**source,task_id=tid,session_revision=expected+1)
            def commit(result,tid):
                live=self.get(uid,sid)
                if live['revision']!=expected:
                    raise Conflict('教学会话已更新')
                self.store.after_commit(lambda:live.update(coach=draft,revision=expected+1,seen=time.monotonic()))
                return result
            tid=self.jobs.submit(uid,'llm',work,room=source.get('room_id'),revision=source.get('state_revision'),
                                 callback=commit,commit_lock=self.lock,metadata=task_metadata('coach_answer',chosen))
            response=dict(task_id=tid,session_id=sid,snapshot_id=original.snapshot_id,session_revision=expected)
            item['commands'][cid]=(fingerprint,response)
            return response

    def stale(self, source, uid):
        try:
            _,fresh=self.source_view(source,uid)
            return fresh!=source
        except ValueError:
            return True

    def status(self, uid, sid):
        with self.lock:
            item=self.get(uid,sid)
            item['seen']=time.monotonic()
            return dict(stale=self.stale(item['source'],uid),**item['source'],
                        snapshot_id=item['coach'].snapshot_id,session_revision=item['revision'])

"""HTTP commands and frozen teaching sessions; network work only in bounded jobs."""
import copy
import time
from dataclasses import asdict

from flask import request, jsonify
from flask_login import current_user

from .rooms import Rooms, Conflict, NotFound
from .billing import validate_selection, funded_call
from .compute import analyze, prepare_coach
from ..ai.llm.coach import CoachSession
from ..ai.llm.client import DeepSeekAPIClient
from ..ai.llm.config import LLMConfig


def install(app):
    store=app.extensions['service_store'];jobs=app.extensions['service_jobs'];vault=app.extensions['service_vault']
    rooms=Rooms(store,jobs,vault,run=app.config['SCHEDULER'])
    app.extensions['service_rooms']=rooms
    import atexit
    atexit.register(rooms.close)
    coaches={}
    import threading
    coach_lock=threading.RLock()

    @app.errorhandler(Conflict)
    def conflict(exc):
        return jsonify(error=str(exc)),409

    @app.errorhandler(NotFound)
    def notfound(exc):
        return jsonify(error=str(exc)),404

    @app.route('/api/rooms',methods=['GET','POST'])
    def tables():
        if request.method=='POST':
            return jsonify(rooms.create(current_user,request.get_json() or {})),201
        return jsonify(rooms=rooms.listing(current_user.id))

    @app.post('/api/rooms/join')
    def join():
        return jsonify(rooms.join(current_user,(request.get_json() or {}).get('token')))

    @app.get('/api/rooms/<rid>')
    def table(rid):
        return jsonify(rooms.view(rid,current_user.id))

    @app.post('/api/rooms/<rid>/presence')
    def presence(rid):
        rooms.presence(rid,current_user.id,(request.get_json() or {}).get('online',True) is True)
        return jsonify(ok=True)

    @app.post('/api/rooms/<rid>/commands')
    def command(rid):
        return jsonify(rooms.command(rid,current_user.id,request.get_json() or {}))

    @app.post('/api/rooms/<rid>/analyze')
    def table_analysis(rid):
        uid=current_user.id
        view,revision=rooms.snapshot(rid,uid)
        body=request.get_json() or {}
        kind=body.get('kind','mc')
        if kind not in ('llm','mc','blind'):
            raise ValueError('未知分析模型')
        choice=validate_selection(store,body.get('selection')) if kind=='llm' else None
        def work(tid):
            if kind=='llm':
                from ..ai.llm.agent import LLMAgent
                with funded_call(store,vault,uid,choice,rid,tid) as cfg:
                    value=asdict(LLMAgent(cfg).analyze(view))
            else:
                value=jobs.process(analyze,view,kind,task=tid)
            value.update(room_id=rid,state_revision=revision,task_id=tid)
            return value
        tid=jobs.submit(uid,'llm' if kind=='llm' else 'cpu',work,room=rid,revision=revision)
        return jsonify(task_id=tid,room_id=rid,state_revision=revision),202

    def source_view(body,uid):
        if body.get('source','room')=='room':
            rid=body.get('room_id')
            view,revision=rooms.snapshot(rid,uid)
            return view,dict(source='room',room_id=rid,state_revision=revision)
        if body.get('source')=='arena':
            service=app.extensions.get('service_arena')
            if not service:
                raise ValueError('竞技场尚不可用')
            return service.snapshot(uid,body)
        raise ValueError('未知局面来源')

    @app.post('/api/coach/sessions')
    def create_coach():
        body=request.get_json() or {};uid=current_user.id
        chosen=validate_selection(store,body.get('selection'))
        view,source=source_view(body,uid)
        if not view.my_hand:
            raise ValueError('你已出完手牌，请在下一局分析')
        # Evidence construction is CPU work too. No external call at creation.
        def work(tid):
            coach=CoachSession.from_prepared(jobs.process(prepare_coach,view,task=tid))
            with coach_lock:
                now=time.monotonic()
                for sid in [sid for sid,item in coaches.items() if now-item['seen']>1800]:
                    coaches.pop(sid)
                owned=[sid for sid,item in coaches.items() if item['owner']==uid]
                while len(owned)>=4:
                    coaches.pop(owned.pop(0))
                coaches[coach.id]=dict(owner=uid,coach=coach,selection=chosen,source=source,seen=now)
            return dict(coach.describe(),**source,task_id=tid)
        return jsonify(task_id=jobs.submit(uid,'cpu',work,room=source.get('room_id'),revision=source.get('state_revision'))),202

    @app.post('/api/coach/sessions/<sid>/messages')
    def coach_message(sid):
        uid=current_user.id;body=request.get_json() or {};question=body.get('question')
        if not isinstance(question,str) or not question.strip() or len(question)>4000:
            raise ValueError('问题须为 1–4000 字符')
        with coach_lock:
            item=coaches.get(sid)
            if not item or item['owner']!=uid or time.monotonic()-item['seen']>1800:
                raise NotFound('教学会话不存在或已过期')
            item['seen']=time.monotonic()
            coach=item['coach'];chosen=copy.deepcopy(item['selection']);source=copy.deepcopy(item['source'])
        def work(tid):
            with funded_call(store,vault,uid,chosen,source.get('room_id'),tid) as cfg:
                coach.config=cfg;coach.client=DeepSeekAPIClient(cfg)
                try:
                    result=coach.ask(question)
                finally:
                    # Do not retain a plaintext key for the lifetime of a coaching conversation.
                    cfg.api_key=''
                try:
                    _,fresh=source_view(source,uid)
                    result['stale']=fresh!=source
                except ValueError:
                    result['stale']=True
            return dict(result,**source,task_id=tid)
        tid=jobs.submit(uid,'llm',work,room=source.get('room_id'),revision=source.get('state_revision'))
        return jsonify(task_id=tid,session_id=sid,snapshot_id=coach.snapshot_id),202

    @app.get('/api/coach/sessions/<sid>')
    def coach_status(sid):
        uid=current_user.id
        with coach_lock:
            item=coaches.get(sid)
            if not item or item['owner']!=uid or time.monotonic()-item['seen']>1800:
                raise NotFound('教学会话不存在或已过期')
            source=item['source']
            try:
                _,fresh=source_view(source,uid)
                stale=fresh!=source
            except ValueError:
                stale=True
            return jsonify(stale=stale,**source,snapshot_id=item['coach'].snapshot_id)

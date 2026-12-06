"""Owned tables, transactional commands, and revision-fenced background decisions."""
import copy
import hashlib
import json
import secrets
import threading
import time
import uuid

from .accounts import digest
from .storage import dumps
from .match import Match
from .compute import decide, fallback, legal_choice, MC_FAST
from .billing import funded_call, validate_selection
from .jobs import BusyError
from .configuration import execution_config, task_metadata
from ..eval.store import CURRENT_RULES_VERSION
from ..rules import RulesEngine


class Conflict(ValueError):
    pass


class NotFound(ValueError):
    pass


class Rooms:
    def __init__(self,store,jobs,vault,run=True):
        self.store,self.jobs,self.vault=store,jobs,vault
        self.lock=threading.RLock()
        # Lock lookup can occur inside a task commit transaction. It must not
        # wait on the room directory lock, which creation holds while saving.
        self.lock_registry=threading.Lock()
        self.rooms={}
        self.room_locks={}
        self.seen={}
        self.pending={}
        self.stop=threading.Event()
        for row in store.all("SELECT * FROM rooms WHERE status NOT IN ('closed','complete')"):
            room=json.loads(row['state'])
            room['match']=Match.load(room['match'])
            room.setdefault('execution_config',copy.deepcopy(MC_FAST))
            if room['status'] in ('active','tribute','paused'):
                room['resume_status']=room.get('resume_status') or room['status']
                if room['resume_status']=='paused':
                    room['resume_status']='tribute' if room['match'].pending else 'active'
                room['status']='paused'
                room['pause_reason']='restart'
                room['revision']+=1
                self._save(room)
            self.rooms[room['id']]=room
        self.thread=None
        if run:
            self.thread=threading.Thread(target=self._loop,name='table-scheduler',daemon=True)
            self.thread.start()

    def _lock_for(self,rid):
        with self.lock_registry:
            return self.room_locks.setdefault(rid,threading.RLock())

    def _update_cpu_gate(self):
        with self.lock:
            active=any(r['status'] in ('active','tribute') for r in self.rooms.values())
        self.jobs.cpu_queue.set_active_tables(active)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(2)

    def _encoded(self,room):
        return dict(room,match=room['match'].dump())

    def _save(self,room,command=None,task=None,new_round=False,events=()):
        with self.store.connect(write=True) as db:
            if task:
                row=db.execute('SELECT status FROM tasks WHERE id=?',(task,)).fetchone()
                if not row or row['status']!='running':
                    return False
            db.execute('INSERT OR REPLACE INTO rooms VALUES (?,?,?,?,?,?,?)',
                       (room['id'],room['owner'],room['invite_digest'],room['revision'],room['status'],
                        dumps(self._encoded(room)),time.time()))
            if command:
                cid,uid,fp=command
                db.execute('INSERT INTO commands VALUES (?,?,?,?,?)',
                           (room['id'],cid,uid,fp,dumps(dict(room_id=room['id'],state_revision=room['revision']))))
            if new_round:
                match=room['match']
                db.execute('INSERT INTO replay_rounds(room_id,round_number,rules_version,format,checkpoint) VALUES (?,?,?,?,?)',
                           (room['id'],match.state.round_number,CURRENT_RULES_VERSION,1,dumps(match.dump())))
            for action,seat,value in events:
                state=room['match'].state
                db.execute("""UPDATE replay_rounds SET events=json_insert(events,'$[#]',json(?)),completed=?
                              WHERE room_id=? AND round_number=? AND rules_version=?""",
                           (dumps([action,seat,value,state.trick_number]),int(state.round_over),room['id'],
                            state.round_number,CURRENT_RULES_VERSION))
        return True

    def _owned(self,rid,uid):
        room=self.rooms.get(rid)
        if room is None:
            row=self.store.one('SELECT state FROM rooms WHERE id=?',(rid,))
            if row:
                room=json.loads(row['state']);room['match']=Match.load(room['match'])
        if not room or uid not in room['members']:
            raise NotFound('牌桌不存在或你未加入')
        return room

    def create(self,user,body):
        mode=body.get('mode','practice');ai=body.get('ai','mc')
        if mode not in ('practice','friends') or ai not in ('mc','llm','blind'):
            raise ValueError('未知牌桌类型或 AI')
        name=body.get('name','一起练习')
        if not isinstance(name,str) or not 1<=len(name.strip())<=40:
            raise ValueError('桌名须为 1–40 个字符')
        selection=validate_selection(self.store,body.get('selection')) if ai=='llm' else None
        llm_seats=body.get('llm_seats',[1]) if ai=='llm' else []
        if not isinstance(llm_seats,list) or (ai=='llm' and not 1<=len(llm_seats)<=4) or any(type(p) is not int or p not in range(4) for p in llm_seats):
            raise ValueError('大模型座位须为 0–3')
        with self.lock:
            if len([r for r in self.rooms.values() if r['status'] not in ('closed','complete')])>=5:
                raise BusyError('当前已有 5 张牌桌，请先结束闲置牌桌')
            token=secrets.token_urlsafe(24)
            rid=uuid.uuid4().hex
            room=dict(id=rid,name=name.strip(),owner=user.id,invite_digest=digest(token),revision=1,
                      status='lobby',mode=mode,ai=ai,selection=selection,llm_seats=llm_seats,execution_config=execution_config(self.store),
                      members={user.id:dict(name=user.name,seat=0,ready=False,auto=False)},
                      match=Match(),turn_started=time.time(),metrics=[],pause_reason=None,resume_status=None)
            self._save(room)
            self.rooms[rid]=room
            self.seen[(rid,user.id)]=time.time()
            return dict(room_id=rid,invite=rid+'.'+token)

    def join(self,user,token):
        if not isinstance(token,str) or '.' not in token:
            raise ValueError('房间邀请码无效')
        rid,secret=token.split('.',1)
        with self._lock_for(rid):
            room=self.rooms.get(rid)
            if not room or not secrets.compare_digest(room['invite_digest'],digest(secret)):
                raise NotFound('房间邀请码无效')
            if user.id in room['members']:
                return dict(room_id=rid)
            if room['mode']=='practice' or room['status']!='lobby' or len(room['members'])>=4:
                raise ValueError('牌桌无法加入（已开始、已满或为独立练习）')
            candidate=copy.deepcopy(room)
            candidate['members'][user.id]=dict(name=user.name,seat=None,ready=False,auto=False)
            candidate['revision']+=1
            self._save(candidate)
            self.rooms[rid]=candidate
            self.seen[(rid,user.id)]=time.time()
            return dict(room_id=rid)

    def presence(self,rid,uid,online=True):
        with self._lock_for(rid):
            room=self._owned(rid,uid)
            self.seen[(rid,uid)]=time.time() if online else 0
            if online and room['status']=='paused' and room['pause_reason']=='offline':
                candidate=copy.deepcopy(room)
                candidate.update(status=candidate['resume_status'],pause_reason=None,turn_started=time.time())
                candidate['revision']+=1
                self._save(candidate)
                self.rooms[rid]=candidate

    def view(self,rid,uid):
        with self._lock_for(rid):
            room=self._owned(rid,uid)
            member=room['members'][uid];pid=member['seat']
            pending=self.pending.get(rid)
            own_task=pending if pending and self.jobs.get(uid,pending) else None
            return dict(room_id=rid,state_revision=room['revision'],task_id=own_task,
                        name=room['name'],owner=room['owner'],viewer_id=uid,seat=pid,status=room['status'],
                        mode=room['mode'],ai=room['ai'],selection=room['selection'],llm_seats=room.get('llm_seats',[]),
                        members=[dict(user_id=u,**m,online=time.time()-self.seen.get((rid,u),0)<30)
                                 for u,m in room['members'].items()],
                        game=room['match'].public(pid) if pid is not None else None,
                        thinking=bool(pending),turn_deadline=room['turn_started']+120,
                        pause_reason=room['pause_reason'],metrics=room['metrics'][-12:],
                        allowed_actions=self.allowed_actions(room,uid,bool(pending)))

    @staticmethod
    def allowed_actions(room,uid,thinking):
        owner=uid==room['owner']
        member=room['members'][uid]
        seat=member['seat']
        status=room['status']
        match=room['match']
        actions=['close'] if owner and status not in ('complete','closed') else []
        if status=='lobby':
            actions+=['seat']
            if not owner:
                actions+=['leave']
            elif room['mode']=='friends':
                actions+=['invite']
            if seat is not None:
                actions+=['ready']
            if owner and all(m['ready'] and m['seat'] is not None for m in room['members'].values()):
                actions+=['start']
        elif status=='paused' and owner:
            actions+=['resume']
        elif status=='round_over' and owner:
            actions+=['next']
        elif status in ('active','tribute') and seat is not None:
            actions+=['auto']
            if not thinking and status=='tribute' and any(e['receiver']==seat for e in match.pending):
                actions+=['return']
            if not thinking and status=='active' and not member['auto'] and not match.pending and match.state.current_player==seat:
                actions+=['play']
                state=match.state
                if RulesEngine(state.level).validate_play([],state.hands[seat],state.table,seat,state.finished_positions).is_legal:
                    actions+=['pass']
        return actions

    def rotate_invite(self,rid,uid):
        with self._lock_for(rid):
            room=self._owned(rid,uid)
            if room['owner']!=uid or room['mode']!='friends' or room['status']!='lobby':
                raise Conflict('只有等待开局的好友桌房主可以生成邀请')
            candidate=copy.deepcopy(room)
            token=secrets.token_urlsafe(24)
            candidate['invite_digest']=digest(token)
            self._save(candidate)
            self.rooms[rid]=candidate
            return dict(room_id=rid,invite=rid+'.'+token)

    def listing(self,uid):
        with self.lock:
            return [dict(room_id=r['id'],name=r['name'],status=r['status'],players=len(r['members']))
                    for r in self.rooms.values() if uid in r['members'] and r['status']!='closed']

    def snapshot(self,rid,uid):
        with self._lock_for(rid):
            room=self._owned(rid,uid);pid=room['members'][uid]['seat']
            if pid is None or room['match'].state is None:
                raise ValueError('请先选座并开局')
            return copy.deepcopy(room['match'].view(pid)),room['revision']

    def command(self,rid,uid,body):
        cid=body.get('command_id');expected=body.get('state_revision')
        if not isinstance(cid,str) or not 8<=len(cid)<=80 or type(expected) is not int:
            raise ValueError('动作需要幂等 ID 和预期局面版本')
        fp=hashlib.sha256(dumps(body).encode()).hexdigest()
        with self._lock_for(rid):
            room=self._owned(rid,uid)
            old=self.store.one('SELECT * FROM commands WHERE room_id=? AND command_id=?',(rid,cid))
            if old:
                if old['owner']!=uid or old['fingerprint']!=fp:
                    raise Conflict('动作 ID 已被其他请求使用')
                return json.loads(old['result'])
            if room['revision']!=expected:
                raise Conflict('局面已更新，请核对后重新操作')
            candidate=copy.deepcopy(room)
            self._apply(candidate,uid,body)
            candidate['revision']+=1
            action=body['action']
            seat=room['members'][uid]['seat']
            events=()
            if action=='return':
                events=(('return',seat,body['card_id']),)
            elif action in ('play','pass'):
                events=(('play',seat,body.get('card_ids') if action=='play' else []),)
            self._save(candidate,(cid,uid,fp),new_round=action in ('start','next'),events=events)
            self.rooms[rid]=candidate
            if candidate['status'] in ('closed','complete'):
                self.rooms.pop(rid,None)
                self.seen={k:v for k,v in self.seen.items() if k[0]!=rid}
                task=self.pending.pop(rid,None)
                if task:self.jobs.cancel(candidate['owner'],task)
            self._update_cpu_gate()
            return dict(room_id=rid,state_revision=candidate['revision'])

    def _apply(self,room,uid,body):
        action=body.get('action');member=room['members'][uid];pid=member['seat'];match=room['match']
        owner=room['owner']==uid
        if action=='seat':
            seat=body.get('seat')
            if room['status']!='lobby' or type(seat) is not int or seat not in range(4):
                raise ValueError('当前不能选座')
            if any(m['seat']==seat for u,m in room['members'].items() if u!=uid):
                raise Conflict('该座位已有人')
            member.update(seat=seat,ready=False)
        elif action=='ready':
            if room['status']!='lobby' or pid is None:
                raise ValueError('请先选座')
            member['ready']=bool(body.get('enabled',not member['ready']))
        elif action=='start':
            if not owner or room['status']!='lobby' or not all(m['ready'] and m['seat'] is not None for m in room['members'].values()):
                raise ValueError('仅房主可在全部真人准备后开局')
            if room['ai']=='llm' and body.get('confirm_funding') is not True:
                raise ValueError('请确认房间 AI 使用所选付费来源')
            match.deal([m['seat'] for m in room['members'].values()])
            room.update(status='active',turn_started=time.time())
        elif action=='next':
            if not owner or room['status']!='round_over':
                raise ValueError('仅房主可在结算后开始下一局')
            match.deal([m['seat'] for m in room['members'].values()])
            room.update(status='tribute' if match.pending else 'active',turn_started=time.time())
        elif action in ('play','pass','return'):
            if room['status'] not in ('active','tribute') or pid is None or room['id'] in self.pending:
                raise Conflict('请等待当前决策完成')
            if action=='return':
                match.return_card(pid,body.get('card_id'))
                room['status']='tribute' if match.pending else 'active'
            else:
                match.act(pid,[] if action=='pass' else body.get('card_ids'))
                room['status']='complete' if match.winner is not None else 'round_over' if match.state.round_over else 'active'
            room['turn_started']=time.time()
        elif action=='auto':
            member['auto']=bool(body.get('enabled'))
        elif action=='resume':
            if not owner or room['status']!='paused':
                raise ValueError('仅房主可恢复暂停牌桌')
            room.update(status=room['resume_status'],pause_reason=None,turn_started=time.time())
        elif action=='close':
            if not owner:
                raise ValueError('仅房主可结束牌桌')
            room['status']='closed'
        elif action=='leave':
            if room['status']=='lobby' and not owner:
                room['members'].pop(uid)
            else:
                raise ValueError('开局后离开保留座位；可关闭页面或由房主结束牌桌')
        else:
            raise ValueError('未知动作')

    def _loop(self):
        while not self.stop.wait(.25):
            try:
                self.tick()
            except Exception:
                # Keep scheduler alive; failures do not write unvalidated game state.
                import logging
                logging.getLogger(__name__).exception('Table scheduler failed')

    def tick(self):
        self._update_cpu_gate()
        with self.lock:
            ids=list(self.rooms)
        for rid in ids:
            with self._lock_for(rid):
                room=self.rooms.get(rid)
                if room is None:
                    continue
                if room['status'] in ('closed','complete'):
                    self.rooms.pop(rid,None);self.pending.pop(rid,None)
                    self.seen={k:v for k,v in self.seen.items() if k[0]!=rid}
                    continue
                tid=self.pending.get(rid)
                now=time.time()
                account=self.store.one('SELECT active FROM users WHERE id=?',(room['owner'],))
                if account and not account['active'] and room['status'] in ('active','tribute'):
                    if tid:self.jobs.cancel(room['owner'],tid)
                    candidate=copy.deepcopy(room)
                    candidate.update(resume_status=room['status'],status='paused',pause_reason='account_disabled')
                    candidate['revision']+=1
                    self._save(candidate);self.rooms[rid]=candidate
                    continue
                if room['status'] in ('active','tribute') and all(
                        now-self.seen.get((rid,uid),0)>30 for uid in room['members']):
                    # A queued model request must not start after everybody leaves.
                    # Already-sent HTTP cannot be uncharged; cancellation fences its result.
                    if tid:
                        self.jobs.cancel(room['owner'],tid)
                        self.pending.pop(rid,None)
                    candidate=copy.deepcopy(room)
                    candidate.update(resume_status=room['status'],status='paused',pause_reason='offline')
                    candidate['revision']+=1;self._save(candidate);self.rooms[rid]=candidate
                    continue
                if tid:
                    task=self.store.one('SELECT status FROM tasks WHERE id=?',(tid,))
                    if task and task['status'] in ('failed','cancelled','interrupted','complete'):
                        self.pending.pop(rid,None)
                    else:
                        continue
                if room['status'] not in ('active','tribute'):
                    continue
                if room['status']=='tribute':
                    candidate=copy.deepcopy(room)
                    events=[]
                    for ex in list(candidate['match'].pending):
                        uid=next((u for u,m in room['members'].items() if m['seat']==ex['receiver']),None)
                        if uid and now-self.seen.get((rid,uid),0)<30 and not room['members'][uid]['auto'] and now-room['turn_started']<120:
                            continue
                        legal=candidate['match'].public(ex['receiver'])['pending_returns'][0]['legal_ids']
                        candidate['match'].return_card(ex['receiver'],legal[0])
                        events.append(('return',ex['receiver'],legal[0]))
                    if len(candidate['match'].pending)!=len(room['match'].pending):
                        candidate['revision']+=1
                        if not candidate['match'].pending:
                            candidate.update(status='active',turn_started=now)
                        self._save(candidate,events=events);self.rooms[rid]=candidate
                    continue
                pid=room['match'].state.current_player
                human=next((u for u,m in room['members'].items() if m['seat']==pid),None)
                if human and now-self.seen.get((rid,human),0)<30 and not room['members'][human]['auto'] and now-room['turn_started']<120:
                    continue
                kind=('mc' if room['members'][human]['auto'] else 'blind') if human else (
                    'llm' if room['ai']=='llm' and pid in room.get('llm_seats',[1]) else
                    'mc' if room['ai']=='llm' else room['ai'])
                view=copy.deepcopy(room['match'].view(pid))
                revision=room['revision'];owner=room['owner'];selection=copy.deepcopy(room['selection'])
                configuration=copy.deepcopy(room.get('execution_config') or execution_config(self.store))
                def work(tid,view=view,kind=kind,owner=owner,selection=selection,rid=rid,configuration=configuration):
                    if kind=='llm':
                        try:
                            from ..ai.llm.agent import LLMAgent
                            with funded_call(self.store,self.vault,owner,selection,rid,tid) as cfg:
                                agent=LLMAgent(cfg)
                                cards=agent.choose_play(view)
                                if not legal_choice(view,cards):
                                    return dict(card_ids=fallback(view),metrics=dict(source='fallback',fallback=True,error_category='invalid_output'))
                                return dict(card_ids=[c.id for c in cards],metrics=agent.last_decision)
                        except Exception as exc:
                            return dict(card_ids=fallback(view),metrics=dict(source='fallback',fallback=True,
                                        error_category=getattr(exc,'category','configuration')))
                    try:
                        return self.jobs.process(decide,view,kind,configuration,task=tid)
                    except Exception:
                        return dict(card_ids=fallback(view),metrics=dict(source='fallback',fallback=True,error_category='cpu_timeout'))
                def commit(result,tid,rid=rid,revision=revision,pid=pid):
                    with self._lock_for(rid):
                        current=self.rooms.get(rid)
                        if current is None:
                            return dict(discarded=True,reason="closed")
                        if current['revision']!=revision or current['status']!='active':
                            return dict(discarded=True,reason='stale_revision',room_id=rid,state_revision=revision)
                        candidate=copy.deepcopy(current)
                        candidate['match'].act(pid,result['card_ids'])
                        candidate['revision']+=1;candidate['turn_started']=time.time()
                        match=candidate['match']
                        candidate['status']='complete' if match.winner is not None else 'round_over' if match.state.round_over else 'active'
                        # Opponent explanations can mention their remaining hand. Expose metrics only.
                        metrics={k:v for k,v in (result.get('metrics') or {}).items() if k in {
                            'source','decision_source','fallback','error_category','model','provider','elapsed_ms',
                            'tokens','usage','usage_known','cache_hit','attempts','finish_reason','decision_id','cost_usd'}}
                        metrics.update(player_id=pid,task_id=tid,state_revision=revision)
                        candidate['metrics']=(candidate['metrics']+[metrics])[-200:]
                        if not self._save(candidate,task=tid,events=(('play',pid,result['card_ids']),)):
                            return dict(discarded=True,reason='cancelled')
                        self.store.after_commit(lambda:self.rooms.__setitem__(rid,candidate))
                        return dict(room_id=rid,state_revision=candidate['revision'],metrics=metrics)
                try:
                    tid=self.jobs.submit(owner,'llm' if kind=='llm' else 'cpu',work,room=rid,revision=revision,callback=commit,priority=0,commit_lock=self._lock_for(rid),metadata=task_metadata('room_action',dict(algorithm=kind,parameters=configuration,selection=selection)))
                    self.pending[rid]=tid
                except BusyError:
                    continue

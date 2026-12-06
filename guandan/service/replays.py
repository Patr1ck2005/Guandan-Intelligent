"""Participant-only replay of committed online rounds."""
import json

from flask import jsonify, request
from flask_login import current_user

from .compute import analyze
from .configuration import execution_config, task_metadata
from .rooms import NotFound
from ..eval.store import CURRENT_RULES_VERSION
from ..match import Match


class Replays:
    def __init__(self, store, jobs):
        self.store = store
        self.jobs = jobs

    def listing(self, uid, offset=0):
        rows = self.store.all(
            """SELECT rooms.id, updated, json_extract(state,'$.name') AS name,
                      json_extract(state,'$.match.results') AS results,
                      json_extract(m.value,'$.seat') AS seat
               FROM rooms JOIN json_each(state,'$.members') AS m
               WHERE m.key=? AND json_extract(m.value,'$.seat') IS NOT NULL
               AND json_array_length(state,'$.match.results')>0
               ORDER BY rooms.updated DESC, rooms.id DESC LIMIT 51 OFFSET ?""", (uid, offset))
        rooms = []
        for room in rows[:50]:
            archive = self.store.all(
                """SELECT round_number, json_array_length(events) AS steps FROM replay_rounds
                   WHERE room_id=? AND completed=1 AND format=1 AND rules_version=?""",
                (room['id'], CURRENT_RULES_VERSION))
            steps = {r['round_number']: r['steps'] for r in archive}
            rooms.append(dict(room_id=room['id'], name=room['name'], updated_at=room['updated'],
                              seat=room['seat'], rounds=[
                dict(round_number=i, steps=steps.get(i), **result)
                for i, result in enumerate(json.loads(room['results']), 1)]))
        return dict(rooms=rooms, next_offset=offset+50 if len(rows)>50 else None)

    def position(self, uid, rid, number, step):
        record = self.store.one(
            """SELECT r.*, json_extract(m.value,'$.seat') AS seat
               FROM replay_rounds AS r JOIN rooms ON rooms.id=r.room_id
               JOIN json_each(rooms.state,'$.members') AS m
               WHERE r.room_id=? AND r.round_number=? AND m.key=?
               AND json_extract(m.value,'$.seat') IS NOT NULL AND r.completed=1""", (rid, number, uid))
        if not record or record['format']!=1 or record['rules_version']!=CURRENT_RULES_VERSION:
            raise NotFound('没有可重放的逐手记录')
        events = json.loads(record['events'])
        if not 0<=step<=len(events):
            raise NotFound('复盘步骤不存在')
        match = Match.load(json.loads(record['checkpoint']))
        trick_starts = {str(match.state.trick_number):0}
        for i,event in enumerate(events,1):
            if len(event)==4:
                trick_starts.setdefault(str(event[3]),i)
        for event in events[:step]:
            action,seat,value = event[:3]
            if action=='return':
                match.return_card(seat,value)
            else:
                match.act(seat,value)
        return match, record['seat'], len(events), trick_starts

    @staticmethod
    def can_analyze(match, seat):
        return not match.state.round_over and not match.pending and seat==match.state.current_player

    def launch(self, uid, rid, number, step, kind):
        match, seat, _, _ = self.position(uid,rid,number,step)
        if not self.can_analyze(match,seat):
            raise ValueError('仅可分析本人尚未出牌的回合')
        view = match.view(seat)
        configuration = execution_config(self.store)

        def work(tid):
            result = self.jobs.process(analyze,view,kind,configuration,task=tid)
            return dict(result,room_id=rid,replay_round=number,replay_step=step,task_id=tid)

        metadata = task_metadata('analysis',dict(algorithm=kind,parameters=configuration,
                                                  replay_round=number,replay_step=step))
        return self.jobs.submit(uid,'cpu',work,room=rid,metadata=metadata)


def install(app):
    replays = Replays(app.extensions['service_store'],app.extensions['service_jobs'])
    app.extensions['service_replays'] = replays

    @app.get('/api/replays')
    def replay_list():
        offset = request.args.get('offset',0,type=int)
        if not 0<=offset<=100000:
            raise ValueError('复盘列表页码无效')
        return jsonify(replays.listing(current_user.id,offset))

    @app.get('/api/replays/<rid>/<int:number>/<int:step>')
    def replay_position(rid,number,step):
        match,seat,count,tricks = replays.position(current_user.id,rid,number,step)
        return jsonify(room_id=rid,round_number=number,step=step,steps=count,
                       rules_version=CURRENT_RULES_VERSION,can_analyze=replays.can_analyze(match,seat),trick_starts=tricks,
                       game=match.public(seat))

    @app.post('/api/replays/<rid>/<int:number>/<int:step>/analyze')
    def replay_analyze(rid,number,step):
        kind = (request.get_json() or {}).get('kind','mc')
        if kind not in ('mc','blind'):
            raise ValueError('复盘支持算法分析')
        return jsonify(task_id=replays.launch(current_user.id,rid,number,step,kind)),202

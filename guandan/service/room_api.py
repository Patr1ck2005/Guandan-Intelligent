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

    @app.post('/api/rooms/<rid>/invite')
    def rotate_invite(rid):
        return jsonify(rooms.rotate_invite(rid,current_user.id))

    @app.post('/api/rooms/<rid>/commands')
    def command(rid):
        return jsonify(rooms.command(rid,current_user.id,request.get_json() or {}))

    from .analysis import AnalysisService
    analysis=AnalysisService(store,jobs,vault,rooms,app.extensions['service_arena'])
    app.extensions['service_analysis']=analysis

    @app.post('/api/rooms/<rid>/analyze')
    def table_analysis(rid):
        return jsonify(analysis.launch(current_user.id,rid,request.get_json() or {})),202

    from .coaching import Coaching
    coaching=Coaching(store,jobs,vault,analysis.source_view)
    app.extensions['service_coaching']=coaching

    @app.post('/api/coach/sessions')
    def create_coach():
        return jsonify(coaching.create(current_user.id,request.get_json() or {})),202

    @app.post('/api/coach/sessions/<sid>/messages')
    def coach_message(sid):
        return jsonify(coaching.message(current_user.id,sid,request.get_json() or {})),202

    @app.get('/api/coach/sessions/<sid>')
    def coach_status(sid):
        return jsonify(coaching.status(current_user.id,sid))

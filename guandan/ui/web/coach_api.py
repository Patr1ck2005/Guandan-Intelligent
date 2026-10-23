"""Browser-owned, short-lived teaching sessions bound to frozen public views."""
import copy
import threading
import time
import uuid

from flask import Blueprint, jsonify, request, session

from ...ai.llm.coach import CoachSession
from ...ai.llm.config import LLMConfig, PROVIDERS, public_config
from ...ai.llm.client import LLMClientError
from ...ai.llm.context import public_snapshot, snapshot_id
from ...ai.player_view import PlayerView

coach_bp = Blueprint("coach_api", __name__)
_sessions = {}
_lock = threading.Lock()
_TTL = 1800


def _owner():
    if "coach_owner" not in session:
        session["coach_owner"] = uuid.uuid4().hex
    return session["coach_owner"]


def _view(source):
    pid = source.get("perspective", 0)
    if type(pid) is not int or not 0 <= pid < 4:
        raise ValueError("玩家视角须为 0–3")
    if source.get("source", "game") == "game":
        from .app import _get_game
        game = _get_game()
        # A game user's own hand is the only private hand available to coaching.
        if pid != game.HUMAN_ID:
            raise ValueError("游戏教练仅使用你的玩家视角 P0")
        with game._lock:
            if game.state is None:
                raise ValueError("请先创建牌局")
            return copy.deepcopy(PlayerView(game.state, pid, game.action_log, game._tribute_records))
    if source.get("source") == "arena":
        from .arena_api import _get_sim
        sim = _get_sim(source.get("sim_id"))
        if sim is None:
            raise ValueError("请先初始化竞技场模拟局面")
        with sim.lock:
            return copy.deepcopy(PlayerView(sim.state, pid, sim.action_log))
    raise ValueError("未知局面来源")


@coach_bp.get("/api/llm/profiles")
def profiles():
    from ...ai.registry import get_schema
    return jsonify(providers=PROVIDERS, params=get_schema()["decider"]["models"]["llm"]["params"],
                   defaults=LLMConfig(provider="bai").public())


@coach_bp.post("/api/coach/sessions")
def create_session():
    data = request.get_json(silent=True) or {}
    try:
        view = _view(data)
        if not view.my_hand:
            raise ValueError("此玩家已经出完手牌")
        cfg = public_config(data.get("config") or {"provider": "bai"})
        if not isinstance(cfg, dict):
            raise ValueError("配置须为对象")
        cfg = {k: v for k, v in cfg.items() if k in LLMConfig.__dataclass_fields__}
        coach = CoachSession(view, LLMConfig(**cfg))
        source = {k: data[k] for k in ("source", "sim_id", "perspective") if k in data}
        owner = _owner()
        with _lock:
            now = time.monotonic()
            for key in [k for k, v in _sessions.items() if now - v[0] > _TTL]:
                _sessions.pop(key)
            if len(_sessions) >= 128:
                _sessions.pop(min(_sessions, key=lambda k: _sessions[k][0]))
            _sessions[coach.id] = (now, owner, source, coach)
        return jsonify(coach.describe()), 201
    except (ValueError, TypeError) as exc:
        return jsonify(error=str(exc)), 400


@coach_bp.post("/api/coach/sessions/<sid>/messages")
def message(sid):
    owner = _owner()
    with _lock:
        entry = _sessions.get(sid)
        if entry is None or entry[1] != owner or time.monotonic() - entry[0] > _TTL:
            return jsonify(error="会话不存在或已过期"), 404
        _, _, source, coach = entry
        _sessions[sid] = (time.monotonic(), owner, source, coach)
    try:
        # Neither game lock nor session registry lock is held during HTTP.
        result = coach.ask((request.get_json(silent=True) or {}).get("question"))
        try:
            result["stale"] = snapshot_id(public_snapshot(_view(source))) != coach.snapshot_id
        except ValueError:
            result["stale"] = True
        return jsonify(result)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except LLMClientError as exc:
        return jsonify(error=str(exc), error_category=exc.category, snapshot_id=coach.snapshot_id), 502

"""Protocol, information boundary and frozen teaching acceptance (no live HTTP)."""
import asyncio
import copy
import json
import threading
import time

import httpx
import pytest

from guandan.ai.llm.config import LLMConfig, public_config
from guandan.ai.llm.client import DeepSeekAPIClient, LLMAuthError, LLMClientError, LLMIncompleteError, LLMTimeoutError
from guandan.ai.llm.cache import LLMResponseCache
from guandan.ai.llm.context import public_snapshot
from guandan.ai.llm.coach import CoachSession
from guandan.ai.llm.agent import LLMAgent
from guandan.ai.llm.identity import profile_identity
from guandan.ai.player_view import PlayerView
from guandan.game_state import GameState
from guandan.card import Card
from guandan.table import TableState
from guandan.rules import RulesEngine


def view():
    return PlayerView(GameState(level=5, round_number=1, hands=tuple(
        tuple(Card.from_id(i) for i in ids) for ids in ([0, 1, 2, 3, 4], [13, 14], [26, 27], [39, 40])),
        current_player=0, table=TableState(), trick_number=1), 0)


def completion(content='{"choice":0,"reason":"保留控制牌"}', **extra):
    return {"model": "actual-model", "choices": [{"message": {"content": content}, "finish_reason": "stop"}], **extra}


def client(handler, **kwargs):
    return DeepSeekAPIClient(LLMConfig(provider="bai", api_key="test-secret", stream=False, **kwargs),
                             transport=httpx.MockTransport(handler))


def test_legacy_and_bai_profiles(monkeypatch):
    monkeypatch.setenv("BAI_API_KEY", "test-secret")
    assert LLMConfig().provider == "deepseek"
    c = LLMConfig(provider="bai")
    assert (c.model, c.reasoning_effort, c.max_tokens, c.timeout_s) == ("deepseek-v4.1-flash", "high", 8192, 60)
    assert "test-secret" not in repr(c) and "api_key" not in c.public()
    assert c.api_base_url == "https://api.b.ai/v1"
    assert DeepSeekAPIClient(LLMConfig(api_base_url="https://example.com/v1/")).endpoint == "https://example.com/v1/chat/completions"
    custom = LLMConfig(provider="custom", api_base_url="https://example.com/openai", model="my-model")
    assert DeepSeekAPIClient(custom).endpoint == "https://example.com/openai/chat/completions"
    assert not LLMConfig(use_cache="False").use_cache


@pytest.mark.parametrize("base", ["https://secret@example.com/v1", "https://example.com/?key=secret", "file:///secret"])
def test_reject_credential_urls(base):
    with pytest.raises(ValueError):
        LLMConfig(api_base_url=base)


def test_missing_key_never_calls_http(monkeypatch):
    import guandan.ai.llm.config as config
    monkeypatch.setattr(config, "load_api_key", lambda name: "")
    c = DeepSeekAPIClient(LLMConfig(provider="bai"), transport=httpx.MockTransport(lambda r: pytest.fail("network")))
    with pytest.raises(LLMAuthError):
        c.chat([])
    assert c.attempts == 0


@pytest.mark.parametrize("status,attempts", [(401, 1), (403, 1), (400, 1), (429, 2), (503, 2)])
def test_retry_only_transient(status, attempts):
    c = client(lambda r: httpx.Response(status, json={"error": "private provider body test-secret"}))
    with pytest.raises(LLMClientError) as e:
        c.chat([])
    assert c.attempts == attempts
    assert "test-secret" not in str(e.value)


def test_network_retry_succeeds():
    calls = []
    def respond(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("private network detail")
        return httpx.Response(200, json=completion(usage=None))
    result = client(respond).chat([])
    assert len(calls) == 2 and result["usage"] == {} and result["model"] == "actual-model"


def test_total_deadline():
    async def slow(request):
        await asyncio.sleep(.2)
        return httpx.Response(200, json=completion())
    c = client(slow, timeout_s=.02)
    started = time.monotonic()
    with pytest.raises(LLMTimeoutError):
        c.chat([])
    assert time.monotonic() - started < .15 and c.attempts == 1


def test_stream_empty_events_and_usage():
    events = [{"choices": []}, {"choices": [{"delta": {"content": '{"choice":0}'}}], "model": "actual-stream"},
              {"choices": [{"delta": {}, "finish_reason": "stop"}]}, {"choices": [], "usage": {"total_tokens": 17}}]
    wire = ':heartbeat\n\ndata:\n\n' + ''.join('data: '+json.dumps(e)+'\n\n' for e in events) + 'data: [DONE]\n\n'
    c = DeepSeekAPIClient(LLMConfig(api_key="test", stream=True), transport=httpx.MockTransport(lambda r: httpx.Response(200, text=wire)))
    r = c.chat([])
    assert r["content"] == '{"choice":0}' and r["usage"]["total_tokens"] == 17
    assert r["finish_reason"] == "stop" and r["model"] == "actual-stream"


@pytest.mark.parametrize("data", [ {"choices": []}, {"choices": None},
    {"choices": [{"message": {"content": '{"choice":0}'}, "finish_reason": "length"}]},
    {"choices": [{"message": {"reasoning_content": '{"choice":0}'}, "finish_reason": "stop"}]}])
def test_incomplete_never_used(data):
    c = client(lambda r: httpx.Response(200, json=data))
    with pytest.raises(LLMIncompleteError):
        c.chat([])
    assert c.attempts == 1


@pytest.mark.parametrize("text,mode", [('{"choice":99999}', 'candidate'), ('{"choice":false}', 'candidate'),
    ('{"play":"pass"}', 'free'), ('{"play":[0,0]}', 'free'), ('{"play":[107]}', 'free'), ('[]', 'free')])
def test_invalid_decisions_fall_back_and_not_cached(text, mode, tmp_path):
    a = LLMAgent(LLMConfig(mode=mode, api_key="test"))
    a._cache = LLMResponseCache(str(tmp_path / "cache.json"))
    a._client.chat = lambda *args: {"content": text, "usage": None, "model": "actual"}
    v = view()
    result = a.analyze(v)
    cards = [Card.from_id(i) for i in result.choice.card_ids]
    assert RulesEngine(v.level).validate_play(cards, v.my_hand, v.table, 0, []).is_legal
    assert result.metrics["fallback"] and result.metrics["error_category"] == "invalid_decision"
    assert not a._cache._data


def test_cache_identity_and_billing(tmp_path):
    messages = [{"role": "system", "content": "rules"}]
    a, b = LLMConfig(provider="bai"), LLMConfig(provider="deepseek", model="deepseek-v4.1-flash")
    key = LLMResponseCache.request_key
    assert key(a, messages) != key(b, messages)
    assert key(a, messages) != key(a, [{"role": "system", "content": "other rules"}])
    assert key(a, messages) != key(LLMConfig(provider="bai", reasoning_effort="low"), messages)
    agent = LLMAgent(a); agent._cache = LLMResponseCache(str(tmp_path / "cache.json"))
    agent._client.chat = lambda *args: {"content": '{"choice":0}', "usage": {"total_tokens": 19}, "model": "actual"}
    assert agent.analyze(view()).metrics["decision_source"] == "llm"
    r = agent.analyze(view())
    assert r.metrics["decision_source"] == "cache" and r.metrics["tokens"] == 0
    assert agent.usage_summary()["api_calls"] == 1
    assert profile_identity({"id": "llm", "provider": "bai"}) != profile_identity({"id": "llm", "provider": "bai", "reasoning_effort": "low"})


def test_hidden_cards_do_not_change_play_or_coach_inputs():
    a = view(); b = copy.deepcopy(a)
    assert not hasattr(a, "_state")
    state = b.simulation_state()
    state.hands = (b.my_hand, (Card.from_id(15), Card.from_id(16)), (), ())
    b = PlayerView(state, b.player_id)
    b._opponent_sizes = dict(a._opponent_sizes)
    assert public_snapshot(a) == public_snapshot(b)
    ca, cb = CoachSession(a), CoachSession(b)
    assert ca.messages == cb.messages and ca.snapshot_id == cb.snapshot_id
    captured = []
    agent = LLMAgent(LLMConfig(use_cache=False))
    agent._client.chat = lambda messages, tracker: captured.append(messages) or {"content": '{"choice":0}', "usage": {}, "model": "test"}
    agent.analyze(a); agent.analyze(b)
    assert captured[0] == captured[1]


def test_coach_freezes_and_validates_references():
    v = view(); coach = CoachSession(v)
    original = copy.deepcopy(coach.snapshot)
    v.table.record_pass(1)
    assert coach.snapshot == original
    coach.client.chat = lambda *a: {"content": '{"answer":"分析","candidate_ids":[99999]}'}
    with pytest.raises(LLMClientError):
        coach.ask("为什么")
    assert len(coach.messages) == 1


def test_coach_api_owner_lock_and_no_mutation(monkeypatch):
    from guandan.ui.web import app as webapp, coach_api
    app = webapp.app
    c = app.test_client(); other = app.test_client()
    c.get('/game')
    with c.session_transaction() as s: sid = s['game_id']
    game = webapp._unwrap_game(webapp._games[sid])
    before = public_snapshot(PlayerView(game.state, 0, game.action_log))
    created = c.post('/api/coach/sessions', json={"source": "game", "config": {"provider": "bai"}})
    assert created.status_code == 201
    csid = created.json["session_id"]; frozen = created.json["snapshot_id"]
    def fake_chat(self, messages, tracker):
        acquired = []
        def check():
            ok = game._lock.acquire(blocking=False); acquired.append(ok)
            if ok: game._lock.release()
        t = threading.Thread(target=check); t.start(); t.join(timeout=1)
        assert acquired == [True]
        assert frozen == coach_api._sessions[csid][3].snapshot_id
        return {"content": '{"answer":"胜率未知","candidate_ids":[0]}', "usage": {}, "model": "actual", "elapsed_ms": 1}
    monkeypatch.setattr(DeepSeekAPIClient, "chat", fake_chat)
    url = f'/api/coach/sessions/{csid}/messages'
    assert other.post(url, json={"question":"越界"}).status_code == 404
    assert c.post('/api/coach/sessions', json={"perspective":1}).status_code == 400
    first = c.post(url, json={"question":"分析"})
    assert first.status_code == 200 and not first.json["stale"]
    assert public_snapshot(PlayerView(game.state, 0, game.action_log)) == before
    game.state.trick_number += 1
    second = c.post(url, json={"question":"追问"})
    assert second.json["stale"] and second.json["snapshot_id"] == frozen


def test_secret_not_in_config_response_or_database(tmp_path):
    from guandan.ui.web.app import app
    from guandan.eval.store import store_run, get_run
    c = app.test_client()
    response = c.post('/api/config', json={"players":{"1":{"decider":"llm","params":{"api_key":"never-save","provider":"bai"}}}})
    assert response.status_code == 200 and "never-save" not in response.text
    assert "never-save" not in (tmp_path / "config.json").read_text()
    rid = store_run('match', {"api_key":"never-save"}, {"a":{"id":"llm","api_key":"never-save"}, "b":{"id":"blind"}, "n_games":1,"a_wins":1,"b_wins":0})
    assert "never-save" not in json.dumps(get_run(rid))


def test_arena_coach_snapshot_keeps_public_actions():
    from guandan.ui.web.app import app
    c = app.test_client()
    sim = c.post('/api/arena/sim/init_custom', json={"hands":{"0":[0,1,2],"1":[13,14],"2":[26,27],"3":[39,40]}, "current_player":0,"level":5}).json
    stepped = c.post('/api/arena/sim/step', json={"sim_id":sim["sim_id"],"player_id":0,"card_ids":[0]})
    assert stepped.status_code == 200
    result = c.post('/api/coach/sessions', json={"source":"arena","sim_id":sim["sim_id"],"perspective":1})
    assert result.status_code == 201
    snapshot = result.json['snapshot']
    assert snapshot['player_id'] == 1 and snapshot['actions'][0]['cards'] == [0]
    assert [c['id'] for c in snapshot['hand']] == [13,14]


def test_game_explanation_is_session_owned():
    from guandan.ui.web import app as webapp
    a, b = webapp.app.test_client(), webapp.app.test_client()
    a.get('/game'); b.get('/game')
    with a.session_transaction() as s: sid=s['game_id']
    game = webapp._unwrap_game(webapp._games[sid])
    game.llm_decisions[1] = {"decision_id":"private-decision", "snapshot_id":"original", "explanation":"one round"}
    assert a.get('/api/llm_reasoning').json['entries'][0]['decision_id'] == 'private-decision'
    assert b.get('/api/llm_reasoning').json['entries'] == []
    game.start_new_round()
    assert a.get('/api/llm_reasoning').json['entries'] == []


def test_benchmark_separates_llm_profiles_and_keeps_telemetry(monkeypatch):
    from guandan.eval.eval_api import run_scenario_benchmark
    from guandan.arena.scenarios import ALL_SCENARIOS
    from guandan.eval.store import store_run, get_run
    monkeypatch.setattr(DeepSeekAPIClient, 'chat', lambda *a: {"content":'{"choice":0}',"usage":{"total_tokens":7},"model":"actual"})
    profiles=[{"id":"llm","provider":"bai","use_cache":False,"reasoning_effort":effort} for effort in ('high','low')]
    result = run_scenario_benchmark(ALL_SCENARIOS[:1], profiles)
    assert len(result['summary']) == 2
    assert result['summary'][0]['llm_counts']['llm'] == 1
    rid = store_run('benchmark', {"models":profiles}, result)
    saved = get_run(rid)
    assert saved['rules_era'] == 'current'
    assert len(saved['summary']['llm_decisions']) == 2
    assert saved['summary']['llm_decisions'][0]['metrics']['model'] == 'actual'


def test_load_legacy_config_preserves_deepseek():
    from guandan.ui.web.app import _normalize_config
    data = {"players":{"1":{"decider":"llm","params":{"model":"deepseek-chat"}}},
            "decider":{"model_params":{"llm":{"model":"deepseek-reasoner"}}}}
    _normalize_config(data)
    assert data['players'][1]['params']['provider'] == 'deepseek'
    assert data['decider']['model_params']['llm']['provider'] == 'deepseek'


def test_game_suggestion_preserves_unknown_win_rate_and_actual_choice(monkeypatch):
    from guandan.ui.web import app as webapp
    c = webapp.app.test_client(); c.get('/game')
    with c.session_transaction() as s: sid=s['game_id']
    game = webapp._unwrap_game(webapp._games[sid])
    game._game_started = True
    game.state.current_player = 0
    game._ai_running = False
    game.config['players'][0] = {'decider':'llm', 'params':{'provider':'bai','use_cache':False}}
    monkeypatch.setattr(DeepSeekAPIClient,'chat',lambda *args: {'content':'{"choice":1}', 'usage':{}, 'model':'actual-model'})
    response = c.get('/api/suggest')
    assert response.status_code == 200
    data = response.json
    assert data['metrics']['model'] == 'actual-model'
    assert data['candidates'][0]['chosen']
    assert all(x['win_rate'] is None for x in data['candidates'])

import copy
import threading

from guandan.ui.interactive import InteractiveGame


def test_config_invalid_tail_changes_nothing():
    from guandan.ui.web import app as web
    with web.app.test_client() as client:
        old = client.get('/api/config').json['config']
        reply = client.post('/api/config', json={
            'decider': {'default_model': 'blind'}, 'players': {'4': {}}})
        assert reply.status_code == 400
        assert client.get('/api/config').json['config'] == old


def test_config_disk_failure_is_visible_and_rolls_back(monkeypatch):
    from guandan.ui.web import app as web
    with web.app.test_client() as client:
        old = client.get('/api/config').json['config']
        monkeypatch.setattr(web.os, 'replace', lambda *a: (_ for _ in ()).throw(OSError()))
        reply = client.post('/api/config', json={'decider': {'default_model': 'blind'}})
        assert reply.status_code == 503
        assert client.get('/api/config').json['config'] == old


def test_slow_inference_does_not_block_read_and_stale_result_is_discarded(monkeypatch):
    from guandan.ai import registry
    entered, release = threading.Event(), threading.Event()
    class Slow:
        def choose_play(self, view):
            entered.set()
            assert release.wait(3)
            return []
    game = InteractiveGame(agent_timeout_ms=0)
    game.start_new_round()
    game.state.current_player = 1
    game._ai_running = True
    monkeypatch.setattr(registry, 'create_agent_for_player', lambda *a: Slow())
    worker = threading.Thread(target=game.advance_ai)
    worker.start()
    assert entered.wait(1)
    reader = threading.Thread(target=game.get_state)
    reader.start()
    reader.join(.5)
    assert not reader.is_alive()
    game.start_new_round()
    fresh = copy.deepcopy(game.state)
    release.set()
    worker.join(3)
    assert game.state == fresh


def test_get_state_is_pure():
    game = InteractiveGame()
    game.start_new_round()
    game._ai_running = True
    old = copy.deepcopy(game.state)
    revision = game.state_revision
    assert game.get_state() == game.get_state()
    assert game.state == old and game.state_revision == revision

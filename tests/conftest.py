"""Every test owns its storage; reset_for_tests cannot escape this sandbox."""
import os
import tempfile
from pathlib import Path
import pytest

_SESSION_TMP = Path(tempfile.mkdtemp(prefix="guandan-pytest-"))
os.environ["GUANDAN_EVAL_DB"] = str(_SESSION_TMP / "history.sqlite")
os.environ["GUANDAN_SCENARIO_BANK"] = str(_SESSION_TMP / "scenarios.json")
os.environ["GUANDAN_LOG_DIR"] = str(_SESSION_TMP / "logs")

@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    # Unit tests must never fall through a missing mock into a real provider.
    import httpx
    def offline_request(*args, **kwargs):
        raise AssertionError('Real HTTP transport is disabled in pytest; use MockTransport')
    async def offline_async_request(*args, **kwargs):
        raise AssertionError('Real HTTP transport is disabled in pytest; use MockTransport')
    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', offline_request)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, 'handle_async_request', offline_async_request)
    from guandan.eval import store, eval_api
    from guandan.ui.web import app as webapp
    from guandan.ai.llm import cache, tracker
    from guandan.eval import scenario_bank
    store.reset_for_tests(str(tmp_path / "history.sqlite"))
    monkeypatch.setattr(store, "_TEST_DB", str(tmp_path / "history.sqlite"))
    monkeypatch.setenv("GUANDAN_SCENARIO_BANK", str(tmp_path / "scenarios.json"))
    monkeypatch.setattr(scenario_bank, "_bank", scenario_bank.ScenarioBank(scenario_bank.load_curated_scenarios()))
    monkeypatch.setattr(webapp, "_CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(eval_api, "_config_json_path", lambda: str(tmp_path / "config.json"))
    monkeypatch.setattr(cache, "_cache_singleton", cache.LLMResponseCache(str(tmp_path / "cache.json")))
    monkeypatch.setattr(tracker, "_token_tracker", None)
    yield
    store.reset_for_tests(str(_SESSION_TMP / "history.sqlite"))

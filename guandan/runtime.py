"""Explicit per-application resources; legacy CLI defaults remain opt-in fallbacks."""
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path

current_resources = ContextVar('guandan_resources', default=None)
private_runtime = ContextVar('private_runtime', default=False)


class RuntimeResources:
    def __init__(self, directory):
        from .eval.store import HistoryDatabase
        from .eval.scenario_bank import ScenarioBank, load_curated_scenarios
        from .ai.llm.cache import LLMResponseCache
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.history = HistoryDatabase(self.directory/'history.sqlite')
        self.bank = ScenarioBank(load_curated_scenarios(),path=self.directory/'scenarios.json',strict=True)
        self.cache = LLMResponseCache(str(self.directory/'cache.json'))

    @contextmanager
    def bind(self):
        token=current_resources.set(self)
        try:
            yield self
        finally:
            current_resources.reset(token)

    def close(self):
        self.history.close()

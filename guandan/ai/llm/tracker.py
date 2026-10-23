"""Token usage and cost tracking for LLM calls."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float | None = None

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
            cost_usd=None,
        )


class TokenTracker:
    """Tracks token usage and cost per game and across all games."""

    def __init__(self):
        self._call_count: int = 0
        self._game_usage = TokenUsage()
        self._total_usage = TokenUsage()
        self.calls = []

    def record(self, usage: dict, model: str, provider: str = "deepseek"):
        usage = usage or {}
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        total = int(usage.get("total_tokens") or (prompt + completion))
        self.calls.append({"provider": provider, "model": model, "usage": dict(usage), "usage_known": bool(usage), "cost_usd": None})

        entry = TokenUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total,
            cost_usd=None,
        )
        self._game_usage += entry
        self._total_usage += entry
        self._call_count += 1

    @property
    def call_count(self) -> int:
        return self._call_count

    @property
    def game_total(self) -> TokenUsage:
        return self._game_usage

    @property
    def all_time_total(self) -> TokenUsage:
        return self._total_usage

    def reset_game(self):
        self._game_usage = TokenUsage()
        self._call_count = 0
        self.calls = []

    def summary(self) -> str:
        g = self._game_usage
        t = self._total_usage
        return (
            f"LLM tokens — Game: {g.total_tokens} tokens / cost unknown in {self._call_count} calls | "
            f"All-time: {t.total_tokens} tokens / cost unknown"
        )


_token_tracker: TokenTracker | None = None


def get_token_tracker() -> TokenTracker:
    global _token_tracker
    if _token_tracker is None:
        _token_tracker = TokenTracker()
    return _token_tracker

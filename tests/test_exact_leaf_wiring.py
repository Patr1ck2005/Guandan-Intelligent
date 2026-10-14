"""The exact-leaf knob must actually REACH exact_value.

ex24 (exact_below_cards=24) is judged by a match panel; if the exact leaf
never fired, the arm would be a bit-identical fake control and the panel
would measure nothing. This test counts exact_value calls on a small state
(<= 24 cards total) and asserts the wiring works end to end from a registry
profile. The monkeypatch works because mc_decider imports exact_value inside
_run_one_simulation, so the module attribute is resolved at call time.
"""

from __future__ import annotations

import random

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent


def test_exact_leaf_fires_on_small_states(monkeypatch):
    import guandan.ai.models.endgame_solver as solver

    calls = {"n": 0}
    real = solver.exact_value

    def counting(*a, **kw):
        calls["n"] += 1
        return real(*a, **kw)

    monkeypatch.setattr(solver, "exact_value", counting)

    rng = random.Random(5)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    small = GameState(level=2, round_number=1,
                      hands=tuple(tuple(h[:5]) for h in hands),
                      current_player=0, trick_number=1)
    agent = build_player_agent({
        "id": "mc", "num_samples": 1, "time_limit_ms": 120000,
        "inner": "fast", "enumerator": "top_n",
        "exact_below_cards": 24, "exact_time_limit_ms": 300})
    agent.choose_play(PlayerView(small, 0))
    assert calls["n"] > 0, (
        "exact_value was never called on a <=24-card state - the ex24 arm "
        "would be a bit-identical fake control in the panel")


def test_exact_leaf_not_called_when_disabled():
    import guandan.ai.models.endgame_solver as solver

    calls = {"n": 0}
    real = solver.exact_value

    def counting(*a, **kw):
        calls["n"] += 1
        return real(*a, **kw)

    monkeypatch_calls = counting
    rng = random.Random(5)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    small = GameState(level=2, round_number=1,
                      hands=tuple(tuple(h[:5]) for h in hands),
                      current_player=0, trick_number=1)
    agent = build_player_agent({
        "id": "mc", "num_samples": 1, "time_limit_ms": 120000,
        "inner": "fast", "enumerator": "top_n"})
    solver.exact_value = monkeypatch_calls
    try:
        agent.choose_play(PlayerView(small, 0))
    finally:
        solver.exact_value = real
    assert calls["n"] == 0, (
        "exact_value fired with exact_below_cards=0 - the default must keep "
        "the historic rollout-only behaviour")

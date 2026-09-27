"""The random decider is the project's noise floor.

Without it there is no way to distinguish "weak" from "uninformative": if a
model cannot beat uniform-random selection among legal plays, its choices
carry no information, and the fix is completely different from tuning.

Motivation (RESEARCH_NOTES 19/20): the flagship's search was measured WORSE
than the fast heuristic on two of four bots, so the next question is whether
MC's rollout value carries any signal at all. A registered random baseline
makes that answerable - and puts a floor on the benchmark chart.
"""

from __future__ import annotations

import random

from guandan.ai.registry import create_agent_for_player
from guandan.ai.agent import RandomAgent


def _cfg(decider, params=None):
    # The real shape: per-player "params" (or decider.model_params.<id>).
    # The first version of this test used a made-up "decider_params" key, so
    # the params never reached the factory and the test failed on its own
    # fixture rather than on the code.
    p = {"decider": decider}
    if params:
        p["params"] = params
    return {"players": {i: p for i in range(4)},
            "decider": {"default_model": decider}}


def test_random_is_registered_and_constructible():
    a = create_agent_for_player(_cfg("random"), 0)
    assert isinstance(a, RandomAgent)


def test_pass_prob_is_forwarded_not_silently_dropped():
    """Same defect class the project has hit twice: a declared param that
    never reaches the object (registry hop this time)."""
    a = create_agent_for_player(_cfg("random", {"pass_prob": 0.75}), 0)
    assert isinstance(a, RandomAgent)
    assert abs(a.pass_prob - 0.75) < 1e-9, a.pass_prob


def test_random_plays_legal_cards_or_passes():
    from guandan.deck import Deck
    from guandan.game_state import GameState
    from guandan.ai.player_view import PlayerView
    from guandan.rules import RulesEngine
    rng = random.Random(3)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    st = GameState(level=2, round_number=1, hands=tuple(hands),
                   current_player=0, trick_number=1)
    a = RandomAgent(pass_prob=0.0)
    rules = RulesEngine(2)
    for _ in range(40):
        play = a.choose_play(PlayerView(st, 0))
        if not play:
            continue
        res = rules.validate_play(cards=list(play), hand=st.hands[0],
                                  table_state=st.table, player_id=0,
                                  finished_positions=())
        assert res.is_legal, (play, getattr(res, "reason", None))


def test_the_decider_appears_in_the_schema():
    from guandan.ai.registry import get_schema
    models = get_schema()["decider"]["models"]
    assert "random" in models
    assert "pass_prob" in models["random"]["params"]

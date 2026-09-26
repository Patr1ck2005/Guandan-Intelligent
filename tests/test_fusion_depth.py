"""Tests for EPIMC-lite: the rollout's information-consistency depth.

Rationale (arXiv 2408.02380 + this project's own finding that a greedy
INFORMED decider is the worst mid-game decider): the rollout policy is the
source of strategy fusion, because an informed policy plays as if it knew
every hand. `fusion_depth=k` makes the first k plies use the
public-information policy and only then switch to the informed one; k=0
must reproduce the historic behavior exactly.
"""

from __future__ import annotations

import random

from guandan.card import Card
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.agent import BlindAgent
from guandan.ai.mc_decider import MCDecider
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import RandomSampler


class _CountingInner:
    """Legal-play policy that counts how often the rollout consults it."""
    name = "counting"

    def __init__(self):
        self.calls = 0
        self._blind = BlindAgent()

    def choose_play(self, view):
        self.calls += 1
        return self._blind.choose_play(view)


def _small_state(keep=5, level=2):
    rng = random.Random(11)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    kept = tuple(tuple(h[:keep]) for h in hands)
    played = [c for h in hands for c in h[keep:]]
    st = GameState(level=level, round_number=1, hands=kept,
                   current_player=0, trick_number=1)
    st.played_cards = played
    return st


def _inner_calls_for(fusion_depth, seed=17):
    st = _small_state()
    view = PlayerView(st, 0)
    inner = _CountingInner()
    dec = MCDecider(sampler=RandomSampler(), inner=inner, num_samples=1,
                    time_limit_ms=30000, fusion_depth=fusion_depth)
    random.seed(seed)
    pool = dec._build_determinization_pool(view, 1)
    dec._run_one_simulation(view, None, None, sampled=pool[0])
    return inner.calls


def test_fusion_depth_zero_uses_the_inner_policy_throughout():
    calls = _inner_calls_for(0)
    assert calls > 1, "a rollout should consult the policy on many plies"


def test_large_fusion_depth_never_consults_the_inner_policy():
    assert _inner_calls_for(10_000) == 0


def test_fusion_depth_2_delays_but_does_not_remove_the_inner_policy():
    calls = _inner_calls_for(2)
    full = _inner_calls_for(0)
    assert 0 < calls < full, (calls, full)


def test_default_fusion_depth_is_zero():
    dec = MCDecider()
    assert dec.fusion_depth == 0


def test_fusion_depth_is_reproducible():
    assert _inner_calls_for(2, seed=23) == _inner_calls_for(2, seed=23)


def test_fusion_depth_does_not_break_analyze():
    """The decision still produces a legal choice with the knob on."""
    st = _small_state()
    view = PlayerView(st, 0)
    dec = MCDecider(sampler=RandomSampler(), inner=_CountingInner(),
                    num_samples=3, time_limit_ms=30000, fusion_depth=3)
    random.seed(7)
    res = dec.analyze(view)
    assert res.choice is not None
    hand_ids = {c.id for c in view.my_hand}
    for cid in res.choice.card_ids or []:
        assert cid in hand_ids

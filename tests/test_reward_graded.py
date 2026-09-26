"""Tests for the graded (level-differential) reward and its plumbing.

Why this exists: a Guandan round pays 1, 2 or 3 levels (一末 / 一三 / 双上),
so maximizing P(win the round) throws away a 3x payoff spread. The graded
reward returns the expected level swing and must be a strict refinement of
the binary one: same sign (same winner), more information about magnitude.
"""

from __future__ import annotations

import random

from guandan.card import Card
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.sim_core import graded_reward, playout, round_reward


def _state(finished=None, level=2):
    rng = random.Random(3)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    st = GameState(level=level, round_number=1, hands=hands,
                   current_player=0, trick_number=1)
    if finished is not None:
        st.finished_positions = list(finished)
    return st


def test_graded_reward_pays_the_level_gain():
    # teams: {0: 0, 1: 1, 2: 0, 3: 1}
    # 双上: first + second on team 0 -> +3 levels
    assert graded_reward(_state([0, 2, 1]), 0) == 1.0
    # 一三: first and third on team 0 -> +2 levels
    assert graded_reward(_state([0, 1, 2]), 0) == 2 / 3
    # 一末: partner last -> +1 level
    assert graded_reward(_state([0, 1, 3]), 0) == 1 / 3


def test_graded_reward_is_negative_and_mirrored_for_the_loser():
    st = _state([0, 2, 1])                     # team 0 wins with 双上
    assert graded_reward(st, 1) == -1.0         # team 1 lost by 3 levels
    st2 = _state([1, 3, 0])                     # 双上 for team 1
    assert graded_reward(st2, 1) == 1.0
    assert graded_reward(st2, 0) == -1.0


def test_graded_reward_sign_always_matches_binary_reward():
    """The graded reward must be a strict refinement: same winner."""
    for finished in ([0, 2, 1], [0, 1, 2], [0, 1, 3], [1, 3, 0],
                     [2, 0, 3], [3, 1, 2]):
        for team in (0, 1):
            st = _state(list(finished))
            binary = round_reward(st, team)
            graded = graded_reward(st, team)
            assert (graded > 0) == (binary > 0.5), (finished, team)
            assert abs(graded) <= 1.0


def test_graded_reward_falls_back_to_binary_when_not_terminal():
    st = _state()                               # nobody finished
    for team in (0, 1):
        assert graded_reward(st, team) == round_reward(st, team)


def test_playout_uses_the_reward_fn():
    st = _state([0, 2, 1])                      # already terminal
    assert playout(st, lambda s, a: [], 0) == 1.0
    assert playout(st, lambda s, a: [], 1) == 0.0
    sentinel = lambda s, t: 0.42
    assert playout(st, lambda s, a: [], 0, reward_fn=sentinel) == 0.42
    assert playout(st, lambda s, a: [], 0, reward_fn=graded_reward) == 1.0
    assert playout(st, lambda s, a: [], 1, reward_fn=graded_reward) == -1.0


def _small_state(level=2, keep=5):
    rng = random.Random(11)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    kept = tuple(tuple(h[:keep]) for h in hands)
    played = [c for h in hands for c in h[keep:]]
    st = GameState(level=level, round_number=1, hands=kept,
                   current_player=0, trick_number=1)
    st.played_cards = played
    return st


def test_mc_binary_mode_is_unchanged_and_reports_a_probability():
    from guandan.ai.mc_decider import MCDecider
    from guandan.ai.models.informed_scorer import InformedScorer
    from guandan.ai.player_view import PlayerView
    from guandan.ai.sampler import create_sampler

    random.seed(5)
    dec = MCDecider(sampler=create_sampler("random"), inner=InformedScorer(),
                    num_samples=6, time_limit_ms=30000)
    res = dec.analyze(PlayerView(_small_state(), 0))
    assert res.choice is not None
    for c in res.candidates:
        assert 0.0 <= c.win_rate <= 1.0
        assert c.detail["reward"] == "binary"
        # binary mode: the ranking metric IS the win rate
        assert abs(c.score - c.win_rate) < 1e-9


def test_mc_graded_mode_ranks_by_level_swing_but_still_reports_win_rate():
    from guandan.ai.mc_decider import MCDecider
    from guandan.ai.models.informed_scorer import InformedScorer
    from guandan.ai.player_view import PlayerView
    from guandan.ai.sampler import create_sampler

    random.seed(5)
    dec = MCDecider(sampler=create_sampler("random"), inner=InformedScorer(),
                    num_samples=6, time_limit_ms=30000, reward="graded")
    assert dec.reward == "graded"
    res = dec.analyze(PlayerView(_small_state(), 0))
    assert res.choice is not None
    for c in res.candidates:
        # win_rate stays a PROBABILITY even in graded mode
        assert 0.0 <= c.win_rate <= 1.0
        # the ranking metric is the expected level swing in [-1, 1]
        assert -1.0 <= c.score <= 1.0
        assert c.detail["reward"] == "graded"
        assert c.detail["rank_metric"] == c.score
        assert c.detail["samples"] > 0


def test_mc_default_reward_is_binary():
    from guandan.ai.mc_decider import MCDecider
    dec = MCDecider()
    assert dec.reward == "binary" and dec._reward_fn is None

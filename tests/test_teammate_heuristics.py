"""Blind team-structure tests (unified formula).

The pre-refactor per-effect weights (support_teammate_lead etc.) are gone:
one ``team_support`` knob now scales a FIXED public-info sub-structure
(see ai/unified_scorer.py — BLIND_* derived constants). These tests lock
the structure's direction (support low follows, cover opponents, push a
finished teammate) and its scaling behaviour.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from guandan.card import Card, Rank, Suit  # noqa: E402
from guandan.combo import Combo, ComboType  # noqa: E402
from guandan.ai.params import AIParams  # noqa: E402
from guandan.ai.scorer import score_play, teammate_context_score  # noqa: E402
from guandan.ai.unified_scorer import Weights  # noqa: E402


def _card(rank: Rank, suit: Suit = Suit.CLUBS, deck: int = 0) -> Card:
    for i in range(deck * 54, deck * 54 + 54):
        c = Card.from_id(i)
        if c.rank == rank and c.suit == suit:
            return c
    raise ValueError(f"no card {rank} {suit}")


def _single(card: Card) -> Combo:
    return Combo(combo_type=ComboType.SINGLE, cards=(card,),
                 main_rank=card.rank, length=1, level=2)


def test_support_teammate_lead_prefers_low_follow():
    """Teammate owns the table: following low scores higher than covering high."""
    hand = tuple(_card(r) for r in [Rank.THREE, Rank.K])
    low = _single(_card(Rank.THREE))
    high = _single(_card(Rank.K))
    ctx = {"player_id": 0, "last_played_player": 2,  # teammate (seat 2) owns table
           "teammate_passed": False, "finished_positions": []}
    p = AIParams(team_support=2.0)
    s_low = score_play(low, hand, tuple(), low, 2, p, context=ctx)
    s_high = score_play(high, hand, tuple(), low, 2, p, context=ctx)
    assert s_low > s_high, f"low {s_low} should beat high {s_high}"


def test_team_support_scales_linearly():
    """Doubling team_support doubles the team adjustment, zero removes it."""
    hand = tuple(_card(r) for r in [Rank.THREE, Rank.K])
    low = _single(_card(Rank.THREE))
    ctx = {"player_id": 0, "last_played_player": 2,
           "teammate_passed": False, "finished_positions": []}
    s0 = score_play(low, hand, tuple(), low, 2,
                    AIParams(team_support=0.0), context=ctx)
    s1 = score_play(low, hand, tuple(), low, 2,
                    AIParams(team_support=1.0), context=ctx)
    s2 = score_play(low, hand, tuple(), low, 2,
                    AIParams(team_support=2.0), context=ctx)
    base = s1 - s0
    assert base > 0, "teammate-owned table must add a positive team term"
    assert s2 - s0 == pytest_approx(2 * base)


def test_block_opponent_lead_bonus():
    """Opponent owns the table and the partner passed: covering gets a bonus."""
    hand = tuple(_card(r) for r in [Rank.TEN])
    cover = _single(_card(Rank.TEN))
    opp_ctx = {"player_id": 0, "last_played_player": 1,  # opponent owns table
               "teammate_passed": True, "finished_positions": []}
    mate_ctx = {"player_id": 0, "last_played_player": 2,  # teammate owns table
                "teammate_passed": True, "finished_positions": []}
    p = AIParams(team_support=1.0)
    s_opp = score_play(cover, hand, tuple(), cover, 2, p, context=opp_ctx)
    s_mate = score_play(cover, hand, tuple(), cover, 2, p, context=mate_ctx)
    assert s_opp > s_mate, "covering an opponent should outscore overriding a partner"


def test_push_teammate_endgame_bonus():
    """Partner finished: playing more cards scores proportionally higher."""
    hand3 = tuple(_card(r) for r in [Rank.THREE, Rank.FOUR, Rank.FIVE])
    single = _single(_card(Rank.THREE))
    ctx_fin = {"player_id": 0, "last_played_player": -1,
               "teammate_passed": False, "finished_positions": [2]}
    ctx_not = {"player_id": 0, "last_played_player": -1,
               "teammate_passed": False, "finished_positions": []}
    p = AIParams(team_support=1.0)
    s_fin = score_play(single, hand3, hand3[1:], None, 2, p, context=ctx_fin)
    s_not = score_play(single, hand3, hand3[1:], None, 2, p, context=ctx_not)
    assert s_fin - s_not == pytest_approx(1.0 * 1.0)  # BLIND_PUSH × 1 card


def test_bombs_get_half_endgame_bonus():
    """Bombs are precious: endgame push applies at half weight."""
    bomb_cards = [_card(Rank.SIX, Suit.CLUBS), _card(Rank.SIX, Suit.DIAMONDS),
                  _card(Rank.SIX, Suit.HEARTS), _card(Rank.SIX, Suit.SPADES)]
    bomb = Combo(combo_type=ComboType.NORMAL_BOMB, cards=tuple(bomb_cards),
                 main_rank=Rank.SIX, length=4, level=2)
    hand = tuple(bomb_cards) + tuple(_card(r) for r in [Rank.THREE])
    ctx = {"player_id": 0, "last_played_player": -1,
           "teammate_passed": False, "finished_positions": [2]}
    got = teammate_context_score(bomb, None, 2, ctx, AIParams(team_support=1.0))
    assert got == pytest_approx(1.0 * 4 * 0.5), f"bomb bonus {got}"


def test_no_context_neutral():
    """context=None (or empty) returns exactly 0 adjustment."""
    hand = tuple(_card(r) for r in [Rank.THREE])
    single = _single(_card(Rank.THREE))
    p = AIParams(team_support=2.0)
    assert teammate_context_score(single, None, 2, None, p) == 0.0
    assert teammate_context_score(single, None, 2, {}, p) == 0.0
    a = score_play(single, hand, tuple(), None, 2, p, context=None)
    b = score_play(single, hand, tuple(), None, 2, p, context={})
    assert a == b


def test_zero_team_support_disables_team_terms():
    """team_support=0 removes every team term (pure tempo/bomb/control)."""
    hand = tuple(_card(r) for r in [Rank.THREE, Rank.K])
    low = _single(_card(Rank.THREE))
    ctx = {"player_id": 0, "last_played_player": 2,
           "teammate_passed": False, "finished_positions": [2]}
    w_off = Weights(team_support=0.0)
    from guandan.ai.unified_scorer import team_structure_blind
    assert team_structure_blind(low, low, 2, 0, 2, ctx) != 0.0
    # via score_play the scaled contribution vanishes
    s_off = score_play(low, hand, tuple(), low, 2,
                       AIParams(team_support=0.0), context=ctx)
    s_on = score_play(low, hand, tuple(), low, 2,
                      AIParams(team_support=1.0), context=ctx)
    assert s_on > s_off


def pytest_approx(expected, tol=1e-6):
    class _A:
        def __eq__(self, other):
            return abs(other - expected) < tol
    return _A()

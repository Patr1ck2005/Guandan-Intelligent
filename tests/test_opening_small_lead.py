"""Tests for the opening small-lead preference.

Motivation (RESEARCH_NOTES 24): on 40 genuine full-hand opening leads, the
candidate with the highest external value is a SINGLE in 62% of positions and
a PAIR in 25%, while our policy opens with TRIPLE_PAIR / CONSECUTIVE_PAIRS /
STRAIGHT. Section 18's length penalty - tested on 14-card truncated states -
hurt, but the opening regime (full 27-card hands, first leads only) had never
been tested.

The mechanism is deliberately narrow: a bonus for a single/pair lead, only
while holding at least SMALL_LEAD_MIN_CARDS cards (the round's first lead or
two). The drift sweep showed the wider version (bonus active for the whole
opening) repairing the first four decisions and then giving the gain back
deeper into the round.
"""

from __future__ import annotations

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.ai.unified_scorer import (SMALL_LEAD_MIN_CARDS, Weights,
                                       score_terms)


def _cards(displays):
    out = []
    for d in displays:
        for i in range(108):
            c = Card.from_id(i)
            if c.display == d and c not in out:
                out.append(c)
                break
    return tuple(out)


def _hand(n):
    out, seen = [], set()
    for i in range(108):
        c = Card.from_id(i)
        if c.display in seen:
            continue
        out.append(c)
        seen.add(c.display)
        if len(out) >= n:
            break
    return tuple(out)


def _combo(cards):
    return Combo(combo_type=(ComboType.PAIR if len(cards) == 2
                             else ComboType.SINGLE),
                 cards=cards, main_rank=cards[0].rank, length=len(cards),
                 level=2)


def _terms(hand, cards, weight, is_lead=True):
    return score_terms(_combo(cards), pid=0, hand_before=hand,
                       hand_after=tuple(c for c in hand
                                        if c.id not in {x.id for x in cards}),
                       level=2, weights=Weights(opening_small_lead=weight),
                       perspective="blind", context={"is_lead": is_lead})


def test_default_is_off():
    assert Weights().opening_small_lead == 0.0
    hand = _hand(27)
    assert "opening_lead" not in _terms(hand, (hand[0],), 0.0)


def test_single_lead_is_rewarded_at_the_first_lead():
    hand = _hand(27)
    t = _terms(hand, (hand[0],), 3.0)
    assert t.get("opening_lead") == 3.0


def test_pair_lead_is_rewarded_but_not_a_longer_lead():
    hand = _hand(27)
    pair = (hand[0], next(c for c in hand[1:]
                          if c.rank == hand[0].rank))
    if len(pair) == 2:
        t = _terms(hand, pair, 3.0)
        assert t.get("opening_lead") == 3.0
    triple = (hand[0],) + tuple(c for c in hand[1:]
                                if c.rank == hand[0].rank)[:2]
    if len(triple) == 3:
        t = _terms(hand, triple, 3.0)
        assert "opening_lead" not in t


def test_gate_is_narrow_to_the_first_leads():
    """Below SMALL_LEAD_MIN_CARDS the bonus must not fire: the wide version
    repaired the opening and then lost the gain deeper into the round."""
    hand = _hand(SMALL_LEAD_MIN_CARDS - 1)
    assert "opening_lead" not in _terms(hand, (hand[0],), 3.0)
    big = _hand(SMALL_LEAD_MIN_CARDS)
    assert _terms(big, (big[0],), 3.0).get("opening_lead") == 3.0


def test_only_applies_to_leads():
    hand = _hand(27)
    assert "opening_lead" not in _terms(hand, (hand[0],), 3.0, is_lead=False)

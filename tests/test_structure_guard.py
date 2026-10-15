"""The opening structure guard: a mechanism aimed where the deficit is.

Section 21 localised the whole match deficit with a drift curve on genuine
27-card round starts: the bot playing our seats is worth -0.014 levels per
round, our policy on the same seats -0.457, and about 56% of that damage
happens within our FIRST FOUR decisions. Everything after that adds almost
nothing. So the opening - how a full hand is organised and which structures
get broken in the first few leads - is where the work is.

The scorer's tempo term only compares hand COUNTS after a play, and section 18
showed those barely differ between very different plays (3.57 vs 3.59). What
was missing is a PLAN: an explicit decomposition of the hand into intended
plays, which can then be protected while the frame still matters.

`structure_guard` penalises a play that partially consumes a planned structure
of >= 3 cards (playing one whole is exactly what the plan wants). It applies
only while holding >= OPENING_MIN_CARDS, i.e. in the opening, where section 21
says the damage is. One knob, pure public information, no learning.
"""

from __future__ import annotations

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.ai.hand_plan import broken_structures, plan_hand, structure_size
from guandan.ai.unified_scorer import (OPENING_MIN_CARDS, Weights, score_terms)


def _cards(displays):
    out = []
    for d in displays:
        for i in range(108):
            c = Card.from_id(i)
            if c.display == d and c not in out:
                out.append(c)
                break
    return tuple(out)


def _combo(cards):
    return Combo(combo_type=(ComboType.PAIR if len(cards) == 2
                             else ComboType.SINGLE),
                 cards=cards, main_rank=cards[0].rank, length=len(cards),
                 level=2)


def _straight_hand():
    """3,4,5,6,7 of spades plus junk singles."""
    return _cards(["S3", "S4", "S5", "S6", "S7", "S9", "SJ", "SK"])


def test_plan_groups_a_straight_together():
    hand = _straight_hand()
    plan = plan_hand(hand, 2)
    straight = [c for c in hand if c.display.startswith("S") and
                c.display[1:] in ("3", "4", "5", "6", "7")]
    keys = {plan[c.id] for c in straight}
    assert len(keys) == 1, "3-4-5-6-7 must land in one planned structure"
    assert structure_size(plan)[keys.pop()] == 5


def test_plan_groups_plate_and_ace_low_run():
    """钢板 (exactly 2 consecutive triples) and the A-low straight are planable.

    The planner had no 钢板 step at all, and its straight loop started at rank 3
    — both were aligned with the rules fix (section 33), so a hand holding
    333444 used to be shed as two separate triples.
    """
    plate_hand = _cards(["C3", "D3", "S3", "C4", "D4", "S4", "C9", "D9", "HK"])
    plan = plan_hand(plate_hand, 2)
    plate = [c for c in plate_hand if c.display[1] in ("3", "4")]
    keys = {plan[c.id] for c in plate}
    assert len(keys) == 1, "333444 must land in one planned 钢板"
    assert structure_size(plan)[keys.pop()] == 6

    low_hand = _cards(["CA", "D2", "H3", "S4", "C5", "S9", "SJ", "SK"])
    plan2 = plan_hand(low_hand, 2)
    low_run = [c for c in low_hand
               if c.display in ("CA", "D2", "H3", "S4", "C5")]
    keys2 = {plan2[c.id] for c in low_run}
    assert len(keys2) == 1, "A-2-3-4-5 must be planned as one straight"
    assert structure_size(plan2)[keys2.pop()] == 5


def test_taking_one_card_out_of_a_planned_straight_counts_as_a_break():
    hand = _straight_hand()
    plan = plan_hand(hand, 2)
    single = _combo((hand[0],))            # one card of the straight
    assert broken_structures(single, plan) == 1


def test_playing_the_structure_whole_is_not_a_break():
    hand = _straight_hand()
    plan = plan_hand(hand, 2)
    straight = tuple(hand[:5])
    combo = Combo(combo_type=ComboType.STRAIGHT, cards=straight,
                  main_rank=straight[0].rank, length=5, level=2)
    assert broken_structures(combo, plan) == 0


def test_guard_is_off_by_default():
    assert Weights().structure_guard == 0.0
    hand = _straight_hand()
    terms = score_terms(_combo((hand[0],)), pid=0, hand_before=hand,
                        hand_after=hand[1:], level=2, weights=Weights(),
                        perspective="blind", context={"is_lead": True})
    assert "structure" not in terms


def _big_hand(extra=15):
    """A straight plus enough DISTINCT filler cards to be a real opening hand.

    The first version wrote ["S9"] * 13, but the card helper deduplicates by
    display, so the hand came out with 13 cards and the guard correctly stayed
    off - the fixture was wrong, not the code.
    """
    straight = ["S3", "S4", "S5", "S6", "S7"]
    out = list(_cards(straight))
    seen = {c.display for c in out}
    for i in range(108):
        c = Card.from_id(i)
        if c.display in seen:
            continue
        out.append(c)
        seen.add(c.display)
        if len(out) >= len(straight) + extra:
            break
    return tuple(out)


def test_guard_only_applies_while_the_frame_matters():
    hand = _straight_hand()
    # short hand: the opening is over, the guard must not fire
    short = hand[:OPENING_MIN_CARDS - 2]
    terms = score_terms(_combo((short[0],)), pid=0, hand_before=short,
                        hand_after=short[1:], level=2,
                        weights=Weights(structure_guard=3.0),
                        perspective="blind", context={"is_lead": True})
    assert "structure" not in terms
    long_hand = _big_hand()
    assert len(long_hand) >= OPENING_MIN_CARDS, len(long_hand)
    terms = score_terms(_combo((long_hand[0],)), pid=0, hand_before=long_hand,
                        hand_after=long_hand[1:], level=2,
                        weights=Weights(structure_guard=3.0),
                        perspective="blind", context={"is_lead": True})
    assert "structure" in terms and terms["structure"] < 0


def test_guard_scales_with_the_weight():
    long_hand = _big_hand()
    vals = []
    for w in (1.0, 3.0):
        terms = score_terms(_combo((long_hand[0],)), pid=0,
                            hand_before=long_hand, hand_after=long_hand[1:],
                            level=2, weights=Weights(structure_guard=w),
                            perspective="blind", context={"is_lead": True})
        vals.append(terms.get("structure", 0.0))
    assert vals[1] < vals[0] < 0

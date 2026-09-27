"""The lead-length penalty experiment.

Section 17.3 measured that we lead 3.24 cards per lead against the bot's 2.27,
and tools/diag_lead_choice.py then showed the driver is not the hand-count
term: our choice and the hand-count minimiser leave the SAME estimated number
of leads (3.59 vs 3.57), while the `control` term is worth +0.99 per lead in
favour of our (longer) choice. Our lead-length histogram is bimodal - 117
singles, 56 pairs, but also 122 five-card and 42 six-card leads (straights and
tube combos it dumps rather than holding control cards).

That leaves two competing explanations, and they make opposite predictions:
  H1 "small leads are better" (the bot does it) -> penalising length helps;
  H2 "dumping structure while keeping control is right" -> penalising hurts.
`lead_len_penalty` settles it by measurement instead of argument.
"""

from __future__ import annotations

from guandan.combo import Combo, ComboType
from guandan.card import Card
from guandan.ai.unified_scorer import Weights, score_terms


def _combo(n, rank_name="FIVE"):
    cards = []
    for i in range(108):
        c = Card.from_id(i)
        if c.display not in [x.display for x in cards]:
            cards.append(c)
        if len(cards) >= n:
            break
    ct = ComboType.PAIR if n == 2 else (
        ComboType.SINGLE if n == 1 else ComboType.NORMAL_BOMB)
    return Combo(combo_type=ct, cards=tuple(cards), main_rank=cards[0].rank,
                 length=n, level=2)


LEAD_CTX = {"is_lead": True, "partner_size": 9, "opp_min_size": 9,
            "last_played_player": -1}


def test_default_is_off():
    assert Weights().lead_len_penalty == 0.0
    t = score_terms(_combo(5), pid=0, hand_before=_combo(5).cards,
                    hand_after=(), level=2, weights=Weights(),
                    perspective="blind", context=LEAD_CTX)
    assert "lead_len" not in t


def test_penalty_grows_with_length():
    w = Weights(lead_len_penalty=1.0)
    vals = []
    for n in (1, 2, 5):
        c = _combo(n)
        vals.append(score_terms(c, pid=0, hand_before=c.cards, hand_after=(),
                                level=2, weights=w, perspective="blind",
                                context=LEAD_CTX)["lead_len"])
    assert vals[0] == 0.0, "a single is not penalised"
    assert vals[1] < 0 and vals[2] < vals[1], vals


def test_no_penalty_when_responding():
    """The knob targets leads only; a response is a different decision."""
    w = Weights(lead_len_penalty=1.0)
    c = _combo(5)
    t = score_terms(c, pid=0, hand_before=c.cards, hand_after=(), level=2,
                    weights=w, perspective="blind",
                    context={"is_lead": False, "partner_size": 9,
                             "opp_min_size": 9, "last_played_player": 1})
    assert "lead_len" not in t


def test_informed_perspective_is_unaffected():
    w = Weights(lead_len_penalty=3.0)
    c = _combo(5)
    t = score_terms(c, pid=0, hand_before=c.cards, hand_after=(), level=2,
                    weights=w, perspective="informed", context=LEAD_CTX)
    assert "lead_len" not in t

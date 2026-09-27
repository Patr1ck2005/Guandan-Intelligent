"""The cooperative-exit term: mechanism, not another weight on a term.

Measured motivation (RESEARCH_NOTES 13): the first player out decides the
round (100%, 44/44 verified), we win 头游 in only 23% of rounds, and we
convert 1.4% of rounds into 双上 (+3 levels) while the bot converts 30.4%.
Our objective is "did we win the round" (0/1), in which 双上 and 一末 are
IDENTICAL, so nothing pushes a player to get the partner out. Section 14.1
then showed that multiplying the existing per-decision team term by 4-10x
does NOT raise the 双上 rate - the missing thing is a mechanism.

This term is that mechanism, and it uses only PUBLIC information (hand
sizes, who leads the trick): never the partner's or an opponent's cards.

  * partner nearly out and currently winning the trick -> do not overcall
    (penalty grows as the partner gets shorter);
  * partner nearly out and we are leading -> lead low and small so they can
    take over (a bomb or a big combo on our own lead is penalised);
  * an OPPONENT nearly out -> prefer to play rather than pass, to keep the
    lead away from them.

Default is 0.0, i.e. the historic behaviour bit for bit.
"""

from __future__ import annotations

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.ai.unified_scorer import (COOP_SHORT, Weights, _coop_delta,
                                       score_terms)


def _combo(rank_name, main_value, cards_disp, length=1, bomb=False):
    """Build a Combo from display strings (level 2 wildcards unused here)."""
    cards = []
    for d in cards_disp:
        for i in range(108):
            c = Card.from_id(i)
            if c.display == d and c not in cards:
                cards.append(c)
                break
    ct = ComboType.NORMAL_BOMB if bomb else (
        ComboType.PAIR if length == 2 else ComboType.SINGLE)
    return Combo(combo_type=ct, cards=tuple(cards), main_rank=cards[0].rank,
                 length=length, level=2)


def test_default_is_off_and_keeps_the_historical_score():
    w = Weights()
    assert w.partner_exit == 0.0
    low = _combo("THREE", 3, ["S3"])
    ctx = {"partner_size": 1, "last_played_player": 1, "is_lead": True,
           "opp_min_size": 5}
    assert "coop" not in score_terms(low, pid=0, hand_before=low.cards,
                                     hand_after=(), level=2, weights=w,
                                     perspective="blind", context=ctx)


def test_feed_bonus_prefers_a_low_lead_when_the_partner_is_short():
    w = Weights(partner_exit=1.0)
    low = _combo("THREE", 3, ["S3"])
    high = _combo("KING", 13, ["SK"])
    ctx = {"partner_size": 1, "last_played_player": 1, "is_lead": True,
           "opp_min_size": 9}
    d_low = _coop_delta(low, ctx, 0)
    d_high = _coop_delta(high, ctx, 0)
    assert d_low > d_high, (d_low, d_high)
    assert d_low > 0


def test_overcalling_a_short_partner_is_penalised():
    w = Weights(partner_exit=1.0)
    play = _combo("FIVE", 5, ["S5"])
    # partner (seat 2) is winning the trick and has 1 card left
    ctx = {"partner_size": 1, "last_played_player": 2, "is_lead": False,
           "opp_min_size": 8}
    assert _coop_delta(play, ctx, 0) < 0
    # ...and the penalty is bigger the closer the partner is to finishing
    ctx2 = dict(ctx, partner_size=3)
    assert _coop_delta(play, ctx, 0) < _coop_delta(play, ctx2, 0)


def test_no_effect_when_the_partner_is_not_short():
    play = _combo("FIVE", 5, ["S5"])
    for size in (COOP_SHORT + 1, 10, 20):
        ctx = {"partner_size": size, "last_played_player": 2, "is_lead": False,
               "opp_min_size": 8}
        assert _coop_delta(play, ctx, 0) == 0.0


def test_short_opponent_prefers_playing_over_passing():
    play = _combo("FIVE", 5, ["S5"])
    ctx_lead_opp = {"partner_size": 9, "last_played_player": 1,
                    "is_lead": False, "opp_min_size": 1}
    ctx_calm = {"partner_size": 9, "last_played_player": 1,
                "is_lead": False, "opp_min_size": 9}
    assert _coop_delta(play, ctx_lead_opp, 0) > _coop_delta(play, ctx_calm, 0)


def test_bomb_on_our_own_lead_is_penalised_when_feeding():
    bomb = _combo("EIGHT", 8, ["S8", "C8", "D8", "H8"], length=4, bomb=True)
    ctx = {"partner_size": 1, "last_played_player": 1, "is_lead": True,
           "opp_min_size": 9}
    assert _coop_delta(bomb, ctx, 0) < 0


def test_term_scales_with_the_weight():
    play = _combo("THREE", 3, ["S3"])
    ctx = {"partner_size": 1, "last_played_player": 1, "is_lead": True,
           "opp_min_size": 9}
    base = _coop_delta(play, ctx, 0)
    w2 = score_terms(play, pid=0, hand_before=play.cards, hand_after=(),
                     level=2, weights=Weights(partner_exit=2.0),
                     perspective="blind", context=ctx)
    assert w2["coop"] != 0.0
    assert w2["coop"] > 0 if base > 0 else w2["coop"] < 0


def test_informed_perspective_is_unaffected():
    """The term is blind-perspective only; informed scoring must not change."""
    play = _combo("THREE", 3, ["S3"])
    ctx = {"partner_size": 1, "last_played_player": 1, "is_lead": True,
           "opp_min_size": 9}
    terms = score_terms(play, pid=0, hand_before=play.cards, hand_after=(),
                        level=2, weights=Weights(partner_exit=5.0),
                        perspective="informed", context=ctx)
    assert "coop" not in terms

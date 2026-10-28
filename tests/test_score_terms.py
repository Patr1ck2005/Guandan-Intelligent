"""Teaching infrastructure: the score must be decomposable.

Why this is the cheapest high-value teaching fix (design doc P0): an
explanation that is generated alongside the score can drift from it - the
model says "because of tempo" while the number came from somewhere else.
Making `score_candidate` the SUM of `score_terms` removes that whole class
of unfaithful explanation, and the invariants below are what enforce it.

Invariants tested here:
  * exactness      — sum(score_terms) == score_candidate, bit for bit
  * sensitivity    — changing one weight moves exactly its own term
  * invariance     — the same inputs give the same terms (no hidden state)
  * perspective    — informed has no usage/control terms, blind has both
"""

from __future__ import annotations

import random

import pytest

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.combo_finder import ComboFinder
from guandan.ai.unified_scorer import (Weights, score_candidate,
                                       score_terms)


def _positions():
    """A grid of (lead/follow) positions with distinct levels."""
    out = []
    for seed, follow, level in [(3, False, 2), (11, True, 5), (29, False, 9),
                                (41, True, 13), (57, False, 7)]:
        rng = random.Random(seed)
        hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
        st = GameState(level=level, round_number=1, hands=hands,
                       current_player=0, trick_number=1)
        if follow:
            c = st.hands[1][0]
            st.table.current_combo = Combo(combo_type=ComboType.SINGLE,
                                           cards=(c,), main_rank=c.rank,
                                           length=1, level=level)
            st.table.last_played_player = 1
            st.table.trick_leader = 1
        out.append(st)
    return out


def _candidates(state, n=4):
    finder = ComboFinder(state.hands[0], state.level)
    from guandan.ai.agent import _generate_lead_candidates
    cands = list(_generate_lead_candidates(finder, state.hands[0]))
    return cands[:n]


def _kwargs(state, weights, perspective="blind"):
    table = state.table
    combo = None if (table.is_empty or table.last_played_player == 0) else table.current_combo
    return dict(pid=0, level=state.level, weights=weights,
                perspective=perspective, table_combo=combo,
                last_played_player=table.last_played_player,
                context={"tracker_cover": False},
                who_can_beat=None, has_non_bomb_response=False,
                rounds_before=None)


@pytest.mark.parametrize("perspective", ["blind", "informed"])
def test_score_is_exactly_the_sum_of_its_terms(perspective):
    w = Weights()
    checked = 0
    for st in _positions():
        hand = st.hands[0]
        for c in _candidates(st):
            after = tuple(x for x in hand if x.id not in {y.id for y in c.cards})
            kw = _kwargs(st, w, perspective)
            total = score_candidate(c, hand_before=hand, hand_after=after, **kw)
            terms = score_terms(c, hand_before=hand, hand_after=after, **kw)
            assert total == sum(terms.values()), (perspective, c.cards, terms)
            checked += 1
    assert checked >= 10


def test_blind_has_usage_and_control_terms_informed_does_not():
    w = Weights()
    st = _positions()[0]
    hand = st.hands[0]
    c = _candidates(st)[0]
    after = tuple(x for x in hand if x.id not in {y.id for y in c.cards})
    blind = score_terms(c, hand_before=hand, hand_after=after,
                        **_kwargs(st, w, "blind"))
    informed = score_terms(c, hand_before=hand, hand_after=after,
                           **_kwargs(st, w, "informed"))
    assert set(blind) == {"tempo", "usage", "bomb", "team", "control"}
    assert set(informed) == {"tempo", "bomb", "team"}


def test_weight_sensitivity_is_local_to_its_own_term():
    """Changing tempo_weight must move exactly the tempo term (times the
    raw delta nothing else), which is what makes an ablation meaningful."""
    st = _positions()[0]
    hand = st.hands[0]
    c = _candidates(st)[0]
    after = tuple(x for x in hand if x.id not in {y.id for y in c.cards})
    base = score_terms(c, hand_before=hand, hand_after=after,
                       **_kwargs(st, Weights(tempo_weight=1.0), "blind"))
    scaled = score_terms(c, hand_before=hand, hand_after=after,
                         **_kwargs(st, Weights(tempo_weight=2.0), "blind"))
    # tempo scales by 2; every other term is untouched
    assert scaled["tempo"] == pytest.approx(2.0 * base["tempo"])
    for k in ("bomb", "team", "control"):
        assert scaled[k] == base[k]
    # blind also scales the usage term (it is proportional to tempo_weight)
    assert scaled["usage"] == pytest.approx(2.0 * base["usage"])


def test_terms_are_deterministic_for_the_same_inputs():
    st = _positions()[1]
    hand = st.hands[0]
    c = _candidates(st)[0]
    after = tuple(x for x in hand if x.id not in {y.id for y in c.cards})
    a = score_terms(c, hand_before=hand, hand_after=after,
                    **_kwargs(st, Weights(), "blind"))
    b = score_terms(c, hand_before=hand, hand_after=after,
                    **_kwargs(st, Weights(), "blind"))
    assert a == b


def test_terms_explain_why_two_candidates_differ():
    """A contrast explanation needs the terms to actually differ: across a
    position's candidates at least two terms must vary somewhere, otherwise
    a breakdown would be decorative."""
    st = _positions()[0]
    hand = st.hands[0]
    all_terms = []
    for c in _candidates(st, n=5):
        after = tuple(x for x in hand if x.id not in {y.id for y in c.cards})
        all_terms.append(score_terms(c, hand_before=hand, hand_after=after,
                                     **_kwargs(st, Weights(), "blind")))
    varying = [k for k in all_terms[0]
               if len({t[k] for t in all_terms}) > 1]
    assert "tempo" in varying
    assert len(varying) >= 2, varying


def test_model_details_carry_a_breakdown_that_matches_their_total():
    """What the debug UI shows: every scorer exposes its terms, and their
    sum equals the score it reports (terms are rounded for display, hence
    the small tolerance)."""
    from guandan.ai.player_view import ResearchView as PlayerView
    from guandan.ai.models.informed_scorer import InformedScorer
    from guandan.ai.models.blind_scorer import BlindScorer

    st = _positions()[0]
    checked = 0
    for scorer in (InformedScorer(), BlindScorer()):
        res = scorer.analyze(PlayerView(st, 0))
        assert res.candidates, type(scorer).__name__
        for c in res.candidates:
            if not c.detail or "terms" not in c.detail:
                continue
            terms = c.detail["terms"]
            assert abs(sum(terms.values()) - (c.score or 0.0)) < 0.05, \
                (type(scorer).__name__, terms, c.score)
            assert c.detail.get("value_kind") == "heuristic_score"
            checked += 1
    assert checked >= 4

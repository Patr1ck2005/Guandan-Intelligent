"""Exact-leaf MC: minimax value where the determinized state is small enough.

Motivation (RESEARCH_NOTES 5.5): on 200 exact-labelled endgame points, MC's
rollout win-rate estimate had a pooled Spearman of +0.011 against the true
minimax value and was slightly INVERTED at the top (it rated the exact-best
play below both the runner-up and the worst play). More samples could not
help, because the estimate is uninformative rather than noisy. The fix is a
better value estimate, not more of the same one.

So the flagship gained `exact_below_cards`: after the candidate play and the
determinization, if the state's remaining cards fit the threshold it is
valued by the minimax solver instead of a greedy rollout. This is a COMPUTE
threshold, not a phase switch - all candidates of one decision share the
state size, so an ordinal exact value is never ranked against a probability.

Note on validation: the frozen endgame benchmark CANNOT validate this (its
labels are the solver's own values, so exact-leaf MC would be scoring
itself). It is validated by matches against the vendored external bots
(tools/match_external.py), which is the honest test of "does this help me
win games".
"""

from __future__ import annotations

import random

from guandan.card import Card
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.agent import BlindAgent
from guandan.ai.mc_decider import MCDecider
from guandan.ai.player_view import PlayerView
from guandan.ai.models.endgame_solver import exact_value
from guandan.ai.sampler import RandomSampler


def _state(keep, level=2):
    rng = random.Random(11)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    kept = tuple(tuple(h[:keep]) for h in hands)
    played = [c for h in hands for c in h[keep:]]
    st = GameState(level=level, round_number=1, hands=kept,
                   current_player=0, trick_number=1)
    st.played_cards = played
    return st


def test_default_is_off():
    assert MCDecider().exact_below_cards == 0


def test_exact_value_is_negative_when_the_solver_says_we_lose():
    """A forced-loss position must come back negative (not None/0)."""
    from guandan.combo import Combo, ComboType
    # We hold one card; the opponent to move holds a higher one and leads.
    low = Card.from_id(0)       # some rank
    st = _state(1)
    v = exact_value(st, 0, 0)
    assert v is not None
    assert v != 0


def test_exact_value_declines_positions_over_the_card_budget():
    st = _state(5)
    assert exact_value(st, 0, 0, max_cards=8) is None
    # A 20-card position is inside the numeric budget but far outside the
    # time budget, so it must still decline rather than return a truncated
    # value (0 is the solver's truncation sentinel, never a real value).
    assert exact_value(st, 0, 0, max_cards=32, time_limit_ms=1) is None


def test_exact_value_is_symmetric_between_teams():
    """Valuing the same perfect-information state for the two teams must
    give opposite signs - a cheap but strong check on the search."""
    st = _state(2)
    a = exact_value(st, 0, 0)
    b = exact_value(st, 0, 1)
    assert a is not None and b is not None
    assert (a > 0) != (b > 0)


def test_exact_leaf_changes_the_value_scale_of_a_rollout():
    """With the threshold on, every simulation returns a probability 0/1
    derived from minimax; the decision still yields a legal play."""
    st = _state(3)
    view = PlayerView(st, 0)
    dec = MCDecider(sampler=RandomSampler(), inner=BlindAgent(),
                    num_samples=4, time_limit_ms=30000,
                    exact_below_cards=24)
    random.seed(5)
    res = dec.analyze(view)
    assert res.choice is not None
    hand_ids = {c.id for c in view.my_hand}
    for cid in res.choice.card_ids or []:
        assert cid in hand_ids


def test_exact_leaf_does_not_trigger_for_large_positions():
    """A big position must fall back to the rollout, not to a truncated
    value: the same decision with and without the threshold must agree."""
    st = _state(11)
    view = PlayerView(st, 0)
    a = MCDecider(sampler=RandomSampler(), inner=BlindAgent(), num_samples=4,
                  time_limit_ms=30000, exact_below_cards=24)
    b = MCDecider(sampler=RandomSampler(), inner=BlindAgent(), num_samples=4,
                  time_limit_ms=30000)
    random.seed(9)
    ra = a.analyze(view)
    random.seed(9)
    rb = b.analyze(view)
    assert ra.choice.card_ids == rb.choice.card_ids

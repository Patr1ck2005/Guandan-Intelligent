"""The MC decider must degrade, not crash, when its budget is exhausted.

Found by a fuzz run: with a 50 ms cap the decider raised
``IndexError: tuple index out of range`` at

    best = max(results, key=...) if results else (None, 0.0)
    best_wr = best[2]

i.e. the placeholder for "nothing was evaluated" was a 2-tuple while the
code indexed it as a 5-tuple result. The failure mode is the worst possible
one: the decider died exactly when it was most time-pressured (tiny budget,
or one slow first simulation), and in a match that surfaces as a game error
rather than a weaker move.
"""

from __future__ import annotations

import random

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.agent import InformedAgent
from guandan.ai.mc_decider import MCDecider
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import RandomSampler


def _state(keep=8, level=2, seed=3):
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    kept = tuple(tuple(h[:keep]) for h in hands)
    st = GameState(level=level, round_number=1, hands=kept,
                   current_player=0, trick_number=1)
    st.played_cards = [c for h in hands for c in h[keep:]]
    return st


def _decider(ms, samples=2):
    return MCDecider(sampler=RandomSampler(), inner=InformedAgent(),
                     num_samples=samples, time_limit_ms=ms)


def test_zero_budget_returns_a_legal_choice_instead_of_raising():
    st = _state()
    view = PlayerView(st, 0)
    random.seed(1)
    res = _decider(0).analyze(view)
    assert res.choice is not None
    hand_ids = {c.id for c in view.my_hand}
    for cid in (res.choice.card_ids or []):
        assert cid in hand_ids


def test_one_ms_budget_does_not_raise_and_stays_legal():
    st = _state()
    view = PlayerView(st, 0)
    for seed in range(5):
        random.seed(seed)
        res = _decider(1).analyze(view)
        hand_ids = {c.id for c in view.my_hand}
        for cid in (res.choice.card_ids or []):
            assert cid in hand_ids


def test_fallback_is_marked_in_the_detail():
    st = _state()
    view = PlayerView(st, 0)
    random.seed(1)
    res = _decider(0).analyze(view)
    # Either the fallback path was taken (its own marker) or a candidate
    # happened to be scored; both must be reported honestly.
    detail = res.choice.detail or {}
    assert detail.get("phase") in ("fallback", "full", "screen", "refine")


def test_choose_play_on_a_fresh_agent_with_a_tiny_budget():
    """The end-to-end path the engine uses."""
    st = _state()
    random.seed(2)
    cards = _decider(0).choose_play(PlayerView(st, 0))
    hand_ids = {c.id for c in st.hands[0]}
    for c in (cards or []):
        assert c.id in hand_ids


def test_no_budget_means_no_crash_across_many_positions():
    """The original fuzz failure: 40/40 games errored on this path."""
    for seed in range(12):
        st = _state(keep=13, seed=seed)
        random.seed(seed)
        cards = _decider(0).choose_play(PlayerView(st, 0))
        hand_ids = {c.id for c in st.hands[0]}
        for c in (cards or []):
            assert c.id in hand_ids

"""The endgame solver's minimax was wrong for its entire life.

Two bugs, both found by a single invariant: a complete minimax over a fixed
tree with sign-symmetric leaves MUST satisfy

    value(state, my_team=0) + value(state, my_team=1) == 0

It did not. Positions scored as lost for BOTH teams (2 cards each: -2 and
-4), which no zero-sum game permits.

BUG 1 (the real one, present since the file existed)
    opponent nodes used `best = max(best, -val)`, i.e. `-min(val)`: it made
    the OPPONENT COOPERATE. The value is always from MY team's perspective,
    so an opponent node must use `min(val)`. The search was therefore
    systematically optimistic for whoever it was evaluating.

BUG 2 (introduced by the naive fix, kept here as a lesson)
    folding the aggregate into a `best = -999` sentinel breaks `min`:
    `min(-999, 0)` is -999, so every min node whose children all scored
    above the sentinel collapsed to 0. Values are now collected and
    aggregated with max()/min() over the list.

Why this matters beyond the solver: the frozen endgame benchmark's 200
labels were produced by the buggy search, so those labels - and every
conclusion drawn from them - had to be regenerated.

These tests pin the invariant and an independent reference implementation,
so a future "optimisation" of the search cannot silently reintroduce either
bug.
"""

from __future__ import annotations

import random

import pytest

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.combo_finder import ComboFinder
from guandan.state_utils import clone_state, apply_play, next_active_player
from guandan.ai.agent import _generate_lead_candidates, _enumerate_responses
from guandan.ai.sim_core import is_terminal, trick_complete, new_trick
from guandan.ai.models.endgame_solver import EndgameExactSolver, exact_value
from guandan.score import calculate_result

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}


def _state(keep, seed):
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    kept = tuple(tuple(h[:keep]) for h in hands)
    st = GameState(level=2, round_number=1, hands=kept, current_player=0,
                   trick_number=1)
    st.played_cards = [c for h in hands for c in h[keep:]]
    return st


def _reference(state, pid, my_team, depth=0):
    """Independent minimax: the opponent MINIMISES our value."""
    if is_terminal(state):
        r = calculate_result(list(state.finished_positions[:3]))
        return (10 - depth) if r.winning_team == my_team else -(10 - depth)
    pid = next_active_player(state, pid)
    if trick_complete(state):
        new_trick(state)
        pid = state.current_player
    hand = state.hands[pid]
    finder = ComboFinder(hand, state.level)
    table = state.table
    if table.is_empty or table.last_played_player == pid:
        cands = list(_generate_lead_candidates(finder, hand))
    else:
        cands = list(_enumerate_responses(hand, table.current_combo, finder,
                                          state.level))
    can_pass = not table.is_empty and table.last_played_player != pid
    values = []
    for c in cands:
        sim = clone_state(state)
        apply_play(sim, pid, c)
        values.append(_reference(sim, (pid + 1) % 4, my_team, depth + 1))
    if can_pass:
        sim = clone_state(state)
        sim.table.record_pass(pid)
        sim.current_player = (pid + 1) % 4
        values.append(_reference(sim, (pid + 1) % 4, my_team, depth + 1))
    if not values:
        return 0
    return max(values) if TEAMS[pid] == my_team else min(values)


def _solver(state, my_team, ms=60000):
    s = EndgameExactSolver(time_limit_ms=ms)
    s._start_time = __import__("time").time()
    return s._evaluate(clone_state(state), 0, my_team, 0), s


@pytest.mark.parametrize("seed", [11, 12, 13, 14, 15, 16])
def test_value_is_zero_sum_between_the_two_teams(seed):
    st = _state(1, seed)
    v0, _ = _solver(st, 0)
    v1, _ = _solver(st, 1)
    assert v0 == -v1, (v0, v1)
    assert v0 != 0, "an exact value is never 0 (0 is the truncation sentinel)"


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_solver_matches_the_independent_minimax(seed):
    st = _state(1, seed)
    for team in (0, 1):
        got, _ = _solver(st, team)
        want = _reference(clone_state(st), 0, team)
        assert got == want, (seed, team, got, want)


def test_solver_reports_no_dead_end_on_a_plain_position():
    """A dead end means the search reasoned about an unreachable state; it
    was how the sentinel bug showed up, so it must stay at zero."""
    st = _state(1, 11)
    _, s = _solver(st, 0)
    assert s._dead_end_nodes == 0
    assert s._dead_end_samples == []
    assert s._depth_cutoffs == 0
    assert s._search_timed_out is False


def test_exact_value_agrees_with_the_generator_of_labels():
    """The helper MC uses must return the same thing the solver reports."""
    st = _state(2, 11)
    v = exact_value(clone_state(st), 0, 0, time_limit_ms=60000)
    assert v is not None and v != 0
    got, _ = _solver(st, 0)
    assert v == got


def test_reference_implementation_rejects_the_cooperating_opponent():
    """Directly falsify the old formulation on a hand-built case: the old
    code's `max(-val)` is `-min(val)`, which picks the best-for-us branch at
    an opponent node."""
    vals = [-9, 9]           # our value if the opponent lets us win / loses
    assert min(vals) == -9   # opponent minimises us -> we lose
    assert max(-v for v in vals) == 9   # the old (wrong) formulation

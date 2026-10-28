"""Endgame exact solver using minimax search.

For hands with ≤6 cards per player, enumerate all possible play sequences
to find the theoretical optimal play.
"""

from __future__ import annotations

import time
from typing import List, Optional, Tuple

from ...card import Card
from ...combo import Combo
from ...combo_finder import ComboFinder
from ...combo_compare import can_beat
from ...game_state import GameState
from ...state_utils import clone_state, apply_play, next_active_player
from ..player_view import PlayerView
from ..sim_core import is_terminal, trick_complete, new_trick
from .interface import TestableModel, AnalyzeResult, CandidateResult


class EndgameExactSolver(TestableModel):
    """Exact minimax solver — unweighted, pure computation."""
    """Minimax search for endgame positions (≤6 cards per player)."""

    name = "endgame_exact"
    description = "终局精确求解器：≤6张手牌时极小化极大搜索全分支"
    default_config = {"max_depth": 200, "max_cards": 6, "time_limit_ms": 20000}
    MAX_CARDS = 6

    def __init__(self, **config):
        super().__init__(**config)
        self._start_time = 0
        self._time_limit = config.get("time_limit_ms", 20000) / 1000.0
        # Depth cap. This was HARDCODED to 20 and ignored the config, and its
        # truncation returned the sentinel 0 - which acts as a free "draw"
        # for whichever side is truncating and therefore corrupts the value's
        # SIGN. That made the solver report a position as lost for BOTH teams
        # (2 cards each, verified), so every label derived from it is
        # suspect. Pass sequences make legitimate depth much larger than 20
        # even for tiny hands, so the cap must be high enough that a <=24-card
        # position is searched completely; the time limit is the real guard
        # (and callers must treat a timeout as "unknown", not as a value).
        self._max_depth = int(config.get("max_depth", 200))
        self._nodes_searched = 0
        self._max_depth_reached = 0
        self._terminal_evals = 0
        self._search_timed_out = False
        # Truncation must be visible: a truncated value is NOT a value, and
        # silently returning the sentinel 0 corrupts the sign of the result.
        self._depth_cutoffs = 0
        self._dead_end_nodes = 0
        # Sample of states that had no legal move and could not pass. A dead
        # end means the search is reasoning about an unreachable state, so it
        # is worth being able to see one in the debug UI.
        self._dead_end_samples = []

    def analyze(self, view: PlayerView) -> AnalyzeResult:
        t0 = time.time()
        self._start_time = t0
        pid = view.player_id
        state = view.research_state
        hand = view.my_hand
        level = view.level
        table = view.table
        finder = ComboFinder(hand, level)

        # Check hand size
        total_cards = sum(len(state.hands[p]) for p in range(4))
        if total_cards > 24:  # 6 per player × 4
            return AnalyzeResult(
                candidates=[],
                metrics={"error": f"Too many cards ({total_cards}) for exact solve, max {self.MAX_CARDS * 4}"},
                model_name=self.name,
            )

        # Generate candidates
        if table.is_empty or table.last_played_player == pid:
            from ..agent import _generate_lead_candidates
            candidates = _generate_lead_candidates(finder, hand)
            table_combo = None
        else:
            from ..agent import _enumerate_responses
            candidates = _enumerate_responses(hand, table.current_combo, finder, level)
            table_combo = table.current_combo

        can_pass = table_combo is not None and table.last_played_player != pid

        results = []
        teams = {0: 0, 1: 1, 2: 0, 3: 1}
        my_team = teams[pid]

        for c in candidates:
            # Apply play
            sim_state = clone_state(state)
            apply_play(sim_state, pid, c)

            self._nodes_searched = 0
            self._max_depth_reached = 0
            self._terminal_evals = 0
            self._search_timed_out = False

            # Evaluate outcome
            outcome = self._evaluate(sim_state, (pid + 1) % 4, my_team, 0)
            # ``outcome`` is an ORDINAL exact value on a +/-10 scale
            # (sign = who wins the round, magnitude = how fast), NOT a
            # probability. Keeping it in ``win_rate`` made the Arena draw a
            # percentage bar for a number that can be negative, so the two
            # fields are now separate: score = ordinal value, win_rate =
            # the binary outcome the sign encodes.
            score = outcome / 10.0 if outcome else 0.0
            win_rate = 1.0 if outcome > 0 else 0.0

            results.append(CandidateResult(
                combo_type=c.combo_type.name,
                cards=[x.display for x in c.cards],
                card_ids=[x.id for x in c.cards],
                score=score,
                win_rate=win_rate,
                reasoning=(f"精确推演值 {outcome:+d}（"
                           f"{'我方获胜' if outcome > 0 else '对方获胜'}；"
                           f"绝对值越大表示结束越早）"),
                detail={
                    "nodes_searched": self._nodes_searched,
                    "max_depth_reached": self._max_depth_reached,
                    "terminal_evals": self._terminal_evals,
                    "timed_out": self._search_timed_out,
                    "exact_value": outcome,
                    "value_kind": "exact_ordinal",
                },
            ))

        results.sort(key=lambda r: r.score or 0, reverse=True)

        if can_pass:
            sim_state = clone_state(state)
            sim_state.table.record_pass(pid)
            sim_state.current_player = (pid + 1) % 4
            outcome = self._evaluate(sim_state, (pid + 1) % 4, my_team, 0)
            score = outcome / 10.0 if outcome else 0.0

            results.append(CandidateResult(
                combo_type="PASS", cards=[], card_ids=[],
                score=score,
                win_rate=1.0 if outcome > 0 else 0.0,
                reasoning=(f"过牌推演值 {outcome:+d}（"
                           f"{'我方获胜' if outcome > 0 else '对方获胜'}）"),
                detail={"exact_value": outcome,
                        "value_kind": "exact_ordinal"},
            ))

        best = results[0] if results else None
        return AnalyzeResult(
            candidates=results,
            choice=best,
            pass_chosen=(best.combo_type == "PASS" if best else False),
            metrics={"elapsed_ms": (time.time() - t0) * 1000, "nodes": len(results)},
            model_name=self.name,
        )

    def _evaluate(self, state: GameState, current_pid: int, my_team: int, depth: int) -> int:
        """Recursive evaluation. Returns a heuristic score (higher = better for my_team)."""
        self._nodes_searched += 1
        self._max_depth_reached = max(self._max_depth_reached, depth)
        if time.time() - self._start_time > self._time_limit:
            self._search_timed_out = True
            return 0
        if depth > self._max_depth:
            self._depth_cutoffs += 1
            return 0
        if is_terminal(state):
            self._terminal_evals += 1
            from ...score import calculate_result
            result = calculate_result(state.finished_positions[:3])
            teams = {0: 0, 1: 1, 2: 0, 3: 1}
            if result.winning_team == my_team:
                return 10 - depth
            return -10 + depth

        # Find next active player
        current_pid = next_active_player(state, current_pid)

        table = state.table
        hand = state.hands[current_pid]
        finder = ComboFinder(hand, state.level)

        # Check trick end
        if trick_complete(state):
            new_trick(state)
            current_pid = state.current_player
            table = state.table
            hand = state.hands[current_pid]
            finder = ComboFinder(hand, state.level)

        # Generate candidates
        if table.is_empty or table.last_played_player == current_pid:
            from ..agent import _generate_lead_candidates
            candidates = _generate_lead_candidates(finder, hand)
        else:
            from ..agent import _enumerate_responses
            candidates = _enumerate_responses(hand, table.current_combo, finder, state.level)

        can_pass = not table.is_empty and table.last_played_player != current_pid

        # SIGN CONTRACT (this was wrong for the solver's whole life): the
        # value is always from MY team's perspective, so at a node where the
        # mover is an OPPONENT that mover minimises it. The old code used
        # `max(best, -val)`, which is `-min(val)` — i.e. it made the opponent
        # COOPERATE, leaving the search systematically optimistic for whoever
        # it was evaluating. The symptom was a position scoring as won (or
        # lost) for BOTH teams, which no zero-sum game permits.
        #
        # Values are collected and aggregated rather than folded into a
        # sentinel: with `best = -999` initialisation a min node returns the
        # sentinel whenever every child value is above it (`min(-999, 0)` is
        # -999), which silently turned whole subtrees into 0.
        values = []
        teams = {0: 0, 1: 1, 2: 0, 3: 1}
        is_my_team = teams[current_pid] == my_team
        for c in candidates:
            sim = clone_state(state)
            apply_play(sim, current_pid, c)
            values.append(self._evaluate(sim, (current_pid + 1) % 4,
                                         my_team, depth + 1))

        if can_pass:
            sim = clone_state(state)
            sim.table.record_pass(current_pid)
            sim.current_player = (current_pid + 1) % 4
            values.append(self._evaluate(sim, (current_pid + 1) % 4,
                                         my_team, depth + 1))

        if not values:
            self._dead_end_nodes += 1
            if len(self._dead_end_samples) < 5:
                self._dead_end_samples.append({
                    "pid": current_pid, "team": teams[current_pid],
                    "hand": [c.display for c in state.hands[current_pid]],
                    "finished": list(state.finished_positions),
                    "last_played_player": state.table.last_played_player,
                    "pass_count": state.table.pass_count,
                    "is_empty": state.table.is_empty,
                    "combo": (str(state.table.current_combo)
                              if state.table.current_combo else None),
                    "depth": depth,
                })
            return 0

        return max(values) if is_my_team else min(values)


def exact_value(state, current_pid: int, my_team: int,
                time_limit_ms: int = 2000, max_cards: int = 24):
    """Ordinal minimax value of a PERFECT-INFORMATION state for ``my_team``.

    The reusable form of ``_evaluate``: MC calls it as a leaf value where the
    position is small enough to solve exactly, instead of rolling out with a
    greedy policy. Returns ``None`` when the position is too large or the
    search was truncated/timed out, so a caller can fall back to its own
    estimator instead of trusting a partial value (exact terminal values are
    never 0, so a 0 return means truncation).

    Contract note: this is an ORDINAL value (win + speed), not a probability,
    so a caller must use it for ALL candidates of a decision or for none of
    them — mixing scales inside one ranking would be meaningless.
    """
    total = sum(len(state.hands[p]) for p in range(4))
    if total > max_cards:
        return None
    solver = EndgameExactSolver(time_limit_ms=time_limit_ms)
    solver._start_time = time.time()
    v = solver._evaluate(state, current_pid, my_team, 0)
    if solver._search_timed_out or v == 0:
        return None
    return v

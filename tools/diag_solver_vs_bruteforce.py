"""Independent brute-force minimax vs the EndgameExactSolver.

The solver returns the same value's sign for both teams on some positions
(e.g. both positive), which a complete minimax over a fixed tree with
sign-symmetric leaves cannot do. This reimplements the search from scratch
(same state transitions, explicitly written) and compares, so the bug is
localised by difference rather than by reading.

Usage:
    python tools/diag_solver_vs_bruteforce.py [seeds] [keep]
"""

from __future__ import annotations

import random
import sys
import time

sys.path.insert(0, ".")

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.combo_finder import ComboFinder
from guandan.state_utils import clone_state, apply_play, next_active_player
from guandan.ai.agent import _generate_lead_candidates, _enumerate_responses
from guandan.ai.sim_core import is_terminal, trick_complete, new_trick
from guandan.ai.models.endgame_solver import EndgameExactSolver

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}


def brute(state, pid, my_team, depth=0):
    """Fresh minimax. Mutates ``state`` (callers pass a clone)."""
    if is_terminal(state):
        from guandan.score import calculate_result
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
    vals = []
    for c in cands:
        sim = clone_state(state)
        apply_play(sim, pid, c)
        vals.append(brute(sim, (pid + 1) % 4, my_team, depth + 1))
    if can_pass:
        sim = clone_state(state)
        sim.table.record_pass(pid)
        sim.current_player = (pid + 1) % 4
        vals.append(brute(sim, (pid + 1) % 4, my_team, depth + 1))
    if not vals:
        return 0
    if TEAMS[pid] == my_team:
        return max(vals)
    # The opponent minimises OUR value. (`max(-v for v in vals)` would be
    # -min(vals), i.e. it would let the opponent cooperate - that was the
    # solver's original bug, and this reference implementation must not
    # repeat it or it cannot detect anything.)
    return min(vals)


def solver(state, pid, my_team, ms=60000):
    s = EndgameExactSolver(time_limit_ms=ms)
    s._start_time = time.time()
    v = s._evaluate(clone_state(state), pid, my_team, 0)
    return v, s


def main() -> None:
    n_seeds = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    keep = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    bad = 0
    for seed in range(11, 11 + n_seeds):
        rng = random.Random(seed)
        hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
        kept = tuple(tuple(h[:keep]) for h in hands)
        st = GameState(level=2, round_number=1, hands=kept, current_player=0,
                       trick_number=1)
        st.played_cards = [c for h in hands for c in h[keep:]]
        b0 = brute(clone_state(st), 0, 0)
        b1 = brute(clone_state(st), 0, 1)
        s0, _ = solver(st, 0, 0)
        s1, _ = solver(st, 0, 1)
        flag = ""
        if s0 + s1 != 0 or b0 + b1 != 0 or s0 != b0 or s1 != b1:
            flag = "  <-- MISMATCH"
            bad += 1
        print(f"seed={seed} keep={keep}  brute=({b0:4d},{b1:4d}) sum={b0+b1:+d}"
              f"  solver=({s0:4d},{s1:4d}) sum={s0+s1:+d}{flag}")
    print(f"\nmismatching seeds: {bad}/{n_seeds}")


if __name__ == "__main__":
    main()

"""Find the shallowest node where the solver's value stops being zero-sum.

A complete minimax over a fixed tree with sign-symmetric leaves MUST satisfy
value(state, my_team=0) + value(state, my_team=1) == 0. The solver violates
this (verified: 2 cards each -> -2 and -4), so this walks down from the root
along the worst-violating branch and prints each level, which localises the
bug instead of guessing at it.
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


def value(state, pid, team, ms=30000):
    # _evaluate MUTATES the state it is given (new_trick on a closed trick),
    # so every evaluation must get its own clone - otherwise the second call
    # silently searches a different position than the first.
    s = EndgameExactSolver(time_limit_ms=ms)
    s._start_time = time.time()
    v = s._evaluate(clone_state(state), pid, team, 0)
    return v, s


def children(state, pid):
    """(mover, [child states]) using the solver's own transitions."""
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
    out = []
    for c in cands:
        sim = clone_state(state)
        apply_play(sim, pid, c)
        out.append((f"play {[x.display for x in c.cards]}", sim, (pid + 1) % 4))
    if can_pass:
        sim = clone_state(state)
        sim.table.record_pass(pid)
        sim.current_player = (pid + 1) % 4
        out.append(("pass", sim, (pid + 1) % 4))
    return pid, out


def main() -> None:
    keep = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 11
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    kept = tuple(tuple(h[:keep]) for h in hands)
    st = GameState(level=2, round_number=1, hands=kept, current_player=0,
                   trick_number=1)
    st.played_cards = [c for h in hands for c in h[keep:]]

    node, pid = st, 0
    for level in range(10):
        v0, s0 = value(node, pid, 0)
        v1, s1 = value(node, pid, 1)
        mover, kids = children(node, pid)
        print(f"L{level}: mover={mover} mover_team={TEAMS[mover]} "
              f"v0={v0} v1={v1} sum={v0 + v1} n_children={len(kids)} "
              f"cuts={s0._depth_cutoffs}/{s1._depth_cutoffs} "
              f"dead={s0._dead_end_nodes}/{s1._dead_end_nodes} "
              f"to={s0._search_timed_out}/{s1._search_timed_out}")
        if v0 + v1 == 0 or not kids:
            print("  zero-sum holds here -> the violation is above")
            break
        rows = []
        for label, child, cpid in kids:
            c0, _ = value(child, cpid, 0)
            c1, _ = value(child, cpid, 1)
            rows.append((abs(c0 + c1), label, c0, c1, c0 + c1, child, cpid))
        rows.sort(reverse=True)
        worst = rows[0]
        for _, label, c0, c1, s, _, _ in rows[:4]:
            print(f"    child {label:24s} v0={c0:4d} v1={c1:4d} sum={s:+d}")
        node, pid = worst[5], worst[6]


if __name__ == "__main__":
    main()

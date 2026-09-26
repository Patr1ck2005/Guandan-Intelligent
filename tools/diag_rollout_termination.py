"""Diagnostic: do MC rollouts actually reach the round's terminal state?

Motivation: the graded-vs-binary diagnostic printed E[level|win] == 3.00 for
every candidate and n_lose == 0, which can only happen if the rollouts that
scored as "wins" were NON-TERMINAL partial states scored by the binary
fallback (1.0) rather than real terminal rounds. If a large share of
rollouts never terminate, the flagship's win-rate estimates are polluted by
fallback rewards, which would matter a lot.

Prints, over N rollouts on a frozen mid-game position:
  terminal / non-terminal counts, the step distribution, and for
  non-terminal rollouts the reason fingerprint (steps == max_steps, hands
  left, pass count, whether the table still holds a combo).

Usage:
    python tools/diag_rollout_termination.py [rollouts] [max_steps]
"""

from __future__ import annotations

import copy
import json
import os
import random
import sys
from collections import Counter

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.game_state import GameState
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import RandomSampler
from guandan.ai.sim_core import (apply_action, deal_unseen, is_terminal,
                                 next_active_player, new_trick, playout,
                                 round_reward, trick_complete)


def _state_of(pos):
    hands = tuple(tuple(Card.from_id(cid) for cid in h) for h in pos["hands"])
    st = GameState(level=pos["level"], round_number=1, hands=hands,
                   current_player=0, trick_number=1)
    st.played_cards = [Card.from_id(cid) for cid in pos["played"]]
    if pos["follow"] and pos["table_card"] is not None:
        c = Card.from_id(pos["table_card"])
        st.table.current_combo = Combo(combo_type=ComboType.SINGLE,
                                       cards=(c,), main_rank=c.rank,
                                       length=1, level=pos["level"])
        st.table.last_played_player = 1
        st.table.trick_leader = 1
    return st


def instrumented_playout(state, policy, team, max_steps=200):
    """Copy of sim_core.playout with step accounting (kept in sync by hand;
    this is a diagnostic, deliberately a separate implementation)."""
    steps = 0
    plays = passes = tricks = 0
    for step in range(max_steps):
        steps = step + 1
        if is_terminal(state):
            break
        if trick_complete(state):
            new_trick(state)
            tricks += 1
            continue
        current = next_active_player(state, state.current_player)
        state.current_player = current
        cards = policy(state, current)
        if cards:
            plays += 1
        else:
            passes += 1
        apply_action(state, current, cards, state.level)
    return {
        "terminal": is_terminal(state),
        "steps": steps,
        "plays": plays,
        "passes": passes,
        "tricks_closed": tricks,
        "finished": len(state.finished_positions),
        "hands_left": sum(len(h) for h in state.hands),
        "pass_count": state.table.pass_count,
        "table_combo": state.table.current_combo is not None,
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    max_steps = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    with open(os.path.join("data", "bench", "midgame_points.json"),
              encoding="utf-8") as f:
        points = json.load(f)["points"]

    for pos in points[:1]:
        st0 = _state_of(pos)
        print(f"point {pos['index']}: sizes={pos['hand_sizes']} "
              f"follow={pos['follow']} level={pos['level']}")
        dec_inner = InformedScorer()
        sampler = RandomSampler()

        def policy(s, actor):
            return dec_inner.choose_play(PlayerView(s, actor))

        reasons = Counter()
        terminal = 0
        for i in range(n):
            random.seed(1000 + i)
            st = copy.deepcopy(st0)
            sampled = sampler.sample(PlayerView(st, 0))
            deal_unseen(st, 0, sampled)
            info = instrumented_playout(st, policy, 0, max_steps=max_steps)
            if info["terminal"]:
                terminal += 1
            else:
                reasons[(info["steps"] >= max_steps, info["finished"],
                         info["hands_left"] > 0, info["pass_count"],
                         info["table_combo"])] += 1
        print(f"  terminal {terminal}/{n}")
        print("  non-terminal fingerprints "
              "(hit_max_steps, finished, hands_left>0, pass_count, table_has_combo):")
        for k, v in reasons.most_common(6):
            print(f"    {v:3d}x {k}")

        # also: what does the canonical playout return for these?
        vals = Counter()
        for i in range(min(n, 20)):
            random.seed(1000 + i)
            st = copy.deepcopy(st0)
            deal_unseen(st, 0, sampler.sample(PlayerView(st, 0)))
            vals[round(playout(st, policy, 0, max_steps=max_steps), 3)] += 1
        print(f"  canonical playout rewards: {dict(vals)}")


if __name__ == "__main__":
    main()

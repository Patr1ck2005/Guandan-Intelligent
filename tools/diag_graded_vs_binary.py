"""Diagnostic: can the graded (level-swing) objective ever rank differently
from the binary (P(win)) objective?

Motivation: on both the 200-point endgame benchmark and the 42-point
mid-game benchmark, mc-graded chose EXACTLY the same play as mc-binary at
every single point. That is either a structural property of how rounds pay
or a bug in the reward plumbing, and the difference matters: if it is
structural, the graded reward is vacuous and should not be advertised as
an alignment fix.

Math: E[swing] = (P(win)*E[level|win] - P(lose)*E[level|lose]) / 3. If the
conditional levels E[level|win] and E[level|lose] are constant ACROSS
CANDIDATES, then E[swing] is an affine function of P(win) and the two
objectives are provably rank-equivalent. So the diagnostic prints, per
candidate: P(win), E[swing], E[level|win], E[level|lose], n_win, n_lose.

Usage:
    python tools/diag_graded_vs_binary.py [positions] [pool]
"""

from __future__ import annotations

import os
import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.card import Card
from guandan.game_state import GameState
from guandan.ai.candidate_enum import TopNEnumerator, FullEnumerator
from guandan.ai.mc_decider import MCDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import RandomSampler
from guandan.ai.sim_core import graded_reward
from guandan.score import calculate_result

POINT_SEED_BASE = 800000


def _load_points(n):
    import json
    path = os.path.join("data", "bench", "midgame_points.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)["points"][:n]


def _state_of(pos):
    from guandan.combo import Combo, ComboType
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


def _cand_key(c):
    if c is None:
        return "PASS"
    return ",".join(str(x.id) for x in sorted(c.cards, key=lambda x: x.id))


def main() -> None:
    n_pos = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    pool_n = int(sys.argv[2]) if len(sys.argv) > 2 else 256
    for pos in _load_points(n_pos):
        st = _state_of(pos)
        view = PlayerView(st, 0)
        enum = TopNEnumerator(top_n=6, pre_scorer="blind")
        table = view.table
        is_lead = table.is_empty or table.last_played_player == view.player_id
        cands = list(enum.enumerate(view.my_hand, view, is_lead,
                                    table.current_combo if not is_lead else None,
                                    st.level))
        if not is_lead:
            cands.append(None)
        dec = MCDecider(sampler=RandomSampler(), inner=InformedScorer(),
                        num_samples=pool_n, time_limit_ms=600000,
                        reward="graded")   # NOTE: must be graded, else the
                        # rollout returns 1.0/0.0 and E[level|win] is a
                        # meaningless constant 3.0
        random.seed(POINT_SEED_BASE + 50000 + pos["index"])
        pool = dec._build_determinization_pool(view, pool_n)
        print(f"\n=== point {pos['index']} (level {pos['level']}, "
              f"follow={pos['follow']}, {len(cands)} candidates, pool {pool_n}) ===")
        rows = []
        for c in cands:
            n_win = n_lose = 0
            lvl_win = lvl_lose = 0
            swing = 0.0
            for s in pool:
                r = dec._run_one_simulation(view, c, None, sampled=s)
                swing += r
                if r > 0:
                    n_win += 1
                    lvl_win += round(r * 3)
                elif r < 0:
                    n_lose += 1
                    lvl_lose += round(-r * 3)
            n = len(pool)
            p_win = n_win / n
            rows.append({
                "key": _cand_key(c),
                "p_win": p_win,
                "swing": swing / n,
                "lvl_win": (lvl_win / n_win) if n_win else None,
                "lvl_lose": (lvl_lose / n_lose) if n_lose else None,
                "n_win": n_win, "n_lose": n_lose,
            })
        rows.sort(key=lambda r: r["p_win"], reverse=True)
        print(f"{'play':<22} {'P(win)':>7} {'E[swing]':>9} "
              f"{'E[lvl|win]':>10} {'E[lvl|lose]':>11}")
        for r in rows:
            lw = f"{r['lvl_win']:.2f}" if r['lvl_win'] is not None else "  -  "
            ll = f"{r['lvl_lose']:.2f}" if r['lvl_lose'] is not None else "  -  "
            print(f"{r['key']:<22} {r['p_win']:>7.3f} {r['swing']:>+9.4f} "
                  f"{lw:>10} {ll:>11}")
        by_p = max(rows, key=lambda r: r["p_win"])["key"]
        by_s = max(rows, key=lambda r: r["swing"])["key"]
        lvls = [r["lvl_win"] for r in rows if r["lvl_win"] is not None]
        print(f"argmax by P(win) = {by_p}")
        print(f"argmax by swing  = {by_s}   {'SAME' if by_p == by_s else 'DIFFERENT'}")
        if lvls:
            print(f"E[lvl|win] range across candidates: "
                  f"{min(lvls):.2f} .. {max(lvls):.2f}")


if __name__ == "__main__":
    main()

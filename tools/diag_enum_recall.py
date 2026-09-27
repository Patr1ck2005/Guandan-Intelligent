"""Does our CANDIDATE SET even contain the good move?

The flagship prunes the full enumeration with TopNEnumerator(top_n=5,
pre_scorer="blind") before spending any rollouts on it. So if the blind
pre-score ranks the objectively best move outside the top 5, MCDecider can
never choose it, no matter how many samples it gets - and that would explain
the measured "mc is indistinguishable from blind" result far better than any
search or reward question.

This measures recall directly, using the external yardstick from section 10:
for every candidate of a real position, play the rest of the ROUND out with
the vendored bot policy on all four seats, so each candidate gets a value that
does not come from our own model family. Then ask where the best candidate by
that value sits in the blind pre-score order.

Reported: recall@1/@3/@5/@10 of the externally-best candidate, the regret of
the best candidate INSIDE top-5 against the true best, and a random-selection
baseline of the same size.

Usage:
    python tools/diag_enum_recall.py [positions] [workers] [top_n]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from tools.bench_response_external import _bot_agent, _candidates, _harvest, \
    _key, _value_after
from guandan.ai.unified_scorer import Weights
from guandan.ai.hand_eval import estimate_rounds
from guandan.combo_finder import ComboFinder
from guandan.ai.unified_scorer import score_candidate


def _blind_order(st, cands):
    """Rank candidates the way TopNEnumerator's blind pre-scorer would."""
    from guandan.ai.agent import BlindAgent
    from guandan.ai.params import AIParams
    pid = st.current_player
    hand = tuple(st.hands[pid])
    level = st.level
    w = BlindAgent(params=AIParams())._weights()
    teammate = (pid + 2) % 4
    context = {
        "player_id": pid,
        "last_played_player": st.table.last_played_player,
        "teammate_passed": False,
        "finished_positions": st.finished_positions,
        "my_size": len(hand),
        "partner_size": len(st.hands[teammate]),
        "opp_min_size": min((len(st.hands[p]) for p in st.active_players
                             if p != pid and p != teammate), default=None),
        "is_lead": bool(st.table.is_empty
                        or st.table.last_played_player == pid),
    }
    rounds_before = estimate_rounds(hand, level)
    scored = []
    for c in cands:
        if c is None:                      # PASS is always available
            scored.append((None, -1e9))
            continue
        used = {x.id for x in c.cards}
        after = tuple(x for x in hand if x.id not in used)
        s = score_candidate(c, pid=pid, hand_before=hand, hand_after=after,
                            level=level, weights=w, perspective="blind",
                            table_combo=st.table.current_combo,
                            last_played_player=st.table.last_played_player,
                            context=context, rounds_before=rounds_before)
        scored.append((c, s))
    scored.sort(key=lambda t: -t[1])
    return scored


def eval_point(args):
    seed, top_n, mode = args
    st = _harvest(seed, mode)
    if st is None:
        return None
    cands = _candidates(st)
    if len(cands) < 3:
        return None
    values = [_value_after(st, c) for c in cands]
    best_val = max(values)
    ranked = _blind_order(st, cands)
    order_keys = [_key(c) for c, _ in ranked]
    val_by_key = {_key(c): v for c, v in zip(cands, values)}
    ordered_vals = [val_by_key[k] for k in order_keys]
    rank_of_best = next(i for i, v in enumerate(ordered_vals) if v == best_val)
    top = ordered_vals[:top_n]
    n = len(cands)
    return {
        "seed": seed, "n_candidates": n, "best": best_val,
        "rank_of_best": rank_of_best,
        "recall_at": {k: int(rank_of_best < k) for k in (1, 3, 5, 10)},
        "top_regret": best_val - max(top),
        "rand_regret": best_val - statistics.mean(values),
        "median_val_gap": (max(values) - sorted(values)[len(values) // 2]),
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    top_n = int(sys.argv[3]) if len(sys.argv) > 3 else 5
    mode = sys.argv[4] if len(sys.argv) > 4 else "response"
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(eval_point, (6000 + i, top_n, mode))
                for i in range(n)]
        for f in futs:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    print(f"positions={N} mode={mode} top_n={top_n} "
          f"mean_candidates={sum(r['n_candidates'] for r in rows)/N:.2f}")
    for k in (1, 3, 5, 10):
        rec = sum(r["recall_at"][k] for r in rows) / N
        # random baseline: probability the best of n is inside a random k
        base = sum(min(1.0, k / r["n_candidates"]) for r in rows) / N
        print(f"  recall@{k:<2d} (blind pre-score order) {100*rec:5.1f}%   "
              f"random baseline {100*base:5.1f}%")
    tr = sum(r["top_regret"] for r in rows) / N
    rr = sum(r["rand_regret"] for r in rows) / N
    print(f"  regret of best-inside-top{top_n}: {tr:.4f}   "
          f"(random-choice regret {rr:.4f}, so top{top_n} removes "
          f"{100*(1-tr/max(1e-9, rr)):.0f}% of it)")
    print(f"  mean rank of the externally-best candidate: "
          f"{sum(r['rank_of_best'] for r in rows)/N:.2f}")
    path = os.path.join("data", "bench",
                        f"enum_recall_{mode}_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"top_n": top_n, "mode": mode, "rows": rows}, f)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

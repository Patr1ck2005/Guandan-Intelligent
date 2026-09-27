"""Does the blind pre-score's top-5 even CONTAIN a good opening lead?

MCDecider only ever sees TopNEnumerator(top_n=5, pre_scorer="blind"), so if
the blind pre-score ranks the objectively good opening leads outside its top
5, no amount of samples can rescue the flagship in the opening - and that
would explain why blind, mc-blind and (at a starved budget) mc-informed all
sit in the same place in section 22's ranking, far below the external bot.

Section 22 measured the ranking inside a 31-candidate opening set; this
measures the RECALL of that set's best members inside the pre-score's top-k,
on genuine 27-card opening leads, with the external yardstick (bot plays the
round out) as the judge.

Usage:
    python tools/diag_opening_recall.py [positions] [workers] [lead_space]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from tools.bench_response_external import _harvest, _value_after
from tools.diag_enum_recall import _blind_order
from guandan.ai.agent import _generate_lead_candidates
from guandan.combo_finder import ComboFinder


def eval_point(args):
    seed, lead_space = args
    st = _harvest(seed, "lead", None, True)          # genuine full hand
    if st is None:
        return None
    hand = st.hands[0]
    finder = ComboFinder(hand, st.level)
    cands = list(_generate_lead_candidates(finder, hand, lead_space))
    if len(cands) < 5:
        return None
    vals = [_value_after(st, c, "level") for c in cands]
    best = max(vals)
    # the order MCDecider's enumerator actually uses
    ranked = _blind_order(st, cands)
    keys = [tuple(sorted(x.id for x in c.cards)) for c, _ in ranked]
    val_by_key = {tuple(sorted(x.id for x in c.cards)): v
                  for c, v in zip(cands, vals)}
    ordered = [val_by_key[k] for k in keys]
    ranks = [i for i, v in enumerate(ordered) if v >= best - 1e-9]
    first_best = ranks[0] if ranks else len(ordered)
    top5_vals = ordered[:5]
    return {"seed": seed, "n": len(cands), "best": best,
            "first_best_rank": first_best,
            "recall": {k: int(first_best < k) for k in (1, 2, 3, 5, 8, 12)},
            "top5_regret": best - max(top5_vals),
            "mean": sum(vals) / len(vals),
            "oracle_gain_over_mean": best - sum(vals) / len(vals)}


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    lead_space = int(sys.argv[3]) if len(sys.argv) > 3 else 13
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        for f in [ex.submit(eval_point, (96000 + i, lead_space))
                  for i in range(n)]:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    print(f"opening-lead positions={N} lead_space={lead_space} "
          f"mean candidates={sum(r['n'] for r in rows)/N:.1f}")
    print("  recall of the externally-BEST opening lead inside the blind "
          "pre-score order:")
    for k in (1, 2, 3, 5, 8, 12):
        rec = sum(r["recall"][k] for r in rows) / N
        base = sum(min(1.0, k / r["n"]) for r in rows) / N
        print(f"    recall@{k:<2d} {100*rec:5.1f}%   (random pick baseline "
              f"{100*base:5.1f}%)")
    tr = sum(r["top5_regret"] for r in rows) / N
    gain = sum(r["oracle_gain_over_mean"] for r in rows) / N
    print(f"  regret of the best-inside-top5 vs the true best: {tr:.4f} "
          f"(total headroom over a random pick: {gain:.4f})")
    print(f"  mean rank of the best lead: "
          f"{sum(r['first_best_rank'] for r in rows)/N:.2f}")
    path = os.path.join("data", "bench",
                        f"opening_recall_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

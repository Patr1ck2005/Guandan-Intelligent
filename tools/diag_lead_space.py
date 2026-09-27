"""How much of the LEAD action space do we even consider?

tools/diag_enum_recall.py asked whether the top-5 prune loses the best move
WITHIN our candidate list, and the answer was no (recall@5 = 100%). But that
list is not the action space: `_generate_lead_candidates` is a curated table
with hard caps - the five LOWEST singles, five lowest pairs, three triples,
and so on - while `ComboFinder.find_all()` returns 178-225 legal leads for a
fresh 27-card hand. So we consider roughly a TENTH of the legal leads, and
only from the low end of the hand.

That is a pervasive bottleneck (it applies to every lead decision, unlike the
~2% cooperative rules), so this measures whether it costs anything:

  * external value (bot plays out the round, section 10) for our curated
    leads AND for a random sample of the rest of the legal space;
  * the regret of the best curated lead against the best in the wider sample;
  * how often the wider sample's best is a lead we could never generate.

Usage:
    python tools/diag_lead_space.py [positions] [workers] [extra_sample]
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

from tools.bench_response_external import _harvest, _key, _value_after
from guandan.ai.agent import _generate_lead_candidates
from guandan.combo_finder import ComboFinder


def eval_point(args):
    seed, extra, max_total, lead_space = args
    st = _harvest(seed, "lead", max_total)
    if st is None:
        return None
    hand = st.hands[0]
    finder = ComboFinder(hand, st.level)
    curated = list(_generate_lead_candidates(finder, hand, lead_space))
    full = list(finder.find_all())
    cur_keys = {_key(c) for c in curated}
    rest = [c for c in full if _key(c) not in cur_keys]
    if not rest:
        return None
    rng = random.Random(seed)
    sample = rng.sample(rest, min(extra, len(rest)))
    cands = curated + sample
    values = [_value_after(st, c) for c in cands]
    cur_vals = values[:len(curated)]
    wide_vals = values[len(curated):]
    best_all = max(values)
    return {
        "seed": seed, "n_hand": len(hand),
        "n_curated": len(curated), "n_full": len(full), "n_sampled": len(sample),
        "best_curated": max(cur_vals), "best_wide": max(wide_vals),
        "best_all": best_all,
        "regret_curated": best_all - max(cur_vals),
        "wide_better": int(max(wide_vals) > max(cur_vals)),
        "wide_alone_better": int(max(wide_vals) > best_all - 1e-9
                                 and max(wide_vals) > max(cur_vals)),
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    extra = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    max_total = int(sys.argv[4]) if len(sys.argv) > 4 else None
    lead_space = int(sys.argv[5]) if len(sys.argv) > 5 else 0
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(eval_point, (7000 + i, extra, max_total, lead_space))
                for i in range(n)]
        for f in futs:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    print(f"positions={N} extra_sampled={extra} max_total={max_total} "
          f"lead_space={lead_space}")
    print(f"  curated leads per position: {sum(r['n_curated'] for r in rows)/N:.1f}"
          f"   full legal space: {sum(r['n_full'] for r in rows)/N:.1f}"
          f"   coverage {100*sum(r['n_curated'] for r in rows)/max(1, sum(r['n_full'] for r in rows)):.1f}%")
    print(f"  sample size per position : {sum(r['n_sampled'] for r in rows)/N:.1f}")
    print(f"  mean regret of the best CURATED lead vs the best of the "
          f"{extra}-lead wider sample: {sum(r['regret_curated'] for r in rows)/N:+.4f}")
    wb = sum(r["wide_better"] for r in rows) / N
    print(f"  positions where the WIDER sample contained a strictly better lead: "
          f"{100*wb:.1f}%")
    gains = [r["best_wide"] - r["best_curated"] for r in rows
             if r["best_wide"] > r["best_curated"]]
    if gains:
        print(f"  when it did, the average gain was {sum(gains)/len(gains):+.3f} "
              f"(max {max(gains):+.3f})")
    path = os.path.join("data", "bench",
                        f"lead_space_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"extra": extra, "rows": rows}, f)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

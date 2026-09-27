"""Confirm externally-tuned weights with paired statistics and a second bot.

The tuner ranks candidates on one seed list; this re-measures the winner on
fresh seeds, against MORE THAN ONE bot, and reports paired bootstrap CIs for
both the level margin and the win rate. A weight vector that only helps
against the single bot it was tuned on is not a result.

Usage:
    python tools/verify_external_weights.py [games] [workers]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from tools.tune_external import _defaults, play

BOTS = ["2nd-egg-pancake", "fin-caiji"]
BASE_SEED = 210000


def _series(weights, bot, seeds, workers):
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        return [f.result() for f in
                (ex.submit(play, s, weights, bot) for s in seeds)]


def _boot(deltas, reps=4000, seed=11):
    rng = random.Random(seed)
    n = len(deltas)
    means = sorted(sum(deltas[rng.randrange(n)] for _ in range(n)) / n
                   for _ in range(reps))
    return (sum(deltas) / n, means[int(0.025 * reps)], means[int(0.975 * reps)])


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    path = "tools/tune_external_best.json"
    if not os.path.exists(path):
        print(f"missing {path}: run tools/tune_external.py first")
        return
    tuned = json.load(open(path, encoding="utf-8"))["weights"]
    base = _defaults()
    seeds = [BASE_SEED + i for i in range(games)]
    print(f"candidate: {tuned}\nbaseline : {base}\nseeds: {games} paired, "
          f"fresh (base {BASE_SEED})")

    out = {"tuned": tuned, "baseline": base, "games": games, "bots": {}}
    for bot in BOTS:
        b = _series(base, bot, seeds, workers)
        t = _series(tuned, bot, seeds, workers)
        ok = [(x, y) for x, y in zip(b, t)
              if "error" not in x and "error" not in y]
        if not ok:
            print(f"{bot}: no games completed")
            continue
        bm = [x["margin"] for x, _ in ok]
        tm = [y["margin"] for _, y in ok]
        bw = [x["win"] for x, _ in ok]
        tw = [y["win"] for _, y in ok]
        mm, lo, hi = _boot([y - x for x, y in zip(bm, tm)])
        mw, wlo, whi = _boot([y - x for x, y in zip(bw, tw)])
        print(f"\n{bot}  n={len(ok)}")
        print(f"  margin  baseline {sum(bm)/len(bm):+7.3f}  "
              f"tuned {sum(tm)/len(tm):+7.3f}  delta {mm:+.3f} "
              f"[{lo:+.3f}, {hi:+.3f}] "
              f"{'SIGNIFICANT' if (lo > 0 or hi < 0) else 'not significant'}")
        print(f"  winrate baseline {sum(bw)/len(bw):7.3f}  "
              f"tuned {sum(tw)/len(tw):7.3f}  delta {mw:+.3f} "
              f"[{wlo:+.3f}, {whi:+.3f}] "
              f"{'SIGNIFICANT' if (wlo > 0 or whi < 0) else 'not significant'}")
        out["bots"][bot] = {
            "n": len(ok), "margin_base": sum(bm) / len(bm),
            "margin_tuned": sum(tm) / len(tm),
            "margin_delta": mm, "margin_ci": [lo, hi],
            "win_base": sum(bw) / len(bw), "win_tuned": sum(tw) / len(tw),
            "win_delta": mw, "win_ci": [wlo, whi],
        }

    with open("data/bench/external_tuned_weights.json", "w",
              encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("\nsaved -> data/bench/external_tuned_weights.json")


if __name__ == "__main__":
    main()

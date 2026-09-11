"""Stage-3 experiment: ConstrainedSampler vs RandomSampler under MC-v2.

Runs a head-to-head match between two MC profiles that differ ONLY in the
sampler (same CRN/two-stage/inner settings), stores the run, and prints the
Wilson CI. A meaningful win for `constrained` justifies flipping the
default sampler for MC/ISMCTS.

Usage:
    python tools/stage3_sampler_compare.py [n_games] [max_workers]

Defaults: 20 games, 8 workers.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.eval.selfplay import run_match
from guandan.eval.metrics import wilson_interval
from guandan.eval import store

PROF_A = {"id": "mc", "label": "mc-constrained", "sampler": "constrained"}
PROF_B = {"id": "mc", "label": "mc-random", "sampler": "random"}
BASE_SEED = 4242


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    print(f"match: {PROF_A['label']} vs {PROF_B['label']} × {n_games} "
          f"(seed={BASE_SEED}, workers={max_workers})", flush=True)
    m = run_match(PROF_A, PROF_B, n_games=n_games, base_seed=BASE_SEED,
                  agent_timeout_ms=75000, max_workers=max_workers)
    n = m.a_wins + m.b_wins
    if n:
        lo, hi = wilson_interval(m.a_wins, n)
        print(f"result: {m.a_wins}-{m.b_wins} (errors={m.errors}) "
              f"→ {PROF_A['label']} win {100*m.a_wins/n:.1f}% "
              f"CI[{100*lo:.1f}%, {100*hi:.1f}%]  elapsed={m.elapsed_s:.0f}s")
    else:
        print(f"no completed games (errors={m.errors})")

    run_id = store.store_run(
        "match",
        params={"a": PROF_A, "b": PROF_B, "n_games": n_games,
                "seed": BASE_SEED, "max_workers": max_workers},
        result=m.to_dict(), seed=BASE_SEED,
        notes="stage3 sampler comparison (constrained vs random under mc-v2)")
    print(f"stored run_id={run_id}")


if __name__ == "__main__":
    main()

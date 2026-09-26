"""Stage-7 acceptance — clean-baseline validation (post-unification).

Validates the unified baseline after the sim_core / unified_scorer
refactor. Both pairs use the SAME seeds as their pre-refactor
counterparts so the comparison is paired:

  pair 1: blind-clean vs ismcts-v6-depth2   (seeds 4242+40, 20 games)
          pre-refactor reference: 3-17 (stage4, heuristic leaf)
  pair 2: mc-v2-crn   vs ismcts-v6-depth2   (seeds 4242+50, 20 games)
          pre-refactor reference: 19-1 (stage5 round 2)

The ismcts arm is rollout_depth=2 with the heuristic leaf (the value-net
path was removed from the runtime; see ai/ismcts.py).

Usage:
    python tools/stage7_acceptance.py [n_games] [max_workers]
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.eval.selfplay import run_match
from guandan.eval.metrics import wilson_interval
from guandan.eval import store

BASE_SEED = 4242

PAIRS = [
    ({"id": "blind", "label": "blind-clean"},
     {"id": "ismcts", "label": "ismcts-v6-depth2", "rollout_depth": 2},
     40),
    ({"id": "mc", "label": "mc-v2-crn"},
     {"id": "ismcts", "label": "ismcts-v6-depth2", "rollout_depth": 2},
     50),
]


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    for la_prof, lb_prof, offset in PAIRS:
        la, lb = la_prof["label"], lb_prof["label"]
        print(f"\n=== {la} vs {lb} ({n_games} games) ===", flush=True)
        match = run_match(la_prof, lb_prof, n_games=n_games,
                          base_seed=BASE_SEED + offset,
                          agent_timeout_ms=75000, max_workers=max_workers)
        n = match.a_wins + match.b_wins
        if n:
            lo, hi = wilson_interval(match.a_wins, n)
            print(f"result: {la} {match.a_wins}-{match.b_wins} {lb} -> "
                  f"{la} win {100*match.a_wins/n:.1f}% "
                  f"CI[{100*lo:.1f}%, {100*hi:.1f}%] errors={match.errors} "
                  f"elapsed={match.elapsed_s:.0f}s", flush=True)
        else:
            print(f"no completed games (errors={match.errors})", flush=True)
        store.store_run(
            "match",
            params={"a": la_prof, "b": lb_prof, "n_games": n_games,
                    "seed": BASE_SEED + offset, "max_workers": max_workers,
                    "stage": "stage7-clean-baseline"},
            result=match.to_dict(), seed=BASE_SEED + offset,
            notes=f"stage7 clean-baseline acceptance {la} vs {lb} "
                  f"(paired seeds with the pre-refactor reference)")


if __name__ == "__main__":
    main()

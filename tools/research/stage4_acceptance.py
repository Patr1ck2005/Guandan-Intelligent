"""Stage-4 acceptance — ismcts-v4 (rollout_depth=2 + heuristic leaf) pairs.

Per-pair persistence like stage2_acceptance: each match is stored right
after completion so interruptions cannot lose finished data.

Usage:
    python tools/stage4_acceptance.py [n_games] [max_workers]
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
    ({"id": "blind", "label": "blind-v2"},
     {"id": "ismcts", "label": "ismcts-v5-depth2-net", "rollout_depth": 2},
     40),
    ({"id": "mc", "label": "mc-v2-crn"},
     {"id": "ismcts", "label": "ismcts-v5-depth2-net", "rollout_depth": 2},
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
            print(f"result: {la} {match.a_wins}-{match.b_wins} {lb} → "
                  f"{la} win {100*match.a_wins/n:.1f}% "
                  f"CI[{100*lo:.1f}%, {100*hi:.1f}%] errors={match.errors} "
                  f"elapsed={match.elapsed_s:.0f}s", flush=True)
        else:
            print(f"no completed games (errors={match.errors})", flush=True)
        store.store_run(
            "match",
            params={"a": la_prof, "b": lb_prof, "n_games": n_games,
                    "seed": BASE_SEED + offset, "max_workers": max_workers,
                    "stage": "stage5-acceptance-depth2-net"},
            result=match.to_dict(), seed=BASE_SEED + offset,
            notes=f"stage5 acceptance {la} vs {lb} "
                  f"(rollout_depth=2 + value net v2, same seeds as stage4)")


if __name__ == "__main__":
    main()

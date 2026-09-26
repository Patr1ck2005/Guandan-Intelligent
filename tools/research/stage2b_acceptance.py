"""Stage-2b acceptance — ismcts pairs only, with the root-level restructure.

blind-vs-mc was already verified (0-20, errors=0, same as baseline) and does
not involve ismcts. This runs the two pairs that do, each persisted
immediately after completion.

Usage:
    python tools/stage2b_acceptance.py [n_games] [max_workers]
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
     {"id": "ismcts", "label": "ismcts-v3-rootucb"}, 40),
    ({"id": "mc", "label": "mc-v2-crn"},
     {"id": "ismcts", "label": "ismcts-v3-rootucb"}, 50),
]


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    for la_prof, lb_prof, offset in PAIRS:
        la = la_prof["label"]
        lb = lb_prof["label"]
        print(f"\n=== {la} vs {lb} ({n_games} games) ===", flush=True)
        match = run_match(la_prof, lb_prof, n_games=n_games,
                          base_seed=BASE_SEED + offset,
                          agent_timeout_ms=75000, max_workers=max_workers)
        n = match.a_wins + match.b_wins
        if n:
            lo, hi = wilson_interval(match.a_wins, n)
            print(f"result: {la} {match.a_wins}-{match.b_wins} {lb} → "
                  f"{la} win {100*match.a_wins/n:.1f}% "
                  f"CI[{100*lo:.1f}%, {100*hi:.1f}%] errors={match.errors}",
                  flush=True)
        else:
            print(f"no completed games (errors={match.errors})", flush=True)
        store.store_run(
            "match",
            params={"a": la_prof, "b": lb_prof, "n_games": n_games,
                    "seed": BASE_SEED + offset, "max_workers": max_workers,
                    "stage": "stage2b-acceptance-rootucb"},
            result=match.to_dict(), seed=BASE_SEED + offset,
            notes=f"stage2b acceptance {la} vs {lb} (root-level UCB ismcts)")


if __name__ == "__main__":
    main()

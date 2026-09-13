"""Stage-6 significance run — blind-v2 vs mc-v2-crn at 100 games.

The flagship claim (mc-v2-crn dominates blind; CRN flipped the ismcts
matchup) rests on 20-game samples. This run tightens the Wilson CI on the
baseline matchup to ~±10pp so the flagship's edge is statistically solid.

Usage:
    python tools/stage6_confirm_mc.py [n_games] [max_workers] [seed_offset]

Defaults: 100 games, 8 workers (memory discipline), seed 4242+60.
For crash-resilient chunked runs, invoke repeatedly with a seed_offset
(e.g. 4x25 games at offsets 0/25/50/75); each chunk stores its own row
and chunks are aggregated when reporting.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.eval.selfplay import run_match
from guandan.eval.metrics import wilson_interval
from guandan.eval import store

BASE_SEED = 4242 + 60


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    seed_offset = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    seed = BASE_SEED + seed_offset

    la_prof = {"id": "mc", "label": "mc-v2-crn"}
    lb_prof = {"id": "blind", "label": "blind-v2"}
    print(f"=== {la_prof['label']} vs {lb_prof['label']} "
          f"({n_games} games, seed={seed}, workers={max_workers}) ===",
          flush=True)
    match = run_match(la_prof, lb_prof, n_games=n_games,
                      base_seed=seed, agent_timeout_ms=75000,
                      max_workers=max_workers)
    n = match.a_wins + match.b_wins
    if n:
        lo, hi = wilson_interval(match.a_wins, n)
        print(f"result: {la_prof['label']} {match.a_wins}-{match.b_wins} "
              f"{lb_prof['label']} → win {100*match.a_wins/n:.1f}% "
              f"CI[{100*lo:.1f}%, {100*hi:.1f}%] errors={match.errors} "
              f"elapsed={match.elapsed_s:.0f}s", flush=True)
    else:
        print(f"no completed games (errors={match.errors})", flush=True)
    store.store_run(
        "match",
        params={"a": la_prof, "b": lb_prof, "n_games": n_games,
                "seed": seed, "seed_offset": seed_offset,
                "max_workers": max_workers,
                "stage": "stage6-significance"},
        result=match.to_dict(), seed=seed,
        notes="stage6 significance run (chunked-capable): mc-v2-crn vs blind")


if __name__ == "__main__":
    main()

"""Stage-0 baseline — round-robin over blind / mc / ismcts, persisted.

Runs the three reference deciders against each other with a fixed seed via
``run_round_robin`` (per-game isolated RNG → reproducible), computes pairwise
win rates with Wilson 95% CIs, and stores the run in the eval history DB.

Usage:
    python tools/stage0_baseline.py [n_games_per_pair] [max_workers]

Defaults: 20 games per pair, max_workers=8. This snapshot is the reference
point for every later stage: improvements must beat THESE numbers.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

# Silence the game logger: the web server holds logs/guandan.log, so every
# emit here triggers a rollover PermissionError storm on stderr.
import logging
logging.getLogger("guandan").disabled = True

from guandan.eval.selfplay import run_round_robin
from guandan.eval.metrics import wilson_interval
from guandan.eval import store

PROFILES = [
    {"id": "blind", "label": "blind-base"},
    {"id": "mc", "label": "mc-base"},
    {"id": "ismcts", "label": "ismcts-base"},
]

BASE_SEED = 4242


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    print(f"round-robin: {len(PROFILES)} models × {n_games} games/pair "
          f"(seed={BASE_SEED}, workers={max_workers})", flush=True)

    result = run_round_robin(
        PROFILES, n_games=n_games, base_seed=BASE_SEED,
        agent_timeout_ms=75000, max_workers=max_workers,
        progress_cb=lambda done, total, msg: print(f"  [{done}/{total}] {msg}",
                                                   flush=True))

    print("\n=== Elo ranking ===")
    for row in result["ranking"]:
        m = row["model"]
        print(f"  {m.get('label', m.get('id'))}: rating={row['rating']} "
              f"W/L={row['wins']}/{row['losses']}")

    print("\n=== Pairwise win rates (Wilson 95% CI) ===")
    for match in result["matches"]:
        a, b = match["a"], match["b"]
        la = a.get("label", a.get("id"))
        lb = b.get("label", b.get("id"))
        aw, bw, errs = match["a_wins"], match["b_wins"], match["errors"]
        n = aw + bw
        if n == 0:
            print(f"  {la} vs {lb}: no completed games (errors={errs})")
            continue
        lo, hi = wilson_interval(aw, n)
        print(f"  {la} vs {lb}: {aw}-{bw} (errors={errs}) "
              f"→ {la} win {100 * aw / n:.1f}%  CI[{100 * lo:.1f}%, {100 * hi:.1f}%]")

    run_id = store.store_run(
        "round_robin",
        params={"models": PROFILES, "n_games": n_games, "seed": BASE_SEED,
                "max_workers": max_workers, "agent_timeout_ms": 75000},
        result=result, seed=BASE_SEED,
        notes="stage0 baseline snapshot (pre-optimization reference)")
    print(f"\nstored run_id={run_id} (data/eval_history.db)")


if __name__ == "__main__":
    main()

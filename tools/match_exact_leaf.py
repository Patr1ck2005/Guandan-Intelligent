"""Paired external test of the exact leaf (the only non-circular check).

The endgame benchmark cannot validate `exact_below_cards` honestly: its
labels come from the same solver, so an exact-leaf decider partly scores
itself. What it DID show is that exactness is worth far more than samples
(8 samples with exact leaves beat 64 samples without: regret 0.345 vs 0.645)
and that changing the rollout POLICY (blind, or blind for the first ply)
barely moves the number - so the endgame weakness is the estimator, not the
policy's information.

This runs the two configurations against the SAME external bot on the SAME
seeds, which is a paired comparison with an opponent that knows nothing
about our solver.

Usage:
    python tools/match_exact_leaf.py [n_games] [workers] [bot]
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.eval.selfplay import run_match
from guandan.eval.metrics import wilson_interval
from guandan.eval import store

BASE_SEED = 86000
DEFAULT_BOT = "2nd-egg-pancake"      # the weakest rung: our 1-5 baseline


def _mc(**kw):
    prof = {"id": "mc", "num_samples": 8, "time_limit_ms": 3000,
            "inner": "informed", "enumerator": "top_n"}
    prof.update(kw)
    return prof


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    bot = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_BOT

    arms = [
        ("mc-8-plain", _mc()),
        ("mc-8-exact8", _mc(exact_below_cards=8, exact_time_limit_ms=300)),
    ]
    rows = []
    for label, prof in arms:
        prof = dict(prof, label=label)
        opp = {"id": "danlm-bot", "label": f"danlm:{bot}", "bot": bot}
        m = run_match(prof, opp, n_games=n, base_seed=BASE_SEED,
                      agent_timeout_ms=60000, max_workers=workers)
        total = m.a_wins + m.b_wins
        lo, hi = wilson_interval(m.a_wins, total) if total else (0.0, 0.0)
        line = (f"{label:14s} {m.a_wins}-{m.b_wins} vs {bot:20s} -> "
                f"{100 * m.a_wins / total if total else 0:.0f}% "
                f"CI[{100 * lo:.0f}%,{100 * hi:.0f}%] errors={m.errors} "
                f"elapsed={m.elapsed_s:.0f}s")
        print(line, flush=True)
        rows.append(line)
        store.store_run(
            "match",
            params={"a": prof, "b": opp, "n_games": n, "seed": BASE_SEED,
                    "stage": "exact-leaf-ab"},
            result=m.to_dict(), seed=BASE_SEED,
            notes=f"paired external test of the exact leaf vs {bot}")
    with open("tools/match_exact_leaf.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(rows))


if __name__ == "__main__":
    main()

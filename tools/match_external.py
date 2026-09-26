"""External-anchor matches: our models vs a vendored DanLM competition bot.

Purpose: until now every strength claim in this project was INTERNAL (our
models beating each other). This runs paired-seed matches against a
published competition bot so the ladder has an outside reference.

It also plays a weak internal model (blind) against the same bot on the
same seeds, because "mc beat the bot" only means something next to a
baseline that is known to be weak internally - if blind also beats the bot,
the bot is not a useful anchor.

Cost note: the DanLM bots are fast pure-Python rules; the MC decider
dominates the runtime, so the MC budget is deliberately modest here. The
question is "are we competitive with a published bot", not "how strong is
the flagship at full budget".

Usage:
    python tools/match_external.py [n_games] [max_workers] [bot]
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.eval.selfplay import run_match
from guandan.eval.metrics import wilson_interval
from guandan.eval import store

BASE_SEED = 61000
DEFAULT_BOT = "fin-njupt-guandan-ai"

MC_PARAMS = {"num_samples": 32, "time_limit_ms": 3000, "inner": "informed",
             "enumerator": "top_n", "crn_enabled": "True"}


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    bot = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_BOT

    pairs = [
        ({"id": "mc", "label": "mc-crn-32", **MC_PARAMS},
         {"id": "danlm-bot", "label": f"danlm:{bot}", "bot": bot}, 0),
        ({"id": "blind", "label": "blind-clean"},
         {"id": "danlm-bot", "label": f"danlm:{bot}", "bot": bot}, 0),
    ]

    for la_prof, lb_prof, offset in pairs:
        la, lb = la_prof["label"], lb_prof["label"]
        print(f"\n=== {la} vs {lb} ({n_games} games, seed {BASE_SEED + offset}) ===",
              flush=True)
        match = run_match(la_prof, lb_prof, n_games=n_games,
                          base_seed=BASE_SEED + offset,
                          agent_timeout_ms=60000, max_workers=max_workers)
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
                    "stage": "external-anchor"},
            result=match.to_dict(), seed=BASE_SEED + offset,
            notes=f"external anchor ({bot} vendored from DanLM, "
                  f"Apache-2.0 + non-commercial)")


if __name__ == "__main__":
    main()

"""Place our models on the external bot ladder.

The bot-vs-bot ordering in this harness is trustworthy (see
tools/check_adapter_fidelity.py: the DanLM README's strongest baseline
dominates the others, transitively). So instead of only asking "do we beat
the strongest bot", we can locate our models between known rungs:

    2nd-egg-pancake   <   fin-caiji   <   fin-njupt-guandan-ai

If a model loses to the WEAKEST rung, the gap is not marginal. If it beats
the weakest but loses to the strongest, we get a calibrated position to
improve against.

Usage:
    python tools/ladder_external.py [n_games] [max_workers] [samples]
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.eval.selfplay import run_match
from guandan.eval.metrics import wilson_interval
from guandan.eval import store

BASE_SEED = 64000
# Weakest -> strongest, per the adapter fidelity check.
RUNGS = ["2nd-egg-pancake", "fin-caiji", "fin-njupt-guandan-ai"]


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    samples = int(sys.argv[3]) if len(sys.argv) > 3 else 32

    mc = {"id": "mc", "label": f"mc-crn-{samples}",
          "num_samples": samples, "time_limit_ms": 3000,
          "inner": "informed", "enumerator": "top_n", "crn_enabled": "True"}

    rows = []
    for rung in RUNGS:
        bot = {"id": "danlm-bot", "label": f"danlm:{rung}", "bot": rung}
        m = run_match(mc, bot, n_games=n_games, base_seed=BASE_SEED,
                      agent_timeout_ms=60000, max_workers=workers)
        n = m.a_wins + m.b_wins
        lo, hi = wilson_interval(m.a_wins, n) if n else (0.0, 0.0)
        line = (f"mc-crn-{samples} {m.a_wins}-{m.b_wins} {rung:24s} "
                f"-> {100 * m.a_wins / n if n else 0:.0f}% "
                f"CI[{100 * lo:.0f}%,{100 * hi:.0f}%] errors={m.errors} "
                f"elapsed={m.elapsed_s:.0f}s")
        print(line, flush=True)
        rows.append(line)
        store.store_run(
            "match",
            params={"a": mc, "b": bot, "n_games": n_games, "seed": BASE_SEED,
                    "stage": "external-ladder"},
            result=m.to_dict(), seed=BASE_SEED,
            notes=f"external ladder placement vs {rung}")

    # blind on the weakest rung: is the gap flagship-specific or model-wide?
    blind = {"id": "blind", "label": "blind-clean"}
    bot = {"id": "danlm-bot", "label": f"danlm:{RUNGS[0]}", "bot": RUNGS[0]}
    m = run_match(blind, bot, n_games=n_games, base_seed=BASE_SEED,
                  agent_timeout_ms=60000, max_workers=workers)
    n = m.a_wins + m.b_wins
    lo, hi = wilson_interval(m.a_wins, n) if n else (0.0, 0.0)
    line = (f"blind-clean {m.a_wins}-{m.b_wins} {RUNGS[0]:24s} "
            f"-> {100 * m.a_wins / n if n else 0:.0f}% "
            f"CI[{100 * lo:.0f}%,{100 * hi:.0f}%] errors={m.errors}")
    print(line, flush=True)
    rows.append(line)
    with open("tools/ladder_external.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(rows))


if __name__ == "__main__":
    main()

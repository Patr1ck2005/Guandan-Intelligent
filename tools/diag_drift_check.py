"""Per-position check of the drift arms (k=0 vs k=all).

The full-hand drift run printed the SAME mean payoff (0.0988) for "the bot
plays our seats" and "our policy plays our seats for the whole round". Equal
means are this project's standing signal for broken wiring - twice already
(round 14's unwired knob, and this tool's own state-reuse bug) - so this
prints the per-position pairs and counts how many positions actually differ,
instead of trusting the aggregate.

Usage:
    python tools/diag_drift_check.py [positions]
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from tools.diag_drift import _value
from tools.bench_response_external import _harvest

BOT = "fin-njupt-guandan-ai"


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    differ = 0
    ok = 0
    rows = []
    for i in range(n):
        seed = 8300 + i
        st = _harvest(seed, "lead", None, True)
        if st is None:
            continue
        a = _value(st, "ours", 0, BOT)          # bot controls our seats
        b = _value(st, "ours", 999, BOT)        # our policy all round
        c = _value(st, "random", 999, BOT)      # random all round
        rows.append((seed, a, b, c))
        ok += 1
        if abs(a - b) > 1e-9:
            differ += 1
    print(f"positions={ok}")
    print(f"  {'seed':>6s} {'bot plays ours':>15s} {'ours all round':>15s} "
          f"{'random':>9s}")
    for seed, a, b, c in rows:
        print(f"  {seed:6d} {a:15.4f} {b:15.4f} {c:9.4f}")
    print(f"  positions where our policy differs from the bot's: "
          f"{differ}/{ok}")
    if ok:
        print(f"  means: bot {sum(r[1] for r in rows)/ok:.4f}  "
              f"ours {sum(r[2] for r in rows)/ok:.4f}  "
              f"random {sum(r[3] for r in rows)/ok:.4f}")


if __name__ == "__main__":
    main()

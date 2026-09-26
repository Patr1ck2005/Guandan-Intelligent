"""Hunt for engine-illegal plays with fast, many games.

An external match produced one `illegal_play` warning (reason=TOO_WEAK) from
a seat driven by our flagship, and the old warning did not record enough to
reproduce it. game.py now logs the offending cards, the table combo, the
trick number, whether the player was leading, and the agent class, so this
tool can drive many cheap games and report every occurrence with detail.

The MC budget is deliberately tiny (few samples, 50 ms): the point is to
exercise the state plumbing many times, not to play well.

Usage:
    python tools/fuzz_illegal_play.py [games] [workers]
"""

from __future__ import annotations

import re
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.eval.selfplay import run_match

LOG = "logs/guandan.log"


def _log_size() -> int:
    try:
        import os
        return os.path.getsize(LOG)
    except OSError:
        return 0


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    a = {"id": "mc", "label": "mc-tiny", "num_samples": 2,
         "time_limit_ms": 50, "inner": "informed", "enumerator": "top_n"}
    b = {"id": "informed", "label": "informed"}
    start = _log_size()
    m = run_match(a, b, n_games=n, base_seed=81000,
                  agent_timeout_ms=30000, max_workers=workers)
    print(f"{n} games: {m.a_wins}-{m.b_wins} errors={m.errors} "
          f"elapsed={m.elapsed_s:.0f}s")

    # Read only what this run appended (rotation may have moved things, so
    # fall back to scanning the whole file).
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            f.seek(start)
            tail = f.read()
    except OSError:
        tail = ""
    if "illegal_play" not in tail:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            tail = f.read()

    # Only lines carrying the NEW diagnostic fields are trustworthy: older
    # runs (and the shared log) contain thousands of bare
    # "illegal_play player=N | reason=..." lines from before the warning was
    # made diagnosable, and the file is shared with other running jobs.
    hits = [ln for ln in tail.splitlines()
            if "illegal_play" in ln and "agent=" in ln]
    print(f"illegal_play warnings (diagnosable format): {len(hits)}")
    for ln in hits[:10]:
        print("  " + ln.strip()[:400])
    failed = [ln for ln in hits if "fallback_failed" in ln]
    if failed:
        print(f"!! fallback ALSO failed in {len(failed)} cases "
              f"(the game had to pass instead)")


if __name__ == "__main__":
    main()

"""Where does MCDecider actually spend its time?

The power analysis (RESEARCH_NOTES 25) made cost the precondition for further
work: a decisive MC panel (200 games/cell) costs ~40 minutes per cell at the
present 93-112s per game, versus ~3s for the fast heuristic. Hard requirement
2 of the objective is "1-2 orders of magnitude cheaper per decision", so this
profiles the decider on real positions before anything is changed.

It reports the top cumulative functions for a batch of decisions at a fixed
sample count, plus per-decision wall time, so an optimisation can be judged by
both the profile and the clock.

Usage:
    python tools/profile_mc_hotpath.py [decisions] [samples] [inner]
"""

from __future__ import annotations

import cProfile
import io
import pstats
import random
import statistics
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent
from tools.bench_response_external import _bot_agent, _harvest

BOT = "fin-njupt-guandan-ai"


def _positions(n):
    out = []
    for i in range(n):
        st = _harvest(98000 + i, "lead", None, True)   # full-hand starts
        if st is not None:
            out.append(st)
    return out


def _mixed_states(n):
    """Positions spread through a round, not just the opening: the hot path is
    the same but the hand sizes (and so the scorer's cost) differ a lot."""
    out = []
    for i in range(n):
        st = _harvest(98200 + i, "lead", 66, True)     # ~16 cards each
        if st is not None:
            out.append(st)
        st = _harvest(98400 + i, "lead", 27, True)     # ~7 cards each
        if st is not None:
            out.append(st)
    return out


def main() -> None:
    dec = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    samples = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    inner = sys.argv[3] if len(sys.argv) > 3 else "informed"

    agent = build_player_agent({
        "id": "mc", "num_samples": samples, "time_limit_ms": 600000,
        "inner": inner, "enumerator": "top_n", "top_n": 5})
    states = _positions(max(4, dec // 2)) + _mixed_states(max(4, dec // 2))
    states = states[:dec]
    views = [PlayerView(st, 0) for st in states]

    # warm-up so the profile is not dominated by first-call imports
    for v in views[:2]:
        agent.choose_play(v)

    times = []
    pr = cProfile.Profile()
    pr.enable()
    for v in views:
        t0 = time.perf_counter()
        agent.choose_play(v)
        times.append((time.perf_counter() - t0) * 1000)
    pr.disable()

    s = io.StringIO()
    ps = pstats.Stats(pr, stream=s).sort_stats("cumulative")
    ps.print_stats(24)
    print(f"decisions={len(views)} samples={samples} inner={inner}")
    print(f"  per-decision ms: mean {statistics.mean(times):.1f} "
          f"median {statistics.median(times):.1f} "
          f"min {min(times):.1f} max {max(times):.1f}")
    try:
        import guandan.combo_parser as cp
        import guandan.combo_finder as cf
        import guandan.ai.hand_eval as he
        import guandan.ai.agent as ag
        for name, fn in (("parse", getattr(cp, "_parse_key", None)),
                         ("pick_response", getattr(cf, "_pick_response_cached",
                                                   None)),
                         ("rounds", getattr(he, "_estimate_rounds_cached",
                                            None)),
                         ("leads", getattr(ag, "_leads_cached", None))):
            info = getattr(fn, "cache_info", lambda: None)()
            if info is not None:
                tot = info.hits + info.misses
                rate = 100.0 * info.hits / tot if tot else 0.0
                print(f"  cache {name:14s} hits {info.hits:9d} "
                      f"misses {info.misses:9d} hit-rate {rate:5.1f}% "
                      f"size {info.currsize}")
    except Exception as e:                       # noqa: BLE001
        print(f"  (cache stats unavailable: {e})")
    print("  cumulative profile (top entries):")
    for line in s.getvalue().splitlines():
        if line.strip() and ("cumtime" in line or ".py:" in line
                             or "function calls" in line):
            print("   ", line.rstrip()[:150])


if __name__ == "__main__":
    main()

"""Golden decision traces: prove a speed-up did not change any decision.

The cost work (RESEARCH_NOTES 26) caches pure functions on MCDecider's hot
path. A caching bug would be silent - it would change what the agent plays
without failing any existing test - so the change is checked against a trace
captured BEFORE it: the same positions, same config, and the chosen cards,
per-candidate win rates and candidate ordering must all match exactly.

Usage:
    python tools/golden_mc_trace.py capture golden.json [decisions] [samples]
    python tools/golden_mc_trace.py compare golden.json [decisions] [samples]
"""

from __future__ import annotations

import json
import random
import statistics
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent
from tools.bench_response_external import _harvest


def build(samples: int, inner: str = "informed"):
    return build_player_agent({
        "id": "mc", "num_samples": samples, "time_limit_ms": 600000,
        "inner": inner, "enumerator": "top_n", "top_n": 5})


def traps(n: int):
    """A fixed, mixed set of MC decision points: openings, mid-game and
    endgame, so the trace covers the whole hot path."""
    out = []
    for i in range(n):
        for total, base in ((108, 99000), (66, 99200), (27, 99400)):
            st = _harvest(base + i, "lead", total, True)
            if st is not None:
                out.append((base + i, total, st))
    return out[:n]


def run(n: int, samples: int):
    agent = build(samples)
    recs = []
    times = []
    for seed, total, st in traps(n):
        view = PlayerView(st, 0)
        # MCDecider's sampler draws from the GLOBAL random module, so without
        # this the trace is not reproducible run to run: the first version of
        # this tool omitted the seeding, and "all caches disabled" still
        # disagreed with the golden file - which is how the omission was
        # found. Every decision is therefore pinned to its own seed.
        random.seed(seed)
        t0 = time.perf_counter()
        res = agent.analyze(view)
        ms = (time.perf_counter() - t0) * 1000
        times.append(ms)
        cands = []
        for c in res.candidates:
            cands.append({"type": c.combo_type,
                          "ids": sorted(c.card_ids or []),
                          "wr": round(c.win_rate or 0.0, 6),
                          "score": round(c.score or 0.0, 6)})
        recs.append({"seed": seed, "total": total, "ms": round(ms, 1),
                     "choice": sorted(res.choice.card_ids or [])
                     if res.choice else [],
                     "candidates": cands})
    return recs, times


def main() -> None:
    mode = sys.argv[1]
    path = sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 12
    samples = int(sys.argv[4]) if len(sys.argv) > 4 else 8
    recs, times = run(n, samples)
    stats = {"n": len(recs), "samples": samples,
             "mean_ms": round(statistics.mean(times), 1),
             "median_ms": round(statistics.median(times), 1)}
    if mode == "capture":
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"stats": stats, "records": recs}, f, indent=1)
        print(f"captured {stats} -> {path}")
        return
    with open(path, encoding="utf-8") as f:
        golden = json.load(f)
    g = {r["seed"]: r for r in golden["records"]}
    bad_choice, bad_cands, missing = [], [], []
    for r in recs:
        gr = g.get(r["seed"])
        if gr is None:
            missing.append(r["seed"])
            continue
        if gr["choice"] != r["choice"]:
            bad_choice.append((r["seed"], gr["choice"], r["choice"]))
        if gr["candidates"] != r["candidates"]:
            bad_cands.append(r["seed"])
    print(f"decisions compared: {len(recs)} (golden n={golden['stats']['n']})")
    print(f"  choices differing          : {len(bad_choice)}")
    for seed, a, b in bad_choice[:5]:
        print(f"    seed {seed}: golden {a} vs now {b}")
    print(f"  candidate tables differing : {len(bad_cands)} {bad_cands[:5]}")
    print(f"  missing from the golden set: {len(missing)}")
    print(f"  speed: golden {golden['stats']['mean_ms']}ms -> now "
          f"{stats['mean_ms']}ms "
          f"({golden['stats']['mean_ms']/max(1e-9, stats['mean_ms']):.2f}x)")
    if not bad_choice and not bad_cands and not missing:
        print("  VERDICT: bit-identical decisions")
    else:
        print("  VERDICT: BEHAVIOUR CHANGED")


if __name__ == "__main__":
    main()

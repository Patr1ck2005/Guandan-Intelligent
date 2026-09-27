"""Paired bootstrap for the external response benchmark.

Usage: python tools/stat_external_response.py [path]
"""
from __future__ import annotations

import glob
import json
import random
import sys

path = sys.argv[1] if len(sys.argv) > 1 else sorted(
    glob.glob("data/bench/response_external_response_2026*.json"))[-1]
pts = json.load(open(path, encoding="utf-8"))["points"]
print(f"file: {path} | points: {len(pts)}")


def series(name):
    return [p["rows"][name]["value"] for p in pts
            if p["rows"][name]["value"] is not None]


def paired(a, b, reps=4000, seed=7):
    rng = random.Random(seed)
    d = [x - y for x, y in zip(a, b)]
    n = len(d)
    means = sorted(sum(d[rng.randrange(n)] for _ in range(n)) / n
                   for _ in range(reps))
    return sum(d) / n, means[int(0.025 * reps)], means[int(0.975 * reps)]


for x, y in [("danlm-bot", "mc-32"), ("danlm-bot", "blind"),
             ("mc-32", "blind")]:
    m, lo, hi = paired(series(x), series(y))
    tag = "SIGNIFICANT" if (lo > 0 or hi < 0) else "not significant"
    print(f"{x:10s} - {y:8s}: {m:+.4f} [{lo:+.4f}, {hi:+.4f}]  {tag}")

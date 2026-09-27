"""Is the drift curve's apparent gain statistically real? (paired bootstrap)

The drift instrument localised the match deficit and then showed
`opening_small_lead` improving the early opening (k=4: -0.262 -> -0.133) and
the round endpoint (k=999: -0.457 -> -0.376) - yet the four-bot panel was flat.
Before blaming "decision-level gains do not transfer", check the cheaper
explanation: a single position's level payoff has SD ~0.7, so at n=70 the
standard error is ~0.08, which is exactly the size of the claimed gain.

This re-reads saved drift runs and computes PAIRED bootstrap CIs on the
difference between two arms, position by position. If the gain was never
significant, the panel "flatness" is not a transfer problem at all - the
instrument simply never had the power to support the claim.

Usage:
    python tools/diag_drift_power.py A.json B.json [arm_prefix]
"""

from __future__ import annotations

import json
import random
import statistics
import sys


def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return d["ks"], d["rows"]


def boot_diff(pairs, n=20000, seed=12345):
    rng = random.Random(seed)
    diffs = [a - b for a, b in pairs]
    if not diffs:
        return None
    obs = statistics.mean(diffs)
    idx = range(len(diffs))
    means = []
    for _ in range(n):
        s = sum(diffs[rng.choice(idx)] for _ in idx)
        means.append(s / len(diffs))
    means.sort()
    lo = means[int(0.025 * n)]
    hi = means[int(0.975 * n) - 1]
    nz = sum(1 for d in diffs if d != 0)
    return obs, lo, hi, nz, len(diffs)


def main() -> None:
    a_path, b_path = sys.argv[1], sys.argv[2]
    ks_a, ra = load(a_path)
    ks_b, rb = load(b_path)
    by_seed_a = {r["seed"]: r for r in ra}
    by_seed_b = {r["seed"]: r for r in rb}
    common = sorted(set(by_seed_a) & set(by_seed_b))
    print(f"A={a_path}\nB={b_path}\npaired positions={len(common)}")
    print(f"  {'k':>4s} {'A mean':>8s} {'B mean':>8s} {'diff':>8s} "
          f"{'95% CI':>22s} {'sig':>5s} {'unpaired pos':>13s}")
    for k in ks_a:
        key = f"ours_{k}"
        pairs = [(by_seed_a[s][key], by_seed_b[s][key]) for s in common
                 if key in by_seed_a[s] and key in by_seed_b[s]]
        r = boot_diff(pairs)
        if not r:
            continue
        obs, lo, hi, nz, n = r
        ma = statistics.mean(p[0] for p in pairs)
        mb = statistics.mean(p[1] for p in pairs)
        sig = "YES" if (lo > 0 or hi < 0) else "no"
        print(f"  {k:>4} {ma:8.4f} {mb:8.4f} {obs:+8.4f} "
              f"[{lo:+.4f},{hi:+.4f}] {sig:>5s} {100*nz/n:12.0f}%")


if __name__ == "__main__":
    main()

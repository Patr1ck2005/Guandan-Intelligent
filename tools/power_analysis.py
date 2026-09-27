"""How big must a test be before its answer means anything?

Section 25's correction: the drift instrument's apparent gains for
`opening_small_lead` (+0.13 at k=4, +0.08 at the round endpoint) are NOT
significant - the paired bootstrap CI touches or spans zero everywhere. At
n=70 positions with per-position payoff SD ~0.7, the standard error is ~0.08,
i.e. the instrument could not have detected the effect it appeared to show.

That reframes the project's "decision gains do not transfer to matches"
story: before blaming transfer, check whether the decision-level test had the
power to establish a gain at all. This tool turns measured dispersion into
required sample sizes, so the next test of any candidate is sized up front.

Usage:
    python tools/power_analysis.py [drift_sd] [panel_p0]
"""

from __future__ import annotations

import json
import glob
import math
import statistics
import sys

Z_ALPHA = 1.959964          # two-sided 5%
Z_BETA = 0.8416212          # 80% power


def n_for(effect, sd, paired_corr=0.0):
    """Positions/games needed for a two-sided 5% test at 80% power."""
    if effect <= 0:
        return float("inf")
    # paired designs shrink the variance of the difference by (1 - rho)
    sd_d = sd * math.sqrt(max(1e-6, 1.0 - paired_corr))
    return ((Z_ALPHA + Z_BETA) * sd_d / effect) ** 2


def main() -> None:
    sd = float(sys.argv[1]) if len(sys.argv) > 1 else None
    p0 = float(sys.argv[2]) if len(sys.argv) > 2 else 0.10

    if sd is None:
        # measure the per-position dispersion straight from the saved runs
        sds = []
        for path in sorted(glob.glob("data/bench/drift_lead_*.json")):
            try:
                d = json.load(open(path, encoding="utf-8"))
            except Exception:                     # noqa: BLE001
                continue
            ours = [r.get("ours_999") for r in d.get("rows", [])
                    if r.get("ours_999") is not None]
            if len(ours) >= 20:
                sds.append(statistics.pstdev(ours))
        sd = statistics.mean(sds) if sds else 0.70
        print(f"per-position payoff SD measured from saved drift runs: "
              f"{sd:.3f} (from {len(sds)} runs)")

    print(f"\nDRIFT INSTRUMENT (paired positions, per-position SD {sd:.3f})")
    print(f"  {'effect (levels/round)':>24s} {'needed n':>10s}")
    for eff in (0.30, 0.20, 0.15, 0.10, 0.081, 0.05):
        for rho in (0.0, 0.5):
            n = n_for(eff, sd, rho)
            if rho == 0.0:
                print(f"  {eff:>24.3f} {n:10.0f}", end="")
            else:
                print(f"   (rho=0.5: {n:6.0f} positions)")
        print(f"    [unpaired: {n_for(eff, sd, 0.0):.0f}]")
    print("  -> the n=70 runs used so far can only settle effects of "
          f"about {1.4*sd/math.sqrt(70):.2f} levels or larger")

    print(f"\nMATCH INSTRUMENT (binary win/loss, baseline rate p0={p0:.2f})")
    print(f"  {'effect (pp)':>12s} {'needed games/cell':>18s}")
    for pp in (30, 20, 15, 10, 5):
        p1 = min(0.99, p0 + pp / 100.0)
        # unpaired two-proportion sizing
        pbar = (p0 + p1) / 2
        n = ((Z_ALPHA * math.sqrt(2 * pbar * (1 - pbar))
              + Z_BETA * math.sqrt(p0 * (1 - p0) + p1 * (1 - p1)))
             / (p1 - p0)) ** 2
        print(f"  {pp:>12d} {n:18.0f}")
    print("  -> 16-20 games per cell (the panels run so far) can only settle "
          "shifts of roughly 20pp or more; the level metric is the "
          "higher-powered endpoint and should be reported alongside wins")


if __name__ == "__main__":
    main()

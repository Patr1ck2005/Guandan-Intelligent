"""Compare two per-game dumps written by panel_matrix.py --dump <path>.

Both dumps must come from the same seed base and the same cell (model x bot);
per-game arrays are positionally aligned with the seed list, so the paired
bootstrap is valid. Usage:

  python tools/ab_compare.py before.json after.json [cell_key]
"""

from __future__ import annotations

import json
import random
import statistics
import sys


def paired_ci(deltas, boot=4000, seed=19):
    n = len(deltas)
    if not n:
        return 0.0, 0.0, 0.0
    rng = random.Random(seed)
    means = sorted(sum(deltas[rng.randrange(n)] for _ in range(n)) / n
                   for _ in range(boot))
    return (statistics.fmean(deltas), means[int(0.025 * boot)],
            means[int(0.975 * boot) - 1])


def main() -> None:
    before = json.load(open(sys.argv[1], encoding="utf-8"))
    after = json.load(open(sys.argv[2], encoding="utf-8"))
    assert before["seed_base"] == after["seed_base"], "seed bases differ"
    keys = [k for k in before["cells"] if k in after["cells"]]
    if len(sys.argv) > 3:
        keys = [k for k in keys if k == sys.argv[3]]
    print(f"seed_base={before['seed_base']} games={before['games']} "
          f"cells={len(keys)}")
    for key in keys:
        b, a = before["cells"][key], after["cells"][key]
        n = min(len(b["per_game_win"]), len(a["per_game_win"]))
        print(f"\n[{key}] before n={b['n']} win={100*b['win_rate']:.1f}% "
              f"margin={b['margin']:+.2f} levels={b['levels_won']:.2f}")
        print(f"[{key}] after  n={a['n']} win={100*a['win_rate']:.1f}% "
              f"margin={a['margin']:+.2f} levels={a['levels_won']:.2f}")
        print(f"  paired over {n} shared seeds (after - before):")
        for field, label in (("per_game_win", "win rate"),
                             ("per_game_levels", "levels")):
            d = [y - x for x, y in zip(b[field][:n], a[field][:n])]
            m, lo, hi = paired_ci(d)
            sig = "" if lo <= 0 <= hi else "  SIG"
            print(f"    {label:<9} {m:+.4f} [{lo:+.4f}, {hi:+.4f}]{sig}")
        print(f"  wins: before {sum(b['per_game_win'][:n])}/{n}, "
              f"after {sum(a['per_game_win'][:n])}/{n}")


if __name__ == "__main__":
    main()

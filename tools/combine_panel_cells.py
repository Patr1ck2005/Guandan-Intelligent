"""Combine the two mc-fast vs 2nd-egg panels (48 + 60 fresh paired seeds)
into one verdict on the L2 cell: is the true win rate >= 33%?

Reads the stored per-game results from data/bench/panel_matrix.json for the
base-190000 run; the base-190048 run lands in the same file when it finishes
(overwrite), so this tool accepts both files by name:

    python tools/combine_panel_cells.py data/bench/panel_matrix.json

If two files are given, the first is the 48-seed run and the second the
60-seed run:

    python tools/combine_panel_cells.py <old.json> <new.json>
"""

from __future__ import annotations

import json
import random
import sys


def cell_games(path, model, bot):
    d = json.load(open(path, encoding="utf-8"))
    c = d["cells"].get(f"{model}|{bot}")
    if not c or "per_game_win" not in c:
        return []
    return list(c["per_game_win"])


def wilson(wins, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = wins / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / den
    return centre - half, centre + half


def main() -> None:
    paths = sys.argv[1:2] or ["data/bench/panel_matrix.json"]
    if len(sys.argv) > 2:
        paths = sys.argv[1:3]
    model, bot = "mc-fast-8", "2nd-egg-pancake"
    games = []
    for p in paths:
        g = cell_games(p, model, bot)
        print(f"{p}: mc-fast-8 vs 2nd-egg n={len(g)} "
              f"wins={sum(g)} ({100*sum(g)/len(g):.1f}%)" if g
              else f"{p}: no mc-fast-8|2nd-egg cell")
        games += g
    if not games:
        print("nothing to combine")
        return
    n = len(games)
    wins = sum(games)
    lo, hi = wilson(wins, n)
    print(f"\ncombined: n={n} wins={wins} "
          f"win_rate={100*wins/n:.1f}% Wilson95[{100*lo:.1f}, {100*hi:.1f}]")
    print(f"L2 threshold 33%: {'ABOVE' if lo > 33 else 'CI straddles/below'}")
    # paired delta vs blind when both arms exist in the same files
    blind = []
    for p in paths:
        blind += cell_games(p, "blind", bot)
    if blind and len(blind) == n:
        diffs = [a - b for a, b in zip(games, blind)]
        rng = random.Random(7)
        boots = []
        for _ in range(4000):
            s = [diffs[rng.randrange(n)] for _ in range(n)]
            boots.append(sum(s) / n)
        boots.sort()
        print(f"paired win delta vs blind: {sum(diffs)/n:+.4f} "
              f"[{boots[100]:+.4f}, {boots[3899]:+.4f}] "
              f"{'SIG' if boots[100] > 0 or boots[3899] < 0 else 'ns'}")


if __name__ == "__main__":
    main()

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
    args = sys.argv[1:]
    if "--merge" in args:
        i = args.index("--merge")
        out, ins = args[i + 1], args[i + 2:]
        merged = {"cells": {}}
        for p in ins:
            d = json.load(open(p, encoding="utf-8"))
            merged["games"] = d.get("games")
            merged["seed_base"] = d.get("seed_base")
            merged["bots"] = d.get("bots", merged.get("bots"))
            merged["cells"].update(d.get("cells", {}))
        with open(out, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False)
        print(f"merged {len(ins)} files -> {out} "
              f"({len(merged['cells'])} cells)")
        return
    if "--pair" in args:
        # canonical order: <file> --pair ARM_A ARM_B [bot]
        i = args.index("--pair")
        if i < 1:
            print("usage: combine_panel_cells.py <file> --pair A B [bot]")
            return
        path = args[i - 1]
        a_name = args[i + 1]
        b_name = args[i + 2]
        bot = args[i + 3] if len(args) > i + 3 else "2nd-egg-pancake"
        _pair_mode(path, a_name, b_name, bot)
        return
    if len(args) > 1:
        paths = args[:2]
    else:
        paths = args or ["data/bench/panel_matrix.json"]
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

    # --generic mode: paired delta between ANY two arms of ONE file--
    # usage: python tools/combine_panel_cells.py <file> --pair A B <bot>
    if "--pair" in sys.argv:
        i = sys.argv.index("--pair")
        a_name, b_name = sys.argv[i + 1], sys.argv[i + 2]
        bot2 = sys.argv[i + 3] if len(sys.argv) > i + 3 else bot
        _pair_mode(paths[-1], a_name, b_name, bot2)


def _pair_mode(path, a_name, b_name, bot):
    """Paired win delta between any two arms of ONE panel file."""
    ga = cell_games(path, a_name, bot)
    gb = cell_games(path, b_name, bot)
    if not ga or len(ga) != len(gb):
        print(f"pair mode: missing/unbalanced cells "
              f"({len(ga)} vs {len(gb)} games) for {a_name}/{b_name} vs {bot}")
        return
    diffs = [x - y for x, y in zip(ga, gb)]
    rng = random.Random(7)
    boots = []
    for _ in range(4000):
        s = [diffs[rng.randrange(len(diffs))] for _ in range(len(diffs))]
        boots.append(sum(s) / len(s))
    boots.sort()
    lo2, hi2 = wilson(sum(ga), len(ga))
    print(f"{a_name} vs {bot}: {100*sum(ga)/len(ga):.1f}% n={len(ga)} "
          f"Wilson[{100*lo2:.1f}, {100*hi2:.1f}]")
    print(f"paired win delta {a_name} - {b_name}: "
          f"{sum(diffs)/len(diffs):+.4f} "
          f"[{boots[100]:+.4f}, {boots[3899]:+.4f}] "
          f"{'SIG' if boots[100] > 0 or boots[3899] < 0 else 'ns'}")


if __name__ == "__main__":
    main()

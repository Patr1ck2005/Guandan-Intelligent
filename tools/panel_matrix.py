"""The panel matrix: models x bots, the project's acceptance instrument.

Rounds 9-11 produced three consecutive effects that looked real against ONE
opponent and failed against a second (RESEARCH_NOTES 15.5: tuning +1.88 then
-1.43; the response yardstick collapsing from n=42 to n=129; the cooperative
mechanism helping fin-njupt and significantly hurting fin-caiji). The lesson
is that a single-opponent number is a hypothesis, not a result.

This is the instrument that makes the protocol cheap: play every model
against every bot in a panel, with the SAME seed per game index across the
whole matrix (common random numbers), and report each cell with its own n and
Wilson CI - never an average that can hide one win and one loss.

Every cell is persisted as a `match` run, so the panel also feeds the
benchmark chart and the ladder (the bots appear as anchors on it).

Usage:
    python tools/panel_matrix.py [games] [workers] [models] [bots]
      models: comma list of JSON profiles (default: blind,mc-8)
      bots:   comma list of DanLM bot ids (default: 4-bot panel)
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent
from guandan.eval.metrics import wilson_interval

BASE_SEED = 190000
DEFAULT_BOTS = ["fin-njupt-guandan-ai", "fin-caiji", "2nd-egg-pancake",
                "part-youre-right"]
DEFAULT_MODELS = {
    "blind": {"id": "blind"},
    "mc-8": {"id": "mc", "num_samples": 8, "time_limit_ms": 2000,
             "inner": "informed", "enumerator": "top_n"},
}


def play(seed, prof, bot):
    rng = random.Random(seed)
    random.seed(seed)
    opp = {"id": "danlm-bot", "bot": bot}
    agents = [build_player_agent(prof if s % 2 == 0 else opp)
              for s in range(4)]
    try:
        res = Game(agents, level=2, agent_timeout_ms=60000,
                   rng=rng).play_game()
    except Exception as e:                       # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    return {"win": 1 if res.winning_team == 0 else 0,
            "margin": res.final_levels[0] - res.final_levels[1],
            "levels_won": sum(rr.level_change for rr in res.round_results
                              if rr.winning_team == 0),
            "rounds": res.rounds_played}


def cell(prof, bot, seeds, workers, label=None):
    label = label or bot
    done = {"n": 0}
    t0 = time.time()
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(play, s, prof, bot): i for i, s in enumerate(seeds)}
        by_index = {}
        for f in cf.as_completed(futs):
            by_index[futs[f]] = f.result()
            done["n"] += 1
            # Progress lines: a long cell used to be a black box (the only
            # output was the final per-cell summary), which cost several
            # diagnostic rounds every time a cell ran slow. One line per
            # quarter of the cell, wall-clock so far.
            if done["n"] % max(1, len(seeds) // 4) == 0 or done["n"] == len(seeds):
                print(f"    [{label}] {done['n']}/{len(seeds)} games "
                      f"({time.time()-t0:.0f}s)", flush=True)
    # CRITICAL: restore SEED ORDER. The per_game_* arrays are paired
    # positionally across cells (same seed index = same game), and
    # as_completed yields in completion order - without the re-sort every
    # paired bootstrap in the panel would silently compare different games.
    rows = [by_index[i] for i in range(len(seeds))]
    ok = [r for r in rows if "error" not in r]
    n = len(ok)
    if not n:
        return {"n": 0, "errors": len(rows)}
    wins = sum(r["win"] for r in ok)
    lo, hi = wilson_interval(wins, n)
    return {"n": n, "wins": wins, "losses": n - wins,
            "win_rate": wins / n, "ci": [lo, hi],
            "margin": sum(r["margin"] for r in ok) / n,
            "levels_won": sum(r["levels_won"] for r in ok) / n,
            # per-game values: every cell uses the same seeds, so cells are
            # paired and these allow per-bot paired deltas (an average across
            # bots can hide winning one and losing another).
            "per_game_margin": [r["margin"] for r in ok],
            "per_game_win": [r["win"] for r in ok],
            "per_game_levels": [r["levels_won"] for r in ok],
            "errors": len(rows) - n}


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    models = DEFAULT_MODELS
    if len(sys.argv) > 3 and sys.argv[3] not in ("-", ""):
        spec_arg = sys.argv[3]
        if spec_arg.startswith("@"):
            # A file is the reliable way to pass JSON through a shell that
            # keeps mangling quotes, and it makes the panel reproducible.
            with open(spec_arg[1:], encoding="utf-8") as f:
                models = json.load(f)
        else:
            models = {}
            for spec in spec_arg.split(";"):
                name, _, js = spec.partition("=")
                if not js:                 # a bare name -> the built-in
                    if name not in DEFAULT_MODELS:
                        print(f"unknown model '{name}'; known: "
                              f"{', '.join(DEFAULT_MODELS)}")
                        return
                    models[name] = DEFAULT_MODELS[name]
                else:
                    models[name] = json.loads(js)
    bots = (sys.argv[4].split(",") if len(sys.argv) > 4 and sys.argv[4]
            else DEFAULT_BOTS)
    global BASE_SEED
    if len(sys.argv) > 5 and sys.argv[5]:
        BASE_SEED = int(sys.argv[5])
    seeds = [BASE_SEED + i for i in range(games)]
    print(f"panel: {len(models)} models x {len(bots)} bots, {games} paired "
          f"seeds per cell, seed base {BASE_SEED}")

    out = {"games": games, "seed_base": BASE_SEED, "models": models,
           "bots": bots, "cells": {}}
    for mname, prof in models.items():
        for bot in bots:
            t0 = time.time()
            c = cell(prof, bot, seeds, workers, label=f"{mname}|{bot}")
            out["cells"][f"{mname}|{bot}"] = c
            if not c["n"]:
                print(f"  {mname:8s} vs {bot:26s} no games completed")
                continue
            print(f"  {mname:8s} vs {bot:26s} n={c['n']:3d} "
                  f"win={100*c['win_rate']:5.1f}% "
                  f"CI[{100*c['ci'][0]:4.1f},{100*c['ci'][1]:5.1f}] "
                  f"margin={c['margin']:+6.2f} "
                  f"levels={c['levels_won']:5.2f} ({time.time()-t0:.0f}s)",
                  flush=True)
            try:
                from guandan.eval import store
                store.store_run(
                    "match",
                    params={"a": prof, "b": {"id": "danlm-bot", "bot": bot},
                            "n_games": c["n"], "seed": BASE_SEED,
                            "stage": "panel-matrix"},
                    result={"a_wins": c["wins"], "b_wins": c["losses"],
                            "errors": c["errors"], "n_games": c["n"],
                            "a_win_rate": c["win_rate"]},
                    seed=BASE_SEED,
                    notes=f"panel matrix {mname} vs {bot}")
            except Exception as e:               # noqa: BLE001
                print(f"    store persist skipped: {e}")

    print("\nwin-rate matrix (rows = models, cols = bots):")
    header = "model".ljust(14) + "".join(b[:12].ljust(14) for b in bots)
    print(header)
    for mname in models:
        row = mname.ljust(14)
        for bot in bots:
            c = out["cells"].get(f"{mname}|{bot}", {})
            row += (f"{100*c['win_rate']:.0f}% n={c.get('n', 0)}"
                    .ljust(14) if c.get("n") else "-".ljust(14))
        print(row)

    # Per-bot paired deltas against the FIRST model (the baseline arm), so the
    # panel verdict can never be "the average went up" while one bot went down.
    names = list(models)
    if len(names) > 1:
        base = names[0]
        print(f"\npaired deltas vs {base} (per bot, 4000 bootstrap samples):")
        for mname in names[1:]:
            better = worse = flat = 0
            for bot in bots:
                b = out["cells"].get(f"{base}|{bot}", {})
                c = out["cells"].get(f"{mname}|{bot}", {})
                if not b.get("n") or not c.get("n") or b["n"] != c["n"]:
                    continue
                for key, name in (("per_game_win", "win"),
                                  ("per_game_levels", "levels")):
                    d = [y - x for x, y in zip(b[key], c[key])]
                    n = len(d)
                    rng = random.Random(7)
                    means = sorted(sum(d[rng.randrange(n)] for _ in range(n)) / n
                                   for _ in range(4000))
                    lo, hi = means[100], means[3899]
                    sig = "SIG" if (lo > 0 or hi < 0) else "ns"
                    if sig == "SIG":
                        if sum(d) > 0:
                            better += 1
                        else:
                            worse += 1
                    else:
                        flat += 1
                    print(f"  {mname:12s} vs {bot[:24]:24s} {name:6s} "
                          f"{sum(d)/n:+.4f} [{lo:+.4f}, {hi:+.4f}] {sig}")
            verdict = ("PASS" if worse == 0 and better > 0 else
                       "FAIL (significant regression on this panel)" if worse
                       else "flat (no bot moved)")
            print(f"  -> {mname}: {better} significant gain(s), {worse} "
                  f"significant regression(s), {flat} flat :: {verdict}")
    with open("data/bench/panel_matrix.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("saved -> data/bench/panel_matrix.json")

    # Optional per-game dump: A/B comparisons (e.g. the rules-fix before/after
    # arms) need the per-game arrays, which the store only keeps aggregated.
    # Positional alignment with the seed list is what makes a paired bootstrap
    # valid, so the seeds travel with the arrays.
    if "--dump" in sys.argv:
        idx = sys.argv.index("--dump")
        dump_path = sys.argv[idx + 1]
        payload = {"games": games, "seed_base": BASE_SEED, "models": models,
                   "bots": bots,
                   "cells": {k: {"n": c["n"], "win_rate": c["win_rate"],
                                 "ci": list(c["ci"]), "margin": c["margin"],
                                 "levels_won": c["levels_won"],
                                 "errors": c["errors"],
                                 "seed_order": seeds[:len(c["per_game_win"])],
                                 "per_game_win": c["per_game_win"],
                                 "per_game_levels": c["per_game_levels"]}
                             for k, c in out["cells"].items()}}
        with open(dump_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print(f"per-game dump -> {dump_path}")


if __name__ == "__main__":
    main()

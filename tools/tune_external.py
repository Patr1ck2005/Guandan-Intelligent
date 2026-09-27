"""Tune the weight vector against an EXTERNAL objective.

Every tuner in this project optimised an internal metric (games against
ourselves, or the shared-pool value), and sections 7/10 showed those metrics
are misaligned with real strength: we can look best internally and lose every
game to a published bot. Section 11 then localised two concrete symptoms -
we pass too much (53-57% of decisions vs the bot's ~49%) and spend 58% more
bombs - both of which are exactly what the six weight knobs control.

So the objective here is outside the project: play the vendored DanLM bot and
maximise the LEVEL MARGIN (final_levels[us] - final_levels[them]). Margin is
used instead of win/loss because at 0-17% win rate a binary objective is
almost all floor, while the margin still moves when we lose less badly.

Discipline that makes this meaningful:
  * PAIRED SEEDS - every candidate, including the current default, plays the
    same seeds, so differences are paired and the comparison is not swamped
    by deal variance;
  * the default is always evaluated in the same run, so the reported gain is
    a delta against a measured baseline, not against a remembered number;
  * results carry n, and the final report says plainly how many games the
    winning vector was confirmed on - a 24-game phase-1 ranking is a
    HYPOTHESIS, not a result.

Usage:
    python tools/tune_external.py [phase1_candidates] [games] [workers]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent
from guandan.ai.unified_scorer import Weights
import dataclasses

BASE_SEED = 101000
OPPONENT = "2nd-egg-pancake"          # weakest rung: most room for signal
KNOBS = [f.name for f in dataclasses.fields(Weights)]
# Ranges are deliberately modest around the defaults: this is a tuning pass,
# not an invitation to leave the interpretable region of the weight space.
SPACE = {
    "tempo_weight": (2.0, 12.0),
    "bomb_discipline": (0.0, 3.0),
    "team_support": (0.0, 3.0),
    "control_preservation": (0.0, 3.0),
    "pass_threshold": (-1.5, 1.5),
    "sim_pass_prob": (0.0, 0.4),
}


def play(seed, weights, opponent=OPPONENT):
    """One game: our blind agent (with ``weights``) vs the external bot.
    Returns the level margin for team 0."""
    rng = random.Random(seed)
    random.seed(seed)
    prof = {"id": "blind", **weights}
    opp = {"id": "danlm-bot", "bot": opponent}
    agents = [build_player_agent(prof if s % 2 == 0 else opp)
              for s in range(4)]
    try:
        res = Game(agents, level=2, agent_timeout_ms=60000,
                   rng=rng).play_game()
    except Exception as e:                       # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    our, theirs = res.final_levels[0], res.final_levels[1]
    return {"margin": our - theirs, "win": 1 if res.winning_team == 0 else 0,
            "rounds": res.rounds_played}


def evaluate(weights, seeds, workers):
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(play, s, weights) for s in seeds]
        rows = [f.result() for f in futs]
    ok = [r for r in rows if "error" not in r]
    if not ok:
        return {"n": 0, "margin": None, "win_rate": None, "errors": len(rows)}
    n = len(ok)
    return {"n": n, "margin": sum(r["margin"] for r in ok) / n,
            "win_rate": sum(r["win"] for r in ok) / n,
            "rounds": sum(r["rounds"] for r in ok) / n,
            "errors": len(rows) - n}


def _defaults():
    return {k: getattr(Weights(), k) for k in KNOBS}


def _sample(rng, base, scale):
    """Perturb the base vector; scale 0 = identical to base."""
    out = {}
    for k in KNOBS:
        lo, hi = SPACE[k]
        if scale <= 0:
            out[k] = base[k]
            continue
        span = (hi - lo) * scale
        out[k] = round(min(hi, max(lo, base[k] + rng.uniform(-span / 2, span / 2))), 3)
    return out


def main() -> None:
    cands = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    games = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    phase2_games = int(sys.argv[4]) if len(sys.argv) > 4 else 120

    seeds = [BASE_SEED + i for i in range(games)]
    rng = random.Random(4242)
    base = _defaults()

    print(f"objective: level margin vs {OPPONENT} | {games} paired seeds | "
          f"{workers} workers")
    t0 = time.time()
    baseline = evaluate(base, seeds, workers)
    print(f"BASELINE {base}\n  margin={baseline['margin']:+.3f} "
          f"win={baseline['win_rate']:.3f} n={baseline['n']} "
          f"({time.time()-t0:.0f}s)", flush=True)

    results = []
    for i in range(cands):
        w = _sample(rng, base, 1.0 if i else 0.0)
        r = evaluate(w, seeds, workers)
        if r["margin"] is None:
            continue
        results.append((r["margin"], w, r))
        print(f"  cand {i:2d} margin={r['margin']:+.3f} win={r['win_rate']:.3f} "
              f"n={r['n']}", flush=True)

    results.sort(key=lambda t: -t[0])
    print(f"\nphase 1 best (n={games}, HYPOTHESIS only):")
    for m, w, r in results[:3]:
        print(f"  margin={m:+.3f} win={r['win_rate']:.3f} {w}")

    # Phase 2: confirm the top vectors (and the baseline) on fresh, disjoint
    # seeds. Without this the ranking is just the noise of one seed list.
    if phase2_games > games:
        seeds2 = [BASE_SEED + 50000 + i for i in range(phase2_games)]
        print(f"\nphase 2 confirmation on {phase2_games} fresh paired seeds:")
        b2 = evaluate(base, seeds2, workers)
        print(f"  BASELINE margin={b2['margin']:+.3f} win={b2['win_rate']:.3f} "
              f"n={b2['n']}")
        for m, w, r in results[:3]:
            r2 = evaluate(w, seeds2, workers)
            delta = r2["margin"] - b2["margin"]
            print(f"  margin={r2['margin']:+.3f} (delta {delta:+.3f}) "
                  f"win={r2['win_rate']:.3f} n={r2['n']} {w}", flush=True)
            # Save the BEST phase-2 vector, not the last one evaluated: writing
            # inside the loop left the file holding whichever candidate
            # happened to be ranked third (found when a verification run
            # silently used the wrong weights).
            if m == results[0][0]:
                with open("tools/tune_external_best.json", "w",
                          encoding="utf-8") as f:
                    json.dump({"weights": w, "phase1": r, "phase2": r2,
                               "baseline_phase2": b2, "opponent": OPPONENT,
                               "seeds": seeds2[:5]}, f, ensure_ascii=False,
                              indent=1)


if __name__ == "__main__":
    main()

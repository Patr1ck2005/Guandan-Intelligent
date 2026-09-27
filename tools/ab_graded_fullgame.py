"""Does aligning the objective with the REAL payoff help? (binary vs graded)

Section 13 measured the structure of the match gap: the first player out wins
the round 100% of the time, we win 头游 in only 23% of rounds, and we convert
just 1.4% of rounds into 双上 (+3 levels) while the bot converts 30.4%. Our MC
maximises P(win the round), in which 双上 and 一末 are IDENTICAL - the
objective does not see the 1/2/3 level payoff at all.

`reward="graded"` makes the rollouts return the level swing instead, so this
measures whether the graded objective changes what actually matters (levels,
双上 rate) in real games against the external bot - not on a tiny endgame
benchmark, which is where it was dismissed before.

Paired seeds: both arms face the same bot on the same deals.

Usage:
    python tools/ab_graded_fullgame.py [games] [workers] [bot]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent

BOT = "fin-njupt-guandan-ai"
TEAM_OF = {0: 0, 1: 1, 2: 0, 3: 1}


def play_one(seed, reward, bot=BOT, samples=8):
    rng = random.Random(seed)
    random.seed(seed)
    prof = {"id": "mc", "num_samples": samples, "time_limit_ms": 2000,
            "inner": "informed", "enumerator": "top_n", "reward": reward}
    opp = {"id": "danlm-bot", "bot": bot}
    agents = [build_player_agent(prof if s % 2 == 0 else opp)
              for s in range(4)]
    try:
        res = Game(agents, level=2, agent_timeout_ms=60000,
                   rng=rng).play_game()
    except Exception as e:                       # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    dbl = sum(1 for rr in res.round_results
              if rr.winning_team == 0 and rr.level_change == 3)
    return {"margin": res.final_levels[0] - res.final_levels[1],
            "win": 1 if res.winning_team == 0 else 0,
            "double": dbl, "rounds": res.rounds_played,
            "levels_won": sum(rr.level_change for rr in res.round_results
                              if rr.winning_team == 0)}


def run(reward, seeds, workers, bot, samples):
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        return [f.result() for f in
                (ex.submit(play_one, s, reward, bot, samples) for s in seeds)]


def _boot(deltas, reps=4000, seed=5):
    rng = random.Random(seed)
    n = len(deltas)
    ms = sorted(sum(deltas[rng.randrange(n)] for _ in range(n)) / n
                for _ in range(reps))
    return sum(deltas) / n, ms[int(0.025 * reps)], ms[int(0.975 * reps)]


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    bot = sys.argv[3] if len(sys.argv) > 3 else BOT
    samples = int(sys.argv[4]) if len(sys.argv) > 4 else 8
    seeds = [130000 + i for i in range(games)]
    print(f"binary vs graded vs {bot}: {games} paired seeds, "
          f"mc samples={samples}")

    out = {}
    for reward in ("binary", "graded"):
        rows = [r for r in run(reward, seeds, workers, bot, samples)
                if "error" not in r]
        n = len(rows) or 1
        out[reward] = {
            "n": len(rows),
            "margin": sum(r["margin"] for r in rows) / n,
            "win_rate": sum(r["win"] for r in rows) / n,
            "double_rate": sum(r["double"] for r in rows) / n,
            "levels_won": sum(r["levels_won"] for r in rows) / n,
            "raw": rows,
        }
        print(f"  {reward:7s} n={len(rows)} margin={out[reward]['margin']:+.3f} "
              f"win={out[reward]['win_rate']:.3f} "
              f"双上/game={out[reward]['double_rate']:.3f} "
              f"levels_won={out[reward]['levels_won']:.2f}", flush=True)

    if out["binary"]["raw"] and out["graded"]["raw"]:
        b, g = out["binary"]["raw"], out["graded"]["raw"]
        m, lo, hi = _boot([y["margin"] - x["margin"] for x, y in zip(b, g)])
        dm, dlo, dhi = _boot([y["double"] - x["double"] for x, y in zip(b, g)])
        print(f"\ngraded - binary (paired):")
        print(f"  margin  {m:+.3f} [{lo:+.3f}, {hi:+.3f}] "
              f"{'SIGNIFICANT' if (lo > 0 or hi < 0) else 'not significant'}")
        print(f"  双上/game {dm:+.3f} [{dlo:+.3f}, {dhi:+.3f}] "
              f"{'SIGNIFICANT' if (dlo > 0 or dhi < 0) else 'not significant'}")
        out["paired"] = {"margin_delta": m, "margin_ci": [lo, hi],
                         "double_delta": dm, "double_ci": [dlo, dhi]}
    for k in out:
        out[k].pop("raw", None) if isinstance(out[k], dict) else None
    with open("data/bench/ab_graded_fullgame.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("saved -> data/bench/ab_graded_fullgame.json")


if __name__ == "__main__":
    main()

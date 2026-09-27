"""Can the EXISTING team term produce cooperative play (双上)?

Section 13 measured the gap's structure: we turn 1.4% of rounds into 双上
(+3 levels) while the bot turns in 30.4%, and the round is decided by who
produces the first player out. Our objective (round win, 0/1) cannot
distinguish 双上 from 一末, so no incentive to get the partner out exists.

The blind scorer does have a team term (team_structure_blind:
TEAM_TEAMMATE_COVER / TEAM_NO_COUNTER / TEAM_OPPONENT_COUNTER) scaled by
`team_support`. This asks the cheap, direct question: does raising that one
weight actually increase the 双上 rate in real games against the external bot?

Cheap on purpose: the blind agent plays in seconds, so this is measurable now,
whereas the equivalent MC experiment (enough samples for the graded metric to
separate) costs 5-10 minutes per game.

Usage:
    python tools/ab_team_support.py [games] [workers]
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
BASE_SEED = 150000


def play(seed, weights):
    rng = random.Random(seed)
    random.seed(seed)
    prof = {"id": "blind", **weights}
    opp = {"id": "danlm-bot", "bot": BOT}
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
            "win": 1 if res.winning_team == 0 else 0, "double": dbl,
            "rounds": res.rounds_played,
            "levels_won": sum(rr.level_change for rr in res.round_results
                              if rr.winning_team == 0)}


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    seeds = [BASE_SEED + i for i in range(games)]
    arms = [("team=1(默认)", {"team_support": 1.0}),
            ("team=4", {"team_support": 4.0}),
            ("team=10", {"team_support": 10.0})]
    out = {}
    for label, w in arms:
        with cf.ProcessPoolExecutor(max_workers=workers) as ex:
            rows = [f.result() for f in (ex.submit(play, s, w) for s in seeds)]
        ok = [r for r in rows if "error" not in r]
        n = max(1, len(ok))
        rounds = sum(r["rounds"] for r in ok) or 1
        res = {"n": len(ok),
               "margin": sum(r["margin"] for r in ok) / n,
               "win_rate": sum(r["win"] for r in ok) / n,
               "double_per_game": sum(r["double"] for r in ok) / n,
               "double_per_round": sum(r["double"] for r in ok) / rounds,
               "levels_won": sum(r["levels_won"] for r in ok) / n}
        out[label] = res
        print(f"{label:12s} n={res['n']} margin={res['margin']:+.2f} "
              f"win={res['win_rate']:.3f} 双上/局={res['double_per_game']:.3f} "
              f"双上/回合={res['double_per_round']:.3f} "
              f"levels_won={res['levels_won']:.2f}", flush=True)
    with open("data/bench/ab_team_support.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("saved -> data/bench/ab_team_support.json")


if __name__ == "__main__":
    main()

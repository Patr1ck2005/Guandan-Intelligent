"""Where does a flagship GAME actually spend its time?

`tools/diag_mc_budget.py` shows MCDecider honours its per-decision budget
exactly (50/150/500 ms -> 1.00x). But 30 mc-150ms games took 1663 s, i.e.
~7 minutes per game, while the game profile says our two seats see only ~40
decisions per game - which at 150 ms is ~6 seconds. So the cost is NOT the
decisions, and wrong guesses about it have already shaped the plans
(section 14.2 abandoned an experiment because "each game takes 5-10 minutes").

This times a whole game and attributes it: our agents' choose_play calls, the
opponents' calls, and the remaining engine time (rules validation, cloning,
logging, thread pool).

Usage:
    python tools/diag_game_cost.py [games] [our_model_json] [bot]
"""

from __future__ import annotations

import json
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent

BOT = "fin-njupt-guandan-ai"
COST = {"ours": 0.0, "theirs": 0.0, "calls": 0, "their_calls": 0}


class Timer:
    def __init__(self, inner, mine):
        self.inner = inner
        self.mine = mine

    def choose_play(self, view):
        t0 = time.perf_counter()
        out = self.inner.choose_play(view)
        dt = time.perf_counter() - t0
        if self.mine:
            COST["ours"] += dt
            COST["calls"] += 1
        else:
            COST["theirs"] += dt
            COST["their_calls"] += 1
        return out


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    prof = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {
        "id": "mc", "num_samples": 512, "time_limit_ms": 150,
        "inner": "informed", "enumerator": "top_n"}
    bot = sys.argv[3] if len(sys.argv) > 3 else BOT
    for g in range(games):
        COST.update(ours=0.0, theirs=0.0, calls=0, their_calls=0)
        rng = random.Random(320000 + g)
        random.seed(320000 + g)
        agents = [Timer(build_player_agent(prof if s % 2 == 0
                                          else {"id": "danlm-bot", "bot": bot}),
                        mine=(s % 2 == 0))
                  for s in range(4)]
        t0 = time.perf_counter()
        res = Game(agents, level=2, agent_timeout_ms=60000,
                   rng=rng).play_game()
        total = time.perf_counter() - t0
        ours, theirs = COST["ours"], COST["theirs"]
        other = total - ours - theirs
        print(f"game {g}: total {total:7.1f}s | ours {ours:7.1f}s "
              f"({COST['calls']} calls, {1000*ours/max(1,COST['calls']):.0f}ms each)"
              f" | bot {theirs:6.1f}s ({COST['their_calls']} calls, "
              f"{1000*theirs/max(1,COST['their_calls']):.0f}ms each) "
              f"| engine {other:6.1f}s | rounds={res.rounds_played} "
              f"levels={res.final_levels}")


if __name__ == "__main__":
    main()

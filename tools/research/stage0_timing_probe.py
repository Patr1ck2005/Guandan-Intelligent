"""Timing probe — how long does ONE game take per model pairing?

Measures wall clock of a single seeded game for blind-vs-blind and
blind-vs-mc so the stage-0 baseline can pick a game count that fits a
sane wall-clock budget. Not persisted to the eval store.
"""

from __future__ import annotations

import random
import sys
import time

sys.path.insert(0, ".")

# Silence the game logger: the web server holds logs/guandan.log, so every
# emit here triggers a rollover PermissionError storm on stderr.
import logging
logging.getLogger("guandan").disabled = True

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent

PAIRS = [
    ("blind vs blind", {"id": "blind"}, {"id": "blind"}),
    ("blind vs mc", {"id": "blind"}, {"id": "mc"}),
    ("blind vs ismcts", {"id": "blind"}, {"id": "ismcts"}),
]


def main() -> None:
    for label, pa, pb in PAIRS:
        seed = 4242
        rng = random.Random(seed)
        random.seed(seed)
        agents = [
            build_player_agent(pa), build_player_agent(pb),
            build_player_agent(pa), build_player_agent(pb),
        ]
        game = Game(agents, level=2, agent_timeout_ms=75000, rng=rng)
        t0 = time.time()
        result = game.play_game()
        dt = time.time() - t0
        print(f"{label}: {dt:.1f}s  rounds={result.rounds_played} "
              f"winning_team={result.winning_team}")


if __name__ == "__main__":
    main()

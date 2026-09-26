"""Stage-1 hotspot profiler — cProfile agent calls inside worker threads.

The game loop runs every agent call in a ThreadPoolExecutor, so a plain
cProfile run only sees lock waits. Here every agent is wrapped so profiling
is enabled/disabled AROUND choose_play in the worker thread itself, and all
samples accumulate into one Profile object.

Usage:
    python tools/stage1_profile.py [profile_a] [profile_b]

Defaults: mc vs blind, one full seeded game.
"""

from __future__ import annotations

import cProfile
import io
import pstats
import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent


class _ProfiledAgent:
    """Proxy agent: profiles choose_play in whichever thread calls it."""

    def __init__(self, inner, prof: cProfile.Profile):
        self._inner = inner
        self._prof = prof

    def choose_play(self, view):
        self._prof.enable()
        try:
            return self._inner.choose_play(view)
        finally:
            self._prof.disable()


def main() -> None:
    pa = {"id": sys.argv[1]} if len(sys.argv) > 1 else {"id": "mc"}
    pb = {"id": sys.argv[2]} if len(sys.argv) > 2 else {"id": "blind"}

    prof = cProfile.Profile()

    seed = 4242
    rng = random.Random(seed)
    random.seed(seed)
    agents = [
        _ProfiledAgent(build_player_agent(pa), prof),
        _ProfiledAgent(build_player_agent(pb), prof),
        _ProfiledAgent(build_player_agent(pa), prof),
        _ProfiledAgent(build_player_agent(pb), prof),
    ]
    game = Game(agents, level=2, agent_timeout_ms=75000, rng=rng)
    result = game.play_game()

    buf = io.StringIO()
    stats = pstats.Stats(prof, stream=buf)
    stats.sort_stats("cumulative").print_stats(40)
    stats.sort_stats("tottime").print_stats(30)
    print(buf.getvalue())

    print(f"\n=== game summary: rounds={result.rounds_played} "
          f"winning_team={result.winning_team} ===")


if __name__ == "__main__":
    main()

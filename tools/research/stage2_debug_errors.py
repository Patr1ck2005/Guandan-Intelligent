"""Reproduce the stage-2 acceptance ismcts game errors with full tracebacks.

Runs one seeded game per (pair, seed) that errored during acceptance and
prints the recorded GameRecord.error for each.
"""

from __future__ import annotations

import random
import sys
import traceback

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent


def play_one(seed: int, pa_id: str, pb_id: str) -> str:
    rng = random.Random(seed)
    random.seed(seed)
    agents = [
        build_player_agent({"id": pa_id}), build_player_agent({"id": pb_id}),
        build_player_agent({"id": pa_id}), build_player_agent({"id": pb_id}),
    ]
    game = Game(agents, level=2, agent_timeout_ms=75000, rng=rng)
    try:
        result = game.play_game()
        return f"OK rounds={result.rounds_played} team={result.winning_team}"
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def main() -> None:
    # Acceptance seeds: base 4242 + (i*3 + j)*20
    # pair (0,2) blind vs ismcts → offset 40 → seeds 4282..4301
    # pair (1,2) mc vs ismcts → offset 50 → seeds 4292..4311 — wait:
    # run_round_robin: base_seed + (i * len(profiles) + j) * n_games
    # profiles [blind, mc, ismcts]: (0,1)→(0*3+1)*20=20, (0,2)→40, (1,2)→50
    cases = []
    for k in range(20):
        cases.append(("blind-vs-ismcts", 4242 + 40 + k, "blind", "ismcts"))
    for k in range(20):
        cases.append(("mc-vs-ismcts", 4242 + 50 + k, "mc", "ismcts"))

    only_first = "--first" in sys.argv
    for label, seed, pa, pb in cases:
        err = play_one(seed, pa, pb)
        print(f"[{label} seed={seed}] {err}", flush=True)
        if only_first and not err.startswith("OK"):
            # Full traceback for the first failure
            rng = random.Random(seed)
            random.seed(seed)
            agents = [
                build_player_agent({"id": pa}), build_player_agent({"id": pb}),
                build_player_agent({"id": pa}), build_player_agent({"id": pb}),
            ]
            game = Game(agents, level=2, agent_timeout_ms=75000, rng=rng)
            try:
                game.play_game()
            except Exception:
                traceback.print_exc()
            return
    print("done", flush=True)


if __name__ == "__main__":
    main()

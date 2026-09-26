"""Stage-1 behavior-preservation gate.

Performance edits must NOT change game outcomes. This replays the three
seeded pairings from the stage-0 timing probe and checks every game record
(rounds + winning team) against the pre-edit reference values.

Reference (measured 2026-09-08, pre-optimization, seed=4242):
    blind vs blind  : rounds=13 winning_team=0
    blind vs mc     : rounds=9  winning_team=1
    blind vs ismcts : rounds=7  winning_team=1

Usage:
    python tools/stage1_verify.py [--quick]   # --quick skips the ismcts pair

Exit code 0 = outcomes identical, nonzero otherwise.
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent

REFERENCE = [
    ("blind", "blind", 13, 0),
    ("blind", "mc", 9, 1),
    ("blind", "ismcts", 7, 1),
]


def main() -> int:
    quick = "--quick" in sys.argv
    failures = 0
    for pa_id, pb_id, ref_rounds, ref_team in REFERENCE:
        if quick and "ismcts" in (pa_id, pb_id):
            print(f"skip {pa_id} vs {pb_id} (--quick)")
            continue
        seed = 4242
        rng = random.Random(seed)
        random.seed(seed)
        agents = [
            build_player_agent({"id": pa_id}), build_player_agent({"id": pb_id}),
            build_player_agent({"id": pa_id}), build_player_agent({"id": pb_id}),
        ]
        game = Game(agents, level=2, agent_timeout_ms=75000, rng=rng)
        result = game.play_game()
        ok = (result.rounds_played == ref_rounds
              and result.winning_team == ref_team)
        status = "OK " if ok else "FAIL"
        print(f"[{status}] {pa_id} vs {pb_id}: rounds={result.rounds_played} "
              f"team={result.winning_team} (ref {ref_rounds}/{ref_team})")
        failures += 0 if ok else 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

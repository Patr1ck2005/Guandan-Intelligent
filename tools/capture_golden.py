"""Capture golden InformedScorer behavior for the unification equivalence
test — run BEFORE any scorer change; tests/golden assert equality after.

Usage:
    python tools/capture_golden.py [out_path]

Writes lead + follow scenario analyses for six seeded deals.
"""

from __future__ import annotations

import json
import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.combo import Combo, ComboType
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.player_view import ResearchView as PlayerView


def _rec(scenario, result):
    choice = "PASS"
    if result.choice is not None and result.choice.cards:
        choice = list(result.choice.cards)  # already display strings
    return {
        "scenario": scenario,
        "choice": choice,
        "scores": [[c.combo_type, round(c.score or 0.0, 4)]
                   for c in result.candidates],
    }


def main() -> None:
    out_path = sys.argv[1] if len(sys.argv) > 1 else \
        "tests/fixtures/golden_informed_scores.json"
    records = []
    for seed in (11, 22, 33, 44, 55, 66):
        rng = random.Random(seed)
        hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
        state = GameState(level=2, round_number=1, hands=hands,
                          current_player=0, trick_number=1)

        sc = InformedScorer()
        records.append({"seed": seed,
                        **_rec("lead", sc.analyze(PlayerView(state, 0)))})

        # follow scenario: opponent 1 leads a single from their hand
        c = state.hands[1][0]
        state.table.current_combo = Combo(
            combo_type=ComboType.SINGLE, cards=(c,), main_rank=c.rank,
            length=1, level=state.level)
        state.table.last_played_player = 1
        state.table.trick_leader = 1

        sc2 = InformedScorer()
        records.append({"seed": seed,
                        **_rec("follow", sc2.analyze(PlayerView(state, 0)))})

    import os
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=1)
    print(f"captured {len(records)} records -> {out_path}")


if __name__ == "__main__":
    main()

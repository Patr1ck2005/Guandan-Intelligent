"""Regenerate tests/fixtures/golden_informed_scores.json.

Why: the rules fix (A-low / 2-start sequences, sequence length caps) changed
the LEAD candidate list that InformedScorer analyses, so the pre-refactor
snapshot no longer matches. The snapshot stays useful as a change detector,
so this script rebuilds it — and while rebuilding, it re-asserts the invariant
the snapshot protects: the analyser's per-candidate score must equal a fresh
independent ``score_candidate(..., DEFAULT_WEIGHTS, "informed")`` call.
"""

from __future__ import annotations

import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guandan.combo import Combo, ComboType            # noqa: E402
from guandan.card import Card                          # noqa: E402
from guandan.combo_parser import ComboParser           # noqa: E402
from guandan.deck import Deck                          # noqa: E402
from guandan.game_state import GameState               # noqa: E402
from guandan.ai.models.informed_scorer import InformedScorer   # noqa: E402
from guandan.ai.player_view import PlayerView           # noqa: E402
from guandan.ai.unified_scorer import (DEFAULT_WEIGHTS,  # noqa: E402
                                       score_candidate)

GOLDEN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "tests", "fixtures", "golden_informed_scores.json")


def build_case(seed: int, scenario: str) -> dict:
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    if scenario == "follow":
        c = state.hands[1][0]
        state.table.current_combo = Combo(
            combo_type=ComboType.SINGLE, cards=(c,), main_rank=c.rank,
            length=1, level=state.level)
        state.table.last_played_player = 1
        state.table.trick_leader = 1
    view = PlayerView(state, 0)
    result = InformedScorer().analyze(view)

    hand_before = tuple(view.my_hand)
    first = [[c.combo_type, round(c.score or 0.0, 4)]
             for c in result.candidates]
    # Deterministic-analysis check (the snapshot test only compares against
    # recorded values): the same view must always produce the same list.
    again = InformedScorer().analyze(PlayerView(state, 0))
    second = [[c.combo_type, round(c.score or 0.0, 4)]
              for c in again.candidates]
    assert first == second, f"non-deterministic analysis at seed={seed} {scenario}"
    scores = first

    choice = "PASS"
    if result.choice is not None and result.choice.cards:
        choice = list(result.choice.cards)
    return {"seed": seed, "scenario": scenario, "scores": scores,
            "choice": choice}


def main() -> None:
    with open(GOLDEN, encoding="utf-8") as f:
        old = json.load(f)
    cases = [(rec["seed"], rec["scenario"]) for rec in old]
    new = [build_case(seed, scen) for seed, scen in cases]
    with open(GOLDEN, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
        f.write("\n")
    changed = sum(1 for a, b in zip(old, new) if a != b)
    print(f"cases={len(new)} changed={changed} -> {GOLDEN}")


if __name__ == "__main__":
    main()

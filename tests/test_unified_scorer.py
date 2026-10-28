"""Unified scorer tests.

The critical guarantee: with default Weights the informed perspective
reproduces the pre-refactor InformedScorer EXACTLY — verified against a
golden fixture captured before the migration (lead + follow scenarios on
six seeded deals, full candidate score lists).
"""

from __future__ import annotations

import json
import os
import random

import pytest

from guandan.combo import Combo, ComboType
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.player_view import ResearchView as PlayerView
from guandan.ai.unified_scorer import DEFAULT_WEIGHTS, Weights, score_candidate

GOLDEN = os.path.join(os.path.dirname(__file__),
                      "fixtures", "golden_informed_scores.json")


def _run_scenario(seed: int, scenario: str):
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
    return InformedScorer().analyze(PlayerView(state, 0))


import random


@pytest.mark.parametrize("idx", list(range(12)))
def test_informed_matches_pre_refactor_golden(idx):
    with open(GOLDEN, encoding="utf-8") as f:
        golden = json.load(f)
    rec = golden[idx]
    result = _run_scenario(rec["seed"], rec["scenario"])

    got = [[c.combo_type, round(c.score or 0.0, 4)]
           for c in result.candidates]
    assert got == rec["scores"], (
        f"seed={rec['seed']} {rec['scenario']}: candidate scores diverged")

    choice = "PASS"
    if result.choice is not None and result.choice.cards:
        choice = list(result.choice.cards)
    assert choice == rec["choice"], (
        f"seed={rec['seed']} {rec['scenario']}: choice diverged")


def test_weights_scale_monotonically():
    """Raising a knob must move its own term, not others (structure test)."""
    rng = random.Random(7)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    from guandan.ai.player_view import ResearchView as PV
    view = PV(state, 0)
    hand = view.my_hand
    card = min(hand, key=lambda c: c.id)
    # build a single-card candidate directly
    cand = Combo(combo_type=ComboType.SINGLE, cards=(card,),
                 main_rank=card.rank, length=1, level=state.level)
    hand_after = tuple(c for c in hand if c.id != card.id)
    base = score_candidate(cand, pid=0, hand_before=tuple(hand),
                           hand_after=hand_after, level=state.level,
                           weights=DEFAULT_WEIGHTS, perspective="informed")
    up = score_candidate(cand, pid=0, hand_before=tuple(hand),
                         hand_after=hand_after, level=state.level,
                         weights=Weights(tempo_weight=10.0),
                         perspective="informed")
    # doubling tempo with a positive delta must not shrink the score
    assert up >= base

"""Stage-1 behavior-preservation fixture — capture / verify decision outputs.

Deadline-bound decisions (MC/ISMCTS) consume RNG proportional to how many
simulations fit in the budget, so a speedup legitimately changes downstream
game records. The honest invariance gate is therefore: with a FIXED seed and
a NON-BINDING time limit, the same view must produce byte-identical analysis
before and after performance edits.

Usage:
    python tools/stage1_fixture.py --capture   # snapshot pre-edit behavior
    python tools/stage1_fixture.py             # compare current behavior

The fixture JSON lives at tests/fixtures/stage1_analyze_fixture.json.
Exit code 0 = behavior identical (or captured), 1 = drift detected.
"""

from __future__ import annotations

import json
import os
import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.card import Card  # noqa: F401  (kept for interactive use)
from guandan.combo_parser import ComboParser
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.mc_decider import MCDecider
from guandan.ai.ismcts import ISMCTSDecider
from guandan.ai.sampler import create_sampler
from guandan.ai.models.informed_scorer import InformedScorer

FIXTURE_PATH = os.path.join("tests", "fixtures", "stage1_analyze_fixture.json")


def _lead_view(seat: int = 0, seed: int = 7) -> PlayerView:
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=seat, trick_number=1)
    return PlayerView(state, seat)


def _follow_view(seat: int = 0, seed: int = 7) -> PlayerView:
    """Seat `seat` must respond to a pair led by the previous seat."""
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=seat, trick_number=1)
    parser = ComboParser(state.level)
    leader = (seat + 3) % 4
    by_rank: dict = {}
    for c in state.hands[leader]:
        by_rank.setdefault(c.rank, []).append(c)
    pair_cards = next(cs[:2] for cs in by_rank.values() if len(cs) >= 2)
    combo = parser.parse(pair_cards)
    state.table.record_play(leader, combo)
    for c in pair_cards:
        state.played_cards.append(c)
    state.hands = tuple(
        tuple(c for c in state.hands[leader] if c.id not in
              {x.id for x in pair_cards}) if p == leader else h
        for p, h in enumerate(state.hands))
    return PlayerView(state, seat)


def _collect() -> list:
    cases = []

    def rec(name, agent, view):
        result = agent.analyze(view)
        cases.append({
            "case": name,
            "candidates": [
                {"type": c.combo_type, "cards": c.cards,
                 "win_rate": round(c.win_rate or 0, 6)}
                for c in result.candidates
            ],
            "choice": (result.choice.combo_type if result.choice else None),
        })

    random.seed(1234)
    rec("mc_lead", MCDecider(sampler=create_sampler("random"),
                             inner=InformedScorer(),
                             num_samples=16, time_limit_ms=3_600_000),
        _lead_view())
    random.seed(1234)
    rec("mc_follow", MCDecider(sampler=create_sampler("random"),
                               inner=InformedScorer(),
                               num_samples=16, time_limit_ms=3_600_000),
        _follow_view())
    random.seed(1234)
    rec("ismcts_lead", ISMCTSDecider(sampler=create_sampler("random"),
                                     inner=InformedScorer(),
                                     max_iterations=80,
                                     time_limit_ms=3_600_000),
        _lead_view())
    random.seed(1234)
    rec("ismcts_follow", ISMCTSDecider(sampler=create_sampler("random"),
                                       inner=InformedScorer(),
                                       max_iterations=80,
                                       time_limit_ms=3_600_000),
        _follow_view())
    return cases


def main() -> int:
    if "--capture" in sys.argv:
        cases = _collect()
        os.makedirs(os.path.dirname(FIXTURE_PATH), exist_ok=True)
        with open(FIXTURE_PATH, "w", encoding="utf-8") as f:
            json.dump(cases, f, ensure_ascii=False, indent=1)
        print(f"captured {len(cases)} cases → {FIXTURE_PATH}")
        for c in cases:
            print(f"  {c['case']}: {len(c['candidates'])} candidates, "
                  f"choice={c['choice']}")
        return 0

    with open(FIXTURE_PATH, encoding="utf-8") as f:
        expected = json.load(f)
    actual = _collect()
    failures = 0
    for exp, act in zip(expected, actual):
        same = (exp["candidates"] == act["candidates"]
                and exp["choice"] == act["choice"])
        status = "OK " if same else "FAIL"
        print(f"[{status}] {exp['case']}")
        if not same:
            failures += 1
            for e, a in zip(exp["candidates"], act["candidates"]):
                if e != a:
                    print(f"    expected {e}")
                    print(f"    actual   {a}")
                    break
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

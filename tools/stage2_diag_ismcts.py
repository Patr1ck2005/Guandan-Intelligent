"""Diagnose ISMCTS-v2 decision quality vs v1 on a fixed lead position.

Prints v2 root children stats (visits/wins/wr per candidate) so systematic
inversion (all wr near 0 / reversed ranking) is visible. Run with --v1 to
compare against the pre-rewrite 1-level implementation (via git stash).
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.ismcts import ISMCTSDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.sampler import create_sampler


def main() -> None:
    rng = random.Random(4242)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    view = PlayerView(state, 0)

    dec = ISMCTSDecider(sampler=create_sampler("random"),
                        inner=InformedScorer(),
                        max_iterations=200, time_limit_ms=20000)
    r = dec.analyze(view)
    m = r.metrics
    print(f"iterations={m['iterations']} max_depth={m['max_depth']} "
          f"determinizations={m['determinizations']}")
    print(f"choice: {r.choice.combo_type} {r.choice.cards} "
          f"wr={r.choice.win_rate:.3f} visits={r.choice.detail['visits']}")
    print("\nroot children (visits, wins, wr, action):")
    for c in r.candidates:
        d = c.detail or {}
        print(f"  {d.get('visits', '?'):>4} {d.get('wins', '?'):>7} "
              f"{(c.win_rate or 0):.3f}  {c.combo_type} {c.cards}")


if __name__ == "__main__":
    main()

"""v4 smoke: rollout_depth + value net → iterations per decision vs v1.

ARCHIVED EXPERIMENT RECORD — this script no longer runs against the
current runtime: the clean-baseline refactor removed the value-net leaf
path from ISMCTSDecider (the `use_value_net` knob is gone), so configs B
and C below are historical. The measured outcome is documented in
guandan/ai/ismcts.py: the calibrated net lost to the heuristic leaf at
depth 2 (12-8 vs 3-17 against blind, same seeds).

Prints iterations, elapsed, choice for three configs on the same fixed
lead position:
  A) v1 exact (rollout_depth=0)          — full informed rollout
  B) v4 (rollout_depth=2 + value net)    — short rollout + net leaf value
  C) v4 (rollout_depth=2, net absent fallback) — short rollout + heuristic
"""

from __future__ import annotations

import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.ismcts import ISMCTSDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.sampler import create_sampler


def run(label, dec, view):
    t0 = time.time()
    r = dec.analyze(view)
    dt = time.time() - t0
    it = r.metrics["iterations"]
    print(f"{label}: {dt:.1f}s iters={it} ({it/max(dt,0.001):.0f}/s) "
          f"choice={r.choice.combo_type} {r.choice.cards} "
          f"wr={r.choice.win_rate:.3f}")


def main() -> None:
    rng = random.Random(4242)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    view = PlayerView(state, 0)
    kw = dict(sampler=create_sampler("random"), inner=InformedScorer(),
              max_iterations=500, time_limit_ms=5000)

    run("A v1 full-rollout      ", ISMCTSDecider(**kw, rollout_depth=0), view)
    run("B v4 depth=2 + net    ", ISMCTSDecider(**kw, rollout_depth=2,
                                            use_value_net=True), view)
    run("C v4 depth=2 heuristic", ISMCTSDecider(**kw, rollout_depth=2,
                                            use_value_net=False), view)


if __name__ == "__main__":
    main()

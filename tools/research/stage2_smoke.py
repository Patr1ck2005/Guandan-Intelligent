"""Quick smoke: IS-MCTS v2 real decision with informed inner."""
import sys
sys.path.insert(0, '.')
import logging
logging.getLogger('guandan').disabled = True

import random
import time

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.ismcts import ISMCTSDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.sampler import create_sampler

rng = random.Random(4242)
hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
state = GameState(level=2, round_number=1, hands=hands,
                  current_player=0, trick_number=1)
view = PlayerView(state, 0)

dec = ISMCTSDecider(sampler=create_sampler('random'), inner=InformedScorer(),
                    max_iterations=500, time_limit_ms=3000)
t0 = time.time()
r = dec.analyze(view)
m = r.metrics
print(f"elapsed={time.time()-t0:.1f}s iterations={m['iterations']} "
      f"max_depth={m['max_depth']} det={m['determinizations']}")
print("choice:", r.choice.combo_type, r.choice.cards,
      f"wr={r.choice.win_rate:.3f} visits={r.choice.detail['visits']}")
print("root_visits:", dec.root_visits())
print("top3:", [(c.combo_type, c.cards, round(c.win_rate or 0, 3),
                 c.detail['visits']) for c in r.candidates[:3]])

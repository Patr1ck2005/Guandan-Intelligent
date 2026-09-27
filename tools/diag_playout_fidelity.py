"""Is our rollout core FAITHFUL to the real engine?

Section 21 found a flat-out contradiction: for a single round from a fresh
27-card deal, the drift experiment (which runs the round through
`sim_core.playout`) says our policy and the bot's policy are worth the same
(+0.07 both), while real games - same policies, same seats, run by `Game` -
show us winning only 25% of rounds, flat from round 1 and never getting worse.

Both cannot be true. The drift experiment differs from a real round in exactly
one important way: the round is played by `playout`, the rollout core that
MCDecider uses for every simulation AND that every external-yardstick
measurement in this project relies on. If `playout` is not equivalent to
`Game._play_round`, then MC has been searching a different game and the
decision-level benchmarks have been measuring a different game too.

This pits them against each other on identical starting states: the same
deterministic policies (blind on our seats, the bot on theirs), same deal,
one round each way, comparing the round winner and level change.

Usage:
    python tools/diag_playout_fidelity.py [rounds] [workers]
"""

from __future__ import annotations

import concurrent.futures as cf
import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.deck import Deck
from guandan.game import Game
from guandan.game_state import GameState
from guandan.rules import RulesEngine
from guandan.state_utils import clone_state
from guandan.ai.sim_core import playout, graded_reward
from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent
from tools.bench_response_external import _bot_agent

BOT = "fin-njupt-guandan-ai"


def _deal_state(seed):
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    return GameState(level=2, round_number=1,
                     hands=tuple(tuple(h) for h in hands),
                     current_player=0, trick_number=1)


def via_playout(seed):
    st = _deal_state(seed)
    bots = {p: _bot_agent(p) for p in range(4)}
    ours = {p: build_player_agent({"id": "blind"}) for p in (0, 2)}

    def policy(state, actor):
        agent = ours.get(actor) or bots[actor]
        return agent.choose_play(PlayerView(state, actor))

    val = playout(clone_state(st), policy, 0, rules_for=RulesEngine,
                  reward_fn=graded_reward)
    return val


def via_engine(seed):
    rng = random.Random(seed)
    random.seed(seed)
    agents = [build_player_agent({"id": "blind"} if s % 2 == 0
                                 else {"id": "danlm-bot", "bot": BOT})
              for s in range(4)]
    game = Game(agents, level=2, agent_timeout_ms=60000, rng=rng)
    # Play exactly ONE round by mirroring the internal setup: Game.play_game
    # deals its own cards from the same rng stream, so we call _play_round.
    rr = game._play_round()
    from guandan.score import calculate_result
    res = calculate_result(list(rr.positions[:3]))
    magnitude = res.level_change / 3.0
    return magnitude if res.winning_team == 0 else -magnitude


def main() -> None:
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        pv = list(ex.map(via_playout, range(91000, 91000 + rounds)))
        eg = list(ex.map(via_engine, range(91000, 91000 + rounds)))
    n = len(pv)
    print(f"rounds={n} (same seed -> same deal for both paths)")
    print(f"  playout  mean level payoff {sum(pv)/n:+.4f}  "
          f"our-round-win {100*sum(1 for v in pv if v > 0)/n:.1f}%")
    print(f"  engine   mean level payoff {sum(eg)/n:+.4f}  "
          f"our-round-win {100*sum(1 for v in eg if v > 0)/n:.1f}%")
    agree = sum(1 for a, b in zip(pv, eg) if abs(a - b) < 1e-9)
    print(f"  identical per round: {agree}/{n}")
    diff = [a - b for a, b in zip(pv, eg)]
    print(f"  mean difference (playout - engine) {sum(diff)/n:+.4f}")


if __name__ == "__main__":
    main()

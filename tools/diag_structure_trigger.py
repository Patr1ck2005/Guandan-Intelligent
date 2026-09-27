"""Is the structure guard inert, or active but wrong?

The full-hand drift run with structure_guard=3 did not repair the opening
deficit (k=1/2 got worse, k=32 clearly worse, endpoint unchanged). Before
concluding anything about the IDEA, this counts how often the guard is even
consulted and how often it changes the chosen play - the same "inert vs wrong"
distinction that mattered for the cooperative rules (sections 15/19).

Usage:
    python tools/diag_structure_trigger.py [rounds] [guard_weight]
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.deck import Deck
from guandan.game import Game
from guandan.game_state import GameState
from guandan.combo_finder import ComboFinder
from guandan.ai.agent import _generate_lead_candidates, _enumerate_responses
from guandan.ai.hand_eval import estimate_rounds
from guandan.ai.hand_plan import broken_structures, plan_hand
from guandan.ai.unified_scorer import OPENING_MIN_CARDS, Weights, score_terms
from guandan.ai.player_view import PlayerView
from guandan.ai.params import AIParams
from guandan.eval.selfplay import build_player_agent

BOT = "fin-njupt-guandan-ai"
S = {"decisions": 0, "opening": 0, "term_nonzero": 0, "flips": 0,
     "breaks_total": 0}


def _best(view, weights):
    pid = view.player_id
    hand = tuple(view.my_hand)
    level = view.level
    table = view.table
    finder = ComboFinder(hand, level)
    if table.is_empty or table.last_played_player == pid:
        cands = list(_generate_lead_candidates(finder, hand, int(
            getattr(weights, "lead_space", 0) or 0)))
    else:
        cands = list(_enumerate_responses(hand, table.current_combo, finder,
                                          level))
    teammate = (pid + 2) % 4
    context = {
        "player_id": pid, "last_played_player": table.last_played_player,
        "teammate_passed": False, "finished_positions": view.finished_positions,
        "my_size": len(hand), "partner_size": view.opponent_hand_size(teammate),
        "opp_min_size": min((view.opponent_hand_size(p)
                             for p in view.active_players
                             if p != pid and p != teammate), default=None),
        "is_lead": bool(table.is_empty
                        or table.last_played_player == pid),
    }
    rb = estimate_rounds(hand, level)
    out = []
    for c in cands:
        used = {x.id for x in c.cards}
        after = tuple(x for x in hand if x.id not in used)
        t = score_terms(c, pid=pid, hand_before=hand, hand_after=after,
                        level=level, weights=weights, perspective="blind",
                        table_combo=table.current_combo,
                        last_played_player=table.last_played_player,
                        context=context, rounds_before=rb)
        out.append((sum(t.values()), t.get("structure", 0.0), c))
    if not out:
        return None, 0
    best = max(out, key=lambda x: x[0])
    return best[2], sum(1 for x in out if x[1])


class Probe:
    def __init__(self, guard):
        self.guard = guard
        self.inner = build_player_agent({"id": "blind"})

    def choose_play(self, view):
        S["decisions"] += 1
        if len(view.my_hand) >= OPENING_MIN_CARDS:
            S["opening"] += 1
            on, _ = _best(view, Weights(structure_guard=self.guard))
            off, _ = _best(view, Weights(structure_guard=0.0))
            hand = tuple(view.my_hand)
            plan = plan_hand(hand, view.level)
            if on is not None:
                b = broken_structures(on, plan)
                if b:
                    S["term_nonzero"] += 1
                    S["breaks_total"] += b
                if off is not None and \
                        [c.id for c in on.cards] != [c.id for c in off.cards]:
                    S["flips"] += 1
        return self.inner.choose_play(view)


def main() -> None:
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    guard = float(sys.argv[2]) if len(sys.argv) > 2 else 3.0
    for i in range(rounds):
        rng = random.Random(92000 + i)
        random.seed(92000 + i)
        agents = [Probe(guard) if s % 2 == 0
                  else build_player_agent({"id": "danlm-bot", "bot": BOT})
                  for s in range(4)]
        try:
            Game(agents, level=2, agent_timeout_ms=60000, rng=rng).play_game()
        except Exception as e:                   # noqa: BLE001
            print(f"game {i} error: {type(e).__name__}: {e}")
    print(f"rounds={rounds} guard={guard}")
    print(f"  decisions (our seats)        : {S['decisions']}")
    print(f"  opening decisions (>= {OPENING_MIN_CARDS} cards): {S['opening']}")
    print(f"  guard term non-zero          : {S['term_nonzero']} "
          f"({100*S['term_nonzero']/max(1,S['opening']):.1f}% of opening "
          f"decisions) | total breaks penalised {S['breaks_total']}")
    print(f"  guard FLIPPED the chosen play: {S['flips']} "
          f"({100*S['flips']/max(1,S['opening']):.1f}% of opening decisions)")


if __name__ == "__main__":
    main()

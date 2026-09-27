"""How often can the cooperative-exit term even fire?

The A/B showed partner_exit does not move the 双上 rate. Two very different
explanations: (a) the trigger is rare, so the term is almost never consulted;
(b) it fires often but does not change the choice. (a) is fixable by widening
the trigger, (b) means the mechanism is wrong. This counts it, and also
counts how often the term actually FLIPS the chosen play.

Usage:
    python tools/diag_coop_trigger.py [games] [weight]
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent
from guandan.ai.unified_scorer import COOP_SHORT, Weights, score_terms
from guandan.combo_finder import ComboFinder
from guandan.ai.agent import _generate_lead_candidates, _enumerate_responses
from guandan.ai.player_view import PlayerView

BOT = "fin-njupt-guandan-ai"
STATS = {"decisions": 0, "short_partner": 0, "trigger": 0, "flips": 0,
         "partner_short_sizes": {},
         # cooperative-veto eligibility (the hard filter added in round 12)
         "resp": 0, "partner_winning": 0, "veto_eligible": 0,
         "veto_blocked_by_finisher": 0, "veto_blocked_by_short_opp": 0}


def _best(view, weights):
    pid = view.player_id
    hand = view.my_hand
    table = view.table
    finder = ComboFinder(hand, view.level)
    if table.is_empty or table.last_played_player == pid:
        cands = list(_generate_lead_candidates(finder, hand))
    else:
        cands = list(_enumerate_responses(hand, table.current_combo, finder,
                                          view.level))
    teammate = (pid + 2) % 4
    ctx = {"player_id": pid, "last_played_player": table.last_played_player,
           "is_lead": bool(table.is_empty
                           or table.last_played_player == pid),
           "partner_size": view.opponent_hand_size(teammate),
           "opp_min_size": min((view.opponent_hand_size(p)
                                for p in view.active_players
                                if p != pid and p != teammate), default=None)}
    scored = []
    for c in cands:
        after = tuple(x for x in hand if x.id not in {y.id for y in c.cards})
        t = score_terms(c, pid=pid, hand_before=hand, hand_after=after,
                        level=view.level, weights=weights,
                        perspective="blind", table_combo=table.current_combo,
                        last_played_player=table.last_played_player,
                        context=ctx)
        scored.append((sum(t.values()), t.get("coop", 0.0), c))
    if not scored:
        return None, ctx
    return max(scored, key=lambda x: x[0])[2], ctx


class Probe:
    """Wraps the blind agent: counts triggers and whether the term flips the
    chosen play (comparing the argmax with and without the term)."""

    def __init__(self, weight):
        self.weight = weight
        self.inner = build_player_agent({"id": "blind"})

    def choose_play(self, view):
        STATS["decisions"] += 1
        pid = view.player_id
        teammate = (pid + 2) % 4
        p_size = view.opponent_hand_size(teammate)
        table = view.table
        if p_size <= COOP_SHORT:
            STATS["short_partner"] += 1
            STATS["partner_short_sizes"][p_size] = \
                STATS["partner_short_sizes"].get(p_size, 0) + 1

        # --- cooperative-veto eligibility (gate = 4, the tested arm) -------
        if not (table.is_empty or table.last_played_player == pid):
            STATS["resp"] += 1
            if table.last_played_player == teammate:
                STATS["partner_winning"] += 1
                opp_min = min((view.opponent_hand_size(p)
                               for p in view.active_players
                               if p != pid and p != teammate), default=99)
                hand = view.my_hand
                can_finish = any(len(c.cards) == len(hand)
                                 for c in _enumerate_responses(
                                     hand, table.current_combo,
                                     ComboFinder(hand, view.level), view.level))
                if p_size <= 4 and opp_min > 2:
                    if can_finish:
                        STATS["veto_blocked_by_finisher"] += 1
                    else:
                        STATS["veto_eligible"] += 1
                elif p_size <= 4:
                    STATS["veto_blocked_by_short_opp"] += 1

        w_on = Weights(partner_exit=self.weight)
        on, ctx = _best(view, w_on)
        if self.weight:
            t = score_terms  # keep flake quiet
            off, _ = _best(view, Weights(partner_exit=0.0))
            if on is not None and off is not None and ctx:
                if [c.id for c in on.cards] != [c.id for c in off.cards]:
                    if ctx.get("partner_size", 9) <= COOP_SHORT or \
                            (ctx.get("opp_min_size") or 9) <= COOP_SHORT:
                        STATS["trigger"] += 1
                        STATS["flips"] += 1
        return self.inner.choose_play(view)


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    weight = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
    for i in range(games):
        rng = random.Random(170000 + i)
        random.seed(170000 + i)
        agents = [Probe(weight) if s % 2 == 0
                  else build_player_agent({"id": "danlm-bot", "bot": BOT})
                  for s in range(4)]
        try:
            Game(agents, level=2, agent_timeout_ms=60000,
                 rng=rng).play_game()
        except Exception as e:                   # noqa: BLE001
            print(f"game {i} error: {type(e).__name__}: {e}")
    d = STATS
    print(f"games={games} weight={weight}")
    print(f"  decisions (our seats)      : {d['decisions']}")
    print(f"  partner has <= {COOP_SHORT} cards : {d['short_partner']} "
          f"({100*d['short_partner']/max(1,d['decisions']):.1f}% of decisions)")
    print(f"  sizes seen: {dict(sorted(d['partner_short_sizes'].items()))}")
    print(f"  term flipped the choice    : {d['flips']} "
          f"({100*d['flips']/max(1,d['decisions']):.1f}% of decisions, "
          f"{100*d['flips']/max(1,d['short_partner']):.1f}% of short-partner "
          f"decisions)")
    print("  --- cooperative veto (hard filter, gate=4) ---")
    print(f"  response decisions         : {d['resp']}")
    print(f"  partner winning the trick  : {d['partner_winning']} "
          f"({100*d['partner_winning']/max(1,d['resp']):.1f}% of responses)")
    print(f"  VETO FIRES (pass instead)  : {d['veto_eligible']} "
          f"({100*d['veto_eligible']/max(1,d['decisions']):.1f}% of decisions, "
          f"{100*d['veto_eligible']/max(1,d['partner_winning']):.1f}% of "
          f"partner-winning situations)")
    print(f"  ...skipped, hand would empty: {d['veto_blocked_by_finisher']}")
    print(f"  ...skipped, opponent <=2    : {d['veto_blocked_by_short_opp']}")


if __name__ == "__main__":
    main()

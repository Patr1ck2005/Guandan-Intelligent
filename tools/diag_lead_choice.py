"""Why do we lead with 3.2 cards when the bot leads with 2.27?

Section 17.3 measured the asymmetry (our cards per lead is 41% higher against
fin-njupt). This asks the decision-level question behind it: at our LEAD
decisions, is the play we choose the one that minimises the estimated number
of remaining leads (手数), or do other terms outvote the tempo term?

Reported per lead decision:
  * whether our choice IS the hand-count minimiser;
  * the length of our choice vs the length of the hand-count minimiser;
  * the term breakdown of our choice vs that candidate, so it is visible
    WHICH term is responsible for leading big.

If the tempo term already prefers the small lead and loses, the fix is in the
weights/terms; if the tempo term itself prefers the big lead, the ESTIMATOR is
at fault (estimate_rounds is not measuring 手数 the way the brief's technique 9
describes).

Usage:
    python tools/diag_lead_choice.py [games] [bot]
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent
from guandan.combo_finder import ComboFinder
from guandan.ai.agent import _generate_lead_candidates
from guandan.ai.hand_eval import estimate_rounds
from guandan.ai.unified_scorer import Weights, score_terms
from guandan.ai.params import AIParams

BOT = "fin-njupt-guandan-ai"

S = {"lead_decisions": 0, "chosen_is_min": 0, "chosen_len": 0, "min_len": 0,
     "chosen_rounds": 0.0, "min_rounds": 0.0, "len_hist": {},
     "term_delta": {}, "no_min_candidate": 0}


def _rounds(hand_tuple, level):
    try:
        return estimate_rounds(hand_tuple, level)
    except Exception:                            # noqa: BLE001
        return None


class Probe:
    def __init__(self):
        self.inner = build_player_agent({"id": "blind"})
        from guandan.ai.agent import BlindAgent
        self.w = BlindAgent(params=AIParams())._weights()

    def choose_play(self, view):
        pid = view.player_id
        table = view.table
        leading = bool(table.is_empty or table.last_played_player == pid)
        if not leading:
            return self.inner.choose_play(view)

        hand = view.my_hand
        level = view.level
        finder = ComboFinder(hand, level)
        cands = list(_generate_lead_candidates(finder, hand))
        if not cands:
            return self.inner.choose_play(view)

        teammate = (pid + 2) % 4
        context = {
            "player_id": pid,
            "last_played_player": table.last_played_player,
            "teammate_passed": False,
            "finished_positions": view.finished_positions,
            "my_size": len(hand),
            "partner_size": view.opponent_hand_size(teammate),
            "opp_min_size": min((view.opponent_hand_size(p)
                                 for p in view.active_players
                                 if p != pid and p != teammate), default=None),
            "is_lead": True,
        }
        rounds_before = estimate_rounds(tuple(hand), level)
        rows = []
        for c in cands:
            used = {x.id for x in c.cards}
            after = tuple(x for x in hand if x.id not in used)
            terms = score_terms(c, pid=pid, hand_before=tuple(hand),
                                hand_after=after, level=level, weights=self.w,
                                perspective="blind", table_combo=None,
                                last_played_player=table.last_played_player,
                                context=context, rounds_before=rounds_before)
            rows.append({"combo": c, "len": c.length, "rounds": _rounds(after, level),
                         "terms": terms, "total": sum(terms.values())})
        # what the agent actually plays (it may pass; but a lead cannot pass)
        play = self.inner.choose_play(view) or []
        chosen_ids = tuple(sorted(x.id for x in play))
        chosen = next((r for r in rows
                       if tuple(sorted(x.id for x in r["combo"].cards))
                       == chosen_ids), None)

        valid = [r for r in rows if r["rounds"] is not None]
        if not valid or chosen is None:
            S["no_min_candidate"] += 1
            return play
        best = min(valid, key=lambda r: r["rounds"])
        S["lead_decisions"] += 1
        S["chosen_len"] += chosen["len"]
        S["min_len"] += best["len"]
        S["chosen_rounds"] += chosen["rounds"]
        S["min_rounds"] += best["rounds"]
        S["len_hist"][chosen["len"]] = S["len_hist"].get(chosen["len"], 0) + 1
        if (tuple(sorted(x.id for x in chosen["combo"].cards))
                == tuple(sorted(x.id for x in best["combo"].cards))):
            S["chosen_is_min"] += 1
        for k in set(chosen["terms"]) | set(best["terms"]):
            S["term_delta"][k] = (S["term_delta"].get(k, 0.0)
                                  + chosen["terms"].get(k, 0.0)
                                  - best["terms"].get(k, 0.0))
        return play


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    bot = sys.argv[2] if len(sys.argv) > 2 else BOT
    for i in range(games):
        rng = random.Random(200000 + i)
        random.seed(200000 + i)
        agents = [Probe() if s % 2 == 0
                  else build_player_agent({"id": "danlm-bot", "bot": bot})
                  for s in range(4)]
        try:
            Game(agents, level=2, agent_timeout_ms=60000, rng=rng).play_game()
        except Exception as e:                   # noqa: BLE001
            print(f"game {i} error: {type(e).__name__}: {e}")

    n = max(1, S["lead_decisions"])
    print(f"games={games} vs {bot} | lead decisions analysed: {S['lead_decisions']}")
    print(f"  our choice IS the min-hand-count lead : "
          f"{S['chosen_is_min']} ({100*S['chosen_is_min']/n:.1f}%)")
    print(f"  mean length  chosen {S['chosen_len']/n:.2f} vs "
          f"min-hand-count {S['min_len']/n:.2f}")
    print(f"  mean est. remaining leads  chosen {S['chosen_rounds']/n:.2f} vs "
          f"min {S['min_rounds']/n:.2f}")
    print(f"  our lead-length histogram: "
          f"{dict(sorted(S['len_hist'].items()))}")
    print(f"  unanalysed lead decisions: {S['no_min_candidate']}")
    print("  term sum (chosen - min-hand-count candidate), averaged per lead:")
    for k, v in sorted(S["term_delta"].items(), key=lambda t: -abs(t[1])):
        print(f"    {k:10s} {v/n:+.3f}")


if __name__ == "__main__":
    main()

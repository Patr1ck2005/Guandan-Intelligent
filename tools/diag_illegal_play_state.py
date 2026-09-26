"""Capture the exact state behind an engine-illegal play.

The fuzz shows engine-illegal plays are NOT rare (194 in a 20-game match of
`informed` vs the DanLM bot, all from the heuristic agent, all four-card
bombs reported as TOO_WEAK). Random-position fuzzing of the enumerators
found nothing, so the trigger is state-dependent, and the warning alone does
not say why.

This replays the same seeds IN PROCESS and wraps every agent: the moment a
returned play fails RulesEngine validation it prints the full position, and
also reports whether that play was even among the candidates the enumerator
offered. That distinguishes the two possible causes:

  * the enumerator offered an illegal move (rules-implementation mismatch), or
  * the agent chose from the LEAD candidate list while the engine (correctly)
    considered it a response - i.e. the two disagree about whether the
    player is leading the trick.

Usage:
    python tools/diag_illegal_play_state.py [games] [base_seed]
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.rules import RulesEngine
from guandan.combo_finder import ComboFinder
from guandan.ai.agent import _generate_lead_candidates, _enumerate_responses
from guandan.eval.selfplay import build_player_agent

A = {"id": "informed", "label": "informed"}
B = {"id": "danlm-bot", "label": "danlm:njupt", "bot": "fin-njupt-guandan-ai"}
HITS: list = []


def _key(cards):
    return tuple(sorted(c.id for c in cards))


class Probe:
    def __init__(self, inner, tag):
        self.inner = inner
        self.tag = tag

    def choose_play(self, view):
        cards = self.inner.choose_play(view) or []
        st = view._state
        table = view.table
        hand = view.my_hand
        try:
            res = RulesEngine(view.level).validate_play(
                cards=list(cards), hand=hand, table_state=st.table,
                player_id=view.player_id,
                finished_positions=st.finished_positions)
        except Exception as e:                       # noqa: BLE001
            res = None
            err = f"{type(e).__name__}: {e}"
        if res is not None and not res.is_legal:
            finder = ComboFinder(hand, view.level)
            is_lead_engine = table.is_empty or table.last_played_player == view.player_id
            lead_cands = list(_generate_lead_candidates(finder, hand))
            resp_cands = ([] if is_lead_engine else
                          list(_enumerate_responses(hand, table.current_combo,
                                                    finder, view.level)))
            in_lead = _key(cards) in {_key(c.cards) for c in lead_cands}
            in_resp = _key(cards) in {_key(c.cards) for c in resp_cands}
            HITS.append({
                "tag": self.tag, "pid": view.player_id, "level": view.level,
                "reason": getattr(res.reason, "name", str(res.reason)),
                "cards": [c.display for c in cards],
                "hand": [c.display for c in hand],
                "table_empty": table.is_empty,
                "last_played_player": table.last_played_player,
                "pass_count": table.pass_count,
                "table_combo": (str(table.current_combo)
                                if table.current_combo else None),
                "table_cards": ([c.display for c in table.current_combo.cards]
                                if table.current_combo else None),
                "engine_thinks_lead": is_lead_engine,
                "in_lead_candidates": in_lead,
                "in_response_candidates": in_resp,
                "n_lead": len(lead_cands), "n_resp": len(resp_cands),
            })
        return cards


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    base = int(sys.argv[2]) if len(sys.argv) > 2 else 82000
    for i in range(n):
        seed = base + i
        rng = random.Random(seed)
        random.seed(seed)
        agents = [Probe(build_player_agent(A), f"A{seed}"),
                  Probe(build_player_agent(B), f"B{seed}"),
                  Probe(build_player_agent(A), f"A{seed}"),
                  Probe(build_player_agent(B), f"B{seed}")]
        try:
            Game(agents, level=2, agent_timeout_ms=30000, rng=rng).play_game()
        except Exception as e:                       # noqa: BLE001
            print(f"seed {seed}: game error {type(e).__name__}: {e}")
        if HITS:
            print(f"first illegal play found at seed {seed}")
            break
    print(f"illegal plays captured: {len(HITS)}")
    for h in HITS[:3]:
        for k, v in h.items():
            print(f"  {k}: {v}")
        print("  ---")


if __name__ == "__main__":
    main()

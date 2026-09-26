"""Do the candidate enumerators and the RulesEngine agree on legality?

`game.py` logs `illegal_play` and coerces the move, so a model that returns
an engine-illegal play only shows up as a warning - but it means two
implementations of the same rules disagree, and the model has been choosing
from a candidate list that includes moves the engine will not accept.

This checks the invariant directly and cheaply, without any model:

    every candidate produced by the enumerators must be engine-legal

It sweeps random positions across all table combo types (with level cards /
wild cards in hand, which is where rule implementations usually diverge) and
reports every mismatch with enough detail to reproduce.

Usage:
    python tools/diag_enum_vs_rules.py [positions] [seed]
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.combo_finder import ComboFinder
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.rules import RulesEngine
from guandan.ai.agent import _generate_lead_candidates, _enumerate_responses


def _random_state(rng, level):
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    st = GameState(level=level, round_number=1, hands=hands,
                   current_player=0, trick_number=1)
    return st


def _table_combo_of(st, rng, kind):
    """Put a legal combo of ``kind`` on the table, played by another seat."""
    finder = ComboFinder(st.hands[1], st.level)
    leads = list(_generate_lead_candidates(finder, st.hands[1]))
    pool = [c for c in leads if c.combo_type == kind]
    if not pool:
        return None
    combo = rng.choice(pool)
    st.table.current_combo = combo
    st.table.last_played_player = 1
    st.table.trick_leader = 1
    st.table.pass_count = 0
    st.hands = tuple(h for h in st.hands)
    return combo


def _validate(st, cards, pid):
    rules = RulesEngine(st.level)
    res = rules.validate_play(cards=list(cards), hand=st.hands[pid],
                              table_state=st.table, player_id=pid,
                              finished_positions=st.finished_positions)
    return res


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 7000
    rng = random.Random(seed)
    kinds = [None] + [k for k in ComboType if k != ComboType.ROCKET]
    checked = 0
    bad = []
    for i in range(n):
        level = rng.choice([2, 2, 2, 5, 7, 10, 13, 14])
        st = _random_state(rng, level)
        kind = rng.choice(kinds)
        if kind is not None:
            if _table_combo_of(st, rng, kind) is None:
                continue
        table_combo = st.table.current_combo
        pid = 0
        hand = st.hands[pid]
        finder = ComboFinder(hand, st.level)
        if table_combo is None:
            cands = list(_generate_lead_candidates(finder, hand))
        else:
            cands = list(_enumerate_responses(hand, table_combo, finder,
                                              st.level))
        for c in cands:
            checked += 1
            res = _validate(st, c.cards, pid)
            if not res.is_legal:
                bad.append({
                    "i": i, "level": level, "mover": pid,
                    "table": (str(table_combo) if table_combo else None),
                    "table_type": (table_combo.combo_type.name
                                   if table_combo else None),
                    "cand": [x.display for x in c.cards],
                    "cand_type": c.combo_type.name,
                    "reason": getattr(res.reason, "name", str(res.reason)),
                    "hand": [x.display for x in hand],
                })
    print(f"positions={n} candidates_checked={checked} "
          f"illegal={len(bad)} ({100.0 * len(bad) / max(1, checked):.3f}%)")
    seen = set()
    for b in bad[:12]:
        key = (b["table_type"], b["cand_type"], b["reason"])
        if key in seen:
            continue
        seen.add(key)
        print(f"  table={b['table_type']} ({b['table']}) "
              f"cand={b['cand_type']} {b['cand']} -> {b['reason']} "
              f"level={b['level']}")
        print(f"    hand={b['hand']}")
    if len(bad) > 12:
        print(f"  ... {len(bad)} total")


if __name__ == "__main__":
    main()

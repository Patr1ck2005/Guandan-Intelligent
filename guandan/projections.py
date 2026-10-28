"""Explicit public-information boundary shared by play and coaching."""
from __future__ import annotations

import hashlib
import json


def public_snapshot(view) -> dict:
    def combo(c):
        return None if c is None else {"type": c.combo_type.name,
                                      "cards": [x.id for x in c.cards]}
    table = view.table
    result = {
        "player_id": view.player_id, "teammate_id": (view.player_id + 2) % 4,
        "level": view.level, "round": view.round_number, "trick": view.trick_number,
        "current_player": view.current_player,
        "hand": [{"id": c.id, "display": c.display} for c in view.my_hand],
        "other_hand_sizes": {str(p): view.opponent_hand_size(p)
                             for p in range(4) if p != view.player_id},
        "finished": list(view.finished_positions),
        "played_cards": [c.id for c in view.played_cards],
        "table": {"combo": combo(table.current_combo),
                  "last_player": table.last_played_player,
                  "leader": table.trick_leader, "passes": table.pass_count},
        "actions": [{"seq": a.seq, "trick": a.trick_id, "player": a.player,
                     "type": a.type, "cards": [c.id for c in a.cards],
                     "passed_on": combo(a.passed_on)} for a in (view.action_log.actions if view.action_log else [])],
        "tribute": view.tribute_public_records(),
    }
    # Detach nested records from mutable game state; never serialize view._state.
    return json.loads(json.dumps(result, ensure_ascii=False))


def snapshot_id(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()[:20]


def snapshot_text(view) -> str:
    return json.dumps(public_snapshot(view), ensure_ascii=False, sort_keys=True)

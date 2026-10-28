"""Owned/offline simulator; independent of HTTP and templates."""
import threading
import copy
from functools import wraps
from ..card import Card
from ..combo_parser import ComboParser
from ..game_state import GameState
from ..rules import RulesEngine
from ..table import TableState
from ..ai.action_log import ActionLog
from ..constants import COMBO_TYPE_CN as _COMBO_TYPE_CN

def _sim_locked(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapped

class Simulator:
    """Drives step-by-step game simulation. Stores GameState + RulesEngine."""

    def __init__(self, scenario):
        self.lock = threading.RLock()
        self.action_log = ActionLog()
        self.level = scenario.level
        self.rules = RulesEngine(scenario.level)
        self._acc_trick_history = []

        # Build hands from scenario
        hands_dict = {0: tuple(Card.from_id(i) for i in scenario.hand)}
        for p, ids in scenario.opponents.items():
            hands_dict[int(p)] = tuple(Card.from_id(i) for i in ids)
        for p in range(4):
            if p not in hands_dict:
                hands_dict[p] = tuple()
        hands_tuple = tuple(hands_dict[p] for p in range(4))

        # Current player: if table exists and has a combo, next player after table_player
        # otherwise current_player from scenario or 0
        current = getattr(scenario, 'current_player', None)
        if current is None:
            if scenario.table:
                current = (scenario.table_player + 1) % 4
            else:
                current = 0

        # Build table
        trick_leader = scenario.table_player if scenario.table else current
        table = TableState(trick_leader=trick_leader, pass_count=0)
        if scenario.table:
            parser = ComboParser(scenario.level)
            combo = parser.parse([Card.from_id(i) for i in scenario.table])
            if combo:
                table.record_play(scenario.table_player, combo)
        # Build played_cards — add all unused cards
        assigned = set(scenario.hand)
        for ids in scenario.opponents.values():
            assigned.update(ids)
        assigned.update(scenario.table or [])
        assigned.update(scenario.played_cards)
        unused = [i for i in range(108) if i not in assigned]
        played_ids = list(scenario.played_cards) + unused
        played_cards = [Card.from_id(i) for i in played_ids]

        # Determine finished positions
        finished = [p for p in range(4) if len(hands_tuple[p]) == 0]

        self.state = GameState(
            level=scenario.level, round_number=1,
            hands=hands_tuple, current_player=current,
            table=table, trick_number=1,
            played_cards=played_cards,
            finished_positions=finished,
        )

    @_sim_locked
    def apply_play(self, player_id, card_ids):
        from ..transitions import play_action, advance, trick_complete
        try:
            play_action(self.state,player_id,card_ids,self.action_log)
            if trick_complete(self.state):
                self._acc_trick_history.extend(self.state.table.trick_history)
            advance(self.state)
            return ''
        except ValueError as exc:
            return str(exc)

    def apply_pass(self, player_id):
        return self.apply_play(player_id,[])

    @classmethod
    def from_custom(cls, hands: dict, table: list, table_player: int,
                    current_player: int, level: int = 2):
        """Factory: build a Simulator from raw hand assignments.

        Args:
            hands: {0: [card_ids], 1: [card_ids], 2: [card_ids], 3: [card_ids]}
            table: list of card_ids on the table (optional, empty list for none)
            table_player: who played the table combo (used as trick_leader)
            current_player: who should play next
            level: game level (2-14)
        """
        sim = cls.__new__(cls)
        sim.lock = threading.RLock()
        sim.action_log = ActionLog()
        sim.level = level
        sim.rules = RulesEngine(level)
        sim._acc_trick_history = []

        hands_tuple = tuple(
            tuple(Card.from_id(i) for i in hands.get(p, [])) for p in range(4)
        )

        # Build table — an unparseable table combo is a hard error: the old
        # silent skip left those cards neither in a hand nor on the table
        # (vanishing from the game entirely).
        trick_leader = table_player if table else current_player
        table_state = TableState(trick_leader=trick_leader, pass_count=0)
        if table:
            parser = ComboParser(level)
            combo = parser.parse([Card.from_id(i) for i in table])
            if not combo:
                raise ValueError("桌面牌不构成合法牌型")
            table_state.record_play(table_player, combo)

        # All cards not in any hand or on table → played
        assigned = set()
        for p in range(4):
            assigned.update(hands.get(p, []))
        assigned.update(table)
        unused = [i for i in range(108) if i not in assigned]
        played_cards = [Card.from_id(i) for i in unused]

        finished = [p for p in range(4) if len(hands_tuple[p]) == 0]

        sim.state = GameState(
            level=level, round_number=1,
            hands=hands_tuple, current_player=current_player,
            table=table_state, trick_number=1,
            played_cards=played_cards,
            finished_positions=finished,
        )
        return sim

    @_sim_locked
    def get_state(self) -> dict:
        """Serialize complete game state for frontend."""
        s = self.state
        player_names = ["你", "右家", "对家", "左家"]

        # Players info
        players = []
        for p in range(4):
            is_finished = p in s.finished_positions
            players.append({
                "id": p, "name": player_names[p],
                "hand_size": 0 if is_finished else len(s.hands[p]),
                "hand": [] if is_finished else [self._card_json(c) for c in s.hands[p]],
                "finished": is_finished,
                "is_current": p == s.current_player,
            })

        # Table combo
        table_combo = None
        if s.table.current_combo is not None:
            tc = s.table.current_combo
            table_combo = {
                "type": tc.combo_type.name,
                "type_cn": _COMBO_TYPE_CN.get(tc.combo_type.value, tc.combo_type.name),
                "cards": [self._card_json(c) for c in tc.cards],
                "length": tc.length,
                "last_player": s.table.last_played_player,
            }

        # Full trick history (accumulated + current)
        trick_history = []
        all_entries = self._acc_trick_history + list(s.table.trick_history)
        for pid, combo in all_entries:
            if combo is None:
                trick_history.append({"player": pid, "pass": True})
            else:
                trick_history.append({
                    "player": pid, "pass": False,
                    "combo": {"type": combo.combo_type.name,
                              "type_cn": _COMBO_TYPE_CN.get(combo.combo_type.value, combo.combo_type.name),
                              "cards": [self._card_json(c) for c in combo.cards],
                              "length": combo.length}
                })

        can_pass = self.rules.can_pass(s.table, s.current_player)
        round_over = len(s.finished_positions) >= 3

        return {
            "players": players,
            "table_combo": table_combo,
            "trick_history": trick_history,
            "current_player": s.current_player,
            "trick_number": s.trick_number,
            "can_pass": can_pass,
            "round_over": round_over,
            "level": s.level,
            "finished_positions": [{"id": pid, "name": player_names[pid]} for pid in s.finished_positions],
            "trick_leader": s.table.trick_leader,
            "pass_count": s.table.pass_count,
        }

    def _card_json(self, card: Card) -> dict:
        suit_names = {0: "C", 1: "D", 2: "H", 3: "S", 4: ""}
        rank_names = {2:"2",3:"3",4:"4",5:"5",6:"6",7:"7",8:"8",9:"9",10:"10",
                      11:"J",12:"Q",13:"K",14:"A",15:"SJ",16:"BJ"}
        return {
            "id": card.id, "rank": card.rank.value,
            "rank_name": rank_names.get(card.rank.value, "?"),
            "suit": card.suit.value,
            "suit_name": suit_names.get(card.suit.value, ""),
            "display": card.display,
            "is_wild": card.is_wild(self.level),
            "is_joker": card.is_joker,
        }



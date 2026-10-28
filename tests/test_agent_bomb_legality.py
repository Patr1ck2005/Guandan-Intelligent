"""The fast agent path must never offer a bomb that cannot beat the table.

Measured bug (found by an engine warning during an external match): the
`_decide` fast path used by the blind/informed agents appended ANY bomb from
the hand when responding:

    bomb = finder._find_any_bomb()
    if bomb and bomb not in candidates:
        candidates.append(bomb)          # no can_beat test

so an agent regularly played a bomb that could not beat the table's (e.g.
four 5s into five Ks). The engine logged `illegal_play ... TOO_WEAK` and
coerced the move: 194 occurrences in a 20-game match, all from this path.

It is not just a lost decision: the SAME policy is the inner rollout agent,
so every rollout that had the agent play an unbeatable bomb simulated a
position the rules forbid, which corrupts the very value estimates the
flagship ranks candidates by.

The checks below go through RulesEngine, so they pin the contract the engine
actually enforces rather than a re-implementation of it.
"""

from __future__ import annotations

import random

from guandan.card import Card
from guandan.combo_finder import ComboFinder
from guandan.combo_compare import can_beat
from guandan.game_state import GameState, TableState
from guandan.rules import RulesEngine
from guandan.ai.agent import BlindAgent, HeuristicAgent, InformedAgent
from guandan.ai.player_view import PlayerView, ResearchView


def _cards(displays):
    out = []
    for d in displays:
        for i in range(108):
            c = Card.from_id(i)
            if c.display == d and c not in out:
                out.append(c)
                break
    return tuple(out)


def _respond_view(level, hand, table_displays, last_player=1, pid=0):
    """Hand for seat ``pid`` and a table combo built by the ENGINE parser."""
    rules = RulesEngine(level)
    table_cards = _cards(table_displays)
    lead = rules.validate_play(cards=list(table_cards), hand=table_cards,
                               table_state=TableState(), player_id=last_player,
                               finished_positions=[])
    assert lead.is_legal, f"test setup: table combo itself illegal ({lead.reason})"
    from guandan.state_utils import clone_state
    st = GameState(level=level, round_number=1,
                   hands=(hand, (), (), ()), current_player=pid,
                   trick_number=3)
    if last_player != pid:
        st.table.current_combo = lead.resolved_combo
        st.table.last_played_player = last_player
        st.table.trick_leader = last_player
    return st


def _validate(view, cards):
    return RulesEngine(view.level).validate_play(
        cards=list(cards or []), hand=view.my_hand, table_state=view.table,
        player_id=view.player_id,
        finished_positions=view.finished_positions)


def test_unbeatable_bomb_is_not_offered_by_the_fast_path():
    """Table: five Ks (one of them a level-6 wild). Hand: a bomb of 5s.
    The 5-card bomb beats the 4-card one, so ours is illegal."""
    hand = _cards(["S5", "S5", "D5", "D5", "SK", "CA", "DA", "H7", "HQ",
                   "S6", "C4", "S2"])
    st = _respond_view(6, hand, ["HK", "HK", "SK", "DK", "H6"])
    view = PlayerView(st, 0)
    finder = ComboFinder(hand, 6)
    # The response enumerator must offer nothing (nothing beats five Ks).
    from guandan.ai.agent import _enumerate_responses
    assert _enumerate_responses(hand, st.table.current_combo, finder, 6) == []


def test_agents_return_only_engine_legal_plays_against_a_bigger_bomb():
    hand = _cards(["S5", "S5", "D5", "D5", "SK", "CA", "DA", "H7", "HQ",
                   "S6", "C4", "S2"])
    st = _respond_view(6, hand, ["HK", "HK", "SK", "DK", "H6"])
    view = PlayerView(st, 0)
    for agent in (BlindAgent(), HeuristicAgent(), InformedAgent()):
        random.seed(3)
        cards = agent.choose_play(ResearchView(st, 0) if isinstance(agent, InformedAgent) else view) or []
        res = _validate(view, cards)
        assert res.is_legal, (
            f"{type(agent).__name__} returned an illegal play "
            f"{[c.display for c in cards]} ({res.reason})")


def test_legal_bomb_is_still_played_when_it_does_beat_the_table():
    """The fix must not remove the bomb option when it IS legal: a bomb of
    8s beats a same-length bomb of 3s (same card count, higher rank)."""
    hand = _cards(["S8", "C8", "D8", "H8", "S5", "C7", "D9", "HJ"])
    st = _respond_view(2, hand, ["C3", "H3", "S3", "C3"])
    view = PlayerView(st, 0)
    finder = ComboFinder(hand, 2)
    from guandan.ai.agent import _enumerate_responses
    cands = list(_enumerate_responses(hand, st.table.current_combo, finder, 2))
    assert any(c.combo_type.name == "NORMAL_BOMB" for c in cands), \
        "the response enumerator must still offer a legal bomb"
    # ...and the agents must be able to pick it up (never an illegal one).
    for agent in (BlindAgent(), HeuristicAgent(), InformedAgent()):
        random.seed(5)
        cards = agent.choose_play(ResearchView(st, 0) if isinstance(agent, InformedAgent) else view) or []
        assert _validate(view, cards).is_legal


def test_any_bomb_offered_is_beatable():
    """Property check over several table bombs: every bomb the enumerator
    offers must satisfy can_beat against the table combo."""
    cases = [
        (2, ["C3", "H3", "S3", "C3"], ["S8", "C8", "D8", "H8", "S5", "C7"]),
        (6, ["HK", "HK", "SK", "DK", "H6"], ["S8", "C8", "D8", "H8", "S5"]),
        (10, ["C10", "H10", "S10", "C10", "H10"], ["S8", "C8", "D8", "H8"]),
        (2, ["SK", "CK", "DK", "HK"], ["S4", "C4", "D4", "H4", "S5"]),
    ]
    from guandan.ai.agent import _enumerate_responses
    for level, table_displays, hand_displays in cases:
        hand = _cards(hand_displays)
        st = _respond_view(level, hand, table_displays)
        finder = ComboFinder(hand, level)
        for c in _enumerate_responses(hand, st.table.current_combo, finder, level):
            assert can_beat(c, st.table.current_combo), (
                f"level {level}: offered {c} which cannot beat "
                f"{st.table.current_combo}")

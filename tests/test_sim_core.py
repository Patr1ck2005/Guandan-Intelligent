"""sim_core contract tests — the single rollout implementation.

Locks the unified simulation contract established in the clean-baseline
refactor:

* current_player ALWAYS points at the pending decision-maker (decision
  point in policy calls; next actor after apply_action);
* check order per step: deadline → terminal → leaf → trick_end — the
  leaf cutoff fires on the PRE-trick-reset state (preserving the
  pre-refactor ismcts semantics);
* illegal plays degrade to passes; deals keep the viewer's hand;
* the REAL game loop maintains the same decision-point contract the
  simulations see (game.py <-> sim_core single semantics).
"""

import random

import pytest

from guandan.combo import Combo, ComboType
from guandan.deck import Deck
from guandan.game import Game
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.sim_core import (apply_action, deal_unseen, playout,
                                 trick_complete)

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}


def _fresh_state(seed=7):
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    return GameState(level=2, round_number=1, hands=hands,
                     current_player=0, trick_number=1)


def _table_combo(state, player=1):
    """Put a single-card combo on the table attributed to ``player``."""
    c = state.hands[player][0]
    state.table.current_combo = Combo(combo_type=ComboType.SINGLE,
                                      cards=(c,), main_rank=c.rank,
                                      length=1, level=state.level)
    state.table.last_played_player = player


def test_playout_decision_point_contract():
    """At every policy call, state.current_player == the actor asked."""
    state = _fresh_state()
    actions = []

    def policy(st, actor):
        actions.append((actor, st.current_player))
        if st.table.is_empty or st.table.last_played_player == actor:
            return [min(st.hands[actor], key=lambda c: c.id)]
        return []

    reward = playout(state, policy, TEAMS[0])
    assert reward in (0.0, 1.0)
    assert actions, "policy must be called at least once"
    for actor, cur in actions:
        assert cur == actor, \
            f"contract violated: current_player={cur}, actor={actor}"


def test_apply_action_legal_play_advances():
    state = _fresh_state()
    card = min(state.hands[0], key=lambda c: c.id)
    apply_action(state, 0, [card], state.level)
    assert state.table.current_combo is not None
    assert state.current_player == 1


def test_apply_action_illegal_becomes_pass():
    state = _fresh_state()
    ghost = [state.hands[1][0]]  # player 0 plays a card from player 1's hand
    before = len(state.played_cards)
    apply_action(state, 0, ghost, state.level)
    assert state.table.current_combo is None
    assert state.table.pass_count == 1
    assert state.current_player == 1
    assert len(state.played_cards) == before


def test_trick_complete_threshold():
    state = _fresh_state()
    assert not trick_complete(state)          # empty table
    _table_combo(state, player=1)
    state.table.pass_count = 2                # 3 others active, 2 passed
    assert not trick_complete(state)
    state.table.pass_count = 3                # everyone else passed
    assert trick_complete(state)


def test_leaf_fires_on_pre_reset_state():
    """Leaf cutoff precedes trick_end: the leaf sees the full table."""
    state = _fresh_state()
    _table_combo(state, player=1)
    state.table.pass_count = 3                # trick-complete AND at cutoff
    seen = {}

    def leaf(st, step):
        seen["combo"] = st.table.current_combo
        seen["step"] = step
        return 0.42

    reward = playout(state, lambda st, a: [], TEAMS[0], leaf_fn=leaf)
    assert reward == pytest.approx(0.42)
    assert seen["step"] == 0
    assert seen["combo"] is not None, \
        "leaf must be evaluated BEFORE the trick reset (check order)"


def test_expired_deadline_returns_partial_without_policy_call():
    import time
    state = _fresh_state()
    calls = []
    reward = playout(state, lambda st, a: calls.append(1) or [], TEAMS[1],
                     deadline=time.time() - 1)
    assert calls == []
    assert reward in (0.0, 1.0)


def test_deal_unseen_keeps_viewer_and_replaces_others():
    state = _fresh_state()
    viewer_hand = state.hands[0]
    seat1_original = state.hands[1]
    seat2_original = state.hands[2]
    sampled = {1: seat2_original, 3: seat1_original}
    deal_unseen(state, 0, sampled)
    assert state.hands[0] == viewer_hand          # viewer untouched
    assert state.hands[1] == seat2_original       # replaced
    assert state.hands[2] == tuple()              # missing from sampled → empty
    assert state.hands[3] == seat1_original


def test_real_game_maintains_current_player_contract():
    """game.py must uphold the same decision-point contract as sim_core."""
    from guandan.eval.selfplay import build_player_agent

    class ContractAgent:
        def __init__(self, inner):
            self.inner = inner

        def choose_play(self, view):
            assert view._state.current_player == view.player_id, \
                (f"real-game contract violated: current_player="
                 f"{view._state.current_player}, actor={view.player_id}")
            return self.inner.choose_play(view)

    agents = [ContractAgent(build_player_agent({"id": "blind"}))
              for _ in range(4)]
    game = Game(agents, level=2, agent_timeout_ms=0, rng=random.Random(99))
    result = game.play_game()
    assert result.winning_team in (0, 1)

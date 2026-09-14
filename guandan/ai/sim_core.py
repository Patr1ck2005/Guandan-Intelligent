"""Canonical simulation core — the ONLY rollout implementation.

Every decider (mc_decider, ismcts, agent.py suggest-sim, endgame_solver)
delegates here. The pre-refactor codebase carried four near-identical
hand-written rollout loops that had drifted apart semantically; this
module is their single source of truth.

Contracts (enforced by tests/test_sim_core.py):

* **current_player**: always points at the player whose decision is
  pending — after a play/pass it is the next actor, at a decision point
  it is the actor being asked. The real game loop (game.py) maintains
  the same contract at its decision points.
* **Terminal**: ``len(finished_positions) >= 3``; the round ends at the
  3rd finisher (``did_team_win`` truncates defensively).
* **Determinism**: randomness enters ONLY through caller-provided
  sampled hands; this module never touches global RNG state.
* **Check order per step**: deadline → terminal → leaf → trick_end →
  policy. This exact order preserves the pre-refactor semantics of all
  three rollout loops (mc, ismcts, agent) — leaf evaluation happens on
  the pre-trick-reset state, deadline wins only over non-terminal
  states.

Rewards are floats in [0, 1] from a team's perspective: 1.0 / 0.0 for
terminal and partial states (matching the old boolean rollouts),
continuous values only via ``leaf_fn`` (value-network cutoffs).
"""

from __future__ import annotations

import time
from typing import Callable, Dict, Optional

from ..game_state import GameState
from ..rules import RulesEngine
from ..state_utils import (apply_play, did_team_win, next_active_player,
                           start_new_trick)

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}

Policy = Callable[[GameState, int], list]           # (state, actor) -> cards
LeafFn = Callable[[GameState, int], Optional[float]]  # (state, step) -> p|None
RulesFor = Callable[[int], RulesEngine]             # level -> engine


def is_terminal(state: GameState) -> bool:
    """Round over once three players have emptied their hands."""
    return len(state.finished_positions) >= 3


def round_reward(state: GameState, team: int) -> float:
    """1.0 if ``team`` won (terminal or partial-state fallback), else 0.0."""
    return 1.0 if did_team_win(state, team) else 0.0


def trick_complete(state: GameState) -> bool:
    """True when everyone active except the last player has passed."""
    table = state.table
    if table.last_played_player < 0:
        return False
    other = [p for p in state.active_players
             if p != table.last_played_player]
    return table.pass_count >= len(other)


def new_trick(state: GameState) -> None:
    """Close the current trick and open the next one, led by the winner."""
    state.current_player = state.table.last_played_player
    start_new_trick(state)


def deal_unseen(state: GameState, viewer_pid: int,
                sampled: Dict[int, tuple]) -> None:
    """Assign determinized hands to the three non-viewer seats in place."""
    for p in range(4):
        if p == viewer_pid:
            continue
        state.hands = tuple(
            sampled.get(p, tuple()) if i == p else h
            for i, h in enumerate(state.hands))


def apply_action(state: GameState, player_id: int, play_cards: list,
                 level: int, rules_for: Optional[RulesFor] = None) -> None:
    """Validate-and-apply one action; illegal or empty plays become passes.

    Single state-advance primitive for simulations (the real game loop
    keeps its richer coercion path in game.py).
    """
    if play_cards:
        rules = rules_for(level) if rules_for else RulesEngine(level)
        result = rules.validate_play(
            cards=play_cards, hand=state.hands[player_id],
            table_state=state.table, player_id=player_id,
            finished_positions=state.finished_positions)
        if result.is_legal:
            apply_play(state, player_id, result.resolved_combo)
            return
    state.table.record_pass(player_id)
    state.current_player = (player_id + 1) % 4


def playout(state: GameState, policy: Policy, team: int, *,
            deadline: Optional[float] = None, max_steps: int = 200,
            leaf_fn: Optional[LeafFn] = None,
            rules_for: Optional[RulesFor] = None) -> float:
    """Run the canonical rollout from ``state`` (mutated in place).

    Stops at terminal, deadline, ``leaf_fn`` cutoff, or ``max_steps``.
    Returns a reward in [0, 1] from ``team``'s perspective.
    """
    for step in range(max_steps):
        if deadline is not None and time.time() > deadline:
            break
        if is_terminal(state):
            break
        if leaf_fn is not None:
            v = leaf_fn(state, step)
            if v is not None:
                return float(v)
        if trick_complete(state):
            new_trick(state)
            continue
        current = next_active_player(state, state.current_player)
        state.current_player = current
        # Hard-stop before a (possibly slow) policy call so the deadline is
        # a true cap (pre-refactor mc/ismcts both carried this second check).
        if deadline is not None and time.time() > deadline:
            break
        play_cards = policy(state, current)
        apply_action(state, current, play_cards, state.level,
                     rules_for=rules_for)
    return round_reward(state, team)

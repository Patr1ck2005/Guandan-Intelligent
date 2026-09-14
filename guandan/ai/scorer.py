"""Compat shim — scoring arithmetic lives in unified_scorer.py.

``score_play`` / ``choose_best_play`` keep their signatures for their
remaining consumers (top-N pre-scoring, LLM hint path) and map onto the
unified blind formula. ``teammate_context_score`` is superseded by the
unified team structure and is kept only for backward-compatible imports.
"""

from __future__ import annotations

from typing import Tuple

from ..combo import Combo
from .unified_scorer import (Weights, choose_candidate, score_candidate,
                             team_structure_blind)

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}


def _weights_from(params) -> Weights:
    """Map an AIParams-like object (or Weights/None) to Weights."""
    if params is None:
        return Weights()
    if isinstance(params, Weights):
        return params
    return Weights(
        tempo_weight=getattr(params, "tempo_weight", Weights.tempo_weight),
        bomb_discipline=getattr(params, "bomb_discipline", Weights.bomb_discipline),
        team_support=getattr(params, "team_support", Weights.team_support),
        control_preservation=getattr(
            params, "control_preservation", Weights.control_preservation),
        pass_threshold=getattr(params, "pass_threshold", Weights.pass_threshold),
        sim_pass_prob=getattr(params, "sim_pass_prob", Weights.sim_pass_prob),
    )


def score_play(
    candidate: Combo,
    hand_before: Tuple,
    hand_after: Tuple,
    table_combo: Combo | None,
    level: int,
    params=None,
    context: dict | None = None,
) -> float:
    """Unified blind-perspective score (pre-refactor signature kept)."""
    ctx = context or {}
    return score_candidate(
        candidate, pid=ctx.get("player_id", 0), hand_before=hand_before,
        hand_after=hand_after, level=level, weights=_weights_from(params),
        perspective="blind", table_combo=table_combo,
        last_played_player=ctx.get("last_played_player", -1),
        context=context)


def choose_best_play(
    candidates: list[Combo],
    hand: Tuple,
    table_combo: Combo | None,
    level: int,
    can_pass: bool = False,
    params=None,
    context: dict | None = None,
) -> Combo | None:
    """Pick the best play from candidates, or None if passing is better."""
    if not candidates:
        return None
    w = _weights_from(params)
    scored = []
    for combo in candidates:
        used_ids = {c.id for c in combo.cards}
        hand_after = tuple(c for c in hand if c.id not in used_ids)
        scored.append((combo, score_play(combo, hand, hand_after,
                                         table_combo, level, params, context)))
    return choose_candidate(scored, w, can_pass)


def teammate_context_score(
    candidate: Combo,
    table_combo: Combo | None,
    level: int,
    context: dict | None,
    params=None,
) -> float:
    """Backward-compatible alias of the unified blind team structure."""
    ctx = context or {}
    return team_structure_blind(
        candidate, table_combo, ctx.get("last_played_player", -1),
        ctx.get("player_id", 0), level, ctx)

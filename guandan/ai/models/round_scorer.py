"""Round scorer — unified-formula blind perspective variant.

Pre-refactor this carried its own scoring formula (round-delta + gap
improvement + counter terms over known hands). It is now a thin variant
of the unified blind perspective with its own default tempo scale;
kept as a non-default inner-model option for research comparisons
(semantics intentionally re-baselined with the unification).
"""

from __future__ import annotations

from .blind_scorer import BlindScorer


class RoundScorer(BlindScorer):
    """estimate_rounds-based scorer (unified formula, own defaults)."""

    name = "RoundScorer"
    description = "轮次评分器：统一公式 blind 视野变体（保留对照）"
    default_config = {
        "tempo_weight": 8.0,
        "bomb_discipline": 1.0,
        "team_support": 1.0,
        "control_preservation": 1.0,
        "pass_threshold": 0.0,
    }

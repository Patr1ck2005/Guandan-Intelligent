"""Blind scorer — unified-formula blind perspective (thin adapter).

Only sees own hand + public info; tempo via estimate_rounds. Config keys
are the unified weights (the pre-refactor AIParams dict is gone).
"""

from __future__ import annotations

import time

from ...combo_finder import ComboFinder
from ..agent import _generate_lead_candidates, _enumerate_responses
from ..hand_eval import estimate_rounds
from ..player_view import PlayerView
from ..unified_scorer import (TEAMS, Weights, score_candidate, score_pass,
                              score_terms)
from .interface import TestableModel, AnalyzeResult, CandidateResult


class BlindScorer(TestableModel):
    """Scores plays using only own hand info (unified blind formula)."""

    name = "BlindScorer"
    description = "盲评器：统一公式 blind 视野（estimate_rounds tempo + 公共信息）"
    default_config = {
        "tempo_weight": 8.0,
        "bomb_discipline": 1.0,
        "team_support": 1.0,
        "control_preservation": 1.0,
        "pass_threshold": 0.0,
    }

    def __init__(self, **config):
        super().__init__(**config)
        self.c = self.config
        self._w = Weights(
            tempo_weight=float(self.c["tempo_weight"]),
            bomb_discipline=float(self.c["bomb_discipline"]),
            team_support=float(self.c["team_support"]),
            control_preservation=float(self.c["control_preservation"]),
            pass_threshold=float(self.c.get("pass_threshold", 0.0)),
        )

    def analyze(self, view: PlayerView) -> AnalyzeResult:
        t0 = time.time()
        pid = view.player_id
        hand = view.my_hand
        level = view.level
        table = view.table
        finder = ComboFinder(hand, level)

        if table.is_empty or table.last_played_player == pid:
            candidates = _generate_lead_candidates(
                finder, hand, int(getattr(self._w, "lead_space", 0) or 0))
            table_combo = None
        else:
            candidates = _enumerate_responses(hand, table.current_combo, finder, level)
            table_combo = table.current_combo

        can_pass = table_combo is not None and table.last_played_player != pid

        teammate = (pid + 2) % 4
        teammate_passed = any(
            actor == teammate and combo is None
            for actor, combo in (table.trick_history or []))
        context = {
            "player_id": pid,
            "last_played_player": table.last_played_player,
            "teammate_passed": teammate_passed,
            "finished_positions": view.finished_positions,
            "level": level,
            # Public sizes for the cooperative-exit term (no hidden info),
            # kept identical to the agent's context so both paths agree.
            "my_size": len(hand),
            "partner_size": view.opponent_hand_size(teammate),
            "opp_min_size": min((view.opponent_hand_size(p)
                                 for p in view.active_players
                                 if p != pid and p != teammate), default=None),
            "is_lead": bool(table.is_empty or table.last_played_player == pid),
        }

        results = []
        hand_t = tuple(hand)
        rounds_before = estimate_rounds(hand_t, level)
        for c in candidates:
            used_ids = {x.id for x in c.cards}
            hand_after = tuple(x for x in hand if x.id not in used_ids)
            terms = score_terms(
                c, pid=pid, hand_before=hand_t, hand_after=hand_after,
                level=level, weights=self._w, perspective="blind",
                table_combo=table_combo,
                last_played_player=table.last_played_player,
                context=context, rounds_before=rounds_before)
            s = sum(terms.values())
            results.append(CandidateResult(
                combo_type=c.combo_type.name,
                cards=[x.display for x in c.cards],
                card_ids=[x.id for x in c.cards],
                score=s,
                reasoning=f"tempo+炸弹纪律+团队+控制={s:.1f}",
                detail={
                    "terms": {k: round(v, 2) for k, v in terms.items()},
                    "total_score": round(s, 1),
                    "value_kind": "heuristic_score",
                },
            ))

        results.sort(key=lambda r: r.score or 0, reverse=True)

        if can_pass:
            ps = score_pass(pid=pid, table_combo=table_combo,
                            last_played_player=table.last_played_player,
                            perspective="blind", weights=self._w)
            results.append(CandidateResult(
                combo_type="PASS", cards=[], card_ids=[],
                score=ps,
                reasoning=f"过牌基线={ps:.1f}",
            ))

        best = results[0] if results else None
        return AnalyzeResult(
            candidates=results, choice=best,
            pass_chosen=(best.combo_type == "PASS" if best else False),
            metrics={"elapsed_ms": (time.time() - t0) * 1000},
            model_name=self.name,
        )


# Alias
HeuristicWrapper = BlindScorer

"""Informed scorer — unified-formula informed perspective.

The class keeps its public interface (TestableModel/AnalyzeResult) and its
analysis flow (candidate generation, counter scan, pass scoring), but ALL
scoring arithmetic now lives in ``unified_scorer`` with
``perspective="informed"``. With default Weights this reproduces the
pre-refactor behaviour EXACTLY (golden fixture:
tests/fixtures/golden_informed_scores.json, asserted by
tests/test_unified_scorer.py).
"""

from __future__ import annotations

import time

from ...combo_finder import ComboFinder
from ...combo_compare import can_beat
from ..player_view import PlayerView
from ..unified_scorer import (TEAMS, Weights, score_candidate, score_pass,
                              score_terms)
from .interface import TestableModel, AnalyzeResult, CandidateResult


class InformedScorer(TestableModel):
    """Scores plays using known four-hand information (unified formula)."""

    name = "InformedScorer"
    description = "全局感知评分器：已知四家手牌，统一公式 informed 视野"
    default_config = {
        "tempo_weight": 5.0,
        "bomb_discipline": 1.0,
        "team_support": 1.0,
        "pass_threshold": 0.0,
    }

    def __init__(self, **config):
        super().__init__(**config)
        self.c = self.config
        self._w = Weights(
            tempo_weight=float(self.c["tempo_weight"]),
            bomb_discipline=float(self.c["bomb_discipline"]),
            team_support=float(self.c["team_support"]),
            pass_threshold=float(self.c.get("pass_threshold", 0.0)),
        )

    def analyze(self, view: PlayerView) -> AnalyzeResult:
        t0 = time.time()
        pid = view.player_id
        state = view.research_state
        hand = view.my_hand
        level = view.level
        table = view.table
        finder = ComboFinder(hand, level)
        # Per-analyze finder cache: hands are frozen for the duration of one
        # analyze, so each player's ComboFinder can be built once and reused
        # across every candidate (profiling showed ~17M rebuilds per game).
        self._finders: dict = {pid: finder}

        if table.is_empty or table.last_played_player == pid:
            from ..agent import _generate_lead_candidates
            candidates = _generate_lead_candidates(finder, hand)
            table_combo = None
        else:
            from ..agent import _enumerate_responses
            candidates = _enumerate_responses(hand, table.current_combo, finder, level)
            table_combo = table.current_combo

        can_pass = table_combo is not None and table.last_played_player != pid

        results = []
        for c in candidates:
            used_ids = {x.id for x in c.cards}
            hand_after = tuple(x for x in hand if x.id not in used_ids)
            # Compute the counter once — the score and the explanation share
            # the same "who can beat this" scan.
            who = self._first_who_can_beat(state, pid, c)
            s, detail = self._score(c, hand, hand_after, state, pid, who)

            results.append(CandidateResult(
                combo_type=c.combo_type.name,
                cards=[x.display for x in c.cards],
                card_ids=[x.id for x in c.cards],
                score=s,
                reasoning=self._explain(c, state, pid, who),
                detail=detail,
            ))

        results.sort(key=lambda r: r.score or 0, reverse=True)

        if can_pass:
            ps = self._score_pass(state, pid)
            results.append(CandidateResult(
                combo_type="PASS", cards=[], card_ids=[], score=ps, reasoning="过牌",
            ))

        best = results[0] if results else None
        return AnalyzeResult(
            candidates=results, choice=best,
            pass_chosen=(best.combo_type == "PASS" if best else False),
            metrics={"elapsed_ms": (time.time() - t0) * 1000},
            model_name=self.name,
        )

    def _hand_finder(self, state, pid: int) -> ComboFinder:
        """Cached ComboFinder for one player's (frozen) hand within the
        current analyze call."""
        key = (id(state), pid)
        f = self._finders.get(key)
        if f is None:
            f = ComboFinder(state.hands[pid], state.level)
            self._finders[key] = f
        return f

    def _score(self, combo, hand_before, hand_after, state, pid, who=None):
        table_combo = state.table.current_combo
        has_resp = None
        if table_combo is not None and not table_combo.is_bomb:
            finder = self._hand_finder(state, pid)
            resp = finder.pick_response(table_combo)
            has_resp = bool(resp and not resp.is_bomb)

        terms = score_terms(
            combo, pid=pid, hand_before=hand_before, hand_after=hand_after,
            level=state.level, weights=self._w, perspective="informed",
            table_combo=table_combo, who_can_beat=who,
            has_non_bomb_response=has_resp)
        s = sum(terms.values())

        if who is None:
            counter_label = "无人能压"
        elif TEAMS[who] == TEAMS[pid]:
            counter_label = f"队友P{who}可接"
        else:
            counter_label = f"对手P{who}能压"

        return s, {
            "counter_who": who, "counter_label": counter_label,
            "total_score": round(s, 1),
            "terms": {k: round(v, 2) for k, v in terms.items()},
            "value_kind": "heuristic_score",
        }

    def _score_pass(self, state, pid):
        table_combo = state.table.current_combo
        partner = (pid + 2) % 4
        teammate_can_beat = None
        if table_combo is not None:
            teammate_can_beat = self._player_can_beat(state, partner, table_combo)
        return score_pass(
            pid=pid, table_combo=table_combo,
            last_played_player=state.table.last_played_player,
            perspective="informed", weights=self._w,
            teammate_can_beat=teammate_can_beat,
            partner_finished=partner in state.finished_positions)

    def _player_can_beat(self, state, pid, combo):
        finder = self._hand_finder(state, pid)
        resp = finder.pick_response(combo)
        if resp and can_beat(resp, combo): return True
        bomb = finder._find_any_bomb()
        return bomb is not None and can_beat(bomb, combo)

    def _first_who_can_beat(self, state, my_pid, combo):
        for p in [my_pid+1, my_pid+2, my_pid+3]:
            p = p % 4
            if p == my_pid or p in state.finished_positions: continue
            if self._player_can_beat(state, p, combo): return p
        return None

    def _explain(self, combo, state, pid, who=None):
        if who is None:
            who = self._first_who_can_beat(state, pid, combo)
        parts = [f"出{combo.combo_type.name}"]
        if who is None: parts.append("| 无人能压")
        elif TEAMS[who] == TEAMS[pid]: parts.append(f"| 队友P{who}可接")
        else: parts.append(f"| 对手P{who}能压")
        return " ".join(parts)


# Alias for backward compatibility
GreedyPerfectSolver = InformedScorer

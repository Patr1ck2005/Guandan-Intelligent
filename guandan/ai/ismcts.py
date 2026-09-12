"""IS-MCTS: Information Set Monte Carlo Tree Search.

Builds on the MC framework with a search tree:
  Select → Expand → Simulate → Backpropagate

NOTE (stage-2 post-mortem): a full multi-level IS-MCTS rewrite was measured
0-20 against blind (baseline 1-level: 20-0 blind) in two acceptance runs —
random untried expansion inside the tree distorts per-candidate win rates
when rollouts use a full-strength informed inner player. This module is
therefore restored to the proven baseline implementation; the stage-2
fixes that ARE kept: did_team_win truncation (game-state contract),
sampler/finder/engine perf work, and CRN for MCDecider. Multi-level search
should be revisited only together with weak-policy rollouts + value-net
leaf evaluation (stage 4 artifacts live in ai/models/nn_value.py).

NOTE (stage-5 negative result): the value-net leaf at rollout_depth=2 —
with a properly calibrated net (83.6% holdout, healthy per-slice
calibration) and CONTINUOUS rewards — was measured 12-8 against blind on
the same seeds where the heuristic leaf goes 3-17 (85% for ismcts).
Mechanism: at 8-ply cutoff the net sees the temporarily favourable state
after spending a bomb but not the long-term cost, and continuous p gaps
between candidates (~0.2) dilute the UCB exploitation signal relative to
binary outcomes. The heuristic rounds-based leaf remains the strongest
leaf for shallow rollouts; use_value_net therefore defaults to False.
The net slot stays wired for future work: candidate-aware features,
training states drawn from the rollout policy itself, deeper cutoffs.

Key parameters:
  max_iterations: max tree iterations
  time_limit_ms: time budget
  ucb_c: exploration constant for UCB
"""

from __future__ import annotations

import math
import random
import time
from typing import List, Optional, Tuple

from ..card import Card
from ..combo import Combo
from ..combo_finder import ComboFinder
from ..combo_compare import can_beat
from ..game_state import GameState
from ..rules import RulesEngine
from ..score import calculate_result
from ..table import TableState
from .player_view import PlayerView
from ..state_utils import clone_state, apply_play, start_new_trick, next_active_player, did_team_win
from .sampler import Sampler, create_sampler
from ..logging import ai_log


class ISMCTSDecider:
    """IS-MCTS decision maker.

    Composes: sampler + inner decider + enumerator + UCB search tree.

    Stage-4 slot: ``rollout_depth`` cuts playouts short and evaluates the
    cut position with the numpy value network (``use_value_net``); without
    weights or with ``rollout_depth == 0`` behavior is identical to the
    baseline (full informed rollout to terminal).

    Stage-5: ``use_value_net`` defaults to False — a calibrated net with
    continuous leaf rewards measured WORSE than the heuristic leaf at
    depth 2 (12-8 vs 3-17 against blind on identical seeds, myopic state
    preference + diluted UCB signal; see module docstring).
    """

    name = "IS-MCTS"
    description = "信息集MC树搜索：UCB选择→展开→模拟→回传"

    def __init__(self, sampler: Sampler = None, inner=None, enumerator=None,
                 max_iterations: int = 500, time_limit_ms: int = 10000,
                 ucb_c: float = 1.4, rollout_depth: int = 0,
                 use_value_net: bool = False, config: dict = None):
        self.sampler = sampler or create_sampler("random")
        self.inner = inner
        self.enumerator = enumerator
        self.max_iterations = max_iterations
        self.time_limit_ms = time_limit_ms
        self.ucb_c = ucb_c
        self.rollout_depth = max(0, int(rollout_depth))
        self.use_value_net = bool(use_value_net)
        self._config = config

    def _leaf_value(self, state: GameState, root_pid: int) -> float:
        """Value-network leaf evaluation for a cut-short rollout.

        Returns a continuous reward in [0, 1]: the net's predicted
        P(root team wins the round) directly. Stage-5 lesson: thresholding
        p at 0.5 into a boolean collapses the UCB signal whenever
        candidate predictions sit on one side of 0.5 (smoke showed
        wr=1.000 for every candidate; the stage-4 bad net showed the
        mirrored wr=0.000). Mean-of-rewards keeps candidate ordering
        discriminative and is identical to a win rate when rewards are
        0/1 terminal outcomes (rollout_depth == 0).

        Missing weights or any net failure degrade to the rounds-based
        heuristic (never raise into gameplay).
        """
        net = None
        if self.use_value_net:
            from .models.nn_value import get_value_net
            net = get_value_net()
        if net is not None:
            try:
                from .models.nn_value import features_for
                p = net.predict(features_for(state, root_pid, state.level))
                if p is not None:
                    return float(p)
            except Exception:
                pass
        # Heuristic fallback: the team with fewer estimated remaining
        # rounds is ahead (0/1 reward, same scale as the net path).
        from .hand_eval import estimate_rounds
        my_team = {0: 0, 1: 1, 2: 0, 3: 1}[root_pid]
        my_rounds = sum(estimate_rounds(state.hands[p], state.level)
                        for p in range(4)
                        if p not in state.finished_positions
                        and {0: 0, 1: 1, 2: 0, 3: 1}[p] == my_team)
        opp_rounds = sum(estimate_rounds(state.hands[p], state.level)
                         for p in range(4)
                         if p not in state.finished_positions
                         and {0: 0, 1: 1, 2: 0, 3: 1}[p] != my_team)
        return 1.0 if opp_rounds > my_rounds else 0.0

    def choose_play(self, view: PlayerView):
        result = self.analyze(view)
        if result.choice and result.choice.combo_type != "PASS":
            card_ids = set(result.choice.card_ids)
            return [c for c in view.my_hand if c.id in card_ids]
        return []

    def analyze(self, view: PlayerView):
        t_start = time.time()
        pid = view.player_id
        hand = view.my_hand
        level = view.level
        table = view.table
        finder = ComboFinder(hand, level)

        ai_log(pid, "decision_start", agent="IS-MCTS",
               hand_size=len(hand), max_iters=self.max_iterations)

        # Generate root candidates
        is_lead = table.is_empty or table.last_played_player == pid
        table_combo = table.current_combo if not is_lead else None

        if self.enumerator:
            try:
                candidates = self.enumerator.enumerate(hand, view, is_lead, table_combo, level)
            except TypeError:
                candidates = self.enumerator.enumerate(hand, None, is_lead, table_combo, level)
        elif is_lead:
            from .agent import _generate_lead_candidates
            candidates = _generate_lead_candidates(finder, hand)
        else:
            from .agent import _enumerate_responses
            candidates = _enumerate_responses(hand, table_combo, finder, level)

        can_pass = table_combo is not None and table.last_played_player != pid

        # Build root node
        sim_state = clone_state(view._state)
        root = _Node(sim_state, pid, view, self.ucb_c)

        # Expand root with candidates
        for c in candidates:
            child_state = clone_state(sim_state)
            apply_play(child_state, pid, c)
            root.add_child(c, child_state)

        if can_pass:
            # Pass action
            pass_state = clone_state(sim_state)
            pass_state.table.record_pass(pid)
            pass_state.current_player = (pid + 1) % 4
            root.add_child(None, pass_state)  # None = pass

        # Main MCTS loop — deadline is a HARD cap including per-iteration sims
        deadline = t_start + self.time_limit_ms / 1000
        iterations = 0
        while iterations < self.max_iterations:
            if time.time() > deadline:
                break

            # Select
            node = self._select(root)

            # Expand (if node has untried actions)
            if node.untried:
                node = self._expand(node, view)

            # Simulate
            result = self._simulate(node, view, deadline)

            # Backpropagate
            self._backpropagate(node, result, pid)

            iterations += 1

        elapsed = (time.time() - t_start) * 1000
        timed_out = iterations >= self.max_iterations

        # Build results from root children — selection by visit count (robust child)
        from .models.interface import AnalyzeResult, CandidateResult
        crs = []
        best_combo = None
        best_visits = -1
        best_cr = None

        for combo, child in root.children:
            wr = child.wins / child.visits if child.visits > 0 else 0.0
            detail = {"visits": child.visits, "wins": child.wins, "ucb_c": self.ucb_c}
            if combo is None:
                cr = CandidateResult(combo_type="PASS", cards=[], card_ids=[],
                                     win_rate=wr, score=wr,
                                     reasoning=f"IS-MCTS: {child.wins:g}/{child.visits}",
                                     detail=detail)
            else:
                cr = CandidateResult(
                    combo_type=combo.combo_type.name,
                    cards=[x.display for x in combo.cards],
                    card_ids=[x.id for x in combo.cards],
                    win_rate=wr, score=wr,
                    reasoning=f"IS-MCTS: {child.wins:g}/{child.visits} visits",
                    detail=detail)
            crs.append(cr)
            if child.visits > best_visits:
                best_visits = child.visits
                best_combo = combo
                best_cr = cr

        crs.sort(key=lambda r: r.win_rate or 0, reverse=True)

        # Robust child (most visited) is the final choice; fall back to crs[0].
        if best_cr is None and crs:
            best_cr = crs[0]

        ai_log(pid, "decision_end", agent="IS-MCTS",
               candidates_scored=[{"type": c.combo_type, "cards": c.cards,
                                   "win_rate": round(c.win_rate or 0, 3)} for c in crs],
               choice=(best_combo.combo_type.name if best_combo else "PASS"),
               choice_cards=[x.display for x in best_combo.cards] if best_combo else [],
               choice_win_rate=round(best_cr.win_rate or 0, 3) if best_cr else 0,
               elapsed_ms=round(elapsed, 1),
               timed_out=timed_out, iterations=iterations)

        return AnalyzeResult(
            candidates=crs,
            choice=best_cr,
            pass_chosen=(best_cr is not None and best_cr.combo_type == "PASS"),
            metrics={"elapsed_ms": elapsed, "iterations": iterations, "timed_out": timed_out},
            model_name="IS-MCTS")

    def _select(self, node: _Node) -> _Node:
        """UCB descent to a leaf node."""
        while node.children and not node.untried:
            node = node.best_child()
        return node

    def _expand(self, node: _Node, view: PlayerView) -> _Node:
        """Expand one untried action into a child node."""
        if not node.untried:
            return node
        # Pick one untried combo (random for exploration diversity)
        combo = node.untried.pop(random.randint(0, len(node.untried) - 1))

        child_state = clone_state(node.state)
        if combo is None:
            # Pass
            # Find current player
            current = next_active_player(child_state, node.state.current_player)
            child_state.table.record_pass(current)
            child_state.current_player = (current + 1) % 4
        else:
            current = next_active_player(child_state, node.state.current_player)
            apply_play(child_state, current, combo)

        child = node.add_child(combo, child_state)
        return child

    def _simulate(self, node: _Node, view: PlayerView,
                  deadline: float | None = None) -> float:
        """Rollout from this node to terminal, return a reward in [0, 1]
        from the ROOT player's perspective (1.0 win / 0.0 loss for real
        terminal outcomes; the value net returns continuous p at the
        cutoff leaf — see _leaf_value).

        ``deadline`` bounds the whole simulation so ``time_limit_ms`` is a
        HARD cap on the search, not just a check between iterations.

        Stage-4 slot: with ``rollout_depth > 0`` the playout is cut short
        and the position is evaluated by the value network (root-perspective
        win probability) when its weights are available; without the net or
        with ``rollout_depth == 0`` the rollout plays to terminal exactly
        like the baseline implementation.
        """
        pid = view.player_id
        my_team = {0: 0, 1: 1, 2: 0, 3: 1}[pid]
        sim_state = clone_state(node.state)

        # Deal unseen cards
        sampled = self.sampler.sample(view)
        for p in range(4):
            if p == pid: continue
            sim_state.hands = tuple(
                sampled.get(p, tuple()) if i == p else h
                for i, h in enumerate(sim_state.hands))

        # Simulate to end
        for step in range(200):
            if deadline is not None and time.time() > deadline:
                return did_team_win(sim_state, my_team)  # hard stop
            if len(sim_state.finished_positions) >= 3:
                result = calculate_result(sim_state.finished_positions)
                return result.winning_team == my_team
            if self.rollout_depth and step >= self.rollout_depth * 4:
                return self._leaf_value(sim_state, pid)

            table = sim_state.table
            if table.last_played_player >= 0:
                other = [p for p in sim_state.active_players if p != table.last_played_player]
                if table.pass_count >= len(other):
                    sim_state.current_player = table.last_played_player
                    start_new_trick(sim_state)
                    continue

            current = next_active_player(sim_state, sim_state.current_player)
            hand = sim_state.hands[current]

            # Hard-stop before a (possibly slow) inner-agent call if budget is gone
            if deadline is not None and time.time() > deadline:
                return did_team_win(sim_state, my_team)

            # Use inner decider
            sim_view = PlayerView(sim_state, current)
            if self.inner:
                play_cards = self.inner.choose_play(sim_view)
            else:
                from .agent import BlindAgent
                play_cards = BlindAgent().choose_play(sim_view)

            rules = RulesEngine(sim_state.level)
            result = rules.validate_play(
                cards=play_cards, hand=hand, table_state=sim_state.table,
                player_id=current, finished_positions=sim_state.finished_positions)
            if result.is_legal and play_cards:
                apply_play(sim_state, current, result.resolved_combo)
            else:
                sim_state.table.record_pass(current)
                sim_state.current_player = (current + 1) % 4

        return did_team_win(sim_state, my_team)

    def _backpropagate(self, node: _Node, reward: float, root_pid: int):
        """Propagate a single reward (root player's team win probability)
        up the tree.

        All nodes on the path share the same outcome from the root player's
        perspective, so each simply accumulates `reward` (0/1 for terminal
        outcomes, continuous p at net leaves). The previous per-node
        team re-mapping credited a child from the NEXT player's perspective,
        inverting win rates at odd depths and making `choice` pick the move
        best for the opponent.
        """
        while node is not None:
            node.visits += 1
            node.wins += reward
            node = node.parent


# ==================================================================
# Tree node
# ==================================================================

class _Node:
    def __init__(self, state: GameState, player_id: int, view: PlayerView, ucb_c: float):
        self.state = state
        self.player_id = player_id
        self.parent: Optional[_Node] = None
        self.children: List[Tuple[Combo | None, _Node]] = []
        self.untried: List[Combo | None] = []  # candidates not yet expanded
        self.visits = 0
        self.wins = 0
        self._ucb_c = ucb_c

    def add_child(self, combo: Combo | None, state: GameState) -> _Node:
        child = _Node(state, self.player_id, None, self._ucb_c)
        child.parent = self
        self.children.append((combo, child))
        return child

    def best_child(self) -> _Node:
        """Select child with highest UCB."""
        best = None
        best_ucb = -float('inf')
        log_visits = math.log(max(1, self.visits))
        for combo, child in self.children:
            if child.visits == 0:
                ucb = float('inf')  # visit unexplored children first
            else:
                exploit = child.wins / child.visits
                explore = self._ucb_c * math.sqrt(log_visits / child.visits)
                ucb = exploit + explore
            if ucb > best_ucb:
                best_ucb = ucb
                best = child
        return best

    def to_json(self) -> dict:
        """Serialize node for frontend tree visualization. Omits state for size."""
        win_rate = round(self.wins / self.visits, 3) if self.visits > 0 else 0
        return {
            "visits": self.visits,
            "wins": self.wins,
            "win_rate": win_rate,
            "children": [
                {
                    "action": {
                        "type": combo.combo_type.name if combo else "PASS",
                        "type_cn": _COMBO_TYPE_CN.get(combo.combo_type, combo.combo_type.name) if combo else "过牌",
                        "cards": [c.display for c in combo.cards] if combo else [],
                    },
                    "node": child.to_json(),
                }
                for combo, child in self.children
            ],
        }


# Canonical map lives in constants.COMBO_TYPE_CN.
from ..constants import COMBO_TYPE_CN as _COMBO_TYPE_CN



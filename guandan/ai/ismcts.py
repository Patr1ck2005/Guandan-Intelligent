"""IS-MCTS: Information Set Monte Carlo Tree Search (stage-2 rewrite).

Standard IS-MCTS (Cowling et al. 2012) adapted to 2v2 Guandan:
  * one determinization per iteration — opponent hands are sampled ONCE at
    the root and the whole select/expand/simulate descent uses that same
    deal (the old implementation re-sampled inside every rollout, which
    could deal a player cards they had already played);
  * action-keyed tree — nodes carry no GameState; win/visit statistics are
    shared across determinizations, so root visits ≈ iteration count;
  * lazy expansion — legal candidates are generated when a node is first
    visited, so the tree actually grows beyond the root (the previous
    implementation never populated `untried` and stayed 1-level);
  * team-perspective UCB — wins are stored from the root player's team;
    at nodes whose mover is on the opposing team the exploitation term
    flips (maximizing the opponent's value = minimizing ours). Teammates
    sit opposite, so the acting team of a child is the team of whoever
    moves NEXT, not simply the opposite of the parent's team;
  * branching_limit caps node width (blind-scored top-k, pass always
    kept) so deep search stays affordable;
  * optional rollout_depth cutoff with a rounds-based heuristic leaf
    value (the stage-4 value network plugs into the same slot);
  * node.to_json(max_depth) keeps the arena debug payload bounded.

Key parameters:
  max_iterations: max tree iterations
  time_limit_ms: hard wall-clock budget for the whole search
  ucb_c: exploration constant for UCB
  branching_limit: max actions expanded per node
  rollout_depth: playout tricks before heuristic cutoff (0 = play to end)
"""

from __future__ import annotations

import math
import random
import time
from typing import Dict, List, Optional, Tuple

from ..card import Card
from ..combo import Combo
from ..combo_finder import ComboFinder
from ..game_state import GameState
from ..rules import RulesEngine
from ..score import calculate_result
from ..table import TableState
from .player_view import PlayerView
from ..state_utils import (apply_play, clone_state, did_team_win,
                           next_active_player, start_new_trick)
from .sampler import Sampler, create_sampler
from ..logging import ai_log

_ACTION_PASS: tuple = ("PASS",)
_TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}


class ISMCTSDecider:
    """Information-set MCTS with per-iteration determinization.

    Composes: sampler + inner decider + enumerator + UCB search tree.
    """

    name = "IS-MCTS"
    description = ("信息集MC树搜索：每迭代一次确定性采样，多层UCB树，"
                   "对手节点按对手视角选择")

    def __init__(self, sampler: Sampler = None, inner=None, enumerator=None,
                 max_iterations: int = 500, time_limit_ms: int = 10000,
                 ucb_c: float = 1.4, branching_limit: int = 8,
                 rollout_depth: int = 0, use_value_net: bool = True,
                 config: dict = None):
        self.sampler = sampler or create_sampler("random")
        self.inner = inner
        self.enumerator = enumerator
        self.max_iterations = max(1, int(max_iterations))
        self.time_limit_ms = time_limit_ms
        self.ucb_c = ucb_c
        self.branching_limit = max(1, int(branching_limit))
        self.rollout_depth = max(0, int(rollout_depth))
        # Stage-4 slot: consult the numpy value network at rollout-cutoff
        # leaves when weights exist (data/models/value_net.npz); any absence
        # or failure silently degrades to the rounds heuristic.
        self.use_value_net = bool(use_value_net)
        self._config = config
        # Search-time stats (reset per analyze)
        self._max_depth_seen = 0
        self._determinizations = 0
        self._root_visits = 0
        self._root_player_id = 0
        self.root: Optional[_Node] = None

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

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

        is_lead = table.is_empty or table.last_played_player == pid
        table_combo = table.current_combo if not is_lead else None

        if self.enumerator:
            try:
                candidates = self.enumerator.enumerate(hand, view, is_lead,
                                                       table_combo, level)
            except TypeError:
                candidates = self.enumerator.enumerate(hand, None, is_lead,
                                                       table_combo, level)
        elif is_lead:
            from .agent import _generate_lead_candidates
            candidates = _generate_lead_candidates(finder, hand)
        else:
            from .agent import _enumerate_responses
            candidates = _enumerate_responses(hand, table_combo, finder,
                                              level)

        can_pass = table_combo is not None and table.last_played_player != pid
        my_team = _TEAMS[pid]
        self._root_player_id = pid

        # Pre-expand root children so every candidate shows up in the
        # result even with a tiny iteration budget. Root width is capped
        # by branching_limit (blind-scored top-k); pass is always kept.
        if len(candidates) > self.branching_limit:
            from .params import DEFAULT_PARAMS
            from .scorer import score_play
            scored = []
            for c in candidates:
                used = {x.id for x in c.cards}
                hand_after = tuple(x for x in hand if x.id not in used)
                s = score_play(c, hand, hand_after, table_combo, level,
                               DEFAULT_PARAMS)
                scored.append((s, c))
            scored.sort(key=lambda t: t[0], reverse=True)
            candidates = [c for _, c in scored[:self.branching_limit]]

        root = _Node(player_id=pid, team=my_team, ucb_c=self.ucb_c,
                     root_team=my_team)
        deadline = t_start + self.time_limit_ms / 1000.0
        root_state = clone_state(view._state)

        for c in candidates:
            # The acting team at the child = team of whoever moves next
            # after this play (turn order is determinization-independent).
            probe = clone_state(root_state)
            self._apply_action(probe, c)
            root.add_child(_action_key(c), c, team=_TEAMS[probe.current_player],
                           ucb_c=self.ucb_c, root_team=my_team)
        if can_pass:
            probe = clone_state(root_state)
            self._apply_action(probe, None)
            root.add_child(_ACTION_PASS, None,
                           team=_TEAMS[probe.current_player],
                           ucb_c=self.ucb_c, root_team=my_team)

        iterations = 0
        timed_out = False
        while iterations < self.max_iterations:
            if time.time() > deadline:
                timed_out = True
                break

            # One determinization per iteration — shared by the descent.
            det = self._determinize(view)
            self._determinizations += 1
            sim_state = clone_state(root_state)
            self._apply_determinization(sim_state, pid, det)

            # --- Select / Expand ---
            node = root
            state = sim_state
            depth = 0
            while True:
                depth += 1
                if depth > self._max_depth_seen:
                    self._max_depth_seen = depth
                available = self._legal_actions(state)
                available_keys = {a for a, _ in available}
                untried = [(a, combo) for a, combo in available
                           if a not in node.expanded_keys()]
                if untried:
                    action_key, combo = random.choice(untried)
                    # The acting team at the child = team of the NEXT
                    # player after applying the action (teammates sit
                    # opposite, so this is NOT just 1 - node.team).
                    self._apply_action(state, combo)
                    child = node.add_child(action_key, combo,
                                           team=_TEAMS[state.current_player],
                                           ucb_c=self.ucb_c,
                                           root_team=node.root_team)
                    node = child
                    break
                # Descend only through actions that are LEGAL in THIS
                # determinization (one determinization per iteration). If
                # none of the node's children are legal here, roll out
                # from the node itself.
                descendable = [(key, child) for key, child in node.children
                               if key in available_keys]
                if not descendable:
                    break
                best_child_node = None
                best_score = -float("inf")
                for key, child in descendable:
                    s = child.ucb_score(self.ucb_c,
                                        parent_visits=node.visits)
                    if s > best_score:
                        best_score = s
                        best_child_node = child
                node = best_child_node
                self._apply_action(state, node.action)

            won = self._rollout(state, my_team, deadline)
            self._backpropagate(node, won)

            iterations += 1

        elapsed = (time.time() - t_start) * 1000

        # Build results — robust child (most visits) wins.
        from .models.interface import AnalyzeResult, CandidateResult
        crs: List[CandidateResult] = []
        best_cr: Optional[CandidateResult] = None
        best_visits = -1
        for key, child in root.children:
            action = root.action_for(key)
            wr = child.wins / child.visits if child.visits > 0 else 0.0
            detail = {"visits": child.visits, "wins": round(child.wins, 3),
                      "ucb_c": self.ucb_c}
            if action is None:
                cr = CandidateResult(combo_type="PASS", cards=[], card_ids=[],
                                     win_rate=wr, score=wr,
                                     reasoning=f"IS-MCTS: {child.visits} visits",
                                     detail=detail)
            else:
                cr = CandidateResult(
                    combo_type=action.combo_type.name,
                    cards=[x.display for x in action.cards],
                    card_ids=[x.id for x in action.cards],
                    win_rate=wr, score=wr,
                    reasoning=f"IS-MCTS: {child.visits} visits",
                    detail=detail)
            crs.append(cr)
            if child.visits > best_visits:
                best_visits = child.visits
                best_cr = cr
        if best_cr is None and crs:
            best_cr = crs[0]
        crs.sort(key=lambda r: r.win_rate or 0, reverse=True)
        self.root = root          # arena_api debug hook: agent.root.to_json()
        self._root_visits = root.visits

        ai_log(pid, "decision_end", agent="IS-MCTS",
               candidates_scored=[{"type": c.combo_type, "cards": c.cards,
                                   "win_rate": round(c.win_rate or 0, 3)}
                                  for c in crs],
               choice=(best_cr.combo_type if best_cr else "PASS"),
               choice_win_rate=round(best_cr.win_rate or 0, 3) if best_cr else 0,
               elapsed_ms=round(elapsed, 1), timed_out=timed_out,
               iterations=iterations, max_depth=self._max_depth_seen)

        return AnalyzeResult(
            candidates=crs,
            choice=best_cr,
            pass_chosen=(best_cr is not None and best_cr.combo_type == "PASS"),
            metrics={"elapsed_ms": elapsed, "iterations": iterations,
                     "timed_out": timed_out,
                     "max_depth": self._max_depth_seen,
                     "determinizations": self._determinizations,
                     "branching_limit": self.branching_limit},
            model_name="IS-MCTS")

    # ------------------------------------------------------------------
    # Diagnostics for tests / frontend
    # ------------------------------------------------------------------

    def max_tree_depth(self) -> int:
        """Deepest select/expand descent seen in the last analyze."""
        return self._max_depth_seen

    def root_visits(self) -> int:
        """Root visit count of the last analyze (≈ iteration count)."""
        return self._root_visits

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _determinize(self, view: PlayerView) -> Dict[int, Tuple[Card, ...]]:
        """Sample one full deal of the unseen cards for this iteration.

        Returned as {player_id: hand} for the three opponents. Sampling is
        delegated to the configured sampler (seat-correct by contract).
        """
        return self.sampler.sample(view)

    def _apply_determinization(self, state: GameState, pid: int,
                               sampled: Dict[int, Tuple[Card, ...]]):
        state.hands = tuple(
            sampled.get(p, ()) if p != pid else h
            for p, h in enumerate(state.hands))

    def _legal_actions(self, state: GameState):
        """Legal (key, combo) actions for `state`'s current player, capped
        at branching_limit via the blind scorer (pass always kept)."""
        current = state.current_player
        hand = state.hands[current]
        level = state.level
        table = state.table
        is_lead = table.is_empty or table.last_played_player == current
        finder = ComboFinder(hand, level)
        if is_lead:
            from .agent import _generate_lead_candidates
            combos = _generate_lead_candidates(finder, hand)
        else:
            from .agent import _enumerate_responses
            combos = _enumerate_responses(hand, table.current_combo,
                                          finder, level)
        actions = [(_action_key(c), c) for c in combos]
        can_pass = (not is_lead) and table.last_played_player != current
        if can_pass:
            actions.append((_ACTION_PASS, None))
        if len(actions) > self.branching_limit:
            from .params import DEFAULT_PARAMS
            from .scorer import score_play
            scored = []
            for key, c in actions:
                if c is None:
                    scored.append((float("inf"), key, c))  # keep pass
                    continue
                used = {x.id for x in c.cards}
                hand_after = tuple(x for x in hand if x.id not in used)
                s = score_play(c, hand, hand_after,
                               None if is_lead else table.current_combo,
                               level, DEFAULT_PARAMS)
                scored.append((s, key, c))
            scored.sort(key=lambda t: t[0], reverse=True)
            actions = [(k, c) for _, k, c in scored[:self.branching_limit]]
        return actions

    def _apply_action(self, state: GameState, combo: Optional[Combo]):
        """Apply the chosen action for state.current_player, then advance."""
        current = state.current_player
        if combo is None:
            state.table.record_pass(current)
            state.current_player = (current + 1) % 4
        else:
            apply_play(state, current, combo)
        # Skip players who just finished so the descent never lands on an
        # empty-hand node.
        if state.current_player in state.finished_positions:
            state.current_player = next_active_player(
                state, state.current_player)
        # Close the trick when every other active player has passed.
        table = state.table
        if table.last_played_player >= 0:
            others = [p for p in state.active_players
                      if p != table.last_played_player]
            if table.pass_count >= len(others):
                leader = table.last_played_player
                state.current_player = leader
                start_new_trick(state)

    def _rollout(self, state: GameState, my_team: int,
                 deadline: float) -> bool:
        """Play out with the current determinization; True if root's team
        wins. ``deadline`` bounds the whole search (hard cap)."""
        for step in range(200):
            if len(state.finished_positions) >= 3:
                result = calculate_result(state.finished_positions)
                return result.winning_team == my_team
            if self.rollout_depth and step >= self.rollout_depth * 4:
                return self._leaf_value(state, my_team)
            if deadline is not None and time.time() > deadline:
                return did_team_win(state, my_team)

            table = state.table
            if table.last_played_player >= 0:
                others = [p for p in state.active_players
                          if p != table.last_played_player]
                if table.pass_count >= len(others):
                    state.current_player = table.last_played_player
                    start_new_trick(state)
                    continue

            current = next_active_player(state, state.current_player)
            state.current_player = current
            hand = state.hands[current]

            # Hard-stop before a (possibly slow) inner-agent call.
            if deadline is not None and time.time() > deadline:
                return did_team_win(state, my_team)

            sim_view = PlayerView(state, current)
            if self.inner:
                play_cards = self.inner.choose_play(sim_view)
            else:
                from .agent import BlindAgent
                play_cards = BlindAgent().choose_play(sim_view)

            rules = RulesEngine(state.level)
            result = rules.validate_play(
                cards=play_cards, hand=hand, table_state=state.table,
                player_id=current,
                finished_positions=state.finished_positions)
            if result.is_legal and play_cards:
                apply_play(state, current, result.resolved_combo)
            else:
                state.table.record_pass(current)
                state.current_player = (current + 1) % 4
        return did_team_win(state, my_team)

    @staticmethod
    def _heuristic_value(state: GameState, my_team: int) -> bool:
        """Rounds-based leaf value: the team with fewer estimated remaining
        rounds is ahead."""
        from .hand_eval import estimate_rounds
        my_rounds = sum(estimate_rounds(state.hands[p], state.level)
                        for p in range(4)
                        if p not in state.finished_positions
                        and _TEAMS[p] == my_team)
        opp_rounds = sum(estimate_rounds(state.hands[p], state.level)
                         for p in range(4)
                         if p not in state.finished_positions
                         and _TEAMS[p] != my_team)
        return opp_rounds > my_rounds

    def _leaf_value(self, state: GameState, my_team: int,
                    net_override=None) -> bool:
        """Stage-4 leaf slot: consult the value network when available,
        otherwise fall back to the rounds heuristic. The net's features are
        built from the ROOT player's perspective so `predict` directly
        answers "does the root team win this round?"."""
        net = net_override
        if net is None and self.use_value_net:
            from .models.nn_value import get_value_net
            net = get_value_net()
        if net is not None:
            try:
                root_pid = self._root_player_id
                feat = self._leaf_features(state, root_pid)
                p = net.predict(feat)
                if p is not None:
                    root_wins = p >= 0.5
                    return (root_wins if my_team == _TEAMS[root_pid]
                            else not root_wins)
            except Exception:
                pass  # any net failure degrades to the heuristic
        return self._heuristic_value(state, my_team)

    @staticmethod
    def _leaf_features(state: GameState, root_pid: int):
        from .models.nn_value import features_for
        return features_for(state, root_pid, state.level)

    @staticmethod
    def _backpropagate(node: "_Node", won: bool):
        """Propagate the root-team outcome up the path."""
        while node is not None:
            node.visits += 1
            if won:
                node.wins += 1
            node = node.parent


# ==================================================================
# Tree node
# ==================================================================

def _action_key(combo: Optional[Combo]) -> tuple:
    if combo is None:
        return _ACTION_PASS
    return (combo.combo_type.name, int(combo.main_rank), combo.length,
            tuple(sorted(c.id for c in combo.cards)))


class _Node:
    """Action-keyed search node; stats aggregate across determinizations."""

    __slots__ = ("player_id", "team", "root_team", "ucb_c", "parent",
                 "children", "actions", "visits", "wins", "action")

    def __init__(self, player_id: int, team: int, ucb_c: float,
                 parent: "_Node" = None, action=None, root_team: int = 0):
        self.player_id = player_id
        self.team = team
        self.root_team = root_team
        self.ucb_c = ucb_c
        self.parent = parent
        self.action = action          # the action that LED here (None at root)
        self.children: List[Tuple[tuple, "_Node"]] = []
        self.actions: Dict[tuple, object] = {}   # key → Combo or None
        self.visits = 0
        self.wins = 0.0

    def expanded_keys(self) -> set:
        return {key for key, _ in self.children}

    def add_child(self, key: tuple, action, team: int,
                  ucb_c: float, root_team: int) -> "_Node":
        child = _Node(player_id=-1, team=team, ucb_c=ucb_c,
                      parent=self, action=action, root_team=root_team)
        self.children.append((key, child))
        self.actions[key] = action
        return child

    def action_for(self, key: tuple):
        return self.actions.get(key)

    def ucb_score(self, ucb_c: float, parent_visits: int = None) -> float:
        """UCB value from THIS node's mover's-team perspective (root-team
        wins stored; sign flips at opponent-team nodes)."""
        if self.visits == 0:
            return float("inf")
        exploit = self.wins / self.visits
        if self.team != self.root_team:
            exploit = 1.0 - exploit
        n = parent_visits if parent_visits is not None else self.visits
        if n > 1:
            return exploit + ucb_c * math.sqrt(math.log(n) / self.visits)
        return exploit

    def best_child(self) -> "_Node":
        """Highest-UCB child."""
        best = None
        best_score = -float("inf")
        for key, child in self.children:
            s = child.ucb_score(self.ucb_c, parent_visits=self.visits)
            if s > best_score:
                best_score = s
                best = child
        return best

    def to_json(self, max_depth: int = 8, _depth: int = 0) -> dict:
        """Serialize for the frontend tree visualization. Omits states;
        ``max_depth`` caps payload size once the tree grows for real."""
        win_rate = round(self.wins / self.visits, 3) if self.visits > 0 else 0
        out = {
            "visits": self.visits,
            "wins": self.wins,
            "win_rate": win_rate,
        }
        if _depth >= max_depth:
            out["truncated"] = True
            return out
        out["children"] = [
            {
                "action": {
                    "type": combo.combo_type.name if combo else "PASS",
                    "type_cn": (_COMBO_TYPE_CN.get(combo.combo_type,
                                                   combo.combo_type.name)
                                if combo else "过牌"),
                    "cards": [c.display for c in combo.cards] if combo else [],
                },
                "node": child.to_json(max_depth, _depth + 1),
            }
            for key, child in self.children
        ]
        return out


# Canonical map lives in constants.COMBO_TYPE_CN.
from ..constants import COMBO_TYPE_CN as _COMBO_TYPE_CN  # noqa: E402

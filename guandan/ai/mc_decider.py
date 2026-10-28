"""MC Decider — samples opponent hands, simulates with an inner decider, picks best."""

from __future__ import annotations

import time
from typing import List, Optional, Tuple

from ..card import Card
from ..combo import Combo
from ..combo_finder import ComboFinder
from ..combo_compare import can_beat
from ..game_state import GameState
from ..rules import RulesEngine
from ..table import TableState
from ..score import calculate_result
from .player_view import PlayerView, ResearchView
from ..state_utils import clone_state, apply_play, did_team_win
from .sampler import Sampler, create_sampler
from .sim_core import deal_unseen, playout, graded_reward, round_reward
from ..logging import ai_log


class MCDecider:
    """Monte Carlo decision maker: sample + simulate + vote.

    Composes:
      sampler: generates opponent hands from unseen pool
      inner:   the decider used inside each simulation (must have choose_play(view))
    """

    name = "MCDecider"
    description = "MC决策器：采样 unseen → 内层决策器模拟 → 胜率投票"

    def __init__(self, sampler: Sampler = None, inner=None,
                 enumerator=None,
                 num_samples: int = 128, time_limit_ms: int = 10000,
                 crn_enabled: bool = True, two_stage: bool = False,
                 refine_top_k: int = 8, selector: str = "uniform",
                 reward: str = "binary", fusion_depth: int = 0,
                 exact_below_cards: int = 0, exact_time_limit_ms: int = 2000,
                 config: dict = None):
        self.sampler = sampler or create_sampler("random")
        self.inner = inner
        self.enumerator = enumerator
        self.num_samples = num_samples
        self.time_limit_ms = time_limit_ms
        # Common Random Numbers (stage 2): one determinization pool is built
        # per decision and EVERY candidate is evaluated against the same
        # pool — a paired comparison that kills cross-candidate sampling
        # noise. two_stage screens all candidates on a quarter pool first
        # and refines only the top refine_top_k on the full pool.
        self.crn_enabled = bool(crn_enabled)
        self.two_stage = bool(two_stage)
        self.refine_top_k = max(1, int(refine_top_k))
        # Candidate-selection policy on the shared pool:
        #   "uniform"            — equal samples per candidate (historic
        #                          behavior, kept as the default)
        #   "sequential_halving" — BAI allocation: eliminate the worse half
        #                          each round, spend the rest on contenders
        #                          (same total compute; see ai/selectors.py)
        self.selector = str(selector or "uniform")
        # Reward the simulations optimize:
        #   "binary" — P(win the round) (historic behavior, default)
        #   "graded" — expected level swing (+/-level_change/3), i.e. the
        #              game's actual payoff; a round pays 1, 2 or 3 levels,
        #              so binary throws away a 3x spread. Both modes still
        #              report win_rate as a probability (see _eval).
        self.reward = str(reward or "binary")
        self._reward_fn = graded_reward if self.reward == "graded" else None
        # EPIMC-lite: plies of the rollout that must use the public-info
        # (blind) policy before the informed policy takes over. 0 = the
        # historic behavior. See _run_one_simulation for the rationale.
        self.fusion_depth = max(0, int(fusion_depth or 0))
        # Exact-leaf threshold: when the remaining cards of the determinized
        # state fit, value it by minimax instead of a rollout. 0 = off (the
        # historic, rollout-only behavior). See _run_one_simulation.
        self.exact_below_cards = max(0, int(exact_below_cards or 0))
        self._exact_ms = max(1, int(exact_time_limit_ms or 2000))
        self._config = config
        # Level-keyed RulesEngine cache: the rollout validates one play per
        # step and a game's level never changes mid-simulation (profiling:
        # 2.9M constructions per game were pure waste; validation itself is
        # only ~2% of runtime but the cache is free).
        self._rules_cache: dict = {}

    def choose_play(self, view: PlayerView):
        """Main entry point. Returns list[Card] like BaseAgent."""
        result = self.analyze(view)
        if result.choice and result.choice.combo_type != "PASS":
            card_ids = set(result.choice.card_ids)
            return [c for c in view.my_hand if c.id in card_ids]
        return []

    def analyze(self, view: PlayerView):
        t_start = time.time()
        pid = view.player_id
        table = view.table
        level = view.level
        hand = view.my_hand
        finder = ComboFinder(hand, level)

        ai_log(pid, "decision_start", agent="MCDecider",
               hand_size=len(hand), samples=self.num_samples)

        # Generate candidates via pluggable enumerator
        is_lead = table.is_empty or table.last_played_player == pid
        table_combo = table.current_combo if not is_lead else None
        if self.enumerator:
            try:
                candidates = self.enumerator.enumerate(hand, view, is_lead, table_combo, level)
            except TypeError:
                # Older enumerator that doesn't accept 'view'
                candidates = self.enumerator.enumerate(hand, None, is_lead, table_combo, level)
        elif is_lead:
            from .agent import _generate_lead_candidates
            # The MC path takes the lead-space width from the inner policy's
            # weights when it has them; otherwise the historic narrow table.
            _ls = 0
            for _obj in (getattr(self, "inner", None),):
                _w = getattr(_obj, "_w", None) or getattr(_obj, "weights", None)
                if _w is not None:
                    _ls = int(getattr(_w, "lead_space", 0) or 0)
            candidates = _generate_lead_candidates(finder, hand, _ls)
        else:
            from .agent import _enumerate_responses
            candidates = _enumerate_responses(hand, table_combo, finder, level)

        can_pass = table_combo is not None and table.last_played_player != pid

        all_candidates = list(candidates)
        if can_pass:
            all_candidates.append(None)  # pass

        results = []  # list of (combo, wr, sims, wins, phase)
        timed_out = False
        deadline = t_start + self.time_limit_ms / 1000  # HARD cap on the decision

        pool = (self._build_determinization_pool(view)
                if self.crn_enabled else None)

        def _eval(candidate, samples_pool, phase: str):
            """Evaluate one candidate against a (shared) sample pool.

            Returns (rank_metric, win_rate, sims, wins, phase). The two
            metrics are separated on purpose:
              * ``win_rate`` is ALWAYS P(win the round) — a probability;
              * ``rank_metric`` is what the decider ranks by: the same
                probability in "binary" mode (historic behavior), or the
                expected level swing in "graded" mode.

            With ``samples_pool=None`` (legacy path) each simulation draws a
            fresh determinization, matching the pre-CRN behavior.
            """
            total = 0.0
            wins = 0
            sims = 0
            if samples_pool is not None:
                for sampled in samples_pool:
                    if time.time() > deadline:
                        break
                    r = self._run_one_simulation(view, candidate, deadline,
                                                 sampled=sampled)
                    total += r
                    wins += 1 if r > 0 else 0
                    sims += 1
            else:
                for _ in range(self.num_samples):
                    if time.time() > deadline:
                        break
                    r = self._run_one_simulation(view, candidate, deadline)
                    total += r
                    wins += 1 if r > 0 else 0
                    sims += 1
            win_rate = wins / sims if sims > 0 else 0.0
            if self.reward == "graded":
                return (total / sims if sims > 0 else 0.0), win_rate, sims, wins, phase
            return win_rate, win_rate, sims, wins, phase

        if self.selector == "sequential_halving" and pool is not None:
            results = self._eval_sequential_halving(view, all_candidates,
                                                    pool, deadline)
            timed_out = bool(getattr(self, "_last_sh_exhausted", False))
        elif self.two_stage and pool is not None:
            # Screen every candidate on a coarse pool, refine only top-k.
            coarse_n = max(1, self.num_samples // 4)
            coarse_pool = pool[:coarse_n]
            screened = []
            for candidate in all_candidates:
                if time.time() > deadline:
                    timed_out = True
                    break
                rank, wr, sims, wins, _ = _eval(candidate, coarse_pool, "screen")
                screened.append((rank, candidate, wr, sims, wins))
            order = sorted(screened, key=lambda t: t[0], reverse=True)
            shortlist = {id(c) for _, c, _, _, _ in order[:self.refine_top_k]}
            for rank, candidate, wr, sims, wins in screened:
                if id(candidate) in shortlist:
                    rank, wr, sims, wins, phase = _eval(candidate, pool, "refine")
                else:
                    phase = "screen"
                results.append((candidate, rank, wr, sims, wins, phase))
        else:
            for candidate in all_candidates:
                if time.time() > deadline:
                    timed_out = True
                    break
                rank, wr, sims, wins, phase = _eval(candidate, pool, "full")
                results.append((candidate, rank, wr, sims, wins, phase))

        if not results:
            # The budget can be exhausted before a single candidate is
            # evaluated (a 50 ms cap, or one slow first simulation). This
            # used to crash with IndexError on a 2-tuple placeholder, i.e.
            # the decider failed exactly when it was most time-pressured.
            # Degrade instead: ask the inner policy, accept its answer only
            # if it is one of the legal candidates, else take the first
            # enumerated candidate (all are legal by construction; PASS is
            # only in the list when passing is allowed).
            timed_out = True
            fallback = self._fallback_play(view, all_candidates)
            results.append((fallback, 0.0, 0.0, 0, 0, "fallback"))
        best = max(results, key=lambda r: r[1])
        best_wr = best[2]
        elapsed = (time.time() - t_start) * 1000

        # Build AnalyzeResult
        from .models.interface import AnalyzeResult, CandidateResult
        crs = []
        sim_agent_name = getattr(self.inner, 'name', 'Blind') if self.inner else 'Blind'
        for c, rank, wr, sims, wins, phase in results:
            detail = {"samples": sims, "wins": wins, "sim_agent": sim_agent_name,
                      "phase": phase, "crn": self.crn_enabled,
                      "reward": self.reward,
                      "rank_metric": rank}
            if c is None:
                crs.append(CandidateResult(
                    combo_type="PASS", cards=[], card_ids=[],
                    win_rate=wr, score=rank, detail=detail))
            else:
                crs.append(CandidateResult(
                    combo_type=c.combo_type.name,
                    cards=[x.display for x in c.cards],
                    card_ids=[x.id for x in c.cards],
                    win_rate=wr, score=rank, detail=detail))

        crs.sort(key=lambda r: r.win_rate or 0, reverse=True)
        best_cr = crs[0] if crs else None

        ai_log(pid, "decision_end", agent="MCDecider",
               candidates_scored=[{
                   "type": c.combo_type,
                   "cards": c.cards,
                   "win_rate": round(c.win_rate or 0, 3),
               } for c in crs],
               choice=(best[0].combo_type.name if best[0] else "PASS"),
               choice_cards=[x.display for x in best[0].cards] if best[0] else [],
               choice_win_rate=round(best_wr, 3),
               elapsed_ms=round(elapsed, 1),
               timed_out=timed_out)

        return AnalyzeResult(
            candidates=crs, choice=best_cr,
            pass_chosen=(best[0] is None),
            metrics={"elapsed_ms": elapsed, "timed_out": timed_out,
                     "crn": self.crn_enabled, "two_stage": self.two_stage},
            model_name="MCDecider")

    def _eval_sequential_halving(self, view: PlayerView, candidates: list,
                                 pool: list, deadline: float) -> list:
        """Allocate the shared determinization pool by Sequential Halving.

        Equal total compute to the uniform path (pool x candidates sims):
        the difference is that the clearly losing half is eliminated each
        round and the remaining budget goes to the contenders. Because the
        first round samples EVERY candidate at least once, a deadline hit
        mid-run still leaves every candidate scored (unlike the uniform
        path, which simply stops and drops the unevaluated tail).

        Returns the same (candidate, win_rate, sims, wins, phase) tuples
        the uniform path produces, so the rest of analyze() is unchanged.
        """
        from .selectors import sequential_halving
        n_pool = max(1, len(pool))
        state = {"exhausted": False}

        def _score(cand, idx):
            if time.time() > deadline:
                state["exhausted"] = True
                return 0.0
            return self._run_one_simulation(view, cand, deadline,
                                            sampled=pool[idx % n_pool])

        budget = n_pool * max(1, len(candidates))
        _best, stats = sequential_halving(candidates, _score, budget)
        self._last_sh_stats = stats
        self._last_sh_exhausted = state["exhausted"]

        results = []
        for c in candidates:
            rank = stats["means"].get(c)
            n = stats["counts"].get(c, 0)
            if rank is None or n == 0:
                continue
            results.append((c, float(rank), float(rank), n, 0, "sh"))
        return results

    def _build_determinization_pool(self, view: PlayerView,
                                    n: int = None) -> list:
        """Sample the CRN pool once per decision: n determinization sets,
        each covering exactly the three opponent seats."""
        n = self.num_samples if n is None else n
        return [self.sampler.sample(view) for _ in range(n)]

    def _run_one_simulation(self, view: PlayerView, my_play: Combo,
                            deadline: float | None = None,
                            sampled: dict = None,
                            reward_fn=None) -> float:
        """Run one simulation. Returns the reward for my team.

        With the default binary reward that is 1.0/0.0 (so truthiness is
        preserved for every existing caller); in "graded" mode it is the
        level swing in [-1, 1]. ``reward_fn`` overrides the instance mode.

        ``deadline`` is a monotonic wall-clock cap (from the decision start);
        if exceeded mid-simulation the sim stops early and reports the current
        state, so ``time_limit_ms`` is a HARD bound on each MC decision.
        ``sampled`` is a precomputed determinization (CRN pool entry); when
        None, fresh hands are sampled per simulation (legacy behavior).

        The rollout itself is the canonical sim_core.playout — check order
        (deadline → terminal → leaf → trick_end) preserves the pre-refactor
        semantics exactly.
        """
        pid = view.player_id
        my_team = {0: 0, 1: 1, 2: 0, 3: 1}[pid]
        rf = reward_fn or self._reward_fn

        # Clone state
        sim_state = view.simulation_state()

        # Apply my play — None means PASS (stage 2: pass is a real
        # candidate with a simulated win rate, not a constant 0).
        if my_play is None:
            sim_state.table.record_pass(pid)
            sim_state.current_player = (pid + 1) % 4
        else:
            apply_play(sim_state, pid, my_play)

        if len(sim_state.finished_positions) >= 3:
            return (rf or round_reward)(sim_state, my_team)

        # Deal unseen cards — precomputed (CRN) or fresh per simulation.
        if sampled is None:
            sampled = self.sampler.sample(view)
        deal_unseen(sim_state, pid, sampled)

        # Exact leaf: after our play and the determinization the position is
        # a PERFECT-INFORMATION state, so when it is small enough it can be
        # valued by minimax instead of a greedy rollout. This is a compute
        # threshold, not a game-phase switch: the SAME estimator is used for
        # every candidate of a given decision (they share the state size), so
        # no ordinal value is ever ranked against a probability.
        # Motivation: the endgame benchmark showed MC's rollout value is
        # essentially uninformative about optimal play (RESEARCH_NOTES 5.5).
        if self.exact_below_cards > 0:
            from .models.endgame_solver import exact_value
            v = exact_value(sim_state, (pid + 1) % 4, my_team,
                            time_limit_ms=self._exact_ms,
                            max_cards=self.exact_below_cards)
            if v is not None:
                return 1.0 if v > 0 else 0.0

        # EPIMC-lite (arXiv 2408.02380): the rollout policy is the source of
        # strategy fusion — an informed policy plays as if it knew every
        # hand, so the determinized value drifts from the information-set
        # value. With fusion_depth=k>0 the first k plies of the rollout use
        # the PUBLIC-INFORMATION (blind) policy and only then switch to the
        # informed one, which delays the perfect-information evaluation.
        # k=0 keeps the historic behavior exactly.
        fusion_depth = max(0, int(getattr(self, "fusion_depth", 0)))

        if fusion_depth > 0:
            from .agent import BlindAgent
            blind_policy = BlindAgent()
            counter = {"n": 0}

            def _policy(st, actor):
                counter["n"] += 1
                if counter["n"] <= fusion_depth:
                    return blind_policy.choose_play(PlayerView(st, actor))
                if self.inner:
                    return self.inner.choose_play(ResearchView(st, actor))
                return blind_policy.choose_play(PlayerView(st, actor))
        else:
            def _policy(st, actor):
                if self.inner:
                    return self.inner.choose_play(ResearchView(st, actor))
                from .agent import BlindAgent
                return BlindAgent().choose_play(PlayerView(st, actor))

        return playout(sim_state, _policy, my_team, deadline=deadline,
                       rules_for=self._rules_for, reward_fn=rf)

    def _rules_for(self, level: int) -> RulesEngine:
        """Per-level RulesEngine cache (rules are stateless validators)."""
        rules = self._rules_cache.get(level)
        if rules is None:
            rules = RulesEngine(level)
            self._rules_cache[level] = rules
        return rules

    def _fallback_play(self, view: PlayerView, all_candidates: list):
        """A legal choice of last resort, used only when the budget ran out
        before any candidate could be scored.

        Asking the inner policy first keeps the move sane (it is the same
        policy the rollouts use); its answer is accepted only when it maps to
        one of the candidates the enumerator already produced, so this can
        never introduce an engine-illegal play. Returning None means PASS,
        which is only in ``all_candidates`` when passing is legal — if the
        list is empty entirely, None is still the best available answer and
        the engine will coerce it (it cannot be a legal lead, but that state
        means the enumerator found no move at all).
        """
        if self.inner is not None:
            try:
                cards = self.inner.choose_play(view) or []
                want = {c.id for c in cards}
                if not cards:
                    if None in all_candidates:
                        return None
                else:
                    for c in all_candidates:
                        if c is not None and {x.id for x in c.cards} == want:
                            return c
            except Exception:       # a fallback must never raise
                pass
        for c in all_candidates:
            if c is not None:
                return c
        return None

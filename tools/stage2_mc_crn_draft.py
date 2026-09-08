"""STAGING COPY — MC CRN + two-stage (stage 2). Do not import; merged into
guandan/ai/mc_decider.py after the stage-0 baseline finishes.

Changes vs the current implementation:
  * Common Random Numbers: the determinization pool is built ONCE per
    decision and every candidate is evaluated against the SAME pool —
    paired comparison kills the cross-candidate sampling noise;
  * two_stage: a coarse screen (num_samples//4) ranks all candidates, only
    the top `refine_top_k` are evaluated on the full pool;
  * PASS becomes a real simulated candidate instead of a constant 0.0;
  * _run_one_simulation accepts a precomputed determinization.
"""

from __future__ import annotations

import time

from .player_view import PlayerView


def _build_determinization_pool(self, view: PlayerView,
                                n: int = None) -> list:
    """Sample n determinization sets once for this decision (CRN pool)."""
    n = self.num_samples if n is None else n
    return [self.sampler.sample(view) for _ in range(n)]


def _eval_candidate(self, view: PlayerView, candidate, pool, deadline,
                    phase: str):
    """Evaluate one candidate against the CRN pool. Returns (wins, sims)."""
    wins = 0
    sims = 0
    for sampled in pool:
        if deadline is not None and time.time() > deadline:
            break
        if self._run_one_simulation(view, candidate, deadline,
                                    sampled=sampled):
            wins += 1
        sims += 1
    return wins, sims, phase


def analyze(view: PlayerView):
    """CRN/two-stage variant of MCDecider.analyze (body replaces the old
    candidate loop; enumeration/result-assembly code unchanged)."""
    # ... existing preamble (candidates, all_candidates, deadline) ...

    pool = (self._build_determinization_pool(view)
            if getattr(self, "crn_enabled", True) else None)

    if getattr(self, "two_stage", False) and pool is not None:
        coarse_n = max(1, self.num_samples // 4)
        coarse_pool = pool[:coarse_n]
        screened = []
        for candidate in all_candidates:
            if time.time() > deadline:
                break
            wins, sims, _ = self._eval_candidate(view, candidate,
                                                 coarse_pool, deadline,
                                                 "screen")
            wr = wins / sims if sims else 0.0
            screened.append((wr, candidate, wins, sims))
        screened.sort(key=lambda t: t[0], reverse=True)
        shortlist = [c for _, c, _, _ in
                     screened[:max(1, getattr(self, "refine_top_k", 8))]]
        results = []
        for candidate in all_candidates:
            if candidate in shortlist:
                wins, sims, phase = self._eval_candidate(
                    view, candidate, pool, deadline, "refine")
            else:
                wins, sims, phase = self._eval_candidate(
                    view, candidate, coarse_pool, deadline, "screen")
            wr = wins / sims if sims else 0.0
            results.append((candidate, wr, sims, wins, phase))
    else:
        results = []
        for candidate in all_candidates:
            if pool is not None:
                wins, sims, phase = self._eval_candidate(
                    view, candidate, pool, deadline, "full")
            else:
                # Legacy path: fresh sampling per simulation.
                wins = sims = 0
                for _ in range(self.num_samples):
                    if time.time() > deadline:
                        break
                    if self._run_one_simulation(view, candidate, deadline):
                        wins += 1
                    sims += 1
                phase = "full"
            wr = wins / sims if sims else 0.0
            results.append((candidate, wr, sims, wins, phase))

    # ... existing result assembly, with detail gaining
    # {"phase": phase, "crn": bool(self.crn_enabled)} ...

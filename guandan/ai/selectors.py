"""Candidate-selection policies for fixed-budget Monte-Carlo decisions.

Why not plain UCB: our setting is *best-arm identification* (BAI) — the
budget is fixed per decision, we only care which candidate wins, and the
candidate list is finite and fully enumerated. UCB1's guarantee is
anytime regret, which pays for exploring arms that cannot win. Sequential
Halving allocates the budget geometrically to the surviving contenders
and has public evidence of beating UCT in this regime (SHOT, Cazenave;
Anytime Sequential Halving in MCTS, arXiv 2411.07171).

Design note specific to this project: `evaluate(candidate, sample_index)`
receives a SHARED sample index, so every surviving arm is scored on the
same determinization within a round (common random numbers). That keeps
the paired comparison the mc_decider already relies on, at no extra cost.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Sequence, Tuple

Evaluate = Callable[[object, int], float]


def sequential_halving(candidates: Sequence, evaluate: Evaluate,
                       budget: int) -> Tuple[object, Dict]:
    """Sequential Halving over a fixed simulation budget.

    ``evaluate(candidate, sample_index) -> float`` returns one sample
    (0/1 for win/loss, or any real reward). Sample indices are allocated
    left to right and are shared across arms within a round, so passing
    the same index to two candidates scores them on the same
    determinization.

    Returns (best_candidate, stats) where stats = {
        "rounds", "samples_used", "means": {candidate: mean},
        "counts": {candidate: n}, "history": [...]}.

    Budget guarantee: ``samples_used <= max(budget, n * rounds)`` where
    ``rounds = ceil(log2(n))`` — the floor exists so every arm gets at
    least one sample, which can exceed a pathologically small budget.
    """
    cands = list(candidates)
    if not cands:
        raise ValueError("no candidates")
    if len(cands) == 1:
        return cands[0], {"rounds": 0, "samples_used": 0,
                          "means": {cands[0]: None}, "counts": {cands[0]: 0},
                          "history": []}

    budget = max(int(budget), 1)
    n_rounds = max(1, math.ceil(math.log2(len(cands))))
    per_round = max(1, budget // n_rounds)

    wins: Dict[object, float] = {c: 0.0 for c in cands}
    counts: Dict[object, int] = {c: 0 for c in cands}
    next_index = 0
    survivors = cands
    history: List[dict] = []

    for r in range(n_rounds):
        if len(survivors) == 1:
            break
        per_arm = max(1, per_round // len(survivors))
        # Shared index stream: all survivors see determinizations
        # [next_index, next_index + per_arm).
        for offset in range(per_arm):
            idx = next_index + offset
            for c in survivors:
                wins[c] += evaluate(c, idx)
                counts[c] += 1
        next_index += per_arm
        ranked = sorted(survivors,
                        key=lambda c: (wins[c] / counts[c] if counts[c] else 0.0),
                        reverse=True)
        keep = max(1, math.ceil(len(ranked) / 2))
        history.append({
            "round": r,
            "survivors_in": len(survivors),
            "samples_per_arm": per_arm,
            "means": {c: (wins[c] / counts[c] if counts[c] else 0.0)
                      for c in survivors},
            "kept": ranked[:keep],
        })
        survivors = ranked[:keep]

    best = max(survivors, key=lambda c: (wins[c] / counts[c] if counts[c] else 0.0))
    stats = {
        "rounds": len(history),
        "samples_used": sum(counts.values()),
        "means": {c: (wins[c] / counts[c] if counts[c] else None) for c in cands},
        "counts": dict(counts),
        "history": history,
    }
    return best, stats


def uniform_allocation(candidates: Sequence, evaluate: Evaluate,
                       budget: int) -> Tuple[object, Dict]:
    """Baseline: every candidate gets the same number of samples (what the
    mc_decider does today), samples shared across candidates per index."""
    cands = list(candidates)
    if not cands:
        raise ValueError("no candidates")
    per_arm = max(1, int(budget) // len(cands))
    wins = {c: 0.0 for c in cands}
    for idx in range(per_arm):
        for c in cands:
            wins[c] += evaluate(c, idx)
    means = {c: wins[c] / per_arm for c in cands}
    best = max(cands, key=lambda c: means[c])
    return best, {"rounds": 1, "samples_used": per_arm * len(cands),
                  "means": means, "counts": {c: per_arm for c in cands},
                  "history": []}

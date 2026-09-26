"""Tests for the candidate-selection policies (ai/selectors.py).

The point of these tests is to validate the ALGORITHM, not the plumbing:
on synthetic arms with known success probabilities, Sequential Halving
must identify the best arm at least as often as uniform allocation under
the same budget, and it must keep the shared-sample (paired) property the
mc_decider relies on.
"""

from __future__ import annotations

import random

import pytest

from guandan.ai.selectors import sequential_halving, uniform_allocation


def _bernoulli_evaluator(means, seed=0):
    """Deterministic evaluator: the sample for (arm, index) is a pure
    function of (seed, arm, index), so both policies see IDENTICAL samples
    for the same budget — a paired comparison."""
    def evaluate(arm, index):
        r = random.Random((seed * 1000003 + arm * 7919 + index) & 0x7FFFFFFF)
        return 1.0 if r.random() < means[arm] else 0.0
    return evaluate


def test_sequential_halving_beats_or_matches_uniform_at_equal_budget():
    """8 arms, one clearly best; SH should win the BAI contest."""
    means = [0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 0.55, 0.85]
    arms = list(range(len(means)))
    budget = 96
    trials = 300
    sh_hits = uni_hits = 0
    for t in range(trials):
        ev = _bernoulli_evaluator(means, seed=t)
        best_sh, _ = sequential_halving(arms, ev, budget)
        best_uni, _ = uniform_allocation(arms, ev, budget)
        sh_hits += (best_sh == 7)
        uni_hits += (best_uni == 7)
    assert sh_hits >= uni_hits, (sh_hits, uni_hits)
    # Sanity: both must be far better than chance (1/8 = 0.125).
    assert sh_hits / trials > 0.5, sh_hits / trials


def test_sequential_halving_shares_sample_indices_within_a_round():
    """Every surviving arm must be scored on the same determinization
    inside a round (the paired/CRN property)."""
    calls = []

    def evaluate(arm, index):
        calls.append((arm, index))
        return 1.0 if arm == 0 else 0.0

    sequential_halving(list(range(4)), evaluate, budget=64)
    # Group the calls of the first round: 2 samples per arm x 4 arms,
    # each index used by all four arms.
    first_round = calls[:8]
    by_index = {}
    for arm, idx in first_round:
        by_index.setdefault(idx, set()).add(arm)
    assert len(by_index) == 2
    for idx, arms in by_index.items():
        assert arms == {0, 1, 2, 3}, (idx, arms)


def test_sequential_halving_budget_is_respected():
    """Guarantee: samples_used <= max(budget, n * rounds) — the floor is
    one sample per arm per round, which can exceed a tiny budget."""
    import math
    arms = list(range(8))
    n_rounds = math.ceil(math.log2(len(arms)))
    for budget in (16, 64, 128, 512):
        _, stats = sequential_halving(
            arms, lambda a, i: 1.0 if a == 3 else 0.0, budget)
        assert stats["samples_used"] <= max(budget, len(arms) * n_rounds), \
            (budget, stats["samples_used"])
        # For budgets that can afford one sample per arm per round, the
        # budget is respected exactly.
        if budget >= len(arms) * n_rounds:
            assert stats["samples_used"] <= budget


def test_sequential_halving_single_candidate_and_tiny_budget():
    best, stats = sequential_halving([7], lambda a, i: 1.0, 64)
    assert best == 7 and stats["samples_used"] == 0

    arms = [0, 1, 2]
    _, stats = sequential_halving(
        arms, _bernoulli_evaluator([0.1, 0.9, 0.2]), budget=2)
    assert stats["samples_used"] >= len(arms)  # every arm gets >= 1 sample


def test_both_policies_agree_on_a_dominant_arm():
    means = [0.2, 0.95, 0.2, 0.2]
    arms = list(range(4))
    ev = _bernoulli_evaluator(means, seed=12345)
    best_sh, stats = sequential_halving(arms, ev, 128)
    best_uni, _ = uniform_allocation(arms, ev, 128)
    assert best_sh == 1 == best_uni
    assert stats["means"][1] > stats["means"][0]


def test_uniform_allocation_matches_current_mc_semantics():
    """Uniform allocation is the current mc_decider behaviour: equal
    samples per candidate, shared determinization per index."""
    calls = []

    def evaluate(arm, index):
        calls.append((arm, index))
        return 1.0

    best, stats = uniform_allocation([0, 1, 2], evaluate, budget=30)
    assert best == 0                      # all tied -> first wins
    assert stats["counts"] == {0: 10, 1: 10, 2: 10}
    assert stats["samples_used"] == 30
    assert all(c == 10 for c in stats["counts"].values())


def test_sequential_halving_is_deterministic_given_the_evaluator():
    means = [0.4, 0.6, 0.5, 0.7]
    arms = list(range(4))
    a, sa = sequential_halving(arms, _bernoulli_evaluator(means, seed=9), 64)
    b, sb = sequential_halving(arms, _bernoulli_evaluator(means, seed=9), 64)
    assert a == b and sa["means"] == sb["means"]


def test_sequential_halving_rejects_empty_candidates():
    with pytest.raises(ValueError):
        sequential_halving([], lambda a, i: 0.0, 10)

"""Archived research modules — NOT part of the runtime path.

Contents:
  nn_value.py — numpy value network for the ISMCTS rollout-cutoff leaf
  (stage 4/5). Measured NEGATIVE result: at depth 2 the calibrated net
  (83.6% holdout, healthy per-slice calibration) lost to the heuristic
  rounds-based leaf — 12-8 vs 3-17 against blind on identical seeds — and
  binary thresholding of its outputs collapsed the UCB signal
  (wr=0.000 with the early net, wr=1.000 with the calibrated one).

Kept for future work: candidate-aware features, training states drawn
from the rollout policy itself, deeper cutoffs. The data pipeline and
trainer live in tools/research/ (stage4_build_dataset, stage5_train).
"""

from __future__ import annotations

__all__ = ["nn_value"]

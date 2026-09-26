"""Stage-5 trainer — fit value net v2 with honest holdout + slice report.

Improvements over stage4_train:
  * explicit 85/15 holdout split (fit's internal split only tracks the
    training part, so stage-4's "holdout accuracy" was partially in-sample);
  * slice report on the held-out part: accuracy AND calibration
    (mean predicted p vs actual win rate) by own-hand-size bucket and by
    lead/follow — the direct test for the shallow-position distortion
    (stage-4 symptom: predictions collapsed to ~0 → wr=0.000).

Usage:
    python tools/stage5_train.py [dataset_path] [epochs]

Defaults: data/models/value_dataset_v2.npz, 80 epochs.
Writes data/models/value_net.npz (picked up by ismcts when
rollout_depth > 0 and use_value_net is on).
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import numpy as np

from guandan.ai.research.nn_value import (FEATURE_DIM, WEIGHTS_PATH,
                                        ValueNetwork)


def _slice_report(net: ValueNetwork, X: np.ndarray, y: np.ndarray) -> str:
    p = net.predict_batch(X)
    pred = p >= 0.5
    own = np.round(X[:, 39] * 27).astype(int)   # own hand size global
    lead = X[:, 38] >= 0.5                       # viewer leads trick
    lines = []

    def row(name, mask):
        n = int(mask.sum())
        if n == 0:
            return f"  {name:<22} n=0"
        acc = float((pred[mask] == (y[mask] >= 0.5)).mean())
        cal_p = float(p[mask].mean())
        cal_y = float(y[mask].mean())
        lines.append(f"  {name:<22} n={n:>6} acc={acc:.3f} "
                     f"cal_p={cal_p:.3f} cal_y={cal_y:.3f} gap={cal_p-cal_y:+.3f}")

    row("overall", np.ones(len(y), dtype=bool))
    row("opening (own>=20)", own >= 20)
    row("mid (10<=own<20)", (own >= 10) & (own < 20))
    row("endgame (1<=own<10)", (own >= 1) & (own < 10))
    row("lead", lead)
    row("follow", ~lead)
    return "\n".join(lines)


def main() -> None:
    dataset_path = sys.argv[1] if len(sys.argv) > 1 else \
        "data/models/value_dataset_v2.npz"
    epochs = int(sys.argv[2]) if len(sys.argv) > 2 else 80

    data = np.load(dataset_path)
    X, y = data["X"].astype(np.float32), data["y"].astype(np.float32)
    assert X.shape[1] == FEATURE_DIM, (X.shape, FEATURE_DIM)
    print(f"dataset: X{X.shape} pos_rate={y.mean():.3f}")

    rng = np.random.default_rng(2025)
    idx = rng.permutation(len(y))
    n_hold = max(1, int(len(y) * 0.15))
    ho_idx, tr_idx = idx[:n_hold], idx[n_hold:]
    Xtr, ytr = X[tr_idx], y[tr_idx]
    Xho, yho = X[ho_idx], y[ho_idx]

    net = ValueNetwork(FEATURE_DIM)
    report = net.fit(Xtr, ytr, epochs=epochs, verbose=True)
    print(f"\ntrain-part best_val_acc={report['best_val_acc']:.3f}")

    print(f"\nHOLDOUT slice report (n={len(yho)}):")
    print(_slice_report(net, Xho, yho))

    path = net.save(WEIGHTS_PATH, meta={
        "feature_dim": FEATURE_DIM, "n_samples": int(X.shape[0]),
        "n_train": int(len(ytr)), "n_holdout": int(len(yho)),
        "stage": "stage5"})
    print(f"\nsaved {path}")


if __name__ == "__main__":
    main()

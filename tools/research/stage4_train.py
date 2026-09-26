"""Stage-4 trainer — fit the numpy value network on the built dataset.

Usage:
    python tools/stage4_train.py [dataset_path] [epochs]

Defaults: data/models/value_dataset.npz, 60 epochs. Writes
data/models/value_net.npz + reports holdout accuracy. The network is only
picked up by ISMCTS when BOTH the file exists and rollout_depth > 0.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from guandan.ai.research.nn_value import (FEATURE_DIM, WEIGHTS_PATH,
                                        ValueNetwork)


def main() -> None:
    dataset_path = sys.argv[1] if len(sys.argv) > 1 else \
        "data/models/value_dataset.npz"
    epochs = int(sys.argv[2]) if len(sys.argv) > 2 else 60

    import numpy as np
    data = np.load(dataset_path)
    X, y = data["X"], data["y"]
    assert X.shape[1] == FEATURE_DIM, (X.shape, FEATURE_DIM)
    print(f"dataset: X{X.shape} pos_rate={y.mean():.3f}")

    net = ValueNetwork(FEATURE_DIM)
    report = net.fit(X, y, epochs=epochs)
    path = net.save(WEIGHTS_PATH, meta={"feature_dim": FEATURE_DIM,
                                        "n_samples": int(X.shape[0])})
    print(f"best_val_acc={report['best_val_acc']:.3f} → saved {path}")


if __name__ == "__main__":
    main()

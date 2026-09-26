"""Stage-4 dataset builder — (features, team-win) pairs from selfplay games.

Plays seeded games between competent agents (mc-v2 vs blind so games vary),
replays every recorded position through the feature extractor, and writes a
.npz dataset for the numpy value network:

  X: float32 [N, F]  — position features from the ROOT player's perspective
  y: float32 [N]     — 1.0 if the ROOT player's team won the ROUND

Feature layout (F = 2+2+1+1+2 = 8 per side × 2 sides + 2 global):
  per side (my team, opp team): hand rank histogram counts (13),
  wild count, joker count, avg hand size — grouped compactly below.

Usage:
    python tools/stage4_build_dataset.py [n_games] [out_path]

Defaults: 40 games → data/models/value_dataset.npz
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

import numpy as np

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent
from guandan.ai.research.nn_value import features_for, FEATURE_DIM

OUT_DEFAULT = "data/models/value_dataset.npz"


def _play_one_game(args):
    """Worker: play one seeded game, return (features, labels) pairs."""
    seed, pa, pb = args
    import random as _random
    from guandan.game import Game as _Game
    from guandan.eval.selfplay import build_player_agent as _build

    rng = _random.Random(seed)
    _random.seed(seed)
    agents = [_build(pa), _build(pb), _build(pa), _build(pb)]
    game = _Game(agents, level=2, agent_timeout_ms=75000, rng=rng)

    positions = []
    orig_trick = _Game._play_trick

    def hooked(self, _orig=orig_trick, _pos=positions):
        if len(self.state.finished_positions) < 3:
            _pos.append((self.state.current_player,
                         features_for(self.state,
                                      self.state.current_player,
                                      self.state.level)))
        return _orig(self)

    _Game._play_trick = hooked
    try:
        result = game.play_game()
    finally:
        _Game._play_trick = orig_trick

    winning_team = result.winning_team
    feats, labels = [], []
    for viewer, feat in positions:
        feats.append(feat)
        labels.append(1.0 if winning_team == {0: 0, 1: 1, 2: 0, 3: 1}[viewer]
                      else 0.0)
    return feats, labels, result.rounds_played


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor, as_completed
    import os

    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    out_path = sys.argv[2] if len(sys.argv) > 2 else OUT_DEFAULT
    max_workers = int(sys.argv[3]) if len(sys.argv) > 3 else 6

    pa = {"id": "mc"}          # v2 defaults (CRN on)
    pb = {"id": "blind"}
    X, y = [], []

    args = [(90000 + g, pa, pb) for g in range(n_games)]
    with ProcessPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(_play_one_game, a) for a in args]
        for i, fut in enumerate(as_completed(futures), 1):
            feats, labels, rounds = fut.result()
            X.extend(feats)
            y.extend(labels)
            print(f"game {i}/{n_games}: rounds={rounds} positions+={len(feats)}",
                  flush=True)

    Xa = np.stack(X)
    ya = np.asarray(y, dtype=np.float32)
    assert Xa.shape[1] == FEATURE_DIM, (Xa.shape, FEATURE_DIM)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    np.savez_compressed(out_path, X=Xa, y=ya)
    print(f"dataset: X{Xa.shape} y{ya.shape} pos_rate={ya.mean():.3f} "
          f"→ {out_path}")


if __name__ == "__main__":
    main()

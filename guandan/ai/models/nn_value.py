"""NumPy value network for Guandan positions (stage 4).

A small MLP that maps a position feature vector (from the ROOT player's
team perspective) to the probability that the root player's team wins the
current round. Used by ISMCTSDecider as the leaf evaluator when a rollout
is cut short (rollout_depth > 0), replacing the rounds-based heuristic.

Design constraints:
  * inference needs ONLY numpy (training too — manual backprop + Adam, so
    torch is not a runtime or even a dev requirement);
  * weights live in ``data/models/value_net.npz``; when the file is
    missing the model reports ``available=False`` and callers fall back to
    the heuristic leaf value — no error paths in gameplay;
  * feature extraction is shared with the dataset builder
    (tools/stage4_build_dataset.py) via ``features_for`` re-implemented
    here as the single source of truth.

Usage:
    net = ValueNetwork.load()          # or ValueNetwork(feature_dim)
    net.available                      # False when no weights on disk
    p = net.predict(features_1d)       # float in [0, 1] or None
"""

from __future__ import annotations

import os
from typing import List, Optional

import numpy as np

from ...card import Rank

WEIGHTS_PATH = os.path.join("data", "models", "value_net.npz")
RANKS = 13  # ranks 2..A; jokers tracked separately
FEATURE_DIM = 2 * (RANKS + 2 + 2) + 7  # per-side(15 hist + 2 scalars) ×2 + 7 global

_TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}


def features_for(state, viewer: int, level: int) -> np.ndarray:
    """Position features from ``viewer``'s team perspective.

    Only the viewer's own cards are read card-by-card; teammates and
    opponents contribute public info (hand sizes, finish order) — never
    their actual cards.
    """
    my_team = _TEAMS[viewer]
    vec: List[float] = []
    for team in (my_team, 1 - my_team):
        hist = np.zeros(RANKS + 2, dtype=np.float32)  # 13 ranks + SJ + BJ
        sizes: List[int] = []
        for p in range(4):
            if _TEAMS[p] != team:
                continue
            hand = state.hands[p]
            sizes.append(len(hand))
            if p == viewer:
                for c in hand:
                    if c.rank == Rank.SMALL_JOKER:
                        hist[13] += 1
                    elif c.rank == Rank.BIG_JOKER:
                        hist[14] += 1
                    else:
                        hist[c.rank.value - 2] += 1
        vec.extend(hist)
        vec.append(float(np.mean(sizes)) if sizes else 0.0)
        vec.append(float(sum(1 for p in range(4)
                             if _TEAMS[p] == team
                             and p in state.finished_positions)))
    # --- global / table-state features ---
    # Derived from table state ONLY (never current_player): mid-trick
    # semantics of current_player differ between the real game loop (stale
    # at trick leader) and simulations (advanced per play), so it is not a
    # consistent feature source. These table features are what make
    # mid-trick / rollout-cutoff positions distinguishable (stage-5 fix
    # for the stage-4 shallow-position distortion).
    table = state.table
    vec.append(len(state.played_cards) / 108.0)
    vec.append(1.0 if (table.last_played_player >= 0
                       and _TEAMS[table.last_played_player] == my_team)
               else 0.0)
    vec.append((len(table.current_combo.cards) / 8.0)
               if table.current_combo is not None else 0.0)
    vec.append(table.pass_count / 3.0)
    vec.append(1.0 if table.is_empty else 0.0)
    vec.append(len(state.hands[viewer]) / 27.0)
    mate = next(p for p in range(4) if p != viewer and _TEAMS[p] == my_team)
    vec.append(len(state.hands[mate]) / 27.0)
    return np.asarray(vec, dtype=np.float32)


class ValueNetwork:
    """3-layer MLP with sigmoid head, numpy-only forward and training."""

    def __init__(self, feature_dim: int = FEATURE_DIM, hidden: tuple = (64, 32),
                 seed: int = 7):
        rng = np.random.default_rng(seed)
        dims = (feature_dim, *hidden, 1)
        self.W = []
        self.b = []
        for i in range(len(dims) - 1):
            fan_in = dims[i]
            limit = np.sqrt(6.0 / (fan_in + dims[i + 1]))
            self.W.append(rng.uniform(-limit, limit,
                                      size=(fan_in, dims[i + 1]))
                          .astype(np.float32))
            self.b.append(np.zeros(dims[i + 1], dtype=np.float32))
        self.available = True

    # ------------------------------------------------------------------
    # Forward / predict
    # ------------------------------------------------------------------

    @staticmethod
    def _sigmoid(z: np.ndarray) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))

    def forward(self, X: np.ndarray):
        """Returns (prob, cache) where cache feeds the backward pass."""
        activations = [X]
        a = X
        L = len(self.W)
        for i in range(L):
            z = a @ self.W[i] + self.b[i]
            a = self._sigmoid(z) if i == L - 1 else np.tanh(z)
            activations.append(a)
        return a.reshape(-1), activations

    def predict(self, features_1d: np.ndarray) -> Optional[float]:
        if not self.available:
            return None
        p, _ = self.forward(features_1d.reshape(1, -1))
        return float(p[0])

    def predict_batch(self, X: np.ndarray) -> np.ndarray:
        p, _ = self.forward(X)
        return p

    # ------------------------------------------------------------------
    # Training (numpy Adam on BCE loss)
    # ------------------------------------------------------------------

    def fit(self, X: np.ndarray, y: np.ndarray, epochs: int = 60,
            batch_size: int = 256, lr: float = 2e-3, seed: int = 11,
            val_split: float = 0.1, verbose: bool = True) -> dict:
        rng = np.random.default_rng(seed)
        n = X.shape[0]
        idx = rng.permutation(n)
        n_val = max(1, int(n * val_split))
        val_idx, tr_idx = idx[:n_val], idx[n_val:]
        Xtr, ytr = X[tr_idx], y[tr_idx]
        Xva, yva = X[val_idx], y[val_idx]

        mW = [np.zeros_like(w) for w in self.W]
        vW = [np.zeros_like(w) for w in self.W]
        mb = [np.zeros_like(b) for b in self.b]
        vb = [np.zeros_like(b) for b in self.b]
        beta1, beta2, eps = 0.9, 0.999, 1e-8
        t = 0
        best_val = -1.0
        history = []
        for epoch in range(epochs):
            order = rng.permutation(Xtr.shape[0])
            for start in range(0, Xtr.shape[0], batch_size):
                sel = order[start:start + batch_size]
                xb, yb = Xtr[sel], ytr[sel]
                p, acts = self.forward(xb)
                # BCE + sigmoid → clean gradient
                delta = (p - yb).reshape(-1, 1).astype(np.float32)
                grads_W = [None] * len(self.W)
                grads_b = [None] * len(self.b)
                for i in range(len(self.W) - 1, -1, -1):
                    grads_W[i] = acts[i].T @ delta / len(sel)
                    grads_b[i] = delta.mean(axis=0)
                    if i > 0:
                        delta = (delta @ self.W[i].T) * (1 - acts[i] ** 2)
                t += 1
                for i in range(len(self.W)):
                    for param, grad, m, v in (
                            (self.W, grads_W, mW, vW),
                            (self.b, grads_b, mb, vb)):
                        m[i] = beta1 * m[i] + (1 - beta1) * grad[i]
                        v[i] = beta2 * v[i] + (1 - beta2) * (grad[i] ** 2)
                        m_hat = m[i] / (1 - beta1 ** t)
                        v_hat = v[i] / (1 - beta2 ** t)
                        param[i] -= lr * m_hat / (np.sqrt(v_hat) + eps)
            pv = self.predict_batch(Xva)
            val_acc = float(((pv >= 0.5) == (yva >= 0.5)).mean())
            train_acc = float(((self.predict_batch(Xtr) >= 0.5)
                               == (ytr >= 0.5)).mean())
            history.append({"epoch": epoch, "train_acc": train_acc,
                            "val_acc": val_acc})
            if val_acc >= best_val:
                best_val = val_acc
            if verbose and (epoch + 1) % 10 == 0:
                print(f"  epoch {epoch+1}/{epochs} train_acc={train_acc:.3f} "
                      f"val_acc={val_acc:.3f}")
        return {"best_val_acc": best_val, "history": history}

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, path: str = WEIGHTS_PATH, meta: dict = None) -> str:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        arrays = {f"W{i}": w for i, w in enumerate(self.W)}
        arrays.update({f"b{i}": b for i, b in enumerate(self.b)})
        if meta:
            for k, v in meta.items():
                arrays[f"meta_{k}"] = np.asarray(v)
        np.savez_compressed(path, **arrays)
        return path

    @classmethod
    def load(cls, path: Optional[str] = None) -> "ValueNetwork":
        """Load weights; a missing file yields available=False (callers
        fall back to the heuristic leaf value). ``path=None`` resolves the
        module-global WEIGHTS_PATH at call time (test-monkeypatchable)."""
        if path is None:
            path = WEIGHTS_PATH
        if not os.path.exists(path):
            net = cls()
            net.available = False
            return net
        data = np.load(path)
        i = 0
        W, b = [], []
        while f"W{i}" in data:
            W.append(data[f"W{i}"])
            b.append(data[f"b{i}"])
            i += 1
        net = cls.__new__(cls)
        net.W = W
        net.b = b
        net.available = True
        return net


# Alias used by the ISMCTS leaf-eval slot
default_value_net: Optional[ValueNetwork] = None


def get_value_net() -> Optional[ValueNetwork]:
    """Process-wide lazy singleton; None when weights are unavailable so
    gameplay falls back to the heuristic value with zero overhead."""
    global default_value_net
    if default_value_net is None:
        net = ValueNetwork.load(WEIGHTS_PATH)  # global read at call time
        default_value_net = net if net.available else None
    return default_value_net

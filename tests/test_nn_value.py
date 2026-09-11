"""Stage-4 value network unit tests.

Covers: feature contract, forward shape/probability bounds, tiny-dataset
training decreases loss, save/load round-trip, missing-weights fallback
(available=False), and the ISMCTS leaf-value integration slot.
"""

from __future__ import annotations

import os

import numpy as np
import pytest

from guandan.ai.models import nn_value
from guandan.ai.models.nn_value import FEATURE_DIM, ValueNetwork, features_for


@pytest.fixture()
def state_view():
    import random

    from guandan.deck import Deck
    from guandan.game_state import GameState
    from guandan.ai.player_view import PlayerView

    rng = random.Random(7)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    return state, PlayerView(state, 0)


def test_feature_dim_contract(state_view):
    state, view = state_view
    feat = features_for(state, view.player_id, state.level)
    assert feat.shape == (FEATURE_DIM,)
    assert feat.dtype == np.float32


def test_features_are_perspective_symmetric(state_view):
    """The same physical position must yield consistent features: the
    viewer's team histogram must equal the sum of the viewer's own cards."""
    state, view = state_view
    feat = features_for(state, view.player_id, state.level)
    own = state.hands[view.player_id]
    hist_slice = feat[:15]  # my team block: 13 ranks + SJ + BJ
    my_hist = np.zeros(15)
    for c in own:
        if c.rank.value in (15, 16):
            my_hist[c.rank.value - 2] += 1  # SJ(15)→13, BJ(16)→14 slots
        else:
            my_hist[c.rank.value - 2] += 1
    # Own cards must be a subset of (<=) the team histogram (teammate adds more)
    assert np.all(hist_slice >= my_hist - 1e-6)


def test_forward_probability_bounds():
    net = ValueNetwork()
    X = np.random.default_rng(1).normal(size=(64, FEATURE_DIM)).astype(np.float32)
    p = net.predict_batch(X)
    assert p.shape == (64,)
    assert np.all((p >= 0.0) & (p <= 1.0))


def test_fit_improves_on_separable_toy_data():
    rng = np.random.default_rng(2)
    n = 512
    X = rng.normal(size=(n, FEATURE_DIM)).astype(np.float32)
    # Linearly separable label on the first feature.
    y = (X[:, 0] > 0).astype(np.float32)
    net = ValueNetwork()
    report = net.fit(X, y, epochs=25, verbose=False)
    acc = float(((net.predict_batch(X) >= 0.5) == (y >= 0.5)).mean())
    assert acc > 0.9, f"toy separable data not learned: acc={acc} " \
                      f"best_val={report['best_val_acc']}"


def test_save_load_roundtrip(tmp_path):
    net = ValueNetwork()
    path = str(tmp_path / "value_net.npz")
    net.save(path)
    loaded = ValueNetwork.load(path)
    assert loaded.available
    X = np.random.default_rng(3).normal(size=(8, FEATURE_DIM)).astype(np.float32)
    np.testing.assert_allclose(net.predict_batch(X), loaded.predict_batch(X),
                               atol=1e-6)


def test_missing_weights_fallback(tmp_path):
    loaded = ValueNetwork.load(str(tmp_path / "nope.npz"))
    assert not loaded.available
    assert loaded.predict(np.zeros(FEATURE_DIM, dtype=np.float32)) is None


def test_get_value_net_singleton(monkeypatch, tmp_path):
    monkeypatch.setattr(nn_value, "WEIGHTS_PATH",
                        str(tmp_path / "absent.npz"), raising=True)
    monkeypatch.setattr(nn_value, "default_value_net", None)
    assert nn_value.get_value_net() is None  # weights absent → heuristic path


def test_ismcts_leaf_slot_uses_network_when_available(state_view, monkeypatch):
    """v4 leaf slot: rollout_depth>0 + available weights → _leaf_value
    consults the net; missing weights or a broken net degrade to the
    rounds heuristic without raising."""
    from guandan.ai.ismcts import ISMCTSDecider

    state, view = state_view
    dec = ISMCTSDecider(rollout_depth=1)
    dec.use_value_net = True

    class _StubNet:
        available = True

        @staticmethod
        def predict(feat):
            return 0.73

    # Stub the singleton lookup so no real weights are needed.
    import guandan.ai.models.nn_value as nv
    monkeypatch.setattr(nv, "get_value_net", lambda: _StubNet())
    assert dec._leaf_value(state, view.player_id) is True

    # Heuristic fallback when the singleton is None (weights absent)
    monkeypatch.setattr(nv, "get_value_net", lambda: None)
    assert isinstance(dec._leaf_value(state, view.player_id), bool)

    # A broken net degrades to the heuristic instead of raising
    class _BrokenNet:
        available = True

        @staticmethod
        def predict(feat):
            raise RuntimeError("boom")

    monkeypatch.setattr(nv, "get_value_net", lambda: _BrokenNet())
    assert isinstance(dec._leaf_value(state, view.player_id), bool)

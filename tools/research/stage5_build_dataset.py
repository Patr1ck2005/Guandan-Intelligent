"""Stage-5 dataset builder — every-decision positions, round-level labels.

Fixes the two distribution mismatches that made the stage-4 value net
distort shallow positions (smoke showed wr=0.000 / choice=SINGLE):

  1. stage-4 recorded only trick-START positions (hook on ``_play_trick``),
     but the net is evaluated at rollout cutoff — mid-trick, arbitrary
     depth. Stage-5 records EVERY player decision (hook on
     ``game.rules.validate_play``, called exactly once per decision).
  2. stage-4 labeled each position with the GAME winner; the leaf value
     estimates P(root team wins the CURRENT ROUND). Stage-5 labels each
     position with its own round's winning team (hook on ``_play_round``).

Features come from nn_value.features_for (v2: adds table-state globals so
mid-trick positions are distinguishable).

Usage:
    python tools/stage5_build_dataset.py [n_games] [out_path] [max_workers] [pa_id] [pb_id]

Defaults: 160 games → data/models/value_dataset_v2.npz, 6 workers,
pa=mc pb=blind (competent mix so games vary; use "blind blind" for a fast
hook sanity run).
Output rows are concatenated in seed order → deterministic dataset.
NOTE: run as a real file (python tools/...), never via python -c —
ProcessPoolExecutor workers cannot resolve functions defined in -c
strings under Windows spawn.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

import numpy as np

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}

OUT_DEFAULT = "data/models/value_dataset_v2.npz"


def _play_one_game(args):
    """Worker: play one seeded game, return (seed, feats, labels, rounds)."""
    seed, pa, pb = args
    import random as _random
    from guandan.game import Game as _Game
    from guandan.eval.selfplay import build_player_agent as _build
    from guandan.ai.research.nn_value import features_for

    rng = _random.Random(seed)
    _random.seed(seed)
    agents = [_build(pa), _build(pb), _build(pa), _build(pb)]
    game = _Game(agents, level=2, agent_timeout_ms=75000, rng=rng)

    rounds: list = []  # [(position_buffer, round_winning_team), ...]
    game._round_buf: list = []

    orig_round = _Game._play_round

    def hooked_round(self, *a, _orig=orig_round, **kw):
        buf: list = []
        self._round_buf = buf
        result = _orig(self, *a, **kw)
        rounds.append((buf, result.winning_team))
        return result

    _Game._play_round = hooked_round

    # Class-level validate_play patch: _play_round RE-CREATES self.rules
    # every round (game.py line 109), so an instance-attribute spy would be
    # wiped after round 1. Identity filter keeps agents' internal sim
    # engines (their own RulesEngine instances) out of the recording.
    from guandan.rules import RulesEngine as _RulesEngine
    orig_validate = _RulesEngine.validate_play

    def spy(self_rules, **kw):
        pid = kw.get("player_id", -1)
        if (self_rules is game.rules and pid >= 0
                and len(game.state.finished_positions) < 3):
            game._round_buf.append(
                (pid, features_for(game.state, pid, game.state.level)))
        return orig_validate(self_rules, **kw)

    _RulesEngine.validate_play = spy

    try:
        result = game.play_game()
    finally:
        _Game._play_round = orig_round
        _RulesEngine.validate_play = orig_validate

    feats, labels = [], []
    for buf, winning_team in rounds:
        for pid, feat in buf:
            feats.append(feat)
            labels.append(1.0 if winning_team == TEAMS[pid] else 0.0)
    return seed, feats, labels, result.rounds_played


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor, as_completed
    import os

    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 160
    out_path = sys.argv[2] if len(sys.argv) > 2 else OUT_DEFAULT
    max_workers = int(sys.argv[3]) if len(sys.argv) > 3 else 6

    pa_id = sys.argv[4] if len(sys.argv) > 4 else "mc"   # v2 defaults (CRN on)
    pb_id = sys.argv[5] if len(sys.argv) > 5 else "blind"
    pa = {"id": pa_id}
    pb = {"id": pb_id}

    args = [(91000 + g, pa, pb) for g in range(n_games)]
    by_seed: dict = {}
    n_failed = 0
    with ProcessPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(_play_one_game, a) for a in args]
        for i, fut in enumerate(as_completed(futures), 1):
            try:
                seed, feats, labels, rounds = fut.result()
            except Exception as e:  # keep building on a single bad game
                n_failed += 1
                print(f"game {i}/{n_games}: FAILED {type(e).__name__}: {e}",
                      flush=True)
                continue
            by_seed[seed] = (feats, labels)
            print(f"game {i}/{n_games} seed={seed}: rounds={rounds} "
                  f"positions+={len(feats)}", flush=True)

    X, y = [], []
    for seed in sorted(by_seed):
        feats, labels = by_seed[seed]
        X.extend(feats)
        y.extend(labels)

    Xa = np.stack(X).astype(np.float32)
    ya = np.asarray(y, dtype=np.float32)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    np.savez_compressed(out_path, X=Xa, y=ya)
    print(f"dataset: X{Xa.shape} y{ya.shape} pos_rate={ya.mean():.3f} "
          f"failed_games={n_failed} → {out_path}", flush=True)


if __name__ == "__main__":
    main()

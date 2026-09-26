"""Stage-2 acceptance tests (post-rollback scope).

The multi-level IS-MCTS rewrite was measured 0-20 against blind (baseline
1-level: 20-0 blind) in two acceptance runs and was rolled back — see the
post-mortem note in guandan/ai/ismcts.py. What remains pinned here:

1. MC Common Random Numbers — all candidates evaluated on the SAME
   determinization pool (crn_enabled), plus two_stage pruning;
2. did_team_win truncation — the round contract ends at the 3rd finish;
   out-of-contract simulation states must not raise.

The stage-4 value network lives in tests/test_nn_value.py.
"""

from __future__ import annotations

import random

import pytest

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import create_sampler


def _fresh_view(seat: int = 0, seed: int = 7) -> PlayerView:
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=seat, trick_number=1)
    return PlayerView(state, seat)


# ==================================================================
# 1. MC Common Random Numbers + two-stage
# ==================================================================

def test_mc_crn_shares_pool_across_candidates():
    """With crn_enabled the sampled opponent hands must be identical across
    candidate evaluations (same deal indexes), enabling paired comparison.
    Contract: same seed → same pool (per-decision reproducibility)."""
    from guandan.ai.mc_decider import MCDecider

    view = _fresh_view(seat=0)
    dec = MCDecider(sampler=create_sampler("random"), inner=None,
                    num_samples=8, time_limit_ms=10000,
                    crn_enabled=True)
    random.seed(99)
    pool_a = dec._build_determinization_pool(view)
    random.seed(99)
    pool_b = dec._build_determinization_pool(view)
    assert len(pool_a) == 8
    for a, b in zip(pool_a, pool_b):
        assert set(a.keys()) == {1, 2, 3}
        for p in (1, 2, 3):
            assert [c.id for c in a[p]] == [c.id for c in b[p]]


def test_mc_two_stage_prunes_to_topk():
    """two_stage keeps only top_k candidates for the refined pass."""
    from guandan.ai.mc_decider import MCDecider

    view = _fresh_view(seat=0)
    dec = MCDecider(sampler=create_sampler("random"), inner=None,
                    num_samples=16, time_limit_ms=20000,
                    crn_enabled=True, two_stage=True, refine_top_k=2)
    result = dec.analyze(view)
    refined = [c for c in result.candidates
               if (c.detail or {}).get("phase") == "refine"]
    assert refined, "no candidates reached the refine phase"
    assert len(refined) <= 2


# ==================================================================
# 2. terminal contract — the round ends at the 3rd finish
# ==================================================================

def test_did_team_win_truncates_overlong_finish_list():
    """did_team_win with >3 finished positions must truncate, not raise
    (defensive contract for out-of-contract simulation states)."""
    from guandan.state_utils import did_team_win

    rng = random.Random(7)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    state.finished_positions = [0, 1, 2, 3]
    # Must not raise; must return a bool.
    assert isinstance(did_team_win(state, 0), bool)


def test_ismcts_baseline_plays_full_game():
    """End-to-end guard: the 1-level ISMCTS must play a full seeded game
    without exceptions (regression for the acceptance-run crashes).

    The ISMCTS seats run a deliberately tiny budget (5 iterations, 300ms):
    this test guards the full-game code path, not decision quality, and the
    default 500-iteration/10s budget made it take >20 minutes of the suite.
    """
    from guandan.game import Game
    from guandan.eval.selfplay import build_player_agent

    small = {"id": "ismcts", "max_iterations": 5, "time_limit_ms": 300}
    seed = 4282
    rng = random.Random(seed)
    random.seed(seed)
    agents = [
        build_player_agent({"id": "blind"}), build_player_agent(small),
        build_player_agent({"id": "blind"}), build_player_agent(small),
    ]
    game = Game(agents, level=2, agent_timeout_ms=75000, rng=rng)
    result = game.play_game()
    assert result.winning_team in (0, 1)

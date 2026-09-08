"""Stage-2 search upgrade acceptance tests.

Pins the three IS-MCTS fixes and the MC variance-reduction upgrade:

1. determinization consistency — within one MCTS iteration every player's
   simulated hand excludes cards that player has already played;
2. multi-level tree — the search grows beyond the root's children
   (previously _Node.untried was never populated → 1-level tree);
3. opponent-node perspective — at a node controlled by the opponent team,
   UCB selection maximizes the OPPONENT's win rate (2v2 zero-sum);
4. MC Common Random Numbers — all candidates are evaluated on the SAME
   determinization pool (crn_enabled), and two_stage prunes to top-k.

Run:  pytest tests/test_search_upgrade.py -v
"""

from __future__ import annotations

import random

import pytest

from guandan.card import Card
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import create_sampler


def _fresh_view(seat: int = 0, seed: int = 7) -> PlayerView:
    return _fresh_state_and_view(seat, seed)[1]


def _fresh_state_and_view(seat: int = 0, seed: int = 7):
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=seat, trick_number=1)
    return state, PlayerView(state, seat)


# ==================================================================
# 1. determinization consistency
# ==================================================================

def test_determinized_hands_exclude_played_cards():
    """The per-iteration determinization must deal each simulated player a
    hand drawn from cards they could still hold — i.e. excluding cards that
    player has publicly played this round."""
    from guandan.combo_parser import ComboParser

    rng = random.Random(7)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    parser = ComboParser(state.level)
    # Find three actual cards of one rank in seat 1's real hand so the log
    # stays consistent with a legal triple play.
    by_rank: dict = {}
    for c in state.hands[1]:
        by_rank.setdefault(c.rank, []).append(c)
    triple_cards = next(cs[:3] for cs in by_rank.values() if len(cs) >= 3)
    parser.parse(triple_cards)  # sanity: must parse as a legal combo

    # Reflect the play in the state BEFORE building the view (PlayerView
    # snapshots my_hand/played_cards at construction time): seat 1 has
    # tabled these three cards.
    played_ids = {c.id for c in triple_cards}
    state.hands = tuple(
        tuple(c for c in state.hands[1] if c.id not in played_ids)
        if p == 1 else h
        for p, h in enumerate(state.hands))
    state.played_cards.extend(triple_cards)

    view = PlayerView(state, 0)
    from guandan.ai.ismcts import ISMCTSDecider
    dec = ISMCTSDecider(sampler=create_sampler("random"), max_iterations=8,
                        time_limit_ms=5000)
    det = dec._determinize(view)
    for p in range(4):
        if p == view.player_id:
            continue
        hand_ids = {c.id for c in det[p]}
        assert not (played_ids & hand_ids), (
            f"seat {p} was dealt cards seat 1 already played")


# ==================================================================
# 2. multi-level tree
# ==================================================================

def test_ismcts_tree_grows_beyond_root():
    """After enough iterations the search must contain nodes deeper than
    the root (tree depth > 1 across iterations sharing action statistics)."""
    from guandan.ai.ismcts import ISMCTSDecider

    view = _fresh_view(seat=0)
    dec = ISMCTSDecider(sampler=create_sampler("random"), max_iterations=200,
                        time_limit_ms=20000)
    result = dec.analyze(view)
    assert result.choice is not None
    max_depth = dec.max_tree_depth()
    assert max_depth >= 2, f"tree stayed shallow: depth={max_depth}"


def test_ismcts_stats_shared_across_iterations():
    """Root visits must equal the iteration count exactly: every iteration
    backpropagates through the root, proving statistics are SHARED across
    determinizations (a per-iteration resampled tree would split them)."""
    from guandan.ai.ismcts import ISMCTSDecider

    view = _fresh_view(seat=0)
    dec = ISMCTSDecider(sampler=create_sampler("random"), max_iterations=120,
                        time_limit_ms=30000)
    result = dec.analyze(view)
    iterations = result.metrics["iterations"]
    assert iterations >= 1
    assert dec.root_visits() == iterations, (
        f"root visits {dec.root_visits()} != iterations {iterations}: "
        "stats not shared")


# ==================================================================
# 3. opponent-node perspective
# ==================================================================

def test_opponent_node_maximizes_opponent_value():
    """At a node whose player is on the opponent team, best_child must pick
    the action with the LOWEST root-team win rate (equivalently the highest
    opponent value), not the highest."""
    from guandan.ai.ismcts import _Node

    parent = _Node(player_id=0, team=0, ucb_c=1.4)
    # Two candidate children, opponent to act.
    good_for_root = _Node(player_id=1, team=1, ucb_c=1.4)
    good_for_root.visits, good_for_root.wins = 50, 40   # 80% root win
    bad_for_root = _Node(player_id=1, team=1, ucb_c=1.4)
    bad_for_root.visits, bad_for_root.wins = 50, 10     # 20% root win
    parent.children = [("A", good_for_root), ("B", bad_for_root)]

    picked = parent.best_child()
    assert picked is bad_for_root, (
        "opponent node picked the action best for the root team")


def test_teammate_node_maximizes_root_value():
    """At a node whose player is on the ROOT's team, selection still
    maximizes root-team win rate."""
    from guandan.ai.ismcts import _Node

    parent = _Node(player_id=0, team=0, ucb_c=1.4)
    good = _Node(player_id=2, team=0, ucb_c=1.4)
    good.visits, good.wins = 50, 40
    bad = _Node(player_id=2, team=0, ucb_c=1.4)
    bad.visits, bad.wins = 50, 10
    parent.children = [("A", good), ("B", bad)]

    assert parent.best_child() is good


# ==================================================================
# 4. MC Common Random Numbers + two-stage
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

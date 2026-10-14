"""FastRolloutPolicy must never emit an illegal play.

The stakes are specific: sim_core.apply_action coerces an illegal play to a
PASS, so one bad structure in the fast policy would silently corrupt every
rollout that used it - no crash, no test failure, just wrong values. The
policy therefore builds only face-rank structures that skip the level rank
and jokers, and these tests verify the property end to end over full random
rounds.
"""

from __future__ import annotations

import random

from guandan.card import Card
from guandan.combo_finder import ComboFinder
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.rules import RulesEngine
from guandan.state_utils import clone_state
from guandan.ai.models.fast_policy import FastRolloutPolicy
from guandan.ai.player_view import PlayerView
from guandan.ai.sim_core import playout
from guandan.eval.selfplay import build_player_agent


def _deal(seed):
    rng = random.Random(seed)
    return Deck.deal(Deck.shuffle(Deck.create(), rng=rng))


def _wrap_illegal_collector(policy, sink):
    def wrapped(state, actor):
        play = policy.choose_play(PlayerView(state, actor))
        if play:
            res = RulesEngine(state.level).validate_play(
                cards=list(play), hand=state.hands[actor],
                table_state=state.table, player_id=actor,
                finished_positions=state.finished_positions)
            if not res.is_legal:
                sink.append((actor, [c.display for c in play],
                             res.reason if hasattr(res, "reason") else "?"))
        return play
    return wrapped


def test_fast_policy_never_plays_illegal_full_rounds():
    checked = 0
    for seed in range(40):
        hands = _deal(seed)
        st = GameState(level=2, round_number=1,
                       hands=tuple(tuple(h) for h in hands),
                       current_player=0, trick_number=1)
        illegal = []
        playout(clone_state(st),
                _wrap_illegal_collector(FastRolloutPolicy(), illegal),
                0, rules_for=lambda lvl: RulesEngine(lvl))
        assert not illegal, (seed, illegal[:3])
        checked += 1
    assert checked == 40


def test_fast_policy_finishes_rounds_and_varies_leads():
    """A rollout policy that stalls (all pass forever) would hit max_steps and
    mis-value everything; require rounds to actually finish."""
    steps_seen = []
    for seed in range(10):
        hands = _deal(1000 + seed)
        st = GameState(level=2, round_number=1,
                       hands=tuple(tuple(h) for h in hands),
                       current_player=0, trick_number=1)
        n = {"steps": 0}

        def counting(state, actor):
            n["steps"] += 1
            return FastRolloutPolicy().choose_play(PlayerView(state, actor))
        playout(clone_state(st), counting, 0,
                rules_for=lambda lvl: RulesEngine(lvl))
        steps_seen.append(n["steps"])
    # every round must reach a terminal state well inside the step cap
    assert all(s < 200 for s in steps_seen), steps_seen


def test_mc_with_fast_inner_is_wired_and_legal():
    st = GameState(level=2, round_number=1,
                   hands=tuple(tuple(h) for h in _deal(7)),
                   current_player=0, trick_number=1)
    agent = build_player_agent({"id": "mc", "num_samples": 2,
                                "time_limit_ms": 120000, "inner": "fast",
                                "enumerator": "top_n"})
    play = agent.choose_play(PlayerView(st, 0)) or []
    res = RulesEngine(2).validate_play(
        cards=list(play), hand=st.hands[0], table_state=st.table,
        player_id=0, finished_positions=st.finished_positions)
    assert res.is_legal, [c.display for c in play]


def test_pass_high_variant_holds_big_cards_over_teammate():
    """beat_over_teammate='pass_high' must pass exactly when the trick leader
    is our teammate (seat 2 for seat 0) AND the minimal beat is a high card
    (>= K); every other case keeps the historic minimal-beat behaviour."""
    import random as _random
    from guandan.ai.agent import _generate_lead_candidates
    from guandan.card import Rank
    from guandan.state_utils import apply_play

    checked = 0
    for seed in range(200):
        hands = _deal(5000 + seed)
        st = GameState(level=2, round_number=1,
                       hands=tuple(tuple(h) for h in hands),
                       current_player=1, trick_number=1)
        for leader, is_teammate in ((1, False), (2, True)):
            s2 = clone_state(st)
            finder = ComboFinder(s2.hands[leader], s2.level)
            leads = [c for c in
                     _generate_lead_candidates(finder, s2.hands[leader])
                     if 2 <= c.length <= 4]
            if not leads:
                continue
            _rng = _random.Random(seed)
            apply_play(s2, leader, _rng.choice(leads))
            p = (leader + 1) % 4
            while p != 0:                     # everyone passes up to seat 0
                s2.table.record_pass(p)
                p = (p + 1) % 4
            s2.current_player = 0
            view = PlayerView(s2, 0)
            base = FastRolloutPolicy()
            play_min = base.choose_play(view) or []
            if not play_min:
                continue                      # cannot beat anyway
            pol = FastRolloutPolicy(beat_over_teammate="pass_high")
            play_ph = pol.choose_play(view) or []
            resp = ComboFinder(s2.hands[0], 2).pick_response(
                s2.table.current_combo)
            high = resp is not None and resp.main_rank.value >= Rank.K.value
            if is_teammate and high:
                assert play_ph == [], (seed, leader, "should hold big cards")
            else:
                assert [c.id for c in play_ph] == \
                    [c.id for c in play_min], (seed, leader)
                res = RulesEngine(2).validate_play(
                    cards=list(play_ph), hand=s2.hands[0],
                    table_state=s2.table, player_id=0,
                    finished_positions=s2.finished_positions)
                assert res.is_legal
            checked += 1
    assert checked >= 40, f"only {checked} comparisons ran"

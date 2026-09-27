"""An EXTERNAL yardstick for mid-game RESPONSE decisions.

Why this exists: every benchmark in this project tested LEAD positions, while
real games are dominated by responses (beat or pass, bomb or not) - that is
also where the illegal-bomb defect lived. And every value metric we have is
internal, which is why our model can look best on the mid-game benchmark and
still lose every game to the vendored competition bots.

The yardstick here is deliberately outside our model family: after a
candidate response is applied, the rest of the ROUND is played out by the
DANLM BOT policy for all four seats, and the score of the candidate is
whether OUR team wins that round. No rollout of ours, no shared-pool value,
no weights - just "what happens if a published competition bot plays this
out".

Honest framing (do not oversell):
  * it measures value against the BOT'S POLICY, not game-theoretic truth, so
    it favours moves that exploit that policy;
  * the continuation uses the true hands (a perfect-information oracle
    rollout), which is what makes it deterministic and cheap - the same
    convention the endgame labels use, so a candidate that only wins because
    the bot cannot see the hands would be flattered;
  * one playout per candidate: the bot is deterministic given the state.

Reported per decider: mean value, regret against the best candidate, and the
optimum-hit rate; the BOT's own decision is scored the same way so it appears
in the table as an external reference point.

Usage:
    python tools/bench_response_external.py [positions] [workers] [bot]
"""

from __future__ import annotations

import json
import os
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.card import Card
from guandan.combo_finder import ComboFinder
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.rules import RulesEngine
from guandan.state_utils import clone_state, apply_play
from guandan.ai.agent import _generate_lead_candidates, _enumerate_responses
from guandan.ai.sim_core import (playout, round_reward,
                                 graded_reward)
from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent

BOT = "fin-njupt-guandan-ai"
KEEP = 14                    # cards per player at the snapshot
POINT_SEED_BASE = 910000


def _bot_agent(seat):
    return build_player_agent({"id": "danlm-bot", "bot": BOT})


def _harvest(seed, mode="response", max_total=None, full=False):
    """Snapshot a mid-game decision for seat 0.

    mode="response": seat 1 leads, seats 2 and 3 pass, seat 0 must respond.
    mode="lead": a few plies are driven with the cheap blind policy until
    seat 0 leads an empty trick with a reduced hand (a realistic mid-game
    lead, unlike the trivial first lead of a round).

    ``max_total`` overrides how far the lead-mode drive goes before the
    snapshot: the default keeps ~10 cards per player, while a larger value
    captures the EARLY game where the legal lead space is far bigger.
    """
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    if full:
        # A GENUINE round start (27 cards each). Every decision benchmark in
        # this project truncated hands to KEEP=14 and marked the rest as
        # already played, i.e. it measured a SHORT mid-game round - exactly
        # the regime where an opening deficit cannot show up (section 21).
        # This mode lets the instruments sample the full-hand opening too.
        return GameState(level=2, round_number=1,
                         hands=tuple(tuple(h) for h in hands),
                         current_player=0, trick_number=1)
    kept = tuple(tuple(h[:KEEP]) for h in hands)
    st = GameState(level=2, round_number=1, hands=kept, current_player=1,
                   trick_number=1)
    st.played_cards = [c for h in hands for c in h[KEEP:]]

    if mode == "lead":
        from guandan.ai.agent import BlindAgent
        from guandan.ai.sim_core import is_terminal, trick_complete, new_trick
        from guandan.state_utils import next_active_player
        blind = BlindAgent()
        st.current_player = 0
        limit = max_total if max_total is not None else 4 * (KEEP - 4)
        for _ in range(400):
            if is_terminal(st):
                return None
            if trick_complete(st):
                new_trick(st)
            if (st.table.is_empty and st.current_player == 0
                    and sum(len(h) for h in st.hands) <= limit):
                return st
            actor = next_active_player(st, st.current_player)
            play = blind.choose_play(PlayerView(st, actor)) or []
            if play:
                # apply_play takes a Combo; resolve the cards the same way the
                # engine does (validate_play returns the resolved combo).
                res = RulesEngine(st.level).validate_play(
                    cards=list(play), hand=st.hands[actor], table_state=st.table,
                    player_id=actor, finished_positions=st.finished_positions)
                if not res.is_legal:
                    return None
                apply_play(st, actor, res.resolved_combo)
            else:
                st.table.record_pass(actor)
                st.current_player = (actor + 1) % 4
        return None

    finder = ComboFinder(st.hands[1], st.level)
    leads = [c for c in _generate_lead_candidates(finder, st.hands[1])
             if c.length >= 2]
    if not leads:
        return None
    lead = rng.choice(leads)
    apply_play(st, 1, lead)                 # seat 1 leads
    for seat in (2, 3):                     # seats 2, 3 pass -> seat 0 responds
        st.table.record_pass(seat)
        st.current_player = (seat + 1) % 4
    if st.current_player != 0:
        return None
    return st


def _key(combo):
    return "PASS" if combo is None else ",".join(
        str(c.id) for c in sorted(combo.cards, key=lambda x: x.id))


def _candidates(st):
    finder = ComboFinder(st.hands[0], st.level)
    if st.table.is_empty:
        cands = list(_generate_lead_candidates(finder, st.hands[0]))
        out = cands                       # a lead cannot pass
    else:
        cands = list(_enumerate_responses(st.hands[0], st.table.current_combo,
                                          finder, st.level))
        out = [None] + cands              # PASS is a legal response
    seen, uniq = set(), []
    for c in out:
        k = _key(c)
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def _value_after(st, cand, metric="win"):
    """External score: play the rest of the ROUND with the bot on all seats.

    metric="win"   -> 1.0/0.0 (did our team win the round)
    metric="level" -> the LEVEL PAYOFF (+-level_change/3): 双上 +1, 一三 +2/3,
                      一末 +1/3. Lead positions were not discriminative under
                      the binary metric (section 10: 38 of 43 positions gave
                      every decider the same value), and the round payoff is
                      the thing the game actually pays, so this adds the
                      resolution the binary metric lacks.
    """
    sim = clone_state(st)
    if cand is None:
        sim.table.record_pass(0)
        sim.current_player = 1
    else:
        apply_play(sim, 0, cand)
    bots = {p: _bot_agent(p) for p in range(4)}

    def policy(state, actor):
        return bots[actor].choose_play(PlayerView(state, actor))

    if metric == "level":
        return playout(sim, policy, 0, rules_for=RulesEngine,
                       reward_fn=graded_reward)
    return playout(sim, policy, 0, rules_for=RulesEngine,
                   reward_fn=round_reward)


def eval_point(seed, names, mode="response", metric="win"):
    # Factories contain lambdas and cannot cross a process boundary, so the
    # worker rebuilds them from plain names (module-level function = picklable).
    deciders = [d for d in _deciders() if d[0] in names]
    st = _harvest(seed, mode)
    if st is None:
        return None
    cands = _candidates(st)
    if len(cands) < 2:
        return None
    values = [_value_after(st, c, metric) for c in cands]
    best = max(values)
    rows = {}
    for name, factory in deciders:
        try:
            agent = factory()
            random.seed(POINT_SEED_BASE + seed)
            play = agent.choose_play(PlayerView(st, 0)) or []
            key = ",".join(str(c.id) for c in sorted(play, key=lambda x: x.id)) \
                if play else "PASS"
            idx = next((i for i, c in enumerate(cands) if _key(c) == key), None)
        except Exception:
            idx = None
        rows[name] = {"value": values[idx] if idx is not None else None,
                      "hit": (1 if idx is not None and values[idx] == best else 0),
                      "chosen": idx is not None}
    return {"seed": seed, "n_candidates": len(cands), "best": best,
            "values": values, "rows": rows}


def _deciders():
    from guandan.ai.mc_decider import MCDecider
    from guandan.ai.sampler import create_sampler
    from guandan.ai.candidate_enum import TopNEnumerator
    from guandan.ai.models.informed_scorer import InformedScorer
    from guandan.ai.agent import BlindAgent

    def _mc(samples=32):
        return MCDecider(sampler=create_sampler("random"),
                         inner=InformedScorer(),
                         enumerator=TopNEnumerator(top_n=5, pre_scorer="blind"),
                         num_samples=samples, time_limit_ms=3000)

    def _bot():
        return _bot_agent(0)

    return [("blind", lambda: BlindAgent()), ("mc-32", _mc), ("danlm-bot", _bot)]


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    base = int(sys.argv[3]) if len(sys.argv) > 3 else 5000
    mode = sys.argv[4] if len(sys.argv) > 4 else "response"
    metric = sys.argv[5] if len(sys.argv) > 5 else "win"

    deciders = _deciders()
    names = [n for n, _ in deciders]
    import concurrent.futures as cf
    points = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(eval_point, base + i, names, mode, metric)
                for i in range(n)]
        for f in futs:
            r = f.result()
            if r:
                points.append(r)
    if not points:
        print("no usable positions")
        return

    print(f"positions={len(points)} mode={mode} bot={BOT} keep={KEEP} "
          f"mean_candidates={sum(p['n_candidates'] for p in points)/len(points):.2f}")
    print(f"\n{'decider':14s} {'mean_value':>10s} {'regret':>8s} {'opt_hit':>8s} {'decided':>8s}")
    for name, _ in deciders:
        vals = [p["rows"][name]["value"] for p in points
                if p["rows"][name]["value"] is not None]
        hits = [p["rows"][name]["hit"] for p in points
                if p["rows"][name]["value"] is not None]
        if not vals:
            print(f"{name:14s} {'-':>10s} {'-':>8s} {'-':>8s} {0:>8d}")
            continue
        regret = sum(p["best"] - p["rows"][name]["value"] for p in points
                     if p["rows"][name]["value"] is not None) / len(vals)
        print(f"{name:14s} {sum(vals)/len(vals):10.3f} {regret:8.3f} "
              f"{sum(hits)/len(hits):8.3f} {len(vals):8d}")
    path = os.path.join("data", "bench",
                        f"response_external_{mode}_"
                        f"{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"bot": BOT, "keep": KEEP, "mode": mode,
                   "points": points}, f)
    print(f"results saved -> {path}")
    _persist(points, mode, deciders)


def _persist(points, mode, deciders):
    """Feed the benchmark chart (decision_bench series) as the other
    decision-level benchmarks do."""
    try:
        from guandan.eval import store as eval_store
        configs = {}
        for name, _ in deciders:
            vals = [p["rows"][name]["value"] for p in points
                    if p["rows"][name]["value"] is not None]
            hits = [p["rows"][name]["hit"] for p in points
                    if p["rows"][name]["value"] is not None]
            if not vals:
                continue
            configs[name] = {
                "n": len(vals),
                "mean_value": sum(vals) / len(vals),
                "mean_win_rate": sum(vals) / len(vals),
                "top1_rate": sum(hits) / len(hits),
                "mean_regret": sum(p["best"] - p["rows"][name]["value"]
                                   for p in points
                                   if p["rows"][name]["value"] is not None)
                                / len(vals),
            }
        rid = eval_store.store_run(
            "decision_bench",
            params={"benchmark": f"external_bot_{mode}", "bot": BOT,
                    "stage": "external-yardstick"},
            result={"benchmark": f"external_bot_{mode}", "n_points": len(points),
                    "configs": configs},
            notes="decision value under the vendored DanLM bot's policy")
        print(f"eval store run id -> {rid}")
    except Exception as e:
        print(f"store persist skipped: {e}")


if __name__ == "__main__":
    main()

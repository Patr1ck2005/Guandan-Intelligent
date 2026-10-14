"""Which evaluator captures the opening-RESPONSE headroom?

Motivation (RESEARCH_NOTES 21/24 + the opening-arms rerun of 2026-10-13): the
drift curve puts -0.20 of the -0.457 levels/round deficit into decisions 2-4
of a round, i.e. RESPONSES, while the opening LEAD choice is already worth
about what the vendored bot gets (+0.18..+0.24 vs +0.20 on the same 30
positions). The lead has an arms instrument; responses never did - this is
it, mirroring tools/diag_opening_arms.py:

  * seat 1 leads (a random legal structure with >= 2 cards, the same driver
    convention as tools/bench_response_external.py), seats 2/3 pass;
  * every legal response for seat 0 - including PASS - is valued by the
    external yardstick (_value_after: the vendored bot plays the rest of the
    round on all four seats, graded level payoff);
  * each arm then plays the position and is scored by the value of its own
    choice, its rank inside the candidate set, and whether it hit the best.

Usage:
    python tools/diag_response_arms.py [positions] [workers] [samples]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from tools.bench_response_external import _bot_agent, _harvest, _value_after
from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent
from guandan.ai.agent import _enumerate_responses, _generate_lead_candidates
from guandan.combo_finder import ComboFinder
from guandan.rules import RulesEngine
from guandan.state_utils import apply_play

SAMPLE_GRID = (8,)


def response_view(st):
    """PlayerView for seat 0 WITH the pass history the harvest implied.

    The ConstrainedSampler reads view.tracker._pass_history; the harvested
    states (seat 1 leads, seats 2/3 pass) only recorded passes on the
    TableState, so without this the tracker is None and a constrained-sampler
    arm silently degrades to the random sampler - a bit-identical fake
    control. The log here mirrors exactly what the harvest did.
    """
    from guandan.ai.action_log import ActionLog
    lead = st.table.current_combo
    if lead is None or st.table.last_played_player < 0:
        return view
    log = ActionLog()
    leader = st.table.last_played_player
    log.record_play(trick_id=st.trick_number, player=leader,
                    cards=list(lead.cards), combo=lead)
    p = (leader + 1) % 4
    while p != 0:                       # the pass chain up to seat 0
        log.record_pass(trick_id=st.trick_number, player=p, table_combo=lead)
        p = (p + 1) % 4
    return PlayerView(st, 0, action_log=log)

BOMB_TYPES = None


def _harvest_bomb_response(seed):
    """Like _harvest_response, but seat 1 leads a random BOMB.

    Motivation (27.2 by-type): every arm answers an opening bomb badly
    (we -0.14..-0.31, bot +0.528 at n=2). This mode samples that vein
    directly: the legal answers are a bigger bomb, a rocket, or PASS.
    """
    global BOMB_TYPES
    if BOMB_TYPES is None:
        from guandan.combo import BOMB_TYPES as BT
        BOMB_TYPES = BT
    rng = random.Random(seed)
    st = _harvest(seed, "response", None, True)
    if st is None:
        return None
    finder = ComboFinder(st.hands[1], st.level)
    leads = [c for c in _generate_lead_candidates(finder, st.hands[1])
             if c.combo_type in BOMB_TYPES]
    if not leads:
        return None
    lead = rng.choice(leads)
    apply_play(st, 1, lead)
    for seat in (2, 3):
        st.table.record_pass(seat)
        st.current_player = (seat + 1) % 4
    if st.current_player != 0:
        return None
    return st


def _harvest_response(seed):
    """A genuine 27-card round start where seat 0 must RESPOND to a lead."""
    rng = random.Random(seed)
    st = _harvest(seed, "response", None, True)   # full hands, empty table
    if st is None:
        return None
    finder = ComboFinder(st.hands[1], st.level)
    leads = [c for c in _generate_lead_candidates(finder, st.hands[1])
             if c.length >= 2]
    if not leads:
        return None
    lead = rng.choice(leads)
    apply_play(st, 1, lead)
    for seat in (2, 3):
        st.table.record_pass(seat)
        st.current_player = (seat + 1) % 4
    if st.current_player != 0:
        return None
    return st


def _legal_combo(st, cards):
    if not cards:
        return None
    res = RulesEngine(st.level).validate_play(
        cards=list(cards), hand=st.hands[0], table_state=st.table,
        player_id=0, finished_positions=st.finished_positions)
    return res.resolved_combo if res.is_legal else None


def eval_point(args):
    seed, samples, mode = (args + ("normal",))[:3] \
        if len(args) < 3 else args
    st = (_harvest_bomb_response(seed) if mode == "bomb"
          else _harvest_response(seed))
    if st is None:
        return None
    finder = ComboFinder(st.hands[0], st.level)
    cands = [None] + list(_enumerate_responses(
        st.hands[0], st.table.current_combo, finder, st.level))
    if len(cands) < 3:
        return None
    key_val = {}
    for c in cands:
        v = _value_after(st, c, "level")
        key_val["PASS" if c is None else
                tuple(sorted(x.id for x in c.cards))] = v
    vals = sorted(key_val.values(), reverse=True)
    med = vals[len(vals) // 2]

    arms = {
        "blind": build_player_agent({"id": "blind"}),
        "bot": _bot_agent(0),
    }
    for s in SAMPLE_GRID:
        arms[f"mc-inf-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "informed", "enumerator": "top_n"})
        arms[f"mc-blind-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "blind", "enumerator": "top_n"})
        arms[f"mc-fast-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "fast", "enumerator": "top_n"})
        # pass_high variant (commit c7f62b7): the fast policy passes instead
        # of outrunning a TEAMMATE when the minimal beat is a high card (>=K).
        # Screened here before any panel is spent on it.
        arms[f"mc-fast-hb-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "fast", "enumerator": "top_n",
            "inner.beat_over_teammate": "pass_high"})
        # Constrained sampler arm: determinizations honor pass history
        # (response_view attaches the log). The instrument trap this arm
        # existed to avoid: without the log the sampler silently degrades to
        # random and the arm is a bit-identical fake control.
        arms[f"mc-fast-cs-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "fast", "enumerator": "top_n", "sampler": "constrained"})
        # EPIMC-lite: ONE public-information (blind) ply at the top of the
        # rollout, then the fast policy. The response disaster of the fully
        # informed inner is fusion; check whether a single blind ply on the
        # cheap policy recovers any of the bot's edge (costs ~one blind step
        # per simulation, ~0.2ms).
        arms[f"mc-fast-f1-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "fast", "enumerator": "top_n", "fusion_depth": 1})
    row = {"seed": seed, "lead_type": st.table.current_combo.combo_type.name,
           "lead_size": st.table.current_combo.length, "n": len(cands),
           "median": med, "max": vals[0], "mean": sum(vals) / len(vals)}
    for name, agent in arms.items():
        random.seed(seed)
        play = agent.choose_play(response_view(st)) or []
        key = "PASS" if not play else tuple(sorted(x.id for x in play))
        if key in key_val:
            row[name] = key_val[key]
            row[f"{name}_rank"] = sorted(key_val.values(),
                                         reverse=True).index(key_val[key]) + 1
        else:
            combo = _legal_combo(st, play)
            row[name] = (_value_after(st, combo, "level")
                         if combo is not None else None)
            row[f"{name}_rank"] = None
    row["PASS"] = key_val.get("PASS")
    return row


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    samples = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    mode = sys.argv[4] if len(sys.argv) > 4 else "normal"
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        for f in [ex.submit(eval_point, (96000 + i, samples, mode))
                  for i in range(n)]:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    print(f"opening-response positions={N} samples={samples} mode={mode} "
          f"mean candidates={sum(r['n'] for r in rows)/N:.1f}")
    print(f"  {'arm':14s} {'mean value':>11s} {'vs set mean':>12s} "
          f"{'mean rank':>10s} {'best-in-set':>12s}")
    base_mean = sum(r["mean"] for r in rows) / N
    ordered = ["blind", "bot"]
    for s in SAMPLE_GRID:
        ordered += [f"mc-inf-{s}", f"mc-blind-{s}", f"mc-fast-{s}",
                    f"mc-fast-hb-{s}", f"mc-fast-cs-{s}", f"mc-fast-f1-{s}"]
    for arm in ordered:
        vs = [r[arm] for r in rows if r.get(arm) is not None]
        rk = [r[f"{arm}_rank"] for r in rows if r.get(f"{arm}_rank")]
        if not vs:
            print(f"  {arm:14s} no valued choices")
            continue
        best = sum(1 for r in rows
                   if r.get(arm) is not None and r[arm] >= r["max"] - 1e-9) / N
        print(f"  {arm:14s} {sum(vs)/len(vs):11.4f} "
              f"{sum(vs)/len(vs) - base_mean:+12.4f} "
              f"{(sum(rk)/len(rk) if rk else float('nan')):10.2f} "
              f"{100*best:11.1f}%")
    # PASS diagnostics: how much is passing worth, and who passes?
    pass_vals = [r["PASS"] for r in rows if r.get("PASS") is not None]
    if pass_vals:
        print(f"  PASS mean value {sum(pass_vals)/len(pass_vals):+.4f} "
              f"(set mean {base_mean:+.4f})")
    print(f"  {'set max':14s} {sum(r['max'] for r in rows)/N:11.4f} "
          f"{sum(r['max'] for r in rows)/N - base_mean:+12.4f}  (oracle)")

    # Paired bootstrap on arm differences (positions are shared, so the
    # comparison is paired; 4000 resamples, 95% CI - same convention as
    # tools/panel_matrix.py).
    rng = random.Random(7)
    usable = [a for a in ordered
              if any(r.get(a) is not None for r in rows)]
    print("  paired diffs (A - B), 95% CI:")
    for i, a in enumerate(usable):
        for b in usable[i + 1:]:
            diffs = [r[a] - r[b] for r in rows
                     if r.get(a) is not None and r.get(b) is not None]
            if len(diffs) < 8:
                continue
            boots = []
            for _ in range(4000):
                s = [diffs[rng.randrange(len(diffs))]
                     for _ in range(len(diffs))]
                boots.append(sum(s) / len(s))
            boots.sort()
            lo, hi = boots[100], boots[3899]
            sig = "SIG" if (lo > 0 or hi < 0) else "   "
            print(f"    {a:12s} - {b:12s} {sum(diffs)/len(diffs):+8.4f} "
                  f"[{lo:+8.4f},{hi:+8.4f}] {sig}")
    path = os.path.join("data", "bench",
                        f"response_arms_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

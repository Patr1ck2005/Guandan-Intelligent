"""Which evaluator captures the opening-lead headroom?

Measured (section 22): at opening leads the candidate set spreads over ~1
level (mean -0.17, best +0.86), a random pick from the set scores -0.17, our
scorer's pick only +0.084 above that, and the bot's +0.117. Both policies are
close to random here while the available headroom is ~0.9 levels - so the
opening lead is the highest-value decision in the game and almost nobody is
capturing it.

This runs several evaluators over the SAME opening positions and values each
choice with the external yardstick, so the arms can be compared by rank inside
their own candidate set. The candidate set is identical for every arm (the
lead generator with a widened space), so the comparison is apples to apples.

Arms: our heuristic (blind), the vendored bot, MCDecider with an INFORMED
rollout, MCDecider with a PUBLIC-INFORMATION (blind) rollout, and a random
pick as the floor.

Usage:
    python tools/diag_opening_arms.py [positions] [workers] [samples]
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
from guandan.ai.agent import _generate_lead_candidates
from guandan.combo_finder import ComboFinder
from guandan.rules import RulesEngine

SAMPLE_GRID = (8,)
# The enumerator width is a DIFFERENT lever from the generator width tested in
# section 19: the generator decides what blind may play, the enumerator
# decides what the SEARCH is allowed to evaluate. Measured recall of the
# externally-best opening lead inside the blind pre-score order is only 50% at
# the default top-5 (section 23), 75% at top-12 - so ~24% of the opening
# headroom is discarded before any rollout happens.
TOP_N_GRID = (5,)
# Opening small-lead preference (section 24): the externally-best opening lead
# is a SINGLE in 62% of positions and a PAIR in 25%, while our policy and the
# bot both open with big structures.
SMALL_LEAD_GRID = (0, 2, 5)


def _legal_combo(st, cards):
    if not cards:
        return None
    res = RulesEngine(st.level).validate_play(
        cards=list(cards), hand=st.hands[0], table_state=st.table,
        player_id=0, finished_positions=st.finished_positions)
    return res.resolved_combo if res.is_legal else None


def eval_point(args):
    seed, samples = args
    st = _harvest(seed, "lead", None, True)
    if st is None:
        return None
    view = PlayerView(st, 0)
    finder = ComboFinder(st.hands[0], st.level)
    cands = list(_generate_lead_candidates(finder, st.hands[0], 13))
    if len(cands) < 3:
        return None
    key_val = {}
    for c in cands:
        v = _value_after(st, c, "level")
        key_val[tuple(sorted(x.id for x in c.cards))] = v
    vals = sorted(key_val.values(), reverse=True)
    med = vals[len(vals) // 2]

    arms = {
        "blind": build_player_agent({"id": "blind"}),
        "bot": _bot_agent(0),
    }
    # Determinism matters more than arm count here. Two runs of this tool
    # disagreed arm by arm (mc-inf-64: +0.158 vs +0.247) even after seeding
    # the global RNG before every arm: the cause is NOT the RNG but the
    # wall-clock budget - how many samples MC completes inside
    # time_limit_ms depends on machine load, so a time-capped arm is only
    # reproducible in distribution. These arms therefore use a LARGE deadline
    # with a small fixed sample count, so the SAMPLE COUNT is the binding
    # constraint and the run is exactly reproducible (verified by running the
    # tool twice and diffing).
    for s in SAMPLE_GRID:
        arms[f"mc-inf-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "informed", "enumerator": "top_n"})
        arms[f"mc-blind-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "blind", "enumerator": "top_n"})
        # Fast rollout inner (2026-10-13): on responses it matched mc-blind's
        # value at 1/28 of the cost (tools/diag_response_arms.py); this arm
        # checks the lead side before any panel is spent on it.
        arms[f"mc-fast-{s}"] = build_player_agent({
            "id": "mc", "num_samples": s, "time_limit_ms": 120000,
            "inner": "fast", "enumerator": "top_n"})
    for tn in TOP_N_GRID:
        arms[f"mc-i8-tn{tn}"] = build_player_agent({
            "id": "mc", "num_samples": 8, "time_limit_ms": 10000,
            "top_n": tn, "inner": "informed", "enumerator": "top_n"})
    # Opening small-lead preference (section 24): the externally-best opening
    # lead is a single/pair in 87% of sampled positions while our policy opens
    # with big structures. Section 18's length penalty was tested on 14-card
    # states, so the full-hand opening regime is new ground.
    for w in SMALL_LEAD_GRID:
        arms[f"blind-sl{w}"] = build_player_agent(
            {"id": "blind", "opening_small_lead": w})
    row = {"seed": seed, "n": len(cands), "median": med, "max": vals[0],
           "mean": sum(vals) / len(vals)}
    for name, agent in arms.items():
        # CRITICAL: every arm must start from the SAME RNG state. MCDecider
        # draws its determinization pool from the global `random` module, so
        # without this the arms contaminate each other through the shared
        # stream: the same configuration measured +0.158 and +0.247 in two
        # runs (the second had a different arm ORDER), and the "sample-count
        # sweet spot" it produced was an artifact of position in the loop.
        random.seed(seed)
        play = agent.choose_play(view) or []
        key = tuple(sorted(x.id for x in play))
        # the arm may pick a card set outside the sampled candidate list
        if key in key_val:
            row[name] = key_val[key]
            row[f"{name}_rank"] = sorted(key_val.values(),
                                        reverse=True).index(key_val[key]) + 1
        else:
            combo = _legal_combo(st, play)
            row[name] = (_value_after(st, combo, "level")
                         if combo is not None else None)
            row[f"{name}_rank"] = None
    return row


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    samples = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        for f in [ex.submit(eval_point, (95000 + i, samples))
                  for i in range(n)]:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    print(f"opening-lead positions={N} samples={samples} "
          f"mean candidates={sum(r['n'] for r in rows)/N:.1f}")
    print(f"  {'arm':14s} {'mean value':>11s} {'vs set mean':>12s} "
          f"{'mean rank':>10s} {'best-in-set':>12s}")
    base_mean = sum(r["mean"] for r in rows) / N
    ordered = ["blind", "bot"]
    for s in SAMPLE_GRID:
        ordered += [f"mc-inf-{s}", f"mc-blind-{s}", f"mc-fast-{s}"]
    for tn in TOP_N_GRID:
        ordered.append(f"mc-i8-tn{tn}")
    for w in SMALL_LEAD_GRID:
        ordered.append(f"blind-sl{w}")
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
    print(f"  {'set max':14s} {sum(r['max'] for r in rows)/N:11.4f} "
          f"{sum(r['max'] for r in rows)/N - base_mean:+12.4f}  (oracle)")
    path = os.path.join("data", "bench",
                        f"opening_arms_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

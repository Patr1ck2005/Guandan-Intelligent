"""Opening decisions head to head: what does the bot choose that we do not?

Section 21 localised the deficit to the opening (56% of a round's damage
inside our first four decisions). The structure guard was an ACTIVE mechanism
(it changed 14% of opening decisions, measured) and still did not help, so the
opening mistake is not "breaking the planned decomposition".

This compares the two policies at the SAME opening positions, decision by
decision, with the external yardstick (the bot plays out the round) as the
judge, and records what each side actually leads - combo type and length - so
the difference can be named rather than guessed. It also measures the value
gap of the FIRST decision, which the drift curve put at ~0.05 levels.

Usage:
    python tools/diag_opening_choice.py [positions] [workers] [bot]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import random
import sys
import time
from collections import Counter

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from tools.bench_response_external import (_bot_agent, _harvest, _value_after)
from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent


def eval_point(args):
    seed, bot_id = args
    st = _harvest(seed, "lead", None, True)      # genuine full hand
    if st is None:
        return None
    view = PlayerView(st, 0)
    ours = build_player_agent({"id": "blind"}).choose_play(view) or []
    theirs = _bot_agent(0).choose_play(view) or []

    def describe(cards):
        if not cards:
            return ("PASS", 0)
        from guandan.combo_parser import ComboParser
        from guandan.rules import RulesEngine
        res = RulesEngine(st.level).validate_play(
            cards=list(cards), hand=st.hands[0], table_state=st.table,
            player_id=0, finished_positions=st.finished_positions)
        if not res.is_legal or res.resolved_combo is None:
            return ("ILLEGAL", len(cards))
        return (res.resolved_combo.combo_type.name, len(cards))

    cands = []
    from guandan.ai.agent import _generate_lead_candidates
    from guandan.combo_finder import ComboFinder
    finder = ComboFinder(st.hands[0], st.level)
    cands = list(_generate_lead_candidates(finder, st.hands[0], 13))

    def value(cards):
        if not cards:
            return None
        from guandan.rules import RulesEngine
        res = RulesEngine(st.level).validate_play(
            cards=list(cards), hand=st.hands[0], table_state=st.table,
            player_id=0, finished_positions=st.finished_positions)
        if not res.is_legal:
            return None
        return _value_after(st, res.resolved_combo, "level")

    v_ours, v_theirs = value(ours), value(theirs)
    # Value EVERY candidate in our own lead set so the comparison is a RANK
    # comparison rather than "against the in-sample maximum" (which is
    # selection-biased and not achievable).
    table = []
    for c in cands:
        v = value(list(c.cards))
        table.append((v if v is not None else None,
                      tuple(sorted(x.id for x in c.cards))))
    vals = [v for v, _ in table if v is not None]
    if not vals:
        return None
    vals_sorted = sorted(vals)
    median = vals_sorted[len(vals_sorted) // 2]

    def rank_of(cards):
        if not cards:
            return None
        key = tuple(sorted(x.id for x in cards))
        for i, (v, k) in enumerate(sorted(
                [(v, k) for v, k in table if v is not None],
                key=lambda t: -t[0])):
            if k == key:
                return i + 1
        return None

    return {"seed": seed, "ours": describe(ours), "theirs": describe(theirs),
            "v_ours": v_ours, "v_theirs": v_theirs,
            "n_cands": len(vals), "mean": sum(vals) / len(vals),
            "median": median, "max": max(vals),
            "rank_ours": rank_of(ours), "rank_theirs": rank_of(theirs)}


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    bot_id = sys.argv[3] if len(sys.argv) > 3 else "fin-njupt-guandan-ai"
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        for f in [ex.submit(eval_point, (94000 + i, bot_id))
                  for i in range(n)]:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    ok = [r for r in rows if r["v_ours"] is not None
          and r["v_theirs"] is not None]
    print(f"positions={N} (both valued: {len(ok)}) bot={bot_id} "
          f"| first-decision level payoff")
    if ok:
        vo = sum(r["v_ours"] for r in ok) / len(ok)
        vt = sum(r["v_theirs"] for r in ok) / len(ok)
        print(f"  ours  {vo:+.4f}   bot {vt:+.4f}   gap {vo - vt:+.4f}")
        better = sum(1 for r in ok if r["v_ours"] > r["v_theirs"])
        same = sum(1 for r in ok if r["v_ours"] == r["v_theirs"])
        print(f"  positions where ours is better: {better}/{len(ok)}, "
              f"equal: {same}")
        mean = sum(r["mean"] for r in rows) / N
        med = sum(r["median"] for r in rows) / N
        mx = sum(r["max"] for r in rows) / N
        print(f"  candidate set (mean/median/max, n={rows[0]['n_cands']}): "
              f"{mean:+.4f} / {med:+.4f} / {mx:+.4f}")
        print(f"  regret vs the set maximum: ours "
              f"{mx - vo:+.4f}  bot {mx - vt:+.4f}")
        print(f"  vs a RANDOM pick from the set (mean): ours "
              f"{vo - mean:+.4f}  bot {vt - mean:+.4f}")
        for name, key in (("ours", "rank_ours"), ("bot", "rank_theirs")):
            rs = [r[key] for r in rows if r.get(key)]
            if rs:
                pct = sum((r["n_cands"] - x) / max(1, r["n_cands"] - 1)
                          for r, x in zip(
                              [r for r in rows if r.get(key)], rs)) / len(rs)
                print(f"  {name:5s} mean rank in the set "
                      f"{sum(rs)/len(rs):.2f} of {rows[0]['n_cands']} "
                      f"(top-{100*pct:.0f}% percentile)")
    for side in ("ours", "theirs"):
        c = Counter(r[side][0] for r in rows)
        lens = Counter(r[side][1] for r in rows)
        print(f"  {side:6s} combo types {dict(c.most_common(6))}")
        print(f"  {side:6s} lengths     {dict(sorted(lens.items()))}")
    path = os.path.join("data", "bench",
                        f"opening_choice_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

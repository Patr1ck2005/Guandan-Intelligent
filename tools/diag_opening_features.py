"""What does the bot see in an opening lead that we do not?

The external bot is the best opening-lead evaluator measured so far (section
23: +0.178 over the set mean, mean rank 8.35 of 31, 30% best-in-set, against
blind's +0.078 / 9.55 / 25% and MC's +0.178 / 10.20 / 25%). The goal explicitly
allows imitating it, so before inventing a mechanism this asks the data WHICH
INTERPRETABLE FEATURE separates good opening leads from bad ones.

For every candidate of a full-hand opening lead it records the external value
(bot plays the round out - deterministic, no sampling) and a small set of
hand-computable features, then reports:

  * each feature's correlation with the external value across candidates;
  * how the bot's chosen lead and ours differ on those features;
  * the value of the best candidate within each feature-defined subset, which
    says whether a feature could be turned into a filter or a term.

Features are deliberately the kind a few-hyperparameter model can use: lead
length, combo type, whether the lead BREAKS a planned structure, resulting
hand count, control cards kept, and whether the lead is the lowest of its kind.

Usage:
    python tools/diag_opening_features.py [positions] [workers] [lead_space]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import statistics
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.card import Rank
from guandan.combo_parser import ComboParser
from guandan.combo_finder import ComboFinder
from guandan.rules import RulesEngine
from guandan.ai.agent import _generate_lead_candidates
from guandan.ai.hand_eval import estimate_rounds
from guandan.ai.hand_plan import broken_structures, plan_hand
from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent
from tools.bench_response_external import _bot_agent, _harvest, _value_after


def _features(hand, level, combo, plan):
    cards = list(combo.cards)
    used = {c.id for c in cards}
    after = tuple(c for c in hand if c.id not in used)
    parser = ComboParser(level)
    parsed = parser.parse(cards)
    ctype = parsed.combo_type.name if parsed else "?"
    control_ranks = {Rank.BIG_JOKER, Rank.SMALL_JOKER}
    level_cards = [c for c in hand if c.is_wild(level)]
    control_before = sum(1 for c in hand
                         if c.rank in control_ranks or c.is_wild(level))
    control_after = sum(1 for c in after
                        if c.rank in control_ranks or c.is_wild(level))
    same_type_ranks = []
    if parsed is not None:
        for c in hand:
            p = parser.parse([c])
            if p is not None and p.combo_type == parsed.combo_type:
                same_type_ranks.append(c.rank.value)
    return {
        "length": combo.length,
        "ctype": ctype,
        "main_rank": float(getattr(combo.main_rank, "value", 0)),
        "breaks": broken_structures(combo, plan),
        "rounds_after": estimate_rounds(after, level),
        "control_kept": control_after,
        "control_delta": control_before - control_after,
        "level_cards_kept": sum(1 for c in after if c.is_wild(level)),
        "level_cards_used": sum(1 for c in cards if c.is_wild(level)),
        "cards_after": len(after),
        "is_lowest_of_type": int(bool(same_type_ranks)
                                 and combo.main_rank.value
                                 <= min(same_type_ranks)),
        "is_highest_of_type": int(bool(same_type_ranks)
                                  and combo.main_rank.value
                                  >= max(same_type_ranks)),
    }


NUMERIC = ("length", "main_rank", "breaks", "rounds_after", "control_kept",
           "control_delta", "level_cards_kept", "level_cards_used",
           "cards_after", "is_lowest_of_type", "is_highest_of_type")


def eval_point(args):
    seed, lead_space = args
    st = _harvest(seed, "lead", None, True)
    if st is None:
        return None
    hand = st.hands[0]
    level = st.level
    finder = ComboFinder(hand, level)
    cands = list(_generate_lead_candidates(finder, hand, lead_space))
    if len(cands) < 6:
        return None
    plan = plan_hand(tuple(hand), level)
    view = PlayerView(st, 0)
    ours = build_player_agent({"id": "blind"}).choose_play(view) or []
    theirs = _bot_agent(0).choose_play(view) or []
    rows = []
    for c in cands:
        v = _value_after(st, c, "level")
        f = _features(hand, level, c, plan)
        f["value"] = v
        f["key"] = tuple(sorted(x.id for x in c.cards))
        rows.append(f)
    ok = {(r["key"]): r for r in rows}
    for r in rows:
        r["seed"] = seed
    return {"seed": seed, "rows": rows,
            "ours": ok.get(tuple(sorted(x.id for x in ours))),
            "theirs": ok.get(tuple(sorted(x.id for x in theirs)))}


def _spearman(xs, ys):
    """Rank correlation (ties averaged) - the right question per position:
    can this feature ORDER the candidates of THIS hand by value?"""
    if len(xs) < 4:
        return None

    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r
    rx, ry = ranks(xs), ranks(ys)
    return _corr(rx, ry)


def _corr(xs, ys):
    if len(xs) < 3 or len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    mx, my = statistics.mean(xs), statistics.mean(ys)
    num = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    dx = sum((a - mx) ** 2 for a in xs) ** 0.5
    dy = sum((b - my) ** 2 for b in ys) ** 0.5
    return num / (dx * dy) if dx and dy else None


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    lead_space = int(sys.argv[3]) if len(sys.argv) > 3 else 13
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        for f in [ex.submit(eval_point, (97000 + i, lead_space))
                  for i in range(n)]:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    allrows = [r for pos in rows for r in pos["rows"]]
    N = len(rows)
    print(f"positions={N} candidate-values={len(allrows)} "
          f"lead_space={lead_space}")

    print("\n  feature correlation with the EXTERNAL value (all candidates):")
    vals = [r["value"] for r in allrows]
    corrs = []
    for feat in NUMERIC:
        xs = [r[feat] for r in allrows]
        c = _corr(xs, vals)
        if c is not None:
            corrs.append((abs(c), c, feat))
    for _, c, feat in sorted(corrs, reverse=True):
        print(f"    {feat:20s} r = {c:+.3f}")

    # The pooled correlation above mixes DIFFERENT hands together. The
    # decision-relevant question is whether a feature can order the
    # candidates of the SAME hand, so compute it per position and average.
    print("\n  WITHIN-POSITION rank correlation (mean over positions) - can the "
          "feature rank this hand's leads?")
    within = {}
    for pos in rows:
        rs = pos["rows"]
        ys = [r["value"] for r in rs]
        for feat in NUMERIC:
            s = _spearman([r[feat] for r in rs], ys)
            if s is not None:
                within.setdefault(feat, []).append(s)
    for feat, ss in sorted(within.items(),
                           key=lambda kv: -abs(statistics.mean(kv[1]))):
        m = statistics.mean(ss)
        print(f"    {feat:20s} mean rho = {m:+.3f}  (n={len(ss)})")

    print("\n  which combo type is the ARGMAX of each position?")
    best_types = {}
    for pos in rows:
        b = max(pos["rows"], key=lambda r: r["value"])
        best_types[b["ctype"]] = best_types.get(b["ctype"], 0) + 1
    tot = sum(best_types.values()) or 1
    for t, k in sorted(best_types.items(), key=lambda kv: -kv[1]):
        print(f"    {t:18s} {k:3d} / {tot}  ({100*k/tot:.0f}%)")

    # combo type: mean value per type, versus how often it is played
    by_type = {}
    for r in allrows:
        by_type.setdefault(r["ctype"], []).append(r["value"])
    print("\n  per combo type: mean external value (n candidates)")
    for t, vs in sorted(by_type.items(), key=lambda kv: -statistics.mean(kv[1])):
        if len(vs) >= 8:
            print(f"    {t:18s} {statistics.mean(vs):+.3f}  (n={len(vs)})")

    print("\n  bot's opening leads vs ours, on the numeric features "
          "(mean over positions where both were in the set):")
    pairs = [(p["theirs"], p["ours"]) for p in rows
             if p.get("theirs") and p.get("ours")]
    print(f"    positions with both: {len(pairs)}")
    if pairs:
        for feat in ("value",) + NUMERIC:
            b = statistics.mean(t[feat] for t, _ in pairs)
            o = statistics.mean(o[feat] for _, o in pairs)
            flag = "  <<<" if abs(b - o) > 0.15 * (abs(b) + 1e-9) else ""
            print(f"    {feat:20s} bot {b:8.3f}   ours {o:8.3f}{flag}")
    path = os.path.join("data", "bench",
                        f"opening_features_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump([{k: v for k, v in r.items() if k != "key"}
                   for r in allrows], f, ensure_ascii=False)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

"""Do interpretable features predict RESPONSE value? (lead-side twin: §24)

On opening LEADS no structural feature predicted external value (pooled
|r| <= 0.08, RESEARCH_NOTES 24) - the lead headroom was context, not cards.
The response side is untested, and it is where the deficit lives (27.2), so
before building a response-value mechanism, check whether anything
interpretable correlates with response value at all.

Runs OFFLINE on data/bench/response_recall.json (27 positions, every legal
response valued by the external yardstick): rebuilds each position
deterministically, computes candidate features, and reports pooled Pearson
|r| plus within-position Spearman rank correlations (the §24 convention,
which removes the between-position value level and keeps only the ordering
signal).

Usage:
    python tools/diag_response_features.py
"""

from __future__ import annotations

import glob
import json
import math
import sys
from collections import defaultdict

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.ai.params import DEFAULT_PARAMS
from guandan.ai.hand_eval import estimate_rounds
from guandan.card import Card, Rank
from guandan.combo_finder import ComboFinder
from guandan.ai.agent import _enumerate_responses
from tools.diag_response_arms import _harvest_response

HIGH = {Rank.A, Rank.K, Rank.Q, Rank.J}


def _features(st, cand, table_combo):
    hand = st.hands[0]
    if cand is None:
        after = hand
        return {"is_pass": 1.0, "main_rank": 0.0, "length": 0.0,
                "is_bomb": 0.0, "uses_wild": 0.0, "rank_gap": 0.0,
                "min_beat": 0.0, "high_kept": sum(
                    1 for c in after if c.rank in HIGH),
                "rounds_after": estimate_rounds(tuple(after), st.level),
                "size_after": len(after)}
    cards = list(cand.cards)
    used = {x.id for x in cards}
    after = tuple(c for c in hand if c.id not in used)
    wild = sum(1 for c in cards if c.rank.value == st.level)
    # is this the minimal beat? (smallest main rank among legal responses of
    # the same type)
    same = [c2 for c2 in _enumerate_responses(
        hand, table_combo, ComboFinder(hand, st.level), st.level)
        if c2.combo_type == cand.combo_type]
    min_rank = min((c2.main_rank.value for c2 in same), default=None)
    feats = {
        "is_pass": 0.0,
        "main_rank": float(cand.main_rank.value),
        "length": float(cand.length),
        "is_bomb": 1.0 if cand.combo_type.name in
                   ("NORMAL_BOMB", "STRAIGHT_FLUSH", "ROCKET") else 0.0,
        "uses_wild": float(wild),
        "rank_gap": float(cand.main_rank.value - table_combo.main_rank.value),
        "min_beat": 1.0 if min_rank is not None
                    and cand.main_rank.value == min_rank else 0.0,
        "high_kept": sum(1 for c in after if c.rank in HIGH),
        "rounds_after": estimate_rounds(tuple(after), st.level),
        "size_after": float(len(after)),
    }
    return feats


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return float("nan")
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return float("nan")
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def _spearman(xs, ys):
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r
    return _pearson(ranks(xs), ranks(ys))


def main() -> None:
    rows = json.load(open("data/bench/response_recall.json",
                          encoding="utf-8"))
    feats_by = defaultdict(lambda: ([], []))   # pooled
    within = defaultdict(list)                 # per-position spearman
    for row in rows:
        st = _harvest_response(row["seed"])
        if st is None:
            continue
        table = st.table.current_combo
        hand = st.hands[0]
        finder = ComboFinder(hand, st.level)
        cands = {tuple(sorted(x.id for x in c.cards)): c
                 for c in _enumerate_responses(hand, table, finder, st.level)}
        cands[()] = None                      # PASS
        vals, names = {}, []
        for key_str, v in row["values"].items():
            key = () if key_str == "PASS" else \
                tuple(int(x) for x in key_str.split(",") if x != "")
            if key not in cands:
                continue
            vals[key] = v
            names.append(key)
        if len(names) < 4:
            continue
        pos_feats = {}
        for key in names:
            f = _features(st, cands[key], table)
            pos_feats[key] = f
            for k, x in f.items():
                feats_by[k][0].append(x)
                feats_by[k][1].append(vals[key])
        for k in pos_feats[names[0]]:
            xs = [pos_feats[key][k] for key in names]
            ys = [vals[key] for key in names]
            if len(set(xs)) > 1:
                within[k].append(_spearman(xs, ys))
    print(f"response features over {len(rows)} saved positions "
          f"(pooled n={len(feats_by['is_pass'][0])})")
    print(f"  {'feature':14s} {'pooled r':>9s} {'within-pos rho':>15s} "
          f"{'n_pos':>6s}")
    for k in sorted(feats_by, key=lambda k: abs(_pearson(*feats_by[k])),
                    reverse=True):
        xs, ys = feats_by[k]
        r = _pearson(xs, ys)
        rhos = [x for x in within.get(k, []) if not math.isnan(x)]
        mr = sum(rhos) / len(rhos) if rhos else float("nan")
        print(f"  {k:14s} {r:+9.3f} {mr:+15.3f} {len(rhos):6d}")
    print("\n(within-position rho removes the between-position value level;")
    print(" near-zero rho across features would repeat the §24 lead verdict:")
    print(" response value is contextual, not card-shaped)")


if __name__ == "__main__":
    main()

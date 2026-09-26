"""Diagnostic: is MC's endgame value estimate NOISY or BIASED?

Context: on the frozen endgame benchmark, mc has higher regret than the
cheap blind heuristic, and neither 8x more samples (mc-512) nor a graded
reward changed that, which rules out pure sampling noise as the cause. This
diagnostic compares MC's per-candidate win-rate estimate against the exact
solver value for the same candidates on the same positions, and reports:

  * rank correlation (Spearman) between MC estimates and exact values
  * how often MC's argmax is the exact-best play
  * accuracy stratified by the exact top-2 gap (near ties vs clear gaps)
  * a calibration table: bin candidates by MC estimate, mean exact value
  * the paired gap MC sees between the exact-best and exact-runner-up

If the correlation is high and errors concentrate in near ties, the
estimator is fine and the loss comes from insufficient discrimination. If
the correlation is low, the rollout value itself is the wrong signal in
endgames and no amount of allocation fixing (SH) can help.

Usage:
    python -m tools.diag_estimator_quality [samples] [workers]
"""

from __future__ import annotations

import json
import os
import random
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.card import Card
from guandan.game_state import GameState
from guandan.ai.candidate_enum import TopNEnumerator
from guandan.ai.mc_decider import MCDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import RandomSampler

BENCH = os.path.join("data", "bench", "decision_points.json")
SAMPLES = 64
POINT_SEED_BASE = 700000


def _state_of(pos):
    hands = tuple(tuple(Card.from_id(cid) for cid in h) for h in pos["hands"])
    return GameState(level=pos["level"], round_number=1, hands=hands,
                     current_player=0, trick_number=1)


def _cand_key(c):
    if c is None:
        return "PASS"
    return ",".join(str(x.id) for x in sorted(c.cards, key=lambda x: x.id))


def eval_point(pos):
    """Use the SOLVER'S OWN candidate generator so that every candidate has
    an exact label (a TopN subset would silently drop the plays the solver
    valued, which made the first version of this diagnostic compare
    different candidate sets)."""
    from guandan.combo_finder import ComboFinder
    from guandan.ai.agent import _generate_lead_candidates

    state = _state_of(pos)
    view = PlayerView(state, 0)
    finder = ComboFinder(view.my_hand, state.level)
    cands = list(_generate_lead_candidates(finder, view.my_hand))
    dec = MCDecider(sampler=RandomSampler(), inner=InformedScorer(),
                    num_samples=SAMPLES, time_limit_ms=600000)
    random.seed(POINT_SEED_BASE + pos["index"])
    pool = dec._build_determinization_pool(view, SAMPLES)
    rows = []
    for c in cands:
        key = _cand_key(c)
        exact = pos["values"].get(key)
        if exact is None:
            continue
        wins = sum(1 for s in pool
                   if dec._run_one_simulation(view, c, None, sampled=s) > 0.5)
        rows.append({"key": key, "exact": exact, "mc": wins / len(pool)})
    return {"index": pos["index"], "rows": rows,
            "n_cands": len(cands)}


def _spearman(xs, ys):
    """Spearman rank correlation with average ranks (no scipy)."""
    n = len(xs)
    if n < 3:
        return None

    def ranks(v):
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = sum((a - mx) ** 2 for a in rx) ** 0.5
    dy = sum((b - my) ** 2 for b in ry) ** 0.5
    return num / (dx * dy) if dx and dy else None


def main() -> None:
    global SAMPLES
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 64
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    SAMPLES = samples
    with open(BENCH, encoding="utf-8") as f:
        points = json.load(f)["points"]

    import concurrent.futures as cf
    results = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(eval_point, points):
            results.append(r)

    corrs, argmax_hits, gaps = [], 0, []
    near = {"n": 0, "hit": 0}
    far = {"n": 0, "hit": 0}
    calib = {}
    paired_gap = []
    best_vs_worst = []
    pooled_mc, pooled_ex = [], []
    n_cands_total = 0
    for r in results:
        rows = r["rows"]
        n_cands_total += r.get("n_cands", len(rows))
        if len(rows) < 2:
            continue
        ex_vals = [x["exact"] for x in rows]
        mc_vals = [x["mc"] for x in rows]
        pooled_mc.extend(mc_vals)
        pooled_ex.extend(ex_vals)
        c = _spearman(mc_vals, ex_vals)
        if c is not None:
            corrs.append(c)
        # tie-aware hit: MC's pick must attain the exact best VALUE
        best_val = max(ex_vals)
        mc_i = max(range(len(rows)), key=lambda i: mc_vals[i])
        hit = int(ex_vals[mc_i] == best_val)
        argmax_hits += hit
        srt = sorted(ex_vals, reverse=True)
        gap = srt[0] - srt[1]
        gaps.append((gap, hit))
        (near if gap <= 1 else far)["n"] += 1
        (near if gap <= 1 else far)["hit"] += hit
        # paired gap MC sees between the exact best and the exact runner-up
        order = sorted(range(len(rows)), key=lambda i: ex_vals[i], reverse=True)
        paired_gap.append(mc_vals[order[0]] - mc_vals[order[1]])
        if len(rows) >= 3:
            best_vs_worst.append(mc_vals[order[0]] - mc_vals[order[-1]])
        for x in rows:
            b = round(x["mc"] * 5) / 5.0     # 5 bins
            calib.setdefault(b, []).append(x["exact"])

    n = len(results)
    print(f"points={n} samples={samples} "
          f"mean_candidates_per_point={n_cands_total / n:.2f}")
    pooled = _spearman(pooled_mc, pooled_ex)
    print(f"pooled Spearman over all {len(pooled_mc)} candidate rows = "
          f"{pooled:+.3f}" if pooled is not None else "pooled Spearman n/a")
    if corrs:
        print(f"mean per-point Spearman(MC estimate, exact value) = "
              f"{sum(corrs) / len(corrs):+.3f}  (n={len(corrs)})")
    print(f"tie-aware argmax == exact-best: {argmax_hits}/{n} = "
          f"{argmax_hits / n:.3f}")
    print(f"  near ties (exact top-2 gap <= 1): {near['hit']}/{near['n']} = "
          f"{near['hit'] / max(1, near['n']):.3f}")
    print(f"  clear gaps (gap >= 2):           {far['hit']}/{far['n']} = "
          f"{far['hit'] / max(1, far['n']):.3f}")
    if paired_gap:
        mg = sum(paired_gap) / len(paired_gap)
        print(f"MC's mean estimate gap (exact-best minus exact-2nd) = "
              f"{mg:+.4f}  (0 would mean MC cannot see the difference at all)")
    if best_vs_worst:
        bw = sum(best_vs_worst) / len(best_vs_worst)
        print(f"MC's mean estimate gap (exact-BEST minus exact-WORST) = "
              f"{bw:+.4f}  (positive = MC prefers the truly better play)")
    print("\ncalibration (MC estimate bin -> mean exact value, n):")
    for b in sorted(calib):
        v = calib[b]
        print(f"  mc~{b:.1f}: exact mean {sum(v) / len(v):+.2f}  (n={len(v)})")


if __name__ == "__main__":
    main()

"""Response-side recall: does the blind pre-score keep the best response?

The lead-side twin of this measurement (RESEARCH_NOTES 23) found the
enumerator discards 24% of the headroom at top-5 and widening cannot recover
it. Responses were never measured - and the response arms (27.2) show a
+0.476 levels/round headroom that nobody but the bot captures, so before
blaming the rollout value again, check the cheap path first: how much value
does the top-5 cut throw away BEFORE any rollout runs?

PASS is never in the enumerator's list (MCDecider appends it separately), so
it is always available and is included here as a candidate.

Usage:
    python tools/diag_response_recall.py [positions] [workers]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.ai.agent import _enumerate_responses
from guandan.ai.candidate_enum import TopNEnumerator
from guandan.ai.params import DEFAULT_PARAMS
from guandan.ai.scorer import score_play
from guandan.combo_finder import ComboFinder
from tools.bench_response_external import _value_after
from tools.diag_response_arms import _harvest_response


def eval_point(seed):
    st = _harvest_response(seed)
    if st is None:
        return None
    hand = st.hands[0]
    finder = ComboFinder(hand, st.level)
    cands = _enumerate_responses(hand, st.table.current_combo, finder,
                                 st.level)
    if not cands:
        return None
    values = {}
    for c in cands:
        values[tuple(sorted(x.id for x in c.cards))] = \
            _value_after(st, c, "level")
    pass_v = _value_after(st, None, "level")
    values["PASS"] = pass_v

    # replicate TopNEnumerator's blind pre-score order (stable sort, ties in
    # enumeration order) and its top-5 cut
    scored = []
    for c in cands:
        used_ids = {x.id for x in c.cards}
        hand_after = tuple(x for x in hand if x.id not in used_ids)
        s = score_play(c, hand, hand_after, st.table.current_combo,
                       st.level, DEFAULT_PARAMS)
        scored.append((c, s))
    scored.sort(key=lambda x: x[1], reverse=True)
    kept = scored[:5]
    kept_keys = {"PASS"} | {tuple(sorted(x.id for x in c.cards))
                            for c, _ in kept}

    best_key = max(values, key=values.get)
    ranks = {}
    order = [tuple(sorted(x.id for x in c.cards)) for c, _ in scored]
    for k, v in values.items():
        ranks[k] = (order.index(k) + 1) if k in order else 0  # 0 = PASS
    return {
        "seed": seed, "n": len(cands),
        "best_key": best_key, "best_value": values[best_key],
        "best_is_pass": best_key == "PASS",
        "best_blind_rank": ranks[best_key],
        "top5_best": max(values[k] for k in kept_keys),
        "all_best": max(values.values()),
        "values": values, "blind_ranks": ranks,
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        for f in [ex.submit(eval_point, 96000 + i) for i in range(n)]:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    print(f"response recall positions={N}")
    in5 = sum(1 for r in rows if r["best_blind_rank"] in (0, 1, 2, 3, 4, 5))
    print(f"  best response inside blind top-5 (or PASS): {in5}/{N} "
          f"= {100*in5/N:.1f}%")
    bp = sum(r["best_blind_rank"] for r in rows
             if not r["best_is_pass"]) / max(1, sum(1 for r in rows
                                                    if not r["best_is_pass"]))
    print(f"  mean blind rank of the best response (non-PASS): {bp:.2f}")
    lost = sum(r["all_best"] - r["top5_best"] for r in rows) / N
    print(f"  value lost to the top-5 cut: {lost:+.4f} levels/position "
          f"(headroom {sum(r['all_best'] - 0 for r in rows)/N:+.4f} abs)")
    n_pass = sum(1 for r in rows if r["best_is_pass"])
    print(f"  PASS is the best choice: {n_pass}/{N} = {100*n_pass/N:.1f}%")
    for r in rows:                       # tuple keys are not JSON-serialisable
        r["values"] = {",".join(map(str, k)) if isinstance(k, tuple) else k: v
                       for k, v in r["values"].items()}
        r["blind_ranks"] = {",".join(map(str, k)) if isinstance(k, tuple)
                            else k: v
                            for k, v in r["blind_ranks"].items()}
        r["best_key"] = (",".join(map(str, r["best_key"]))
                         if isinstance(r["best_key"], tuple) else r["best_key"])
    path = os.path.join("data", "bench", "response_recall.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

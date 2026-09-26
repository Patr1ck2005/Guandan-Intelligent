"""Decision-level regret benchmark — high-power measurement for algorithm changes.

Motivation (research finding, §6): a 20-50 game match has SE(p) ~ 0.08 at
p=0.5, i.e. a 95% CI half-width of ~15pp. That cannot resolve the size of
effect a typical single-decision change produces. This benchmark scores
deciders per DECISION instead of per game, against exact-solver labels, so
the unit of evidence is a labeled position and paired comparisons become
feasible with a few hundred points.

Metric:
  * regret_i = V*(position_i) - V(chosen play)   (exact values, 0-10 scale)
  * top1_i   = 1 if the chosen play attains V*
Positions come from random <=4-card LEAD endgames (same generator as the
synthetic scenario bank); labels come from EndgameExactSolver, which
returns the exact value of EVERY candidate, so no successor search is
needed. Positions whose solve times out are dropped (unreliable labels).

The position set is FROZEN on disk (data/bench/decision_points.json) so
every config is measured on identical points and the comparison is paired;
the summary reports a paired bootstrap CI over positions plus each
config's own mean regret / top-1 rate.

Usage:
    python tools/bench_decision_regret.py build [n] [max_cards]
    python tools/bench_decision_regret.py run
    python tools/bench_decision_regret.py            # build if needed, then run
"""

from __future__ import annotations

import json
import os
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.card import Card
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.eval.scenario_bank import _random_small_hands
from guandan.ai.models.endgame_solver import EndgameExactSolver
from guandan.ai.models.blind_scorer import BlindScorer
from guandan.ai.candidate_enum import FullEnumerator, TopNEnumerator
from guandan.ai.mc_decider import MCDecider
from guandan.ai.ismcts import ISMCTSDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.models.blind_scorer import BlindScorer
from guandan.ai.agent import BlindAgent
from guandan.ai.sampler import create_sampler

BENCH_DIR = os.path.join("data", "bench")
BENCH_FILE = os.path.join(BENCH_DIR, "decision_points.json")
# Every config is run on each point under the SAME RNG seed, so the
# benchmark is reproducible and the paired comparison is variance-reduced
# (a benchmark-level CRN: same sampling stream, different policy).
POINT_SEED_BASE = 700000


def _position_state(pos, level=None):
    hands = tuple(tuple(Card.from_id(cid) for cid in h) for h in pos["hands"])
    return GameState(level=pos["level"] if level is None else level,
                     round_number=1, hands=hands, current_player=0,
                     trick_number=1)


# ----------------------------------------------------------------------
# Frozen position set with exact labels
# ----------------------------------------------------------------------

def _solve_one(args):
    """Worker: solve one random position and return a labeled point or None.

    Module-level so ProcessPoolExecutor can resolve it under Windows spawn
    (run the tool as ``python -m tools.bench_decision_regret`` for the
    parallel path, so workers can import this module).
    """
    seed, max_cards, time_limit_ms = args
    rng = random.Random(seed)
    hands = _random_small_hands(rng, max_cards)
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    view = PlayerView(state, 0)
    solver = EndgameExactSolver(time_limit_ms=time_limit_ms, max_cards=max_cards)
    try:
        res = solver.analyze(view)
    except Exception:
        return None
    cands = res.candidates or []
    if not cands or any((c.detail or {}).get("timed_out") for c in cands):
        return None
    values = {}
    for c in cands:
        key = ",".join(str(i) for i in sorted(c.card_ids)) if c.card_ids else "PASS"
        values[key] = c.detail["exact_value"]
    if len(values) < 2:
        return None
    return {
        "hands": [[c.id for c in h] for h in hands],
        "level": 2,
        "values": values,
        "best_value": max(values.values()),
        "n_candidates": len(values),
    }


def build_parallel(n=200, max_cards=4, seed=90210, time_limit_ms=5000,
                   workers=8):
    """Parallel labeling: each worker solves independent random positions."""
    import concurrent.futures as cf
    os.makedirs(BENCH_DIR, exist_ok=True)
    # Over-provision the attempt budget: some positions solve too slowly.
    tasks = [(seed + 1000 + i, max_cards, time_limit_ms)
             for i in range(int(n * 3))]
    points = []
    it = iter(tasks)
    pending = set()

    def _submit_next(ex):
        try:
            t = next(it)
        except StopIteration:
            return False
        pending.add(ex.submit(_solve_one, t))
        return True

    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        # Sliding window: never queue more than 2x the workers, so a break
        # does not leave hundreds of useless solves running.
        for _ in range(workers * 2):
            if not _submit_next(ex):
                break
        while pending and len(points) < n:
            done, pending = cf.wait(pending, return_when=cf.FIRST_COMPLETED)
            for fut in done:
                res = fut.result()
                if res is not None and len(points) < n:
                    res["index"] = len(points)
                    points.append(res)
                    if len(points) % 20 == 0:
                        print(f"  labeled {len(points)}/{n}", flush=True)
                if len(points) < n:
                    _submit_next(ex)
        for fut in pending:
            fut.cancel()
    with open(BENCH_FILE, "w", encoding="utf-8") as f:
        json.dump({"seed": seed, "max_cards": max_cards,
                   "time_limit_ms": time_limit_ms, "n": len(points),
                   "points": points}, f)
    print(f"frozen {len(points)} labeled decision points -> {BENCH_FILE}")
    return points


def build(n=60, max_cards=4, seed=90210, time_limit_ms=5000):
    os.makedirs(BENCH_DIR, exist_ok=True)
    rng = random.Random(seed)
    points = []
    attempts = 0
    while len(points) < n and attempts < n * 25:
        attempts += 1
        hands = _random_small_hands(rng, max_cards)
        state = GameState(level=2, round_number=1, hands=hands,
                          current_player=0, trick_number=1)
        view = PlayerView(state, 0)
        solver = EndgameExactSolver(time_limit_ms=time_limit_ms,
                                    max_cards=max_cards)
        try:
            res = solver.analyze(view)
        except Exception:
            continue
        cands = res.candidates or []
        if not cands or any((c.detail or {}).get("timed_out") for c in cands):
            continue
        values = {}
        for c in cands:
            key = ",".join(str(i) for i in sorted(c.card_ids)) if c.card_ids else "PASS"
            values[key] = c.detail["exact_value"]
        if len(values) < 2:
            continue
        best = max(values.values())
        points.append({
            "index": len(points),
            "hands": [[c.id for c in h] for h in hands],
            "level": 2,
            "values": values,
            "best_value": best,
            "n_candidates": len(values),
        })
        print(f"  built {len(points)}/{n} (attempts {attempts})", flush=True)
    with open(BENCH_FILE, "w", encoding="utf-8") as f:
        json.dump({"seed": seed, "max_cards": max_cards, "time_limit_ms": time_limit_ms,
                   "n": len(points), "points": points}, f)
    print(f"frozen {len(points)} labeled decision points -> {BENCH_FILE}")
    return points


def load():
    with open(BENCH_FILE, encoding="utf-8") as f:
        return json.load(f)["points"]


# ----------------------------------------------------------------------
# Deciders under test
# ----------------------------------------------------------------------

def _deciders():
    """The configs to compare. Each entry: (label, agent factory)."""
    def _blind():
        return BlindAgent()

    def _informed():
        from guandan.ai.agent import InformedAgent
        return InformedAgent()

    def _mc(samples=64, enumerator=None, inner=None, **kw):
        return MCDecider(sampler=create_sampler("random"),
                         inner=inner if inner is not None else InformedScorer(),
                         enumerator=enumerator or TopNEnumerator(top_n=5, pre_scorer="blind"),
                         num_samples=samples, time_limit_ms=60000, **kw)

    def _ismcts(depth=0):
        return ISMCTSDecider(inner=InformedScorer(),
                             enumerator=FullEnumerator(),
                             max_iterations=200, time_limit_ms=60000,
                             rollout_depth=depth)

    return [
        ("blind", _blind),
        ("mc-topn", lambda: _mc(64)),
        ("mc-blind-rollout", lambda: _mc(64, inner=BlindAgent())),
        ("mc-fusion1", lambda: _mc(64, fusion_depth=1)),
        ("mc-exact8", lambda: _mc(8, exact_below_cards=8,
                                  exact_time_limit_ms=300)),
        ("mc-full-enum", lambda: _mc(48, FullEnumerator())),
        ("mc-512", lambda: _mc(512)),
        ("mc-graded", lambda: _mc(64, reward="graded")),
        ("mc-sh", lambda: _mc(64, selector="sequential_halving")),
        ("ismcts-depth2", lambda: _ismcts(2)),
        ("danlm-njupt", lambda: _danlm("fin-njupt-guandan-ai")),
        ("danlm-caiji", lambda: _danlm("fin-caiji")),
    ]


def _danlm(bot: str):
    """External competition bot (vendored from DanLM) as a decider."""
    from guandan.eval.selfplay import build_player_agent
    return build_player_agent({"id": "danlm-bot", "bot": bot})


def _chosen_key(agent, state, point_index=None) -> tuple:
    """Run the agent on the position; return (key, cards_display).

    The RNG is re-seeded per point with a shared seed so every config sees
    the same sampling stream on that point (reproducible + paired).
    """
    if point_index is not None:
        random.seed(POINT_SEED_BASE + point_index)
    view = PlayerView(state, 0)
    play = agent.choose_play(view)
    if not play:
        return "PASS", "过牌"
    key = ",".join(str(c.id) for c in sorted(play, key=lambda c: c.id))
    return key, " ".join(c.display for c in play)


def evaluate(points, only=None):
    results = {}
    for label, factory in _deciders():
        if only and label not in only:
            continue
        t0 = time.time()
        regrets, hits, unmatched = [], [], 0
        first_error = None
        for pos in points:
            state = _position_state(pos)
            try:
                agent = factory()
                key, _ = _chosen_key(agent, state, pos["index"])
            except Exception as e:
                # Record WHY: silently counting these hid a plain TypeError
                # (a duplicated kwarg in an arm) behind "n=0" for a whole run.
                unmatched += 1
                if first_error is None:
                    first_error = f"{type(e).__name__}: {e}"
                continue
            v = pos["values"].get(key)
            if v is None:
                unmatched += 1
                continue
            regrets.append(pos["best_value"] - v)
            hits.append(1 if v == pos["best_value"] else 0)
        n = len(regrets)
        results[label] = {
            "n": n, "unmatched": unmatched,
            "mean_regret": sum(regrets) / n if n else None,
            "top1_rate": sum(hits) / n if n else None,
            "regrets": regrets, "hits": hits,
            "elapsed_s": time.time() - t0,
        }
        if first_error:
            results[label]["first_error"] = first_error
        r = results[label]
        # An arm that failed on every position has n=0 and None metrics; the
        # old print crashed on that (formatting None with .3f), which hid
        # WHICH arm was broken and why. Report it plainly instead.
        if not n:
            print(f"{label:16s} n=  0 unmatched={unmatched:3d} "
                  f"!! every position failed: {first_error} "
                  f"({r['elapsed_s']:.0f}s)", flush=True)
        else:
            print(f"{label:16s} n={n:3d} unmatched={unmatched:2d} "
                  f"mean_regret={r['mean_regret']:.3f} top1={r['top1_rate']:.3f} "
                  f"({r['elapsed_s']:.0f}s)", flush=True)
    return results


def _paired_bootstrap(a, b, reps=4000, seed=7):
    """Paired bootstrap CI for mean(a-b); a,b are per-position values."""
    if not a or len(a) != len(b):
        return None
    rng = random.Random(seed)
    n = len(a)
    diffs = [x - y for x, y in zip(a, b)]
    means = []
    for _ in range(reps):
        s = 0.0
        for _ in range(n):
            s += diffs[rng.randrange(n)]
        means.append(s / n)
    means.sort()
    lo = means[int(0.025 * reps)]
    hi = means[int(0.975 * reps) - 1]
    return sum(diffs) / n, lo, hi


def report(results, baseline="blind"):
    if baseline not in results:
        return
    base = results[baseline]
    print(f"\n=== paired vs {baseline} (negative regret delta = fewer mistakes) ===")
    for label, r in results.items():
        if label == baseline or not r["n"] or r["n"] != base["n"]:
            continue
        d = _paired_bootstrap(r["regrets"], base["regrets"])
        h = _paired_bootstrap(r["hits"], base["hits"])
        if d:
            print(f"{label:16s} regret delta {d[0]:+.3f} "
                  f"[{d[1]:+.3f}, {d[2]:+.3f}]  |  top1 delta {h[0]:+.3f} "
                  f"[{h[1]:+.3f}, {h[2]:+.3f}]")


def save_results(results, points_file, baseline="blind"):
    """Persist a run so later runs can be compared and charted."""
    import datetime
    os.makedirs(BENCH_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(BENCH_DIR, f"results_{ts}.json")
    paired = {}
    base = results.get(baseline)
    if base and base["n"]:
        for label, r in results.items():
            if label == baseline or not r["n"] or r["n"] != base["n"]:
                continue
            d = _paired_bootstrap(r["regrets"], base["regrets"])
            h = _paired_bootstrap(r["hits"], base["hits"])
            paired[label] = {
                "regret_delta": d[0] if d else None,
                "regret_ci": [d[1], d[2]] if d else None,
                "top1_delta": h[0] if h else None,
                "top1_ci": [h[1], h[2]] if h else None,
            }
    payload = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "points_file": points_file,
        "baseline": baseline,
        "configs": {k: dict(v) for k, v in results.items()},
        "paired_vs_baseline": paired,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    print(f"results saved -> {path}")
    _persist(payload)
    return path


def _persist(payload):
    """Also record the run in the eval store so the benchmark chart shows
    decision-level history (the store is read by /api/eval/benchmark/summary
    under the 'decision_bench' kind)."""
    try:
        from guandan.eval import store as eval_store
        result = {
            "benchmark": "endgame_exact",
            "points_file": payload.get("points_file"),
            "baseline": payload.get("baseline"),
            "n_points": payload.get("configs", {}).get(
                payload.get("baseline", ""), {}).get("n"),
            "configs": {
                label: {k: v for k, v in ent.items()
                        if k not in ("regrets", "hits")}
                for label, ent in payload.get("configs", {}).items()
            },
            "paired_vs_baseline": payload.get("paired_vs_baseline", {}),
        }
        rid = eval_store.store_run(
            "decision_bench",
            params={"benchmark": "endgame_exact",
                    "points_file": payload.get("points_file"),
                    "baseline": payload.get("baseline"),
                    "stage": "decision-level"},
            result=result,
            notes="decision-level regret benchmark (exact-solver labels)")
        print(f"eval store run id -> {rid}")
    except Exception as e:      # never fail the benchmark on a store issue
        print(f"store persist skipped: {e}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "auto"
    if cmd == "buildp":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 200
        max_cards = int(sys.argv[3]) if len(sys.argv) > 3 else 4
        workers = int(sys.argv[4]) if len(sys.argv) > 4 else 8
        build_parallel(n=n, max_cards=max_cards, workers=workers)
        return
    if cmd in ("build", "auto") and (cmd == "build" or not os.path.exists(BENCH_FILE)):
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 60
        max_cards = int(sys.argv[3]) if len(sys.argv) > 3 else 4
        build(n=n, max_cards=max_cards)
    if cmd == "build":
        return
    points = load()
    print(f"loaded {len(points)} frozen decision points from {BENCH_FILE}")
    only = sys.argv[2].split(",") if cmd == "run" and len(sys.argv) > 2 else None
    results = evaluate(points, only=only)
    report(results, baseline="blind")
    save_results(results, BENCH_FILE)


if __name__ == "__main__":
    main()

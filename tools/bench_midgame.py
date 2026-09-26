"""Mid-game decision benchmark — the distribution the endgame benchmark misses.

Why: `tools/bench_decision_regret.py` scores tiny (<=4 card) endgames against
EXACT labels and found the cheap blind heuristic already at/above the
expensive machinery. Match-level evidence (mc-crn 100-0 over blind in full
games) says the flagship's advantage must come from the non-endgame phase,
which that benchmark cannot see. This tool measures DECISIONS in mid-game
positions (8-14 cards per player, lead and follow), where exact labels do
not exist, by a shared-pool value estimate instead:

  * one shared determinization pool per position (CRN) evaluates EVERY
    play any config picked plus the whole candidate set, so all comparisons
    are paired and the sampling noise is common
  * per config: estimated value of its chosen play, and estimated regret
    = max_candidate_value - chosen_value
  * paired bootstrap CI over positions against a baseline config

Honesty note: values here are MC ESTIMATES under the model's own opponent
assumption (informed inner policy), not game-theoretic truth. They are a
quality proxy, not a proof; report them next to the exact-labelled endgame
benchmark, never instead of it.

Usage:
    python -m tools.bench_midgame build [n] [max_cards]
    python -m tools.bench_midgame run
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
from guandan.combo import Combo, ComboType
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.candidate_enum import TopNEnumerator, FullEnumerator
from guandan.ai.mc_decider import MCDecider
from guandan.ai.ismcts import ISMCTSDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.agent import BlindAgent, InformedAgent
from guandan.ai.sampler import RandomSampler

BENCH_DIR = os.path.join("data", "bench")
MID_FILE = os.path.join(BENCH_DIR, "midgame_points.json")
POOL = 192              # shared determinizations per position (value estimate)
POINT_SEED_BASE = 800000


# ----------------------------------------------------------------------
# Positions: truncated deals (removed cards go to played_cards so the
# sampler's unseen pool is exactly the opponents' hands)
# ----------------------------------------------------------------------

def build(n=16, max_cards=11, seed=51500):
    os.makedirs(BENCH_DIR, exist_ok=True)
    points = []
    for i in range(n):
        rng = random.Random(seed + i)
        hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
        keep_each = max_cards - (i % 3)          # 9..11 cards, varied
        played, kept = [], []
        for h in hands:
            kept.append(tuple(h[:keep_each]))
            played.extend(h[keep_each:])
        state = GameState(level=2 + (i % 5), round_number=1,
                          hands=tuple(kept), current_player=0, trick_number=1)
        state.played_cards = list(played)
        follow = (i % 2 == 1)
        table_card = None
        if follow:
            c = state.hands[1][0]
            h1 = tuple(x for x in state.hands[1] if x.id != c.id)
            hs = list(state.hands)
            hs[1] = h1
            state.hands = tuple(hs)
            state.played_cards = list(state.played_cards) + [c]
            state.table.current_combo = Combo(
                combo_type=ComboType.SINGLE, cards=(c,), main_rank=c.rank,
                length=1, level=state.level)
            state.table.last_played_player = 1
            state.table.trick_leader = 1
            table_card = c.id
        points.append({
            "index": i,
            "hands": [[c.id for c in h] for h in state.hands],
            "played": [c.id for c in state.played_cards],
            "level": state.level,
            "follow": follow,
            "table_card": table_card,
            "hand_sizes": [len(h) for h in state.hands],
        })
    with open(MID_FILE, "w", encoding="utf-8") as f:
        json.dump({"seed": seed, "max_cards": max_cards, "n": len(points),
                   "pool": POOL, "points": points}, f)
    print(f"frozen {len(points)} mid-game positions -> {MID_FILE}")
    for p in points[:3]:
        print(f"  point{p['index']}: sizes={p['hand_sizes']} follow={p['follow']}")
    return points


def load():
    with open(MID_FILE, encoding="utf-8") as f:
        return json.load(f)["points"]


def _state_of(pos):
    hands = tuple(tuple(Card.from_id(cid) for cid in h) for h in pos["hands"])
    st = GameState(level=pos["level"], round_number=1, hands=hands,
                   current_player=0, trick_number=1)
    st.played_cards = [Card.from_id(cid) for cid in pos["played"]]
    if pos["follow"] and pos["table_card"] is not None:
        c = Card.from_id(pos["table_card"])
        st.table.current_combo = Combo(combo_type=ComboType.SINGLE,
                                       cards=(c,), main_rank=c.rank,
                                       length=1, level=pos["level"])
        st.table.last_played_player = 1
        st.table.trick_leader = 1
    return st


def _key(play):
    """Key for an agent's return value (list[Card], or None/[] for pass)."""
    if play is None:
        return "PASS"
    return ",".join(str(c.id) for c in sorted(play, key=lambda c: c.id))


def _cand_key(combo):
    """Key for a candidate Combo (or None for pass). Same format as _key."""
    if combo is None:
        return "PASS"
    return ",".join(str(c.id) for c in sorted(combo.cards, key=lambda c: c.id))


# ----------------------------------------------------------------------
# Configs
# ----------------------------------------------------------------------

def _deciders():
    def _mc(samples, enumerator=None, **kw):
        return MCDecider(sampler=RandomSampler(), inner=InformedScorer(),
                         enumerator=enumerator or TopNEnumerator(top_n=5, pre_scorer="blind"),
                         num_samples=samples, time_limit_ms=120000, **kw)

    return [
        ("blind", lambda: BlindAgent()),
        ("mc-binary", lambda: _mc(64)),
        ("danlm-njupt", lambda: _danlm("fin-njupt-guandan-ai")),
        ("danlm-caiji", lambda: _danlm("fin-caiji")),
        ("ismcts-depth2", lambda: ISMCTSDecider(
            inner=InformedScorer(), enumerator=FullEnumerator(),
            max_iterations=200, time_limit_ms=120000, rollout_depth=2)),
    ]


def _danlm(bot: str):
    """External competition bot (vendored from DanLM) as a decider."""
    from guandan.eval.selfplay import build_player_agent
    return build_player_agent({"id": "danlm-bot", "bot": bot})


def _candidate_list(state, enumerator):
    view = PlayerView(state, 0)
    hand = view.my_hand
    table = view.table
    is_lead = table.is_empty or table.last_played_player == view.player_id
    table_combo = table.current_combo if not is_lead else None
    cands = list(enumerator.enumerate(hand, view, is_lead, table_combo, state.level))
    if not is_lead:
        cands.append(None)
    return cands, view


def eval_point(pos):
    """Worker: evaluate one position. Returns per-config choices + values.

    Plays evaluated on the shared pool = the TopN candidate set UNION the
    plays the configs actually picked (resolved against the full legal
    list), so every config's choice has a paired value without paying for
    the entire (large) lead candidate set.
    """
    import random as _r
    state = _state_of(pos)
    enum_top = TopNEnumerator(top_n=5, pre_scorer="blind")
    cands_top, view = _candidate_list(state, enum_top)
    cands_all, _ = _candidate_list(state, FullEnumerator())

    # 1) each config decides (seeded per point for reproducibility)
    choices = {}
    for label, factory in _deciders():
        _r.seed(POINT_SEED_BASE + pos["index"])
        try:
            play = factory().choose_play(PlayerView(state, 0))
        except Exception:
            play = None
        choices[label] = _key(play if play else None)

    # 2) union of plays to score on the shared pool
    by_key = {_cand_key(c): c for c in cands_top}
    all_by_key = {_cand_key(c): c for c in cands_all}
    for k in choices.values():
        if k not in by_key and k in all_by_key:
            by_key[k] = all_by_key[k]

    dec = MCDecider(sampler=RandomSampler(), inner=InformedScorer(),
                    enumerator=enum_top, num_samples=POOL, time_limit_ms=600000,
                    reward="graded")
    _r.seed(POINT_SEED_BASE + 50000 + pos["index"])
    pool = dec._build_determinization_pool(view, POOL)

    t0 = time.time()
    vals, wrs = {}, {}
    for k, play in by_key.items():
        total = 0.0
        wins = 0
        for s in pool:
            # ONE graded rollout yields both metrics: the graded reward is
            # the level swing, and its sign is the round outcome.
            r = dec._run_one_simulation(view, play, None, sampled=s)
            total += r
            wins += 1 if r > 0 else 0
        vals[k] = total / len(pool)          # expected level swing in [-1, 1]
        wrs[k] = wins / len(pool)            # P(win the round)
    best = max(vals.values()) if vals else None
    best_wr = max(wrs.values()) if wrs else None
    return {
        "index": pos["index"],
        "choices": choices,
        "values": vals,
        "win_rates": wrs,
        "best_value": best,
        "best_win_rate": best_wr,
        "n_plays_evaluated": len(vals),
        "elapsed_s": time.time() - t0,
    }


# ----------------------------------------------------------------------
# Aggregation
# ----------------------------------------------------------------------

def _paired_bootstrap(a, b, reps=4000, seed=11):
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
    return (sum(diffs) / n, means[int(0.025 * reps)],
            means[int(0.975 * reps) - 1])


def aggregate(per_point, baseline="mc-binary"):
    """Dual metrics: expected level swing (what graded optimizes) and
    P(win the round) (what binary optimizes). Both come from the same
    shared-pool rollouts, so they stay paired."""
    labels = [l for l, _ in _deciders()]
    out = {}
    for label in labels:
        vals, regs, wrs, wregs = [], [], [], []
        for pp in per_point:
            k = pp["choices"].get(label)
            v = pp["values"].get(k)
            w = pp["win_rates"].get(k)
            if v is None or w is None:
                continue
            vals.append(v)
            wrs.append(w)
            if pp["best_value"] is not None:
                regs.append(pp["best_value"] - v)
            if pp["best_win_rate"] is not None:
                wregs.append(pp["best_win_rate"] - w)
        n = len(vals)
        out[label] = {
            "n": n,
            "mean_value": sum(vals) / n if n else None,
            "mean_value_regret": sum(regs) / len(regs) if regs else None,
            "mean_win_rate": sum(wrs) / n if n else None,
            "mean_win_regret": sum(wregs) / len(wregs) if wregs else None,
            "values": vals, "regrets": regs, "wins": wrs, "win_regrets": wregs,
        }
        o = out[label]
        print(f"{label:14s} n={n:3d} level_swing={o['mean_value']:+.4f} "
              f"(regret {o['mean_value_regret']:.4f}) | win_rate="
              f"{o['mean_win_rate']:.4f} (regret {o['mean_win_regret']:.4f})",
              flush=True)

    base = out.get(baseline)
    print(f"\n=== paired vs {baseline} (positive = better) ===")
    if base and base["n"]:
        for label, r in out.items():
            if label == baseline or not r["n"] or r["n"] != base["n"]:
                continue
            dv = _paired_bootstrap(r["values"], base["values"])
            dw = _paired_bootstrap(r["wins"], base["wins"])
            if dv:
                print(f"{label:14s} level_swing {dv[0]:+.4f} "
                      f"[{dv[1]:+.4f}, {dv[2]:+.4f}]  |  win_rate "
                      f"{dw[0]:+.4f} [{dw[1]:+.4f}, {dw[2]:+.4f}]")
    return out


def run(n_workers=8, limit=None):
    import concurrent.futures as cf
    points = load()
    if limit:
        points = points[:limit]
    print(f"loaded {len(points)} mid-game positions; pool={POOL}; "
          f"workers={n_workers}", flush=True)
    per_point = []
    with cf.ProcessPoolExecutor(max_workers=n_workers) as ex:
        for res in ex.map(eval_point, points):
            per_point.append(res)
            print(f"  point{res['index']} done "
                  f"({res['n_plays_evaluated']} plays, {res['elapsed_s']:.0f}s)",
                  flush=True)
    out = aggregate(per_point)
    import datetime
    path = os.path.join(BENCH_DIR,
                        f"midgame_results_{datetime.datetime.now():%Y%m%d_%H%M%S}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                   "pool": POOL, "per_point": per_point,
                   "aggregate": {k: {kk: vv for kk, vv in v.items()}
                                 for k, v in out.items()}}, f)
    print(f"results saved -> {path}")
    _persist(out)
    return out


def _persist(aggregate_out):
    """Record the run in the eval store under 'decision_bench' so the
    benchmark chart carries decision-level history (see
    store.benchmark_summary)."""
    try:
        from guandan.eval import store as eval_store
        result = {
            "benchmark": "midgame_shared_pool",
            "baseline": "mc-binary",
            "n_points": aggregate_out.get("mc-binary", {}).get("n"),
            "configs": {
                label: {k: v for k, v in ent.items()
                        if k not in ("values", "regrets", "wins",
                                     "win_regrets")}
                for label, ent in aggregate_out.items()
            },
        }
        rid = eval_store.store_run(
            "decision_bench",
            params={"benchmark": "midgame_shared_pool", "pool": POOL,
                    "baseline": "mc-binary", "stage": "decision-level"},
            result=result,
            notes="mid-game decision benchmark (shared-pool values)")
        print(f"eval store run id -> {rid}")
    except Exception as e:      # never fail the benchmark on a store issue
        print(f"store persist skipped: {e}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "auto"
    if cmd == "build":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 16
        cards = int(sys.argv[3]) if len(sys.argv) > 3 else 11
        build(n=n, max_cards=cards)
        return
    if not os.path.exists(MID_FILE):
        build()
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else None
    run(n_workers=workers, limit=limit)


if __name__ == "__main__":
    main()

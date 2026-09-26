"""Stage-2 acceptance — SAME format as the stage-0 baseline, stored PER PAIR.

Runs blind / mc / ismcts with the stage-2 search upgrade (CRN + new IS-MCTS
come in via registry defaults), same seed set and n_games as
tools/stage0_baseline.py. Each pair is a separate run_match persisted
immediately — three full round-robins were lost to session interruptions,
so partial progress must survive. The final summary prints pairwise deltas
against the stored stage-0 baseline run.

Usage:
    python tools/stage2_acceptance.py [n_games_per_pair] [max_workers]

Defaults: 20 games per pair, 8 workers, auto-detect the latest stage-0
baseline round_robin run in the history store.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.eval.selfplay import run_match
from guandan.eval.metrics import wilson_interval
from guandan.eval.elo import update as elo_update
from guandan.eval import store

PROFILES = [
    {"id": "blind", "label": "blind-v2"},
    {"id": "mc", "label": "mc-v2-crn"},
    {"id": "ismcts", "label": "ismcts-v2-tree"},
]

BASE_SEED = 4242


def _find_baseline_run() -> dict | None:
    for run in store.list_runs(kind="round_robin", limit=20):
        if (run.get("notes") or "").startswith("stage0 baseline"):
            return run
    return None


def main() -> None:
    n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    max_workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    print(f"stage-2 acceptance (per-pair store): {len(PROFILES)} models × "
          f"{n_games} games/pair (seed={BASE_SEED}, workers={max_workers})",
          flush=True)

    pairs = [(0, 1), (0, 2), (1, 2)]
    matches = []
    wins = {i: 0 for i in range(len(PROFILES))}
    losses = {i: 0 for i in range(len(PROFILES))}
    ratings = {i: 1500.0 for i in range(len(PROFILES))}
    for pi, (i, j) in enumerate(pairs, 1):
        la = PROFILES[i].get("label", PROFILES[i]["id"])
        lb = PROFILES[j].get("label", PROFILES[j]["id"])
        print(f"\n=== pair {pi}/3: {la} vs {lb} ===", flush=True)
        match = run_match(
            PROFILES[i], PROFILES[j], n_games=n_games,
            base_seed=BASE_SEED + (i * len(PROFILES) + j) * n_games,
            agent_timeout_ms=75000, max_workers=max_workers,
            progress_cb=lambda done, total, msg: print(f"  {msg}", flush=True))
        matches.append(match.to_dict())
        completed = match.a_wins + match.b_wins
        if completed:
            score_i = match.a_wins / completed
            ratings[i] = elo_update(ratings[i], ratings[j], score_i)
            ratings[j] = elo_update(ratings[j], ratings[i], 1 - score_i)
        wins[i] += match.a_wins
        losses[i] += match.b_wins
        wins[j] += match.b_wins
        losses[j] += match.a_wins
        if completed:
            lo, hi = wilson_interval(match.a_wins, completed)
            print(f"  → {la} win {100*match.a_wins/completed:.1f}% "
                  f"CI[{100*lo:.1f}%, {100*hi:.1f}%] errors={match.errors}",
                  flush=True)
        else:
            print(f"  → no completed games (errors={match.errors})", flush=True)
        store.store_run(
            "match",
            params={"a": PROFILES[i], "b": PROFILES[j], "n_games": n_games,
                    "seed": BASE_SEED, "max_workers": max_workers,
                    "stage": "stage2-acceptance-pair"},
            result=match.to_dict(), seed=BASE_SEED,
            notes=f"stage2 acceptance pair {la} vs {lb}")

    order = sorted(range(len(PROFILES)), key=lambda k: -ratings[k])
    ranking = [{"model": PROFILES[k], "rating": round(ratings[k], 1),
                "wins": wins[k], "losses": losses[k]} for k in order]
    result = {"ranking": ranking, "matches": matches}

    print("\n=== Elo ranking (v2) ===")
    for row in ranking:
        m = row["model"]
        print(f"  {m.get('label', m.get('id'))}: rating={row['rating']} "
              f"W/L={row['wins']}/{row['losses']}")

    print("\n=== Pairwise v2 (Wilson 95% CI) ===")
    v2 = {}
    for match in matches:
        a, b = match["a"], match["b"]
        la = a.get("label", a.get("id"))
        lb = b.get("label", b.get("id"))
        aw, bw, errs = match["a_wins"], match["b_wins"], match["errors"]
        n = aw + bw
        if n == 0:
            v2[f"{la}|{lb}"] = None
            print(f"  {la} vs {lb}: no completed games (errors={errs})")
            continue
        lo, hi = wilson_interval(aw, n)
        v2[f"{la}|{lb}"] = (aw, n)
        print(f"  {la} vs {lb}: {aw}-{bw} → {la} win {100*aw/n:.1f}% "
              f"CI[{100*lo:.1f}%, {100*hi:.1f}%]")

    run_id = store.store_run(
        "round_robin",
        params={"models": PROFILES, "n_games": n_games, "seed": BASE_SEED,
                "max_workers": max_workers, "agent_timeout_ms": 75000},
        result=result, seed=BASE_SEED,
        notes="stage2 acceptance (search upgrade round-robin)")
    print(f"\nstored run_id={run_id}")

    # Delta vs stage-0 baseline (same seed / same pair order)
    base = _find_baseline_run()
    if not base:
        print("no stage-0 baseline run found in store; deltas skipped")
        return
    base_result = store.get_run(base["id"])
    print(f"\n=== Deltas vs stage-0 baseline (run {base['id']}) ===")
    base_matches = (base_result.get("result") or {}).get("matches", [])
    for match in base_matches:
        a, b = match.get("a", {}), match.get("b", {})
        la = (a.get("label") or a.get("id") or "").replace("-base", "-v2")
        lb = (b.get("label") or b.get("id") or "").replace("-base", "-v2")
        aw0, bw0 = match.get("a_wins", 0), match.get("b_wins", 0)
        n0 = aw0 + bw0
        cur = v2.get(f"{la}|{lb}")
        if not n0 or not cur:
            print(f"  {la} vs {lb}: (insufficient data)")
            continue
        aw1, n1 = cur
        p0, p1 = aw0 / n0, aw1 / n1
        d = 100 * (p1 - p0)
        print(f"  {la} vs {lb}: {100*p0:.1f}% → {100*p1:.1f}%  "
              f"(delta {d:+.1f}pp, n={n0}→{n1})")


if __name__ == "__main__":
    main()

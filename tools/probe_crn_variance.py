"""CRN variance probe — does decision-level common random numbers actually
reduce the variance that decides which candidate wins?

Why this exists
---------------
`mc_decider` evaluates every candidate on ONE shared determinization pool
(CRN / full dependence) and the docs treated that as an axiom. Yadav et
al., "Using Common Random Numbers for Simulation-based Planning with
Rollouts" (arXiv 2605.04732), Proposition 1 constructs MDPs where the
CRN estimator has HIGHER variance than independent sampling; CRN is only
provably variance-reducing when the compared policies coincide beyond
some depth. So it is an empirical claim for THIS game and must be
measured.

What it measures (per position, equal compute for both schemes)
--------------------------------------------------------------
* marginal variance: Var of each candidate's win-rate estimate
* paired-difference variance: Var of (w_a - w_b) for the reference
  top-2 candidates — the quantity that actually decides the play
* argmax stability: how often the estimated best matches a
  large-sample reference ranking

Design: CRN gives each candidate S samples from ONE pool (cost C*S sims);
IND draws S fresh determinizations per candidate (same C*S sims). With
inner=InformedScorer the simulation is deterministic given a
determinization, so the only randomness is the determinization draw.

Usage:
    python tools/probe_crn_variance.py [positions] [S] [reps] [S_ref]
"""

from __future__ import annotations

import random
import statistics
import sys

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.combo import Combo, ComboType
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.candidate_enum import TopNEnumerator
from guandan.ai.mc_decider import MCDecider
from guandan.ai.models.informed_scorer import InformedScorer
from guandan.ai.player_view import PlayerView
from guandan.ai.sampler import create_sampler


def _make_position(seed: int, follow: bool):
    """A seeded deal, optionally with an opponent single on the table."""
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    if follow:
        c = state.hands[1][0]
        state.table.current_combo = Combo(
            combo_type=ComboType.SINGLE, cards=(c,), main_rank=c.rank,
            length=1, level=state.level)
        state.table.last_played_player = 1
        state.table.trick_leader = 1
    return state


def _candidates(dec: MCDecider, view: PlayerView, hand, level):
    table = view.table
    is_lead = table.is_empty or table.last_played_player == view.player_id
    table_combo = table.current_combo if not is_lead else None
    cands = dec.enumerator.enumerate(hand, view, is_lead, table_combo, level)
    if not is_lead:
        cands = list(cands) + [None]  # PASS is a real candidate
    return cands


def _eval_on_pool(dec, view, cand, pool):
    wins = sum(1 for s in pool
               if dec._run_one_simulation(view, cand, None, sampled=s))
    return wins / len(pool)


def _eval_independent(dec, view, cand, n, seed):
    random.seed(seed)
    wins = 0
    for _ in range(n):
        s = dec.sampler.sample(view)
        if dec._run_one_simulation(view, cand, None, sampled=s):
            wins += 1
    return wins / n


def probe_position(dec, state, idx, S, reps, S_ref, verbose=True):
    view = PlayerView(state, 0)
    hand = view.my_hand
    cands = _candidates(dec, view, hand, state.level)
    if len(cands) < 2:
        return None

    # --- reference ranking (large CRN pool) ---
    random.seed(10_000 + idx)
    ref_pool = dec._build_determinization_pool(view, S_ref)
    ref = [_eval_on_pool(dec, view, c, ref_pool) for c in cands]
    order = sorted(range(len(cands)), key=lambda i: ref[i], reverse=True)
    a, b = order[0], order[1]

    crn_d, ind_d = [], []
    crn_marg = [[] for _ in cands]
    ind_marg = [[] for _ in cands]
    crn_hit = ind_hit = 0

    for r in range(reps):
        random.seed(20_000 + idx * 100 + r)
        pool = dec._build_determinization_pool(view, S)
        cw = [_eval_on_pool(dec, view, c, pool) for c in cands]
        for i, w in enumerate(cw):
            crn_marg[i].append(w)
        crn_d.append(cw[a] - cw[b])
        if max(range(len(cw)), key=lambda i: cw[i]) in (a, b):
            crn_hit += 1

        iw = [_eval_independent(dec, view, c, S, 30_000 + idx * 1000 + r * 10 + i)
              for i, c in enumerate(cands)]
        for i, w in enumerate(iw):
            ind_marg[i].append(w)
        ind_d.append(iw[a] - iw[b])
        if max(range(len(iw)), key=lambda i: iw[i]) in (a, b):
            ind_hit += 1

    var = lambda xs: statistics.variance(xs) if len(xs) > 1 else 0.0
    res = {
        "idx": idx,
        "n_candidates": len(cands),
        "top2": (a, b),
        "ref_gap": ref[a] - ref[b],
        "var_diff_crn": var(crn_d),
        "var_diff_ind": var(ind_d),
        "var_marg_crn": sum(var(m) for m in crn_marg) / len(crn_marg),
        "var_marg_ind": sum(var(m) for m in ind_marg) / len(ind_marg),
        "top2_hit_crn": crn_hit / reps,
        "top2_hit_ind": ind_hit / reps,
        "mean_diff_crn": statistics.fmean(crn_d),
        "mean_diff_ind": statistics.fmean(ind_d),
    }
    if verbose:
        ratio = (res["var_diff_crn"] / res["var_diff_ind"]
                 if res["var_diff_ind"] > 0 else float("nan"))
        print(f"  pos{idx}: C={res['n_candidates']} ref_gap={res['ref_gap']:.3f} | "
              f"Var(diff) CRN={res['var_diff_crn']:.5f} IND={res['var_diff_ind']:.5f} "
              f"ratio={ratio:.2f} | Var(marg) CRN={res['var_marg_crn']:.4f} "
              f"IND={res['var_marg_ind']:.4f} | top2 hit {res['top2_hit_crn']:.2f}/"
              f"{res['top2_hit_ind']:.2f}", flush=True)
    return res


def main() -> None:
    n_pos = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    S = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    reps = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    S_ref = int(sys.argv[4]) if len(sys.argv) > 4 else 48

    dec = MCDecider(sampler=create_sampler("random"), inner=InformedScorer(),
                    enumerator=TopNEnumerator(top_n=5, pre_scorer="blind"),
                    num_samples=S, time_limit_ms=600000, crn_enabled=True)
    print(f"CRN variance probe: positions={n_pos} S={S} reps={reps} S_ref={S_ref}",
          flush=True)
    results = []
    for i in range(n_pos):
        state = _make_position(4242 + i * 7, follow=(i % 2 == 1))
        r = probe_position(dec, state, i, S, reps, S_ref)
        if r:
            results.append(r)

    if not results:
        print("no usable positions")
        return
    vd_c = statistics.fmean(r["var_diff_crn"] for r in results)
    vd_i = statistics.fmean(r["var_diff_ind"] for r in results)
    vm_c = statistics.fmean(r["var_marg_crn"] for r in results)
    vm_i = statistics.fmean(r["var_marg_ind"] for r in results)
    print("\n=== summary (mean over positions) ===")
    print(f"paired-difference variance: CRN={vd_c:.5f} IND={vd_i:.5f} "
          f"ratio={vd_c / vd_i if vd_i else float('nan'):.2f}")
    print(f"marginal variance:          CRN={vm_c:.4f} IND={vm_i:.4f} "
          f"ratio={vm_c / vm_i if vm_i else float('nan'):.2f}")
    print("ratio < 1 means CRN reduces that variance; > 1 means it increases it.")


if __name__ == "__main__":
    main()

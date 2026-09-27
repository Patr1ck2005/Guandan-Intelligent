"""Does MCDecider respect its own time budget?

Measured in the panel: mc at time_limit_ms=150 took 1663 s for 30 games with
8 workers, i.e. roughly 7.5 minutes per game. A game is on the order of 200-300
decisions per seat across our two seats, so 150 ms/decision predicts ~1 minute
per game - a 5-10x discrepancy. Every experiment in this project is gated by
that cost (section 14.2 could not even run the graded-reward A/B), so if the
budget is being overrun this is both a correctness bug and the single most
valuable thing to fix.

This measures the wall time of a real decision at several budgets, plus the
number of samples actually completed, so the discrepancy can be attributed:
budget not enforced, budget enforced only between candidates, or per-decision
setup dominating.

Usage:
    python tools/diag_mc_budget.py [budgets_csv] [positions]
"""

from __future__ import annotations

import random
import statistics
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.player_view import PlayerView
from guandan.ai.registry import create_agent_for_player


def _config(budget, samples=512):
    return {
        "players": {i: {"decider": "mc", "params": {
            "num_samples": samples, "time_limit_ms": budget,
            "inner": "informed", "enumerator": "top_n"}} for i in range(4)},
        "decider": {"default_model": "mc",
                    "model_params": {"mc": {"num_samples": samples,
                                            "time_limit_ms": budget}}},
    }


def _positions(n, seed=310000):
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    kept = tuple(tuple(h[:14]) for h in hands)
    st = GameState(level=2, round_number=1, hands=kept, current_player=0,
                   trick_number=1)
    st.played_cards = [c for h in hands for c in h[14:]]
    return st


def main() -> None:
    budgets = ([int(x) for x in sys.argv[1].split(",")]
               if len(sys.argv) > 1 else [50, 150, 500])
    trials = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    st = _positions(trials)
    print(f"{'budget':>8s} {'n':>3s} {'mean_ms':>9s} {'median_ms':>10s} "
          f"{'max_ms':>8s} {'overrun':>8s}")
    for b in budgets:
        agent = create_agent_for_player(_config(b), 0)
        times = []
        for i in range(trials):
            view = PlayerView(st, 0)
            t0 = time.perf_counter()
            agent.choose_play(view)
            times.append((time.perf_counter() - t0) * 1000.0)
        mean = statistics.mean(times)
        over = mean / max(1.0, b)
        print(f"{b:8d} {len(times):3d} {mean:9.1f} "
              f"{statistics.median(times):10.1f} {max(times):8.1f} "
              f"{over:7.2f}x")


if __name__ == "__main__":
    main()

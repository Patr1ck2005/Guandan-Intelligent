"""Stage-1 throughput benchmark — rollouts/sec for the MC simulation core.

Measures the raw simulation loop that both MCDecider and ISMCTSDecider sit
on (sample unseen hands → clone → rollout with BlindAgent inner) on a fixed
seeded mid-game state. Run before and after performance edits; the ratio is
the honest speedup. Decision quality is NOT touched here.

Usage:
    python tools/stage1_throughput.py [seconds_per_bench]

Defaults: 8s per measurement. Prints rollouts/sec and per-phase timings.
"""

from __future__ import annotations

import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.getLogger("guandan").disabled = True

from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.ai.sampler import create_sampler
from guandan.ai.mc_decider import MCDecider
from guandan.ai.player_view import PlayerView

BENCH_SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0


def build_midgame_view() -> PlayerView:
    """A fixed seeded initial deal (4 × 27 cards), player 0 to act."""
    rng = random.Random(4242)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    state = GameState(level=2, round_number=1, hands=hands,
                      current_player=0, trick_number=1)
    return PlayerView(state, 0)


def bench_rollouts(view: PlayerView, seconds: float) -> dict:
    from guandan.state_utils import clone_state
    from guandan.combo_parser import ComboParser

    decider = MCDecider(sampler=create_sampler("random"), inner=None,
                        num_samples=0, time_limit_ms=0)
    # A fixed legal lead play: the lowest single card.
    hand = view.my_hand
    lowest = min(hand, key=lambda c: (c.rank.value, c.suit.value))
    combo = ComboParser(view.level).parse([lowest])

    n = 0
    sample_t = 0.0
    clone_t = 0.0
    t0 = time.perf_counter()
    deadline = t0 + seconds
    while time.perf_counter() < deadline:
        s0 = time.perf_counter()
        sampled = decider.sampler.sample(view)
        s1 = time.perf_counter()
        st = clone_state(view._state)
        s2 = time.perf_counter()
        decider._run_one_simulation(view, combo, deadline)
        s3 = time.perf_counter()
        sample_t += s1 - s0
        clone_t += s2 - s1
        n += 1
    dt = time.perf_counter() - t0
    return {"rollouts": n, "seconds": dt,
            "per_sec": n / dt,
            "sample_ms": 1000 * sample_t / max(1, n),
            "clone_ms": 1000 * clone_t / max(1, n)}


def main() -> None:
    view = build_midgame_view()
    print(f"benchmark: rollouts on seeded initial deal, "
          f"{BENCH_SECONDS:.0f}s window", flush=True)
    r = bench_rollouts(view, BENCH_SECONDS)
    print(f"rollouts: {r['rollouts']}  →  {r['per_sec']:.1f} rollouts/sec")
    print(f"avg sampler.sample: {r['sample_ms']:.2f} ms/call")
    print(f"avg clone_state:    {r['clone_ms']:.2f} ms/call")


if __name__ == "__main__":
    main()

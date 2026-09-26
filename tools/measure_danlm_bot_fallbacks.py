"""Measure the DanLM-external-bot mismatch rate on real seeded positions.

Why this tool exists
--------------------
The vendored bots were written for a *different* engine and a different
harness, so semantic mismatches are expected. This script makes the rate
visible: for N real seeded deals it replays a couple of real tricks (the
actual ``Game._play_trick`` loop, with blind agents driving), captures the
exact decision positions the game produced, and then asks each
``danlm-bot`` for a decision on those positions.

A "fallback" is any decision where the adapter had to substitute a safe
legal play (pass when possible, otherwise the lowest single) instead of
using the bot's answer — because of an exception, a non-index return, an
out-of-range index, a mutated ``actionList`` entry, or a move our own
``RulesEngine`` rejected.

No full matches are run: each deal is advanced at most ``--tricks`` tricks.

Usage
-----
    python tools/measure_danlm_bot_fallbacks.py
    python tools/measure_danlm_bot_fallbacks.py --positions 20 --bots fin-njupt-guandan-ai
    python tools/measure_danlm_bot_fallbacks.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guandan.ai.action_log import ActionLog                      # noqa: E402
from guandan.ai.agent import FirstPlayAgent                      # noqa: E402
from guandan.ai.external.danlm_bot import (                       # noqa: E402
    BOT_PROFILES, DanLMBotAgent, SUPPORTED_BOTS,
)
from guandan.ai.player_view import PlayerView                    # noqa: E402
from guandan.deck import Deck                                    # noqa: E402
from guandan.game import Game                                    # noqa: E402
from guandan.game_state import GameState                         # noqa: E402


# ----------------------------------------------------------------------
# Position sampling: real deals, real trick loop, real views
# ----------------------------------------------------------------------

def clone_action_log(log: ActionLog) -> ActionLog:
    """Snapshot an ActionLog (it is mutated in place by the game loop)."""
    new = ActionLog()
    for a in log.actions:
        if a.type == "play":
            new.record_play(a.trick_id, a.player, list(a.cards), a.combo)
        else:
            new.record_pass(a.trick_id, a.player, a.passed_on)
    return new


def clone_state(state: GameState) -> GameState:
    from guandan.state_utils import clone_state as _clone
    return _clone(state)


class _Recorder:
    """Agent proxy: records the exact PlayerView the game handed it.

    The driver is ``FirstPlayAgent`` — deterministic and legal by
    construction (it only plays combos ``ComboFinder`` produced and passes
    otherwise), so the sampled positions are real game positions without
    the driving agent's own fallbacks muddying the log.
    """

    def __init__(self, sink):
        self._sink = sink
        self._inner = FirstPlayAgent()

    def choose_play(self, view):
        self._sink.append((
            clone_state(view._state),
            clone_action_log(view.action_log),
            view.player_id,
            list(view.tribute_records),
        ))
        return self._inner.choose_play(view)


def sample_positions(n_positions: int, tricks: int, base_seed: int):
    """Yield ``(state, action_log, seat, tribute_records)`` decision points."""
    collected = 0
    seed = base_seed
    while collected < n_positions:
        sink = []
        rng = random.Random(seed)
        agents = [_Recorder(sink) for _ in range(4)]
        game = Game(agents, level=2, agent_timeout_ms=0, rng=rng)
        deck = Deck.shuffle(Deck.create(), rng=game.rng)
        hands = Deck.deal(deck)
        starter = game.rng.randint(0, 3)
        game.state = GameState(level=2, round_number=1, hands=hands,
                               current_player=starter, trick_number=0)
        try:
            for _ in range(tricks):
                if len(game.state.finished_positions) >= 3:
                    break
                game._play_trick()
        except Exception as exc:                      # noqa: BLE001
            print(f"  [warn] seed {seed}: trick loop stopped early: "
                  f"{type(exc).__name__}: {exc}", file=sys.stderr)
        # One position per recorded seat, but cap so seeds stay balanced:
        # take up to 4 distinct seats per deal.
        seen_seats = set()
        for snap in sink:
            if snap[2] in seen_seats:
                continue
            seen_seats.add(snap[2])
            yield snap
            collected += 1
            if collected >= n_positions:
                break
        seed += 1


# ----------------------------------------------------------------------
# Measurement
# ----------------------------------------------------------------------

def measure(bots, n_positions: int, tricks: int, base_seed: int) -> dict:
    """Returns ``{"bots": {...}, "summary": {...}}``."""
    positions = list(sample_positions(n_positions, tricks, base_seed))
    results = {b: {"decisions": 0, "bot_answers": 0, "fallbacks": 0,
                   "bot_plays": 0, "bot_passes": 0,
                   "pass_when_playable": 0, "reasons": Counter(),
                   "load_error": None} for b in bots}
    diversity = []

    # A fresh agent per (position, bot): one agent == one seat of one game,
    # which is exactly how the registry builds them. Reusing one across
    # positions would desynchronise the state-replay bots.
    for state, log, seat, trib in positions:
        view = PlayerView(state, seat, action_log=log, tribute_records=trib)
        playable = bool(DanLMBotAgent(bot=bots[0])._enumerate(view))
        per_position = {}
        for bot_id in bots:
            agent = DanLMBotAgent(bot=bot_id, seed=12345)
            before = agent.stats["fallbacks"]
            cards = agent.choose_play(view)
            r = results[bot_id]
            r["decisions"] += 1
            choice = (tuple(sorted(c.display for c in cards)) if cards
                      else ("PASS",))
            per_position[bot_id] = choice
            if agent.stats["fallbacks"] > before:
                r["fallbacks"] += 1
            else:
                r["bot_answers"] += 1
                if cards:
                    r["bot_plays"] += 1
                else:
                    r["bot_passes"] += 1
                    if playable:
                        r["pass_when_playable"] += 1
            r["reasons"].update(agent.stats["reasons"])
            r["load_error"] = agent.stats["load_error"]
        diversity.append(len(set(per_position.values())))

    for bot_id in bots:
        r = results[bot_id]
        n = r["decisions"]
        r["fallback_rate"] = round(r["fallbacks"] / n, 4) if n else 0.0
        r["reasons"] = dict(r["reasons"])
    summary = {
        "positions": len(positions),
        "bots": len(bots),
        "decisions": sum(r["decisions"] for r in results.values()),
        "fallbacks": sum(r["fallbacks"] for r in results.values()),
        # Cross-bot choice diversity is evidence the bots read our protocol
        # and react to the position instead of degenerating to one index.
        "distinct_choices_per_position_avg": (
            round(sum(diversity) / len(diversity), 2) if diversity else 0.0),
        "positions_with_multiple_choices": sum(1 for d in diversity if d > 1),
    }
    return {"bots": results, "summary": summary}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--positions", type=int, default=20)
    ap.add_argument("--tricks", type=int, default=2,
                    help="tricks to advance each real deal (no full matches)")
    ap.add_argument("--seed", type=int, default=20260101)
    ap.add_argument("--bots", nargs="*", default=list(SUPPORTED_BOTS))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--unsupported", action="store_true",
                    help="also print why the remaining bots are not wired")
    args = ap.parse_args(argv)

    for bot_id in args.bots:
        if bot_id not in BOT_PROFILES:
            ap.error(f"unknown bot {bot_id!r}")

    measured = measure(args.bots, args.positions, args.tricks, args.seed)
    results, summary = measured["bots"], measured["summary"]

    if args.json:
        out = {"positions": args.positions, "tricks": args.tricks,
               "base_seed": args.seed, "summary": summary, "bots": results}
        if args.unsupported:
            out["not_wired"] = {bid: p.note for bid, p in BOT_PROFILES.items()
                                if not p.supported}
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    print(f"DanLM external-bot fallback rate — {summary['positions']} real "
          f"seeded positions ({args.tricks} trick(s) into each deal)")
    print(f"base_seed={args.seed}\n")
    header = (f"{'bot':24s} {'decisions':>9s} {'bot':>5s} {'fallback':>8s} "
              f"{'rate':>7s} {'plays':>6s} {'passes':>6s} {'pass*':>6s}  reasons")
    print(header)
    print("-" * len(header))
    for bot_id in args.bots:
        r = results[bot_id]
        print(f"{bot_id:24s} {r['decisions']:9d} {r['bot_answers']:5d} "
              f"{r['fallbacks']:8d} {r['fallback_rate']*100:6.1f}% "
              f"{r['bot_plays']:6d} {r['bot_passes']:6d} "
              f"{r['pass_when_playable']:6d}  {r['reasons'] or '-'}")
    total, fall = summary["decisions"], summary["fallbacks"]
    if total:
        print(f"\nTOTAL {fall}/{total} = {fall/total*100:.1f}% fallbacks "
              f"across {len(args.bots)} bots "
              f"({summary['positions']} positions x {len(args.bots)} bots)")
    print(f"cross-bot choice diversity: "
          f"{summary['distinct_choices_per_position_avg']} distinct choices / "
          f"position on average; "
          f"{summary['positions_with_multiple_choices']}/{summary['positions']} "
          f"positions had >1 distinct choice")
    print("pass* = answered PASS even though a non-pass play was available "
          "(legal, but a likely silent-semantics-mismatch signal)")

    if args.unsupported:
        print("\nVendored but not wired:")
        for bid, prof in BOT_PROFILES.items():
            if not prof.supported:
                print(f"  {bid:24s} {prof.note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

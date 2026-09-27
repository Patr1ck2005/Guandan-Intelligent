"""Does the cooperative-exit mechanism actually produce 双上?

Section 13: the gap is 头游 and 双上 (we convert 1.4% of rounds into +3
against the bot's 30.4%). Section 14.1: multiplying the existing per-decision
team term by 4-10x does NOT raise the 双上 rate. This tests the actual
mechanism added in `partner_exit` (do not overcall a short partner; feed them
a low lead; keep the lead away from a short opponent) - only public hand
sizes are used.

Carrier is the fast blind agent on purpose: hundreds of real games against
the external bot in minutes, so the 双上 rate (a rare event: ~0.3/game) can
be measured at all. Diagnostic, not a strength claim.

Usage:
    python tools/ab_partner_exit.py [games_per_arm] [workers] [bot]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent

BOT = "fin-njupt-guandan-ai"
TEAM_OF = {0: 0, 1: 1, 2: 0, 3: 1}
BASE_SEED = 160000


def play(seed, weights, bot=BOT):
    rng = random.Random(seed)
    random.seed(seed)
    prof = {"id": "blind", **weights}
    opp = {"id": "danlm-bot", "bot": bot}
    agents = [build_player_agent(prof if s % 2 == 0 else opp)
              for s in range(4)]
    try:
        res = Game(agents, level=2, agent_timeout_ms=60000,
                   rng=rng).play_game()
    except Exception as e:                       # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    firsts = sum(1 for rr in res.round_results
                 if TEAM_OF[rr.positions[0]] == 0)
    dbl = sum(1 for rr in res.round_results
              if rr.winning_team == 0 and rr.level_change == 3)
    twos = sum(1 for rr in res.round_results
               if rr.winning_team == 0 and rr.level_change == 2)
    return {"margin": res.final_levels[0] - res.final_levels[1],
            "win": 1 if res.winning_team == 0 else 0,
            "double": dbl, "two": twos, "firsts": firsts,
            "rounds": res.rounds_played,
            "levels_won": sum(rr.level_change for rr in res.round_results
                              if rr.winning_team == 0)}


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    bot = sys.argv[3] if len(sys.argv) > 3 else BOT
    weights = ([float(x) for x in sys.argv[4].split(",")]
               if len(sys.argv) > 4 else [0.0, 0.5, 1.0, 2.0])
    global BASE_SEED
    if len(sys.argv) > 5:
        BASE_SEED = int(sys.argv[5])
    seeds = [BASE_SEED + i for i in range(games)]
    arms = [(f"exit={w:g}" if w else "off(0)", {"partner_exit": w})
            for w in weights]
    out = {}
    for label, w in arms:
        with cf.ProcessPoolExecutor(max_workers=workers) as ex:
            rows = [f.result() for f in (ex.submit(play, s, w, bot)
                                         for s in seeds)]
        ok = [r for r in rows if "error" not in r]
        n = max(1, len(ok))
        rounds = sum(r["rounds"] for r in ok) or 1
        d = {"n": len(ok),
             "margin": sum(r["margin"] for r in ok) / n,
             "win_rate": sum(r["win"] for r in ok) / n,
             "double_per_game": sum(r["double"] for r in ok) / n,
             "double_per_round": sum(r["double"] for r in ok) / rounds,
             "two_per_round": sum(r["two"] for r in ok) / rounds,
             "first_rate": sum(r["firsts"] for r in ok) / rounds,
             "levels_won": sum(r["levels_won"] for r in ok) / n,
             "rounds": rounds,
             # per-game values, kept for the paired analysis below
             "per_game_margin": [r["margin"] for r in ok],
             "per_game_double": [r["double"] for r in ok],
             "per_game_levels": [r["levels_won"] for r in ok]}
        out[label] = d
        print(f"{label:10s} n={d['n']:3d} margin={d['margin']:+7.2f} "
              f"win={d['win_rate']:.3f} 头游率={d['first_rate']:.3f} "
              f"双上/局={d['double_per_game']:.3f} "
              f"双上/回合={d['double_per_round']:.4f} "
              f"+2/回合={d['two_per_round']:.4f} "
              f"levels_won={d['levels_won']:.2f}", flush=True)

    # Paired analysis against the off arm: same seeds, so the per-game
    # differences are paired and the CI is meaningful even though both the
    # margin and the 双上 count are noisy per game.
    off = out[arms[0][0]]
    print("\npaired vs off (4000 bootstrap resamples):")
    for label, _ in arms[1:]:
        d = out[label]
        for key, name in (("per_game_margin", "margin"),
                          ("per_game_double", "双上/局"),
                          ("per_game_levels", "levels_won")):
            a, b = off[key], d[key]
            if len(a) != len(b) or not a:
                continue
            deltas = [y - x for x, y in zip(a, b)]
            rng = random.Random(7)
            n = len(deltas)
            means = sorted(sum(deltas[rng.randrange(n)] for _ in range(n)) / n
                           for _ in range(4000))
            lo, hi = means[100], means[3899]
            tag = "SIGNIFICANT" if (lo > 0 or hi < 0) else "not significant"
            print(f"  {label:10s} {name:11s} {sum(deltas)/n:+.4f} "
                  f"[{lo:+.4f}, {hi:+.4f}] {tag}")
    with open("data/bench/ab_partner_exit.json", "w", encoding="utf-8") as f:
        json.dump({"seed_base": BASE_SEED, "bot": bot, "arms": out}, f,
                  ensure_ascii=False, indent=1)
    print("saved -> data/bench/ab_partner_exit.json")


if __name__ == "__main__":
    main()

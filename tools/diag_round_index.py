"""Round-by-round: we are EVEN in a single round, so where does the game go?

Section 21's drift experiment (n=66, full 27-card starts) found that our
policy and the bot's policy produce the SAME mean level payoff for a single
round from a fresh deal (0.0657 vs 0.0707) while random collapses (-0.227).
Yet in real games the bot beats us 0-6 and takes 头游 77% of rounds.

The two facts can only be reconciled ACROSS rounds. Real games run 8-11
rounds with 进贡/还贡 between them: the round winner receives the loser's
largest card, so a marginal early win feeds itself. Tribute is an engine rule
applied symmetrically, but its EFFECT compounds - and not one instrument in
this project has ever looked at round 2 onwards.

This reports our win/头游 rate by round index, which separates "we are out-
played from the start" from "we lose a compounding resource war".

Usage:
    python tools/diag_round_index.py [games] [workers] [bot] [our_model]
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


def play_one(args):
    seed, bot, ours = args
    rng = random.Random(seed)
    random.seed(seed)
    agents = [build_player_agent(ours if s % 2 == 0
                                 else {"id": "danlm-bot", "bot": bot})
              for s in range(4)]
    try:
        res = Game(agents, level=2, agent_timeout_ms=60000,
                   rng=rng).play_game()
    except Exception as e:                       # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    rounds = []
    for i, rr in enumerate(res.round_results, start=1):
        rounds.append({"index": i, "winner": rr.winning_team,
                       "first_team": TEAM_OF[rr.positions[0]],
                       "level_change": rr.level_change})
    return {"rounds": rounds, "winner": res.winning_team,
            "levels": res.final_levels, "tributes": len(res.tribute_records)}


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    bot = sys.argv[3] if len(sys.argv) > 3 else BOT
    ours = ({"id": sys.argv[4]} if len(sys.argv) > 4
            else {"id": "blind"})
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        rows = [f.result() for f in
                (ex.submit(play_one, (90000 + i, bot, ours))
                 for i in range(games))]
    ok = [r for r in rows if "error" not in r]
    if not ok:
        print("no games completed")
        return
    by_index = {}
    for r in ok:
        for rd in r["rounds"]:
            by_index.setdefault(rd["index"], []).append(rd)
    wins = sum(1 for r in ok if r["winner"] == 0)
    trib = sum(r["tributes"] for r in ok) / len(ok)
    print(f"games={len(ok)} vs {bot} | our game wins {wins}/{len(ok)} "
          f"| mean tribute events/game {trib:.1f}")
    print(f"  {'round':>5s} {'n':>4s} {'our win%':>9s} {'our 头游%':>10s} "
          f"{'mean level gained':>18s}")
    for idx in sorted(by_index):
        rs = by_index[idx]
        n = len(rs)
        w = sum(1 for rd in rs if rd["winner"] == 0) / n
        f = sum(1 for rd in rs if rd["first_team"] == 0) / n
        g = sum(rd["level_change"] for rd in rs if rd["winner"] == 0) / n
        print(f"  {idx:5d} {n:4d} {100*w:8.1f}% {100*f:9.1f}% {g:18.2f}")
    early = [rd for idx, rs in by_index.items() if idx <= 2 for rd in rs]
    late = [rd for idx, rs in by_index.items() if idx >= 5 for rd in rs]
    for label, rs in (("rounds 1-2", early), ("rounds 5+", late)):
        if rs:
            w = sum(1 for rd in rs if rd["winner"] == 0) / len(rs)
            f = sum(1 for rd in rs if rd["first_team"] == 0) / len(rs)
            print(f"  {label:10s} n={len(rs):4d}  our win {100*w:5.1f}%  "
                  f"our 头游 {100*f:5.1f}%")
    with open("data/bench/round_index.json", "w", encoding="utf-8") as f:
        json.dump({"bot": bot, "games": len(ok), "by_index":
                   {str(k): len(v) for k, v in by_index.items()}}, f,
                  ensure_ascii=False, indent=1)
    print("saved -> data/bench/round_index.json")


if __name__ == "__main__":
    main()

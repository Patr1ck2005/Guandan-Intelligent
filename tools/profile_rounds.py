"""Where do the LEVELS go? A per-round decomposition of the match gap.

Section 11 showed the symptom (we pass more, spend more bombs) and section 12
showed that tuning the score function cannot close a -5..-8 level deficit.
The game's payoff is not "who wins tricks" but the round result: 双上 (+3),
一三 (+2), 一末 (+1). So measure exactly that, per round, for both sides.

Reported per lineup:
  * 头游 rate - does OUR team produce the first player out? (the single most
    predictive event in Guandan, checked here rather than assumed)
  * round payoff distribution (share of rounds worth +3 / +2 / +1)
  * tribute activity, and the average levels gained per round by each side

If the bot converts far more rounds into +3 while we convert into +1, the gap
is cooperation/tempo (getting the partner out), not trick-level play - and
that is a completely different thing to work on than card choices.

Usage:
    python tools/profile_rounds.py [games_per_lineup] [workers]
"""

from __future__ import annotations

import concurrent.futures as cf
import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent

BOT = "fin-njupt-guandan-ai"
TEAM_OF = {0: 0, 1: 1, 2: 0, 3: 1}


def play_one(seed, prof_a, prof_b):
    rng = random.Random(seed)
    random.seed(seed)
    agents = [build_player_agent(prof_a if s % 2 == 0 else prof_b)
              for s in range(4)]
    try:
        res = Game(agents, level=2, agent_timeout_ms=60000,
                   rng=rng).play_game()
    except Exception as e:                       # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    rounds = []
    for rr in res.round_results:
        first_team = TEAM_OF[rr.positions[0]]
        rounds.append({"winner": rr.winning_team, "first_team": first_team,
                       "level_change": rr.level_change,
                       "a_tribute": bool(res.tribute_records)})
    return {"rounds": rounds, "winner": res.winning_team,
            "levels": res.final_levels, "n_rounds": res.rounds_played}


def summarize(label, rows):
    n = len(rows)
    if not n:
        print(f"{label:14s} no games")
        return
    all_rounds = [r for row in rows for r in row["rounds"]]
    rt = len(all_rounds)
    a_first = sum(1 for r in all_rounds if r["first_team"] == 0)
    a_win = sum(1 for r in all_rounds if r["winner"] == 0)
    # payoff distribution: which level_change values does each side actually get
    def dist(team):
        d = {1: 0, 2: 0, 3: 0}
        for r in all_rounds:
            if r["winner"] == team:
                d[r["level_change"]] = d.get(r["level_change"], 0) + 1
        return d
    da, db = dist(0), dist(1)
    games_a = sum(1 for r in rows if r["winner"] == 0)
    print(f"\n{label}  games={n}  A wins={games_a} ({100*games_a/n:.0f}%)  "
          f"rounds={rt}  mean rounds/game={rt/n:.2f}")
    print(f"  头游率(我方) {100*a_first/rt:.1f}%   回合胜率(我方) "
          f"{100*a_win/rt:.1f}%")
    print(f"  我方回合收益分布: +3(双上) {100*da[3]/rt:.1f}%  "
          f"+2(一三) {100*da[2]/rt:.1f}%  +1(一末) {100*da[1]/rt:.1f}%")
    print(f"  对手回合收益分布: +3 {100*db[3]/rt:.1f}%  "
          f"+2 {100*db[2]/rt:.1f}%  +1 {100*db[1]/rt:.1f}%")
    print(f"  平均每回合等级: 我方 {sum(da[k]*k for k in da)/rt:+.3f}  "
          f"对手 {sum(db[k]*k for k in db)/rt:+.3f}")
    # does 头游 predict the round? check the assumption explicitly
    if a_first:
        won_given_first = sum(1 for r in all_rounds
                              if r["first_team"] == 0 and r["winner"] == 0)
        print(f"  我方拿到头游时赢下该回合: {100*won_given_first/a_first:.1f}% "
              f"({won_given_first}/{a_first})")


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    lineups = [
        ("bot-vs-bot", {"id": "danlm-bot", "bot": BOT},
         {"id": "danlm-bot", "bot": BOT}),
        ("blind-vs-bot", {"id": "blind"}, {"id": "danlm-bot", "bot": BOT}),
        ("informed-vs-bot", {"id": "informed"},
         {"id": "danlm-bot", "bot": BOT}),
    ]
    for label, pa, pb in lineups:
        rows = []
        with cf.ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(play_one, 95000 + i, pa, pb) for i in range(games)]
            for f in futs:
                r = f.result()
                if r and "error" not in r:
                    rows.append(r)
        summarize(label, rows)


if __name__ == "__main__":
    main()

"""Game-level profile: WHERE does the gap against the bots actually live?

The external decision-level yardstick (section 10) showed our response
decisions are on par with the vendored bot, yet we lose matches decisively -
so the difference must live in the strategic layer that a single-decision
oracle cannot see. This measures the GAME, not the decision.

It wraps every agent with a counter (decisions, plays, passes, bombs, cards
played) and records the game result, then compares lineups:

    danlm-bot vs danlm-bot     the bot's own baseline behaviour
    <model>   vs danlm-bot     us against it

If, say, we spend our bombs earlier, pass more, or finish our first player
with more cards left than the bot does, it shows up here and names the layer
to work on. Everything is measured from real games with real rules.

Usage:
    python tools/profile_games.py [games_per_lineup] [workers]
"""

from __future__ import annotations

import random
import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.game import Game
from guandan.eval.selfplay import build_player_agent

BOT = "fin-njupt-guandan-ai"
BOMB_TYPES = {"NORMAL_BOMB", "STRAIGHT_FLUSH", "ROCKET"}


class Stats:
    """Counts what an agent actually did (bombs, passes, tempo)."""

    def __init__(self, inner, seat):
        self.inner = inner
        self.seat = seat
        self.decisions = 0
        self.plays = 0
        self.passes = 0
        self.bombs = 0
        self.cards = 0
        # Initiative: how often this agent acts while HOLDING the lead. Who
        # owns the lead decides who empties first, so this is the most direct
        # read on the tempo gap (the round is won by the first player out).
        self.leads = 0
        self.lead_cards = 0

    def choose_play(self, view):
        self.decisions += 1
        table = view.table
        leading = bool(table.is_empty
                       or table.last_played_player == view.player_id)
        if leading:
            self.leads += 1
        cards = self.inner.choose_play(view) or []
        if cards:
            self.plays += 1
            self.cards += len(cards)
            if leading:
                self.lead_cards += len(cards)
            # A bomb is any play whose resolved combo is a bomb type; the
            # engine's own resolution is the authority, so ask it.
            from guandan.rules import RulesEngine
            res = RulesEngine(view.level).validate_play(
                cards=list(cards), hand=view.my_hand,
                table_state=view._state.table, player_id=view.player_id,
                finished_positions=view._state.finished_positions)
            if res.is_legal and res.resolved_combo is not None:
                name = getattr(res.resolved_combo.combo_type, "name", "")
                if name in BOMB_TYPES:
                    self.bombs += 1
        else:
            self.passes += 1
        return cards


def play_one(seed, prof_a, prof_b):
    rng = random.Random(seed)
    random.seed(seed)
    agents, stats = [], []
    for seat in range(4):
        inner = build_player_agent(prof_a if seat % 2 == 0 else prof_b)
        st = Stats(inner, seat)
        agents.append(st)
        stats.append(st)
    try:
        result = Game(agents, level=2, agent_timeout_ms=60000,
                      rng=rng).play_game()
        winner = result.winning_team
        rounds = result.rounds_played
    except Exception as e:                       # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    team = {0: 0, 1: 0, 2: 0, 3: 0}
    for seat in (0, 2):
        team[0] += 0
    a_seats, b_seats = (0, 2), (1, 3)
    agg = {}
    for name, seats in (("a", a_seats), ("b", b_seats)):
        agg[name] = {
            "decisions": sum(stats[s].decisions for s in seats),
            "plays": sum(stats[s].plays for s in seats),
            "passes": sum(stats[s].passes for s in seats),
            "bombs": sum(stats[s].bombs for s in seats),
            "cards": sum(stats[s].cards for s in seats),
            "leads": sum(stats[s].leads for s in seats),
            "lead_cards": sum(stats[s].lead_cards for s in seats),
        }
    return {"winner": winner, "rounds": rounds, "a": agg["a"], "b": agg["b"]}


def main() -> None:
    games = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    # Optional: a single lineup "our model vs ONE bot" for comparing bot
    # behaviour (why we do far better against one competition bot than
    # another is a question only a per-opponent profile can answer).
    import concurrent.futures as cf

    def run(label, pa, pb, base):
        rows = []
        with cf.ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(play_one, base + i, pa, pb)
                    for i in range(games)]
            for f in futs:
                r = f.result()
                if r and "error" not in r:
                    rows.append(r)
        if not rows:
            print(f"{label:14s} no completed games")
            return
        n = len(rows)
        a_wins = sum(1 for r in rows if r["winner"] == 0)
        a = {k: sum(r["a"][k] for r in rows) / n for k in rows[0]["a"]}
        b = {k: sum(r["b"][k] for r in rows) / n for k in rows[0]["b"]}
        rounds = sum(r["rounds"] for r in rows) / n
        print(f"\n{label}  games={n}  A wins={a_wins} ({100*a_wins/n:.0f}%)  "
              f"mean rounds={rounds:.2f}")
        print(f"  {'side':6s} {'decisions':>10s} {'plays':>7s} {'passes':>7s} "
              f"{'pass%':>6s} {'bombs':>6s} {'cards':>7s} {'leads':>7s} "
              f"{'lead%':>6s} {'cards/lead':>10s}")
        for side, d in (("A", a), ("B", b)):
            dec = max(1.0, d["decisions"])
            leads = max(1.0, d["leads"])
            print(f"  {side:6s} {d['decisions']:10.1f} {d['plays']:7.1f} "
                  f"{d['passes']:7.1f} {100*d['passes']/dec:6.1f} "
                  f"{d['bombs']:6.1f} {d['cards']:7.1f} {d['leads']:7.1f} "
                  f"{100*d['leads']/dec:6.1f} {d['lead_cards']/leads:10.2f}")
        share = a["leads"] / max(1.0, a["leads"] + b["leads"])
        print(f"  initiative share (A leads / all leads): {100*share:.1f}%")

    if len(sys.argv) > 3:
        opp = sys.argv[3]
        ours = sys.argv[4] if len(sys.argv) > 4 else "blind"
        pa = {"id": ours} if "=" not in ours else json.loads(ours)
        run(f"{ours}-vs-{opp}", pa, {"id": "danlm-bot", "bot": opp}, 96000)
        return
    lineups = [
        ("bot-vs-bot", {"id": "danlm-bot", "bot": BOT},
         {"id": "danlm-bot", "bot": BOT}),
        ("blind-vs-bot", {"id": "blind"}, {"id": "danlm-bot", "bot": BOT}),
        ("mc8-vs-bot", {"id": "mc", "num_samples": 8, "time_limit_ms": 2000,
                        "inner": "informed", "enumerator": "top_n"},
         {"id": "danlm-bot", "bot": BOT}),
    ]
    for i, (label, pa, pb) in enumerate(lineups):
        run(label, pa, pb, 93000 + i * 1000)


if __name__ == "__main__":
    main()

"""Compounding drift: is our play locally fine but globally incoherent?

Every instrument so far evaluates ONE decision while the BOT plays the rest
(section 10's external yardstick, and its level-metric upgrade). That design
has a blind spot: it cannot see damage that accumulates from OUR policy
continuing to act. And the measurements have a strange shape - single
decisions score on par with the bot, yet we lose the 头游 race 23% against
77% and lose matches 0-6. A policy can be fine at every isolated decision and
still be incoherent over a sequence (each choice breaks a structure the next
choice needed).

This measures exactly that, with a drift curve. From the same position and
the same seeds:

  arm OUR(k)    our policy plays the first k of OUR decisions, then the bot
                finishes the round
  arm RANDOM(k) a random policy plays the first k of our decisions, then the
                bot finishes
  arm BOT       the bot plays everything (the k=0 point, identical for all k)

If the payoff falls as k grows, our policy is compounding-damaging even
though each single decision looked fine; if it is flat, the deficit lives
somewhere these instruments cannot see at all.

Usage:
    python tools/diag_drift.py [positions] [workers] [mode]
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import os
import random
import sys
import time

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.rules import RulesEngine
from guandan.ai.sim_core import playout, graded_reward
from guandan.state_utils import clone_state
from guandan.ai.player_view import PlayerView
from guandan.eval.selfplay import build_player_agent
from tools.bench_response_external import _harvest, _bot_agent

KS = (0, 1, 2, 4, 8, 16, 32, 999)   # 999 = our policy plays every decision


def _ours_profile(spec):
    """Our arm's policy: a name, or @file with a full profile JSON."""
    if not spec:
        return {"id": "blind"}
    if spec.startswith("@"):
        import json
        with open(spec[1:], encoding="utf-8") as f:
            return json.load(f)
    if "=" in spec:
        import json
        name, _, js = spec.partition("=")
        return {"id": name, **json.loads(js)}
    return {"id": spec}


def _value(st, ours_kind, k, bot_id, ours_profile=None):
    """Play the round: `ours_kind` for our first k decisions, bot elsewhere.

    NOTE: playout MUTATES the state it is given, so every call must start from
    a fresh clone. The first version of this tool reused one state across all
    twelve arms, so every arm after the first ran from an already-finished
    round and the whole drift curve came out bit-identical - the same
    "identical numbers mean broken wiring" signature this project keeps
    meeting.
    """
    st = clone_state(st)
    bots = {p: _bot_agent(p) for p in range(4)}
    ours = {}
    if ours_kind == "ours":
        prof = ours_profile or {"id": "blind"}
        ours = {p: build_player_agent(prof) for p in (0, 2)}
    elif ours_kind == "random":
        ours = {p: build_player_agent({"id": "random"}) for p in (0, 2)}
    counter = {"k": 0}

    def policy(state, actor):
        use_ours = (actor in (0, 2) and ours
                    and counter["k"] < k)
        if use_ours:
            counter["k"] += 1
            return ours[actor].choose_play(PlayerView(state, actor))
        return bots[actor].choose_play(PlayerView(state, actor))

    return playout(st, policy, 0, rules_for=RulesEngine,
                   reward_fn=graded_reward)


def eval_point(args):
    seed, mode, bot_id, full, ours_profile = args
    st = _harvest(seed, mode, None, full)
    if st is None:
        return None
    row = {"seed": seed, "bot": bot_id}
    for kind in ("ours", "random"):
        for k in KS:
            row[f"{kind}_{k}"] = _value(st, kind, k, bot_id, ours_profile)
    return row


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    mode = sys.argv[3] if len(sys.argv) > 3 else "lead"
    bot_id = sys.argv[4] if len(sys.argv) > 4 else "fin-njupt-guandan-ai"
    # argv[5] == "full" gives genuine 27-card round starts. Without it every
    # run used the 14-card truncated snapshot, which is the regime where our
    # policy happens to be fine - an earlier version of this tool silently
    # ignored the flag (a shell patch that never applied), and the resulting
    # "we are even in a single round" reading was an artifact of that.
    full = len(sys.argv) > 5 and sys.argv[5] == "full"
    ours_profile = _ours_profile(sys.argv[6] if len(sys.argv) > 6 else "")
    print(f"our arm: {ours_profile}")
    rows = []
    with cf.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(eval_point, (8000 + i, mode, bot_id, full,
                                      ours_profile))
                for i in range(n)]
        for f in futs:
            r = f.result()
            if r:
                rows.append(r)
    if not rows:
        print("no usable positions")
        return
    N = len(rows)
    print(f"positions={N} mode={mode} bot={bot_id} | mean level payoff "
          f"(+1 = 双上, -1 = 被双上)")
    print(f"  {'k':>3s} {'OUR policy':>12s} {'RANDOM':>10s} {'ours-bot0':>11s}")
    base = sum(r["ours_0"] for r in rows) / N
    for k in KS:
        a = sum(r[f"ours_{k}"] for r in rows) / N
        b = sum(r[f"random_{k}"] for r in rows) / N
        print(f"  {k:3d} {a:12.4f} {b:10.4f} {a-base:+11.4f}")
    print("  (k=0 is the bot playing everything, so it must be identical for "
          "both arms - a sanity check)")
    path = os.path.join("data", "bench",
                        f"drift_{mode}_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"ks": list(KS), "rows": rows}, f)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()

"""Pilot: how much does the tribute-return choice actually matter?

The engine's v1 return is "smallest legal card" and has never been compared
against alternatives. Before paying for a match panel, measure the ceiling
offline and for free:

  * for each sampled deal, run the SAME single-down tribute under several
    return policies (paired, so per-deal deltas are meaningful);
  * score the PAYER's resulting hand and the RECEIVER's own hand with the
    informed hand evaluator (``estimate_rounds``: fewer rounds = stronger);
  * our side is the receiver, so we want the payer weak (high rounds) and our
    own hand strong (low rounds) -> track ``swing = payer_rounds -
    receiver_rounds``, higher is better for us;
  * an ORACLE policy (which may look at the payer's real hand) bounds the
    opportunity: if the oracle cannot beat v1 by much, the whole lever is dead
    and no panel is needed.

Pure heuristics, no simulation: ~400 deals run in seconds.
"""

from __future__ import annotations

import os
import random
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guandan.card import effective_rank                       # noqa: E402
from guandan.deck import Deck                                 # noqa: E402
from guandan.ai.hand_eval import estimate_rounds              # noqa: E402
from guandan.tribute import (execute_tribute, plan_tribute,   # noqa: E402
                             return_candidates, smallest_return_card)

_ALL_CARDS = tuple(Deck.create())

LEVEL = 2
# 头游 0 (team0), 二游 1 (team1), 三游 2 (team0), 末游 3 (team1)
POSITIONS = [0, 1, 2, 3]
PAYER, RECEIVER = 3, 0


def _pick_min(recv_id, hand, paid):
    return smallest_return_card(hand, LEVEL)


def _pick_max_legal(recv_id, hand, paid):
    legal = return_candidates(hand, LEVEL)
    if not legal:
        return None
    return max(legal, key=lambda c: (effective_rank(c.rank, LEVEL), c.suit.value))


def _pick_isolated(recv_id, hand, paid):
    """Return the legal card that fits our own hand worst (keep our combos).

    Isolation = how few of OUR other cards sit within ±2 ranks of it; ties go
    to the smaller card. Rationale: a card that connects to nothing we hold
    costs us no structure.
    """
    legal = return_candidates(hand, LEVEL)
    if not legal:
        return None
    others = [c for c in hand if all(c.id != l.id for l in legal)]

    def isolation(c):
        r = effective_rank(c.rank, LEVEL)
        return sum(1 for o in others
                   if abs(effective_rank(o.rank, LEVEL) - r) <= 2)

    return min(legal, key=lambda c: (isolation(c),
                                     effective_rank(c.rank, LEVEL)))


def _pick_predictive(recv_id, hand, paid):
    """Sample the payer's possible hands from public info and deny them.

    Public facts at tribute time: the payer gave away their largest non-level
    card, so every remaining non-level card of theirs is <= that card; level
    cards stay possible. Draw `samples` such hands from the unseen pool, add
    each candidate return card to each sample, and pick the candidate that
    leaves the payer needing the most rounds on average. No peeking at the
    real hand — this is the realizable version of ORACLE.
    """
    legal = return_candidates(hand, LEVEL)
    if not legal:
        return None
    mine = {c.id for c in hand}
    pool = [c for c in _ALL_CARDS if c.id not in mine and c.id != paid.id]
    cap = effective_rank(paid.rank, LEVEL)
    allowed = [c for c in pool
               if c.rank.value == LEVEL or effective_rank(c.rank, LEVEL) <= cap]
    rng = random.Random(0x5EED + recv_id)
    samples = []
    for _ in range(24):
        if len(allowed) < 26:
            break
        samples.append(tuple(rng.sample(allowed, 26)))
    if not samples:
        return None
    best, best_key = None, None
    for c in legal:
        total = 0
        for s in samples:
            total += estimate_rounds(s + (c,), LEVEL)
        key = total / len(samples)
        if best_key is None or key > best_key:
            best, best_key = c, key
    return best


POLICIES = {
    "min(v1)": _pick_min,
    "max_legal": _pick_max_legal,
    "isolated": _pick_isolated,
    "predictive": _pick_predictive,
}


def run(deals: int = 400, boot: int = 4000, seed0: int = 77000):
    rows = {name: {"payer": [], "recv": [], "swing": []} for name in POLICIES}
    rows["ORACLE"] = {"payer": [], "recv": [], "swing": []}
    for i in range(deals):
        rng = random.Random(seed0 + i)
        hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))

        def oracle(recv_id, recv_hand, paid, _truth=hands):
            legal = return_candidates(recv_hand, LEVEL)
            if not legal:
                return None
            best, best_key = None, None
            for c in legal:
                probe = tuple(_truth[PAYER]) + (c,)
                key = (estimate_rounds(probe, LEVEL),)
                if best_key is None or key > best_key:
                    best, best_key = c, key
            return best

        for name, chooser in list(POLICIES.items()) + [("ORACLE", oracle)]:
            plan = plan_tribute(POSITIONS, [LEVEL, LEVEL], LEVEL, hands)
            new_hands, done = execute_tribute(hands, plan, LEVEL,
                                              chooser=chooser)
            if not done.exchanges:
                continue
            payer_r = estimate_rounds(new_hands[PAYER], LEVEL)
            recv_r = estimate_rounds(new_hands[RECEIVER], LEVEL)
            rows[name]["payer"].append(payer_r)
            rows[name]["recv"].append(recv_r)
            rows[name]["swing"].append(payer_r - recv_r)

    def paired(a, b, key, rng):
        d = [x - y for x, y in zip(rows[a][key], rows[b][key])]
        if not d:
            return 0.0, 0.0, 0.0
        means = []
        n = len(d)
        for _ in range(boot):
            means.append(sum(d[rng.randrange(n)] for _ in range(n)) / n)
        means.sort()
        return (statistics.fmean(d), means[int(0.025 * boot)],
                means[int(0.975 * boot) - 1])

    print(f"deals={len(rows['min(v1)']['payer'])}  level={LEVEL}  "
          f"single-down: payer={PAYER} -> receiver={RECEIVER} (our side)")
    print(f"\n{'policy':<11} {'payer rounds':>13} {'recv rounds':>12} "
          f"{'swing':>7}")
    for name in list(POLICIES) + ["ORACLE"]:
        r = rows[name]
        print(f"{name:<11} {statistics.fmean(r['payer']):>13.3f} "
              f"{statistics.fmean(r['recv']):>12.3f} "
              f"{statistics.fmean(r['swing']):>7.3f}")

    print("\npaired deltas vs min(v1) [95% bootstrap CI]; swing higher = "
          "better for us:")
    rng = random.Random(12345)
    for name in ["max_legal", "isolated", "ORACLE"]:
        for key, label in (("payer", "payer rounds"), ("recv", "our rounds"),
                           ("swing", "SWING")):
            m, lo, hi = paired(name, "min(v1)", key, rng)
            sig = "" if lo <= 0 <= hi else "  SIG"
            print(f"  {name:<9} {label:<13} {m:+.3f} [{lo:+.3f}, {hi:+.3f}]{sig}")


if __name__ == "__main__":
    run(deals=int(sys.argv[1]) if len(sys.argv) > 1 else 400)

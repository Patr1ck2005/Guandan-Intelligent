"""Is our hand-count (手数) estimate any good? Validated against brute force.

The tempo term of every blind decision is `estimate_rounds(hand)`, i.e. an
estimate of how many plays the hand needs to empty. Section 18's lead
diagnostic showed it barely discriminates between very different plays (3.57
vs 3.59), which is only OK if the estimate is actually accurate - a coarse but
correct count would still be useful.

So this validates it against ground truth. For hands small enough to search
exhaustively (<= 8 cards), the TRUE minimum number of plays is computed by
memoised recursion over every legal combo (the answer "how few plays can empty
this hand" is exactly what a partner-feeding plan optimises). The estimate is
then compared with the truth, and a multi-start greedy alternative is
included to see whether the gap is fixable.

Usage:
    python tools/diag_hand_count.py [hands] [max_cards]
"""

from __future__ import annotations

import random
import statistics
import sys
from functools import lru_cache

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.deck import Deck
from guandan.combo_finder import ComboFinder
from guandan.ai.hand_eval import estimate_rounds


def _key(cards):
    return tuple(sorted(c.id for c in cards))


def brute_force_plays(hand, level, cap=6):
    """Exact minimum number of plays to empty ``hand`` (small hands only)."""
    finder = ComboFinder(tuple(hand), level)
    combos = finder.find_all()
    # index combos by the frozenset of card ids they use
    by_ids = []
    for c in combos:
        by_ids.append((frozenset(x.id for x in c.cards), c))
    have = frozenset(x.id for x in hand)

    @lru_cache(maxsize=None)
    def best(remaining: frozenset) -> int:
        if not remaining:
            return 0
        if len(remaining) > cap_total:
            raise RuntimeError("state too large")
        bestv = len(remaining)          # all singles is always available
        for ids, _c in by_ids:
            if ids <= remaining:
                v = 1 + best(remaining - ids)
                if v < bestv:
                    bestv = v
        return bestv

    cap_total = len(hand)
    return best(have)


def greedy_plays_multi(hand, level):
    """Multi-start greedy hand count: try several decomposition orders."""
    from guandan.card import Rank

    def one_order(order):
        counts = {}
        wilds = 0
        for c in hand:
            if c.is_wild(level):
                wilds += 1
            else:
                counts[c.rank] = counts.get(c.rank, 0) + 1
        plays = 0
        # bombs (4+ of a rank, wildcards fill in)
        for r in sorted(counts, key=lambda r: -counts[r]):
            while counts[r] + wilds >= 4 and counts[r] >= 1:
                need = max(0, 4 - counts[r])
                counts[r] -= 4 - need
                wilds -= need
                plays += 1
                if counts[r] <= 0:
                    counts.pop(r, None)
                    break
        for kind in order:
            progressed = True
            while progressed:
                progressed = False
                if kind == "triple_pair":
                    trip = [r for r, n in counts.items() if n >= 3]
                    pair = [r for r, n in counts.items() if n >= 2]
                    for t in sorted(trip, key=lambda r: -r.value):
                        for p in sorted(pair, key=lambda r: -r.value):
                            if t != p:
                                counts[t] -= 3
                                counts[p] -= 2
                                if counts[t] <= 0: counts.pop(t, None)
                                if counts[p] <= 0: counts.pop(p, None)
                                plays += 1
                                progressed = True
                                break
                        if progressed:
                            break
                elif kind == "straight":
                    ranks = sorted(r for r in counts if 3 <= r.value <= 14)
                    for i in range(len(ranks) - 4):
                        window = ranks[i:i + 5]
                        if all(window[k].value == window[0].value + k
                               for k in range(5)):
                            for r in window:
                                counts[r] -= 1
                                if counts[r] <= 0: counts.pop(r, None)
                            plays += 1
                            progressed = True
                            break
                elif kind == "triple":
                    for r in sorted([r for r, n in counts.items() if n >= 3],
                                    key=lambda r: -r.value):
                        counts[r] -= 3
                        if counts[r] <= 0: counts.pop(r, None)
                        plays += 1
                        progressed = True
                        break
                elif kind == "pair":
                    for r in sorted([r for r, n in counts.items() if n >= 2],
                                    key=lambda r: -r.value):
                        counts[r] -= 2
                        if counts[r] <= 0: counts.pop(r, None)
                        plays += 1
                        progressed = True
                        break
        plays += sum(counts.values()) + wilds     # leftovers as singles
        return plays

    orders = [("triple_pair", "straight", "triple", "pair"),
              ("straight", "triple_pair", "triple", "pair"),
              ("triple", "pair", "straight", "triple_pair"),
              ("pair", "triple", "straight", "triple_pair")]
    return min(one_order(o) for o in orders)


def main() -> None:
    hands = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    max_cards = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    rng = random.Random(410000)
    est, multi, truth = [], [], []
    checked = 0
    for _ in range(hands):
        deck = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
        for h in deck:
            sub = list(h[:max_cards])
            try:
                t = brute_force_plays(sub, 2)
            except Exception:                    # noqa: BLE001
                continue
            est.append(estimate_rounds(tuple(sub), 2))
            multi.append(greedy_plays_multi(tuple(sub), 2))
            truth.append(t)
            checked += 1
    if not checked:
        print("no hands validated")
        return
    print(f"hands validated against brute force: {checked} "
          f"(<= {max_cards} cards each)")
    print(f"  true minimum plays        mean {statistics.mean(truth):.2f}")
    print(f"  estimate_rounds           mean {statistics.mean(est):.2f}  "
          f"exact-hit {100*sum(1 for a,b in zip(est,truth) if a==b)/checked:.0f}%  "
          f"mean error {statistics.mean(a-b for a,b in zip(est,truth)):+.2f}")
    print(f"  multi-start greedy        mean {statistics.mean(multi):.2f}  "
          f"exact-hit {100*sum(1 for a,b in zip(multi,truth) if a==b)/checked:.0f}%  "
          f"mean error {statistics.mean(a-b for a,b in zip(multi,truth)):+.2f}")


if __name__ == "__main__":
    main()

"""Cross-check our combo enumeration against rlcard-guandan's (MIT).

Both engines enumerate "every combo this hand can play". We compare them on the
SAME hands with an engine-independent signature: (mapped combo type, sorted
rank multiset). Suit choices, key-rank conventions and wildcard bookkeeping
differ between engines, so ranking by ranks (not by their key_rank) keeps the
comparison honest.

Usage: python tools/crosscheck_rules_rlcard.py [hands] [--verbose]
"""

from __future__ import annotations

import os
import random
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RLCARD = os.path.join(ROOT, "data", "external", "rlcard-guandan")
sys.path.insert(0, RLCARD)

from guandan.combo import ComboType                       # noqa: E402
from guandan.deck import Deck                             # noqa: E402
from guandan.combo_finder import ComboFinder              # noqa: E402

from guandan_rlcard.game.card_utils import card_from_str  # noqa: E402
from guandan_rlcard.game.judger import GuandanJudger      # noqa: E402
from guandan_rlcard.constants import CARD_RANK            # noqa: E402

# our Rank value -> their rank character (CARD_RANK vocabulary)
RANK_CHAR = {2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9",
             10: "T", 11: "J", 12: "Q", 13: "K", 14: "A", 15: "B", 16: "R"}
SUIT_CHAR = {0: "C", 1: "D", 2: "H", 3: "S"}              # our Suit enum
OUR_TYPE = {
    ComboType.SINGLE: "Single",
    ComboType.PAIR: "Pair",
    ComboType.TRIPLE: "Trips",
    ComboType.TRIPLE_PAIR: "ThreeWithTwo",
    ComboType.STRAIGHT: "Straight",
    ComboType.CONSECUTIVE_PAIRS: "ThreePair",
    ComboType.CONSECUTIVE_TRIPLES: "TwoTrips",
    ComboType.NORMAL_BOMB: "Bomb",
    ComboType.STRAIGHT_FLUSH: "StraightFlush",
    ComboType.ROCKET: "Rocket",
}


def our_sig(combo) -> tuple:
    ranks = tuple(sorted(RANK_CHAR[c.rank.value] for c in combo.cards))
    return (OUR_TYPE[combo.combo_type], ranks)


def their_sig(action) -> tuple:
    ctype, key_rank, cards = action[0], action[1], action[2]
    if ctype == "Bomb" and all(s[0] in ("S", "H") and s[1] == "B" or s == "HR"
                              for s in cards) and len(cards) == 4:
        ctype = "Rocket"                     # their four-joker bomb == our ROCKET
    ranks = tuple(sorted(c[1] for c in cards))
    return (ctype, ranks)


def run(hands_n: int = 12, verbose: bool = False) -> int:
    rng = random.Random(4242)
    mismatches = 0
    for level in (2, 7, 10):
        for h in range(hands_n):
            deal = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
            hand = deal[h % 4]
            ours = {our_sig(c) for c in ComboFinder(hand, level).find_all()
                    if c.combo_type != ComboType.ROCKET}
            their_cards = [card_from_str(SUIT_CHAR[c.suit.value]
                                         + RANK_CHAR[c.rank.value]
                                         if c.rank.value < 15 else
                                         ("HR" if c.rank.value == 16 else "SB"))
                           for c in hand]
            actions = GuandanJudger.playable_actions_from_hand(
                their_cards, CARD_RANK.index(RANK_CHAR[level]))
            theirs = {their_sig(a) for a in actions}
            only_ours = ours - theirs
            only_theirs = theirs - ours
            if only_ours or only_theirs:
                mismatches += 1
                print(f"\nlevel={level} hand#{h}: ours={len(ours)} "
                      f"theirs={len(theirs)} "
                      f"only-ours={len(only_ours)} only-theirs={len(only_theirs)}")
                if verbose:
                    for s in sorted(only_ours)[:6]:
                        print(f"    OURS ONLY   {s}")
                    for s in sorted(only_theirs)[:6]:
                        print(f"    THEIRS ONLY {s}")
            if level == 2 and h == 0 and verbose:
                print(f"  sanity: ours={len(ours)} theirs={len(theirs)} "
                      f"shared={len(ours & theirs)}")
    print(f"\n{hands_n * 3} hands checked, {mismatches} with differences")
    return mismatches


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    run(n, "--verbose" in sys.argv)

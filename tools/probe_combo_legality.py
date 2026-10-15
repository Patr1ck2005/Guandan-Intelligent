"""Legality probe: specific edge-case combos, checked in BOTH engines.

Enumeration set-diffs conflate "not generated" with "illegal", so this probe
asks a sharper question for each case: does the engine accept these exact
cards? For each engine we put the candidate cards in a hand and look for the
combo in its enumeration (their enumerator covers every legal play; ours
claims to as well), and we also call our parser directly.

Usage: python tools/probe_combo_legality.py
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "data", "external", "rlcard-guandan"))

from guandan.card import Card, Rank, Suit                   # noqa: E402
from guandan.combo import ComboType                        # noqa: E402
from guandan.combo_finder import ComboFinder               # noqa: E402

from guandan_rlcard.constants import CARD_RANK             # noqa: E402
from guandan_rlcard.game.card_utils import card_from_str   # noqa: E402
from guandan_rlcard.game.judger import GuandanJudger       # noqa: E402

LEVEL = 2
RANK_CHAR = {2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9",
             10: "T", 11: "J", 12: "Q", 13: "K", 14: "A", 15: "SB", 16: "HR"}
SUIT_CHAR = {Suit.CLUBS: "C", Suit.DIAMONDS: "D", Suit.HEARTS: "H",
             Suit.SPADES: "S", Suit.NONE: ""}
ALL = [Card.from_id(i) for i in range(108)]


def pick(rank: int, n: int, skip_hearts_level: bool = True) -> list:
    """n distinct cards of a rank (avoiding the heart level card = wild when
    we want natural cards)."""
    out = []
    for c in ALL:
        if c.rank.value != rank:
            continue
        if skip_hearts_level and c.suit == Suit.HEARTS and rank == LEVEL:
            continue
        out.append(c)
        if len(out) == n:
            break
    return out


def cards_str(cards) -> str:
    return "+".join(f"{SUIT_CHAR[c.suit]}{RANK_CHAR[c.rank.value]}" for c in cards)


def our_accepts(cards) -> tuple:
    """(parser type, enumerated types) for this exact card set."""
    from guandan.combo_finder import ComboParser
    parsed = ComboParser(LEVEL).parse(list(cards))
    finder = ComboFinder(tuple(cards), LEVEL)
    types = {c.combo_type.name for c in finder.find_all()}
    return (parsed.combo_type.name if parsed else None, types)


def their_accepts(cards) -> set:
    their = [card_from_str(RANK_CHAR[c.rank.value] if c.rank.value >= 15
                           else SUIT_CHAR[c.suit] + RANK_CHAR[c.rank.value])
             for c in cards]
    acts = GuandanJudger.playable_actions_from_hand(
        their, CARD_RANK.index(RANK_CHAR[LEVEL]))
    return {a[0] for a in acts}


CASES = []


def case(name, description, cards, expect):
    CASES.append((name, description, cards, expect))


case("S 2-3-4-5-6", "五次顺 2-3-4-5-6（规则内）",
     [pick(2, 1)[0], pick(3, 1)[0], pick(4, 1)[0], pick(5, 1)[0], pick(6, 1)[0]],
     "legal")
case("S A-2-3-4-5", "最小顺 A-2-3-4-5（规则内）",
     [pick(14, 1)[0], pick(2, 1)[0], pick(3, 1)[0], pick(4, 1)[0], pick(5, 1)[0]],
     "legal")
case("S 3-4-5-6-7", "普通顺（基准）",
     [pick(r, 1)[0] for r in (3, 4, 5, 6, 7)], "legal")
case("S T-J-Q-K-A", "最大顺",
     [pick(r, 1)[0] for r in (10, 11, 12, 13, 14)], "legal")
case("P3 9-9-T-T-J-J", "三连对（基准）",
     pick(9, 2) + pick(10, 2) + pick(11, 2), "legal")
case("P3 A-A-2-2-3-3", "最小三连对（规则内）",
     pick(14, 2) + pick(2, 2) + pick(3, 2), "legal")
case("P4 9-9-T-T-J-J-Q-Q", "四连对（规则禁止，最多3对）",
     pick(9, 2) + pick(10, 2) + pick(11, 2) + pick(12, 2), "illegal")
case("T2 3-3-3-4-4-4", "钢板（2组三张）",
     pick(3, 3) + pick(4, 3), "legal")
case("T3 3-3-3-4-4-4-5-5-5", "三组连续三张（规则禁止，最多2组）",
     pick(3, 3) + pick(4, 3) + pick(5, 3), "illegal")
case("Bomb9 8 natural + 1 wild", "9 张同点炸弹（8 张 + 逢人配）",
     pick(9, 8) + [c for c in ALL if c.rank.value == LEVEL
                   and c.suit == Suit.HEARTS][:1], "legal?")
case("Bomb10 8 natural + 2 wild", "10 张同点炸弹",
     pick(9, 8) + [c for c in ALL if c.rank.value == LEVEL
                   and c.suit == Suit.HEARTS][:2], "legal?")
case("Rocket 4 jokers", "四王炸",
     pick(15, 2) + pick(16, 2), "legal")


def main() -> None:
    print(f"level={LEVEL} (wild = heart {RANK_CHAR[LEVEL]})\n")
    print(f"{'case':<22} {'ours(parser)':<16} {'ours(enumerated)':<34} "
          f"{'theirs':<28} rule")
    for name, desc, cards, expect in CASES:
        parsed, types = our_accepts(cards)
        theirs = their_accepts(cards)
        print(f"{name:<22} {str(parsed):<16} "
              f"{(','.join(sorted(types)) or '-'):<34} "
              f"{(','.join(sorted(theirs)) or '-'):<28} {expect}")
        print(f"    {cards_str(cards)}")


if __name__ == "__main__":
    main()

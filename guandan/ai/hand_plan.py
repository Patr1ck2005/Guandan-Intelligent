"""Explicit structure planning for a full hand (the opening).

Section 21 localised the match deficit precisely: from a genuine 27-card
round start, our policy is worth -0.457 levels per round against the bot's
-0.014, and about 56% of that damage happens within our FIRST FOUR decisions.
Everything after k=4 adds almost nothing. So the problem is the opening: how a
full hand is organised before and during the first few leads.

The existing scorer has a tempo term, but it only sees the hand count
*after* a play (`estimate_rounds`), and section 18 measured that this barely
discriminates between very different plays (3.57 vs 3.59). What it does not
have is a notion of a PLAN: a decomposition of the hand into the structures
the player intends to play, which can then be protected during the opening.
That is what this module provides - pure public information (the player's own
hand), no learning, one consumer (the `structure_guard` term).

`plan_hand` returns a mapping from card id to a structure key, where cards
sharing a key belong to the same intended play. The plan is the greedy
decomposition the tempo estimate already uses implicitly, made explicit so a
candidate play can be checked against it.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

from ..card import Card, Rank
from ..combo_parser import ComboParser
from ..constants import MAX_CONSECUTIVE_PAIRS, MAX_CONSECUTIVE_TRIPLES

STRAIGHT_LEN = 5


def _rank_key(card: Card) -> int:
    return card.rank.value


def plan_hand(hand: Tuple[Card, ...], level: int) -> Dict[int, str]:
    """Greedy decomposition: card id -> structure key (shared within a play).

    Order: bombs, rockets, straights, consecutive pairs, triples, pairs,
    singles. Wildcards are allocated to the first structure that needs them,
    which is exactly the allocation the tempo estimate assumes.
    """
    parser = ComboParser(level)
    plan: Dict[int, str] = {}
    wilds = [c for c in hand if c.is_wild(level)]
    normals = [c for c in hand if not c.is_wild(level)]
    by_rank: Dict[Rank, list] = {}
    for c in normals:
        by_rank.setdefault(c.rank, []).append(c)

    counter = [0]

    def key(kind: str) -> str:
        counter[0] += 1
        return f"{kind}{counter[0]}"

    # 1. bombs (4+ of a rank, wildcards filling in)
    for rank, cards in sorted(by_rank.items(), key=lambda x: -len(x[1])):
        avail = [c for c in cards if c.id not in plan]
        while len(avail) + len(wilds) >= 4 and avail:
            need = max(0, 4 - len(avail))
            chosen = avail[:4 - need] + wilds[:need]
            if not parser.parse(chosen):
                break
            k = key("bomb")
            for c in chosen:
                plan[c.id] = k
                if c in wilds:
                    wilds.remove(c)
            avail = [c for c in avail if c.id not in plan]
            if len(avail) < 1:
                break

    # 2. straights (exactly 5 consecutive; A-low and 2-start runs are legal)
    def try_range(start: int, length: int):
        run = [14 if (start + i) == 1 else (start + i) for i in range(length)]
        subset, need = [], 0
        for r in run:
            cands = [c for c in by_rank.get(Rank(r), []) if c.id not in plan]
            if cands:
                subset.append(cands[0])
            else:
                need += 1
        if need <= len(wilds):
            chosen = subset + wilds[:need]
            parsed = parser.parse(chosen)
            if parsed and parsed.combo_type.name in ("STRAIGHT",
                                                     "STRAIGHT_FLUSH"):
                k = key("straight")
                for c in chosen:
                    plan[c.id] = k
                    if c in wilds:
                        wilds.remove(c)
                return True
        return False

    # Every legal 5-run start: 1 (A counts low) through 10 (T-J-Q-K-A).
    for start in range(1, 11):
        for _ in range(4):                     # several disjoint straights
            if not try_range(start, STRAIGHT_LEN):
                break

    # 3. consecutive pairs (官方规则 caps 三连对 at exactly 3 pairs)
    for num_pairs in (MAX_CONSECUTIVE_PAIRS,):
        for start in range(1, 15 - num_pairs + 1):
            run = [14 if (start + i) == 1 else (start + i)
                   for i in range(num_pairs)]
            subset, need = [], 0
            for r in run:
                cands = [c for c in by_rank.get(Rank(r), []) if c.id not in plan]
                take = min(2, len(cands))
                subset.extend(cands[:take])
                need += 2 - take
            if need <= len(wilds):
                chosen = subset + wilds[:need]
                parsed = parser.parse(chosen)
                if parsed and parsed.combo_type.name == "CONSECUTIVE_PAIRS":
                    k = key("tube")
                    for c in chosen:
                        plan[c.id] = k
                        if c in wilds:
                            wilds.remove(c)

    # 4. consecutive triples / 钢板 (官方规则 caps it at exactly 2 triples).
    # The planner never allocated these at all, so a hand holding 333444 always
    # shed them as two separate triples or as singles; with the caps now
    # enforced by the parser this is a legal (and cheaper) way to dump both.
    for num_triples in (MAX_CONSECUTIVE_TRIPLES,):
        for start in range(1, 15 - num_triples + 1):
            run = [14 if (start + i) == 1 else (start + i)
                   for i in range(num_triples)]
            subset, need = [], 0
            for r in run:
                cands = [c for c in by_rank.get(Rank(r), []) if c.id not in plan]
                take = min(3, len(cands))
                subset.extend(cands[:take])
                need += 3 - take
            if need <= len(wilds):
                chosen = subset + wilds[:need]
                parsed = parser.parse(chosen)
                if parsed and parsed.combo_type.name == "CONSECUTIVE_TRIPLES":
                    k = key("plate")
                    for c in chosen:
                        plan[c.id] = k
                        if c in wilds:
                            wilds.remove(c)

    # 5. triples, 6. pairs, 7. singles
    for kind, size in (("triple", 3), ("pair", 2)):
        for rank, cards in sorted(by_rank.items()):
            avail = [c for c in cards if c.id not in plan]
            while len(avail) + len(wilds) >= size and len(avail) >= 1:
                need = max(0, size - len(avail))
                chosen = avail[:size - need] + wilds[:need]
                if not parser.parse(chosen):
                    break
                k = key(kind)
                for c in chosen:
                    plan[c.id] = k
                    if c in wilds:
                        wilds.remove(c)
                avail = [c for c in avail if c.id not in plan]
                if len(avail) < 1:
                    break
    for c in hand:
        plan.setdefault(c.id, key("single"))
    return plan


def structure_size(plan: Dict[int, str]) -> Dict[str, int]:
    sizes: Dict[str, int] = {}
    for k in plan.values():
        sizes[k] = sizes.get(k, 0) + 1
    return sizes


def broken_structures(candidate, plan: Dict[int, str],
                      min_size: int = 3) -> int:
    """How many planned structures (of at least ``min_size`` cards) this play
    partially consumes.

    Playing a structure WHOLE is fine (and is what the plan wants); taking one
    or two cards out of a planned straight/tube/bomb without playing the rest
    breaks it, which is the opening mistake section 21 points at.
    """
    if candidate is None:
        return 0
    sizes = structure_size(plan)
    taken: Dict[str, int] = {}
    for c in candidate.cards:
        k = plan.get(c.id)
        if k is not None:
            taken[k] = taken.get(k, 0) + 1
    broken = 0
    for k, n in taken.items():
        total = sizes.get(k, 0)
        if total >= min_size and n < total:
            broken += 1
    return broken

"""Combo parser: determine what valid combination a set of played cards forms.

Uses a cascade detector pattern — tries each combo type in descending priority
order. The first match wins. Each detector handles wild card resolution.

Constraints:
  - At most 2 wild cards exist in the entire deck (one heart-level per deck).
  - Wild cards (红心级牌/万能牌) can substitute for any rank 2-A, not jokers.
  - In bombs, wilds add to the card count of the bomb's rank.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from typing import List, Optional, Tuple

from .card import Card, Rank, Suit, effective_rank
from .combo import Combo, ComboType
from .constants import (MAX_BOMB_SIZE, MAX_CONSECUTIVE_PAIRS,
                        MAX_CONSECUTIVE_TRIPLES, MIN_BOMB_SIZE,
                        MIN_CONSECUTIVE_PAIRS, MIN_CONSECUTIVE_TRIPLES)

# parse() is a pure function of (level, the set of cards): the same card set
# always resolves to the same combo. Profiling MCDecider's hot path found
# 489k parse calls costing 13.9s per 20 decisions (RESEARCH_NOTES 26), so the
# result is memoised. The cached Combo holds the Card objects of whichever
# call filled the entry first; that is safe because Card and Combo are frozen
# value objects and every consumer matches cards by id (see apply_play).
_PARSE_CACHE_SIZE = 200_000


@lru_cache(maxsize=_PARSE_CACHE_SIZE)
def _parse_key(level: int, key: Tuple[int, ...]) -> Optional[Combo]:
    parser = _parser_for(level)
    return parser._parse_uncached([Card.from_id(i) for i in key])


@lru_cache(maxsize=64)
def _parser_for(level: int) -> "ComboParser":
    return ComboParser(level)


class ComboParser:
    """Parse a set of played cards into the single highest-priority valid combo."""

    def __init__(self, level: int):
        self.level = level
        # Bound per instance as well, so the cache attribute is available even
        # if a caller reaches for it.
        self._cache = _parse_key

    def parse(self, cards: List[Card]) -> Optional[Combo]:
        """Return the resolved Combo, or None if cards don't form a valid combo."""
        if not cards:
            return None
        import os
        if os.environ.get("GD_NOCACHE_PARSE"):
            return self._parse_uncached(cards)
        # ORDER-PRESERVING key. An id-sorted key was tried first and the
        # golden decision trace caught it immediately: parse() resolves wild
        # cards against the order it is given, so a cache entry filled from
        # sorted cards can return a different combo for the same card set.
        return _parse_key(self.level, tuple(c.id for c in cards))

    def _parse_uncached(self, cards: List[Card]) -> Optional[Combo]:
        """The original implementation (see parse())."""
        if not cards:
            return None

        n = len(cards)
        wilds = [c for c in cards if c.is_wild(self.level)]
        normals = [c for c in cards if not c.is_wild(self.level)]
        wild_count = len(wilds)

        # Detect cascade, highest priority first
        for detector in self._detectors(n, normals, wilds, wild_count):
            result = detector(normals, wilds, wild_count)
            if result is not None:
                return result
        return None

    def _detectors(self, n: int, normals: List[Card], wilds: List[Card], wild_count: int):
        """Yield detector methods applicable for the given card count."""
        if n == 4:
            yield self._try_rocket
        if n == 5:
            yield self._try_straight_flush
        if MIN_BOMB_SIZE <= n <= MAX_BOMB_SIZE:
            yield self._try_normal_bomb
        if n >= 6 and n % 3 == 0:
            yield self._try_consecutive_triples
        if n >= 6 and n % 2 == 0:
            yield self._try_consecutive_pairs
        if n == 5:
            yield self._try_straight
        if n == 5:
            yield self._try_triple_pair
        if n == 3:
            yield self._try_triple
        if n == 2:
            yield self._try_pair
        if n == 1:
            yield self._try_single

    # ------------------------------------------------------------------
    # Detectors
    # ------------------------------------------------------------------

    def _try_rocket(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Rocket / 天王炸: exactly 4 jokers (2 Big + 2 Small). No wilds allowed."""
        all_cards = normals + wilds
        if len(all_cards) != 4:
            return None
        big = sum(1 for c in all_cards if c.rank == Rank.BIG_JOKER)
        small = sum(1 for c in all_cards if c.rank == Rank.SMALL_JOKER)
        if big == 2 and small == 2:
            return Combo(
                combo_type=ComboType.ROCKET,
                cards=tuple(sorted(all_cards, key=lambda c: c.rank)),
                main_rank=Rank.BIG_JOKER,
                length=4,
                level=self.level,
            )
        return None

    def _try_straight_flush(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Straight flush (同花顺): exactly 5 cards, same suit, consecutive."""
        all_cards = normals + wilds
        if len(all_cards) != 5:
            return None

        # Wilds are always hearts — if wilds present, suit must be hearts
        normal_suits = {c.suit for c in normals if not c.is_joker}
        if len(normal_suits) > 1:
            return None
        if wild_count > 0 and normal_suits and next(iter(normal_suits)) != Suit.HEARTS:
            return None
        suit = Suit.HEARTS if wild_count > 0 else (normal_suits.pop() if normal_suits else Suit.HEARTS)

        # No jokers in straight flush
        if any(c.is_joker for c in normals):
            return None

        # Rank 2 is legal here too (2-3-4-5-6 of one suit); only jokers are out.
        return self._resolve_straight(normals, wilds, wild_count, 5, suit)

    def _try_normal_bomb(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Normal bomb (普通炸弹): 4..MAX_BOMB_SIZE same-rank cards.

        MAX_BOMB_SIZE is 10 (8 natural copies plus both 逢人配 wildcards); see
        constants.py for the rule citation.
        """
        total = len(normals) + len(wilds)
        if not (MIN_BOMB_SIZE <= total <= MAX_BOMB_SIZE):
            return None

        # All normals must share the same rank; jokers are not normal ranks (but can't be in bomb anyway)
        if normals:
            normal_ranks = {c.rank for c in normals}
            if len(normal_ranks) > 1:
                return None
            rank = normals[0].rank
        else:
            # All wild — native rank is the level rank
            rank = Rank(self.level)

        # Wilds just add to bomb size
        wild_indices = tuple(
            i for i, c in enumerate(normals + wilds)
            if c.is_wild(self.level)
        )
        all_cards = normals + wilds
        return Combo(
            combo_type=ComboType.NORMAL_BOMB,
            cards=tuple(all_cards),
            main_rank=rank,
            length=total,
            wild_indices=wild_indices,
            level=self.level,
        )

    def _try_consecutive_triples(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Consecutive triples (钢板/飞机): exactly 2 consecutive ranks, 3 each.

        官方规则: 钢板"不可超过2个" — three or more consecutive triples are not
        a legal combo, so they fail to parse (the play is rejected).
        """
        total = len(normals) + len(wilds)
        if total < 6 or total % 3 != 0:
            return None
        num_triples = total // 3
        if not (MIN_CONSECUTIVE_TRIPLES <= num_triples <= MAX_CONSECUTIVE_TRIPLES):
            return None
        return self._resolve_multi(
            normals, wilds, wild_count, num_triples, 3, ComboType.CONSECUTIVE_TRIPLES
        )

    def _try_consecutive_pairs(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Consecutive pairs (连对/板凳): exactly 3 consecutive ranks, 2 each.

        官方规则: 三连对"不可超过3对" — 4+ consecutive pairs are not a legal
        combo (the smallest is AA2233, the largest QQKKAA).
        """
        total = len(normals) + len(wilds)
        if total < 6 or total % 2 != 0:
            return None
        num_pairs = total // 2
        if not (MIN_CONSECUTIVE_PAIRS <= num_pairs <= MAX_CONSECUTIVE_PAIRS):
            return None
        return self._resolve_multi(
            normals, wilds, wild_count, num_pairs, 2, ComboType.CONSECUTIVE_PAIRS
        )

    def _try_straight(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Straight (顺子): exactly 5 consecutive singles.

        官方规则 (江苏竞赛规则): 顺子固定 5 张 — a 6+ card run of singles is
        NOT a legal combo (it fails to parse → the play is illegal). Rank 2 and
        a low Ace ARE legal: the smallest straight is A-2-3-4-5 and 2-3-4-5-6
        sits right above it.
        """
        total = len(normals) + len(wilds)
        if total != 5:
            return None
        if len(normals) == 0:
            return None  # need at least some normal cards to anchor

        # No jokers in straights
        if any(c.is_joker for c in normals):
            return None
        # No duplicate normal ranks
        normal_rank_counter = Counter(c.rank for c in normals)
        if any(v > 1 for v in normal_rank_counter.values()):
            return None

        return self._resolve_straight(normals, wilds, wild_count, total, None)

    def _try_triple_pair(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Triple + Pair (三带二): 5 cards, one triple + one pair of different ranks."""
        return self._try_triple_side(normals, wilds, wild_count, side_size=2, combo_type=ComboType.TRIPLE_PAIR)

    def _try_triple(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Triple (三张): exactly 3 cards of same rank."""
        if len(normals) + len(wilds) != 3:
            return None
        return self._resolve_fixed(normals, wilds, wild_count, 3, ComboType.TRIPLE)

    def _try_pair(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Pair (对子): exactly 2 cards of same rank."""
        return self._resolve_fixed(normals, wilds, wild_count, 2, ComboType.PAIR)

    def _try_single(self, normals: List[Card], wilds: List[Card], wild_count: int) -> Optional[Combo]:
        """Single (单张): exactly 1 card."""
        card = (normals + wilds)[0]
        rank = card.rank
        wild_indices = (0,) if wild_count > 0 else ()
        return Combo(
            combo_type=ComboType.SINGLE,
            cards=(card,),
            main_rank=rank,
            length=1,
            wild_indices=wild_indices,
            level=self.level,
        )

    # ------------------------------------------------------------------
    # Shared resolution helpers
    # ------------------------------------------------------------------

    def _resolve_fixed(
        self, normals: List[Card], wilds: List[Card], wild_count: int,
        required: int, combo_type: ComboType,
    ) -> Optional[Combo]:
        """Resolve combos with a fixed number of same-rank cards (pair=2, triple=3).

        All normals must be of the same rank. Wilds fill the deficit.
        Wilds cannot substitute for jokers.
        """
        total = len(normals) + len(wilds)
        if total != required:
            return None

        if normals:
            normal_ranks = {c.rank for c in normals}
            if len(normal_ranks) > 1:
                return None
            main_rank = normals[0].rank
            # Wilds cannot substitute for jokers
            if wild_count > 0 and main_rank >= Rank.SMALL_JOKER:
                return None
        else:
            # All wild cards: use their native level rank
            main_rank = Rank(self.level)

        wild_indices = tuple(
            i for i, c in enumerate(normals + wilds)
            if c.is_wild(self.level)
        )
        return Combo(
            combo_type=combo_type,
            cards=tuple(normals + wilds),
            main_rank=main_rank,
            length=required,
            wild_indices=wild_indices,
            level=self.level,
        )

    def _try_triple_side(
        self, normals: List[Card], wilds: List[Card], wild_count: int,
        side_size: int, combo_type: ComboType,
    ) -> Optional[Combo]:
        """Resolve triple+pair (side=2).

        The triple and the side pair must have different ranks.
        Wilds can contribute to either component.
        """
        expected_total = 3 + side_size
        all_cards = normals + wilds
        if len(all_cards) != expected_total:
            return None

        normal_ranks = Counter(c.rank for c in normals)

        # Try each normal rank as the triple's rank
        for triple_rank, triple_normal_count in normal_ranks.items():
            needed_wilds_for_triple = max(0, 3 - triple_normal_count)
            if needed_wilds_for_triple > wild_count:
                continue

            remaining_wilds = wild_count - needed_wilds_for_triple
            # Remaining normals are those NOT of the triple rank
            remaining_normals = [c for c in normals if c.rank != triple_rank]
            remaining_count = len(remaining_normals) + remaining_wilds

            if remaining_count != side_size:
                continue

            # Need a pair of rank different from triple
            side_normal_ranks = Counter(c.rank for c in remaining_normals)
            if len(side_normal_ranks) > 1:
                continue
            if side_normal_ranks:
                side_rank = next(iter(side_normal_ranks))
                side_normal_count = side_normal_ranks[side_rank]
                needed_for_side = max(0, 2 - side_normal_count)
                if needed_for_side != remaining_wilds:
                    continue
            else:
                # All remaining are wilds (2 wilds for the pair)
                side_rank = Rank(self.level)

            if side_rank == triple_rank:
                continue

            # Build the combo
            wild_indices = tuple(
                i for i, c in enumerate(all_cards)
                if c.is_wild(self.level)
            )
            return Combo(
                combo_type=combo_type,
                cards=tuple(all_cards),
                main_rank=triple_rank,
                length=expected_total,
                secondary_rank=side_rank,
                side_type='pair',
                wild_indices=wild_indices,
                level=self.level,
            )

        # Try wilds forming the triple entirely (no normal triple rank)
        # This requires wild_count >= 3, which is impossible (max 2 wilds),
        # but for completeness:
        return None

    def _sequence_runs(self, groups: int, per_group: int):
        """Yield ``(start, [rank_value, ...])`` for every legal sequence run.

        A run may start at A with A counting LOW — the official smallest
        sequences (A-2-3-4-5, AA2233, AAA222) — so position 1 is filled by the
        Ace (rank 14) rather than by rank 1. Start 2 is legal too (2-3-4-5-6),
        which an earlier range(3, ...) loop silently excluded.
        """
        for start in range(1, 15 - groups + 1):
            ranks = [14 if (start + i) == 1 else (start + i)
                     for i in range(groups)]
            yield start, ranks

    def _resolve_straight(
        self, normals: List[Card], wilds: List[Card], wild_count: int,
        length: int, suit: Optional[Suit],
    ) -> Optional[Combo]:
        """Resolve a straight (顺子) or straight flush (同花顺).

        Each rank in the consecutive sequence must appear at most once.
        Wilds fill gaps (missing ranks) and count toward total length.
        """
        if not normals:
            return None

        normal_rank_set = {c.rank.value for c in normals}
        best: Optional[Combo] = None

        for _start, run in self._sequence_runs(length, 1):
            run_set = set(run)
            if not normal_rank_set <= run_set:
                continue
            in_range_count = len(normal_rank_set)
            if length - in_range_count != wild_count:
                continue
            combo_type = (ComboType.STRAIGHT_FLUSH if suit is not None
                          else ComboType.STRAIGHT)
            wild_indices = tuple(
                i for i, c in enumerate(normals + wilds)
                if c.is_wild(self.level)
            )
            candidate = Combo(
                combo_type=combo_type,
                cards=tuple(normals + wilds),
                main_rank=Rank(run[-1]),
                length=length,
                suit=suit,
                wild_indices=wild_indices,
                level=self.level,
            )
            # Sequences compare NATURALLY: the level card is not promoted
            # inside a run (a promoted 2-3-4-5-6 would wrongly outrank
            # T-J-Q-K-A). max() here picks the strongest resolution.
            if best is None or candidate.main_rank.value > best.main_rank.value:
                best = candidate

        return best

    def _resolve_multi(
        self, normals: List[Card], wilds: List[Card], wild_count: int,
        num_groups: int, per_group: int, combo_type: ComboType,
    ) -> Optional[Combo]:
        """Resolve consecutive pairs or triples.

        num_groups consecutive ranks, each with per_group cards.
        per_group=2 for consecutive pairs, =3 for consecutive triples.
        """
        if not normals:
            return None

        normal_ranks = Counter(c.rank.value for c in normals)
        # Check no rank exceeds per_group
        if any(v > per_group for v in normal_ranks.values()):
            return None

        best: Optional[Combo] = None
        for _start, run in self._sequence_runs(num_groups, per_group):
            run_set = set(run)
            if not set(normal_ranks) <= run_set:
                continue
            needed_wilds = 0
            for rank_val, have in normal_ranks.items():
                needed_wilds += max(0, per_group - have)
            for rank_val in run:
                if rank_val not in normal_ranks:
                    needed_wilds += per_group
            if needed_wilds != wild_count:
                continue
            wild_indices = tuple(
                i for i, c in enumerate(normals + wilds)
                if c.is_wild(self.level)
            )
            candidate = Combo(
                combo_type=combo_type,
                cards=tuple(normals + wilds),
                main_rank=Rank(run[-1]),
                length=num_groups * per_group,
                wild_indices=wild_indices,
                level=self.level,
            )
            # Natural sequence ordering (no level promotion inside a run).
            if best is None or candidate.main_rank.value > best.main_rank.value:
                best = candidate

        return best

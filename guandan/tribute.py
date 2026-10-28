"""Tribute (进贡/还贡/抗贡) mechanics — 江苏竞赛规则.

After each completed round (except a game-ending round), the losing team
pays tribute to the winning team before the next hand's first trick:

- 双下 (winning team took 1st AND 2nd): both losers each pay one card
  (to the 1st and 2nd place winners respectively) — "双贡".
- 单下 (otherwise): only the worst-placed loser pays one card to the 1st.
- 贡牌: the payer's largest card by effective rank, EXCLUDING level-rank
  cards (级牌不可进贡). Jokers may be paid.
- 抗贡: a payer holding a pair of big jokers (一对大王) refuses tribute.
  In 双贡, if EITHER payer can resist, BOTH tributes are cancelled.
- 还贡: each receiver returns one card of their choice, **at most rank 10**
  (竞技掼蛋竞赛规则: "还一张任意牌（10 以下包含10）"; level cards are
  conventionally excluded). If every card is above 10, the smallest card is
  returned. v1 auto-strategy: the smallest legal card.
- 先出权 (next-round leader):
    * tribute paid, 单下 → the payer leads;
    * tribute paid, 双下 → the payer of the LARGER tribute card leads;
    * 抗贡 (any) → the round's 1st-place player (头游) leads.

The exchange happens AFTER dealing and BEFORE the first trick, so hand
sizes return to 27 for everyone. Tribute cards are public information
(recorded in the exchange log) but are NOT plays — they never enter
``played_cards``.

All selection helpers are deterministic (no RNG) so seeded self-play
stays reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from . import constants
from .card import Card, Rank, effective_rank


Hands = Tuple[Tuple[Card, ...], Tuple[Card, ...],
              Tuple[Card, ...], Tuple[Card, ...]]

# 还贡 cap: the returned card's rank must not exceed 10 (inclusive).
RETURN_MAX_RANK = Rank.TEN


@dataclass
class TributeExchange:
    """One payer/receiver card exchange."""

    payer: int
    receiver: int
    paid_card: Optional[Card] = None
    returned_card: Optional[Card] = None  # None when 抗贡

    def to_dict(self) -> dict:
        return {
            "payer": self.payer,
            "receiver": self.receiver,
            "paid": self.paid_card.display if self.paid_card else None,
            "returned": self.returned_card.display if self.returned_card else None,
        }


@dataclass
class TributePlan:
    """The tribute arrangement for the upcoming round."""

    anti_tribute: bool = False         # 一对大王抗贡 → all tributes cancelled
    exchanges: List[TributeExchange] = field(default_factory=list)
    leader: int = -1                   # who plays first this round
    round_level: int = 2               # 级牌 for the upcoming round

    @property
    def payers(self) -> List[int]:
        return [e.payer for e in self.exchanges]

    def to_dict(self) -> dict:
        return {
            "anti_tribute": self.anti_tribute,
            "leader": self.leader,
            "round_level": self.round_level,
            "exchanges": [e.to_dict() for e in self.exchanges],
        }


def largest_tribute_card(hand: Tuple[Card, ...], level: int) -> Optional[Card]:
    """The payer's largest card by effective rank, excluding 级牌.

    Level-rank cards (all suits of ``level``) may not be paid as tribute,
    which also excludes the wild card (红桃级牌) automatically. Ties are
    broken deterministically by suit value.
    """
    best: Optional[Card] = None
    best_key = (-1, -1)
    for c in hand:
        if c.rank.value == level:
            continue  # 级牌不可进贡
        key = (effective_rank(c.rank, level), c.suit.value)
        if key > best_key:
            best, best_key = c, key
    return best


def return_candidates(hand: Tuple[Card, ...], level: int) -> Tuple[Card, ...]:
    """Cards a tribute receiver may legally return (还贡).

    Competition rules cap the return at rank 10 inclusive: 《竞技掼蛋竞赛规则
    (试行)》"头游还一张任意牌（10 以下包含10）", Wikipedia "a rank not exceeding
    10", pagat.com and 云间牌馆 agree (verified 2026-10-14). Level-rank cards are
    conventionally excluded from the exchange (云间牌馆: 不包含级别牌), so they
    are deprioritised; when only level cards are ≤10, they stay eligible rather
    than making the return impossible.

    An empty result means the whole hand is above 10, where the rules fall back
    to "return the smallest card" — callers then treat any card as legal.
    """
    allowed = tuple(c for c in hand if c.rank.value <= RETURN_MAX_RANK.value)
    non_level = tuple(c for c in allowed if c.rank.value != level)
    return non_level or allowed


def smallest_return_card(hand: Tuple[Card, ...], level: int) -> Optional[Card]:
    """v1 return strategy: the smallest LEGAL card (rank ≤ 10 when possible).

    The smallest card of a hand is normally ≤ 10, so the historical behaviour
    was already rule-compliant; going through ``return_candidates`` makes that
    explicit and keeps it true for hands whose low cards are level cards.
    """
    pool = return_candidates(hand, level) or tuple(hand)
    best: Optional[Card] = None
    best_key = (1 << 30, 1 << 30)
    for c in pool:
        key = (effective_rank(c.rank, level), c.suit.value)
        if key < best_key:
            best, best_key = c, key
    return best


def has_big_joker_pair(hand: Tuple[Card, ...]) -> bool:
    """抗贡 condition: the payer holds BOTH big jokers (一对大王)."""
    return sum(1 for c in hand if c.rank == Rank.BIG_JOKER) >= 2


def _payer_pairs(positions: List[int]) -> Tuple[List[Tuple[int, int]], bool]:
    """Who pays whom. Returns ([(payer, receiver), ...], is_double)."""
    first, second, _third, _fourth = positions
    first_team = constants.TEAMS[first]
    losers = [p for p in positions if constants.TEAMS[p] != first_team]
    if not losers:
        return [], False

    double = constants.TEAMS[second] == first_team
    if double:
        # Both losers pay: worse-placed loser → 头游, other → 二游.
        # losers[] is in finish order (positions order), so losers[0] is
        # the better-placed one → pairs to 头游, losers[1] → 二游.
        return [(losers[0], first), (losers[1], second)], True
    worst = max(losers, key=positions.index)
    return [(worst, first)], False


def plan_tribute(positions: List[int], team_levels: List[int],
                 round_level: int, hands: Optional[Hands] = None) -> TributePlan:
    """Plan the tribute for the upcoming round from the finished round result.

    Args:
        positions: finish order of the completed round ``[头游, 二游, 三游, 末游]``.
        team_levels: [team0, team1] levels (informational; 级牌 = round_level).
        round_level: 级牌 for the upcoming round (头游队伍的级别).
        hands: dealt hands for the upcoming round — required to evaluate
            抗贡 (一对大王). When omitted, 抗贡 cannot be detected and is
            assumed False.

    ``leader`` is -1 for a pending 双下 plan until :func:`execute_tribute`
    resolves which payer produced the larger tribute.
    """
    plan = TributePlan(round_level=round_level)
    if len(positions) != 4:
        return plan

    pairs, _is_double = _payer_pairs(positions)
    if not pairs:
        return plan

    # 抗贡: any payer holding 一对大王 cancels ALL tributes.
    if hands is not None:
        if any(has_big_joker_pair(hands[payer]) for payer, _ in pairs):
            plan.anti_tribute = True
            plan.leader = positions[0]  # 抗贡 → 头游先出
            return plan

    plan.exchanges = [TributeExchange(payer=payer, receiver=receiver)
                      for payer, receiver in pairs]
    if len(plan.exchanges) == 1:
        plan.leader = plan.exchanges[0].payer  # 单下 → 进贡者先出
    # 双下 leader resolved in execute_tribute after cards are picked.
    return plan


def execute_tribute(hands: Hands, plan: TributePlan, level: int,
                    defer_return_for: Optional[int] = None,
                    chooser: Optional[Callable[[int, Tuple[Card, ...], Card],
                                               Optional[Card]]] = None,
                    defer_return_seats=None
                    ) -> Tuple[Hands, TributePlan]:
    """Perform the tribute exchange on the dealt hands. Deterministic.

    Step 1: each payer hands over their largest non-级牌 card.
    Step 2: each receiver returns one legal card (rank ≤ 10) back to that payer.
    Step 3: 先出权 — 单下 payer leads; 双下 → larger tribute's payer leads.

    Args:
        defer_return_for: player id whose receiver-side return is deferred
            (human 还贡 via UI). The tribute card still lands in their hand;
            the exchange's ``returned_card`` stays None until the UI submits
        chooser: optional ``(receiver_id, receiver_hand, paid_card) -> Card``
            hook used for the receiver's return. It is validated against
            :func:`return_candidates` (an illegal or unknown answer falls back
            to the v1 smallest legal card), so a policy can never break the
            rule. ``None`` keeps the historical behaviour byte-for-byte.

    On 抗贡 (``plan.anti_tribute``) hands are returned unchanged.
    """
    if plan.anti_tribute or not plan.exchanges:
        if plan.leader < 0:
            plan.leader = 0
        return hands, plan

    hands_list: List[Tuple[Card, ...]] = [tuple(h) for h in hands]

    # Step 1: pay the largest non-级牌 card (remove from payer).
    for ex in plan.exchanges:
        card = largest_tribute_card(hands_list[ex.payer], level)
        if card is None:
            # Degenerate: payer holds only 级牌 — impossible with 27 cards
            # (at most 8 of any rank). Skip the exchange defensively.
            continue
        ex.paid_card = card
        hands_list[ex.payer] = tuple(
            c for c in hands_list[ex.payer] if c.id != card.id)

    # Step 2: receivers return their smallest card (remove → add to payer).
    for ex in plan.exchanges:
        if ex.paid_card is None:
            continue
        if ex.receiver == defer_return_for or ex.receiver in (defer_return_seats or ()):
            continue  # human will pick the return card in the UI
        legal = return_candidates(hands_list[ex.receiver], level)
        ret = None
        if chooser is not None and legal:
            try:
                picked = chooser(ex.receiver, hands_list[ex.receiver],
                                 ex.paid_card)
            except Exception:                    # a policy must never break a round
                picked = None
            if getattr(picked, "id", None) in {c.id for c in legal}:
                ret = picked
        if ret is None:
            ret = smallest_return_card(hands_list[ex.receiver], level)
        if ret is None:
            continue
        ex.returned_card = ret
        hands_list[ex.receiver] = tuple(
            c for c in hands_list[ex.receiver] if c.id != ret.id)
        hands_list[ex.payer] = hands_list[ex.payer] + (ret,)

    # Paid cards land with the receivers.
    for ex in plan.exchanges:
        if ex.paid_card is not None:
            hands_list[ex.receiver] = hands_list[ex.receiver] + (ex.paid_card,)

    # Step 3: 先出权.
    if len(plan.exchanges) == 1:
        plan.leader = plan.exchanges[0].payer
    else:
        # 双下: larger tribute card's payer leads (deterministic tie-break:
        # the payer paired to the 头游 wins the tie).
        best = max(plan.exchanges,
                   key=lambda ex: (effective_rank(ex.paid_card.rank, level)
                                   if ex.paid_card else -1,))
        plan.leader = best.payer

    return tuple(hands_list), plan

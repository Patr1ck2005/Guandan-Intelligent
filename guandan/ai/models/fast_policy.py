"""A near-free rollout policy for MC playouts.

The informed inner policy costs ~0.65 ms per rollout step (RESEARCH_NOTES 26)
because it enumerates every candidate and scores each one — but a rollout step
only needs the argmax ACTION, not a full ranking. This policy answers
directly:

* response: the minimal beating response from ``ComboFinder.pick_response``
  (memoised, RESEARCH_NOTES 26); if there is none, drop one bomb on a trick
  led by an opponent; otherwise pass.
* lead: dump the biggest non-bomb structure the rank histogram offers,
  lowest rank first; the lowest single as the fallback. Structures never use
  the level rank or jokers, so every emitted card set parses unambiguously
  (an illegal lead would be silently coerced to a pass by ``apply_action``,
  which would corrupt the simulation).

This is a POLICY, not a scorer: it changes what simulations do by design, so
it changes MC's value estimates and must be judged by the external
instruments (opening arms / drift / panel_matrix), never by profiling alone.
"""

from __future__ import annotations

from typing import List

from ...card import Card, Rank
from ...combo_compare import can_beat
from ...combo_finder import ComboFinder
from ...constants import MAX_CONSECUTIVE_PAIRS
from ..player_view import PlayerView

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}

_JOKERS = frozenset({Rank.SMALL_JOKER, Rank.BIG_JOKER})


class FastRolloutPolicy:
    """The cheap playout policy; plugs into MCDecider as inner="fast"."""

    name = "FastRollout"
    description = "极快 rollout 策略：最小可压/炸弹/过牌 + 最大非炸弹结构先出"

    def __init__(self, bomb_vs_opponent: bool = True,
                 beat_over_teammate: str = "min"):
        self.bomb_vs_opponent = bool(bomb_vs_opponent)
        # "min"       — always play the minimal beating response (historic)
        # "pass_high" — pass instead when the trick leader is our TEAMMATE
        #               and the minimal beat is a high card (>= K): do not
        #               burn control cards to outrun a partner
        self.beat_over_teammate = str(beat_over_teammate or "min")

    # -- entry ------------------------------------------------------------
    def choose_play(self, view: PlayerView) -> List[Card]:
        hand = view.my_hand
        table = view.table
        pid = view.player_id
        leading = table.is_empty or table.last_played_player == pid
        if not leading:
            combo = table.current_combo
            leader = table.last_played_player
            finder = ComboFinder(hand, view.level)
            resp = finder.pick_response(combo)
            if resp is not None and can_beat(resp, combo):
                if (self.beat_over_teammate == "pass_high"
                        and 0 <= leader < 4 and TEAMS[leader] == TEAMS[pid]
                        and resp.main_rank.value >= Rank.K.value):
                    return []
                return list(resp.cards)
            if self.bomb_vs_opponent:
                if 0 <= leader < 4 and TEAMS[leader] != TEAMS[pid]:
                    bomb = finder._find_any_bomb()
                    if bomb is not None and can_beat(bomb, combo):
                        return list(bomb.cards)
            return []
        return self._lead(hand, view.level)

    # -- leading ----------------------------------------------------------
    @staticmethod
    def _lead(hand, level: int) -> List[Card]:
        """Biggest safe non-bomb structure, lowest rank first.

        Only face ranks strictly between the level rank and the jokers are
        used, so no wild-card resolution is involved and every structure is
        legal by construction (verified against the parser: 三连对 is capped at
        exactly 3 pairs, straights are exactly 5 singles).
        """
        by_rank: dict = {}
        for c in hand:
            if c.rank in _JOKERS or c.rank.value == level:
                continue
            by_rank.setdefault(c.rank, []).append(c)
        if not by_rank:
            # only jokers / level cards left — lowest single is always legal
            return [min(hand, key=lambda c: c.rank.value)]

        ranks = sorted(by_rank)
        # 1) run of consecutive pairs. 官方规则 caps 三连对 at exactly 3 pairs
        # (a 4-pair run is NOT a legal combo — the play-legality test caught
        # this the moment the parser stopped accepting 4+ pairs), so the run is
        # truncated to its strongest legal 3-pair window. Adjacency is by RANK
        # VALUE: the histogram skips the level rank and jokers, so ranks
        # adjacent in the histogram need not be adjacent in value.
        best_run: list = []
        run: list = []
        for r in ranks:
            if len(by_rank[r]) >= 2:
                if run and r.value != run[-1].value + 1:
                    run = []
                run.append(r)
                if len(run) > len(best_run):
                    best_run = list(run)
            else:
                run = []
        if len(best_run) >= MAX_CONSECUTIVE_PAIRS:
            window = best_run[-MAX_CONSECUTIVE_PAIRS:]
            return [by_rank[r][i] for r in window for i in (0, 1)]
        # 2) triple (+ lowest side pair if available)
        for r in ranks:
            if len(by_rank[r]) >= 3:
                cards = list(by_rank[r][:3])
                for r2 in ranks:
                    if r2 != r and len(by_rank[r2]) >= 2:
                        cards += by_rank[r2][:2]
                        break
                return cards
        # 3) straight of exactly 5 singles
        run = []
        best_straight: list = []
        for r in ranks:
            if run and r.value == run[-1].value + 1:
                run.append(r)
            else:
                run = [r]
            if len(run) >= 5:
                best_straight = run[-5:]
        if best_straight:
            return [by_rank[r][0] for r in best_straight]
        # 4) pair
        for r in ranks:
            if len(by_rank[r]) >= 2:
                return list(by_rank[r][:2])
        # 5) lowest single
        return [by_rank[ranks[0]][0]]

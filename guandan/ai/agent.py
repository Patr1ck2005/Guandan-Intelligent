"""AI agents for Guandan.

HeuristicAgent: greedy play based on hand-quality scoring.
MonteCarloAgent: sample opponent hands, simulate rollout, pick best play.

Architecture:
  Layer 0: hand_eval.py + opponent.py  — analysis
  Layer 1: combo_finder.py             — candidate generation (existing)
  Layer 2: scorer.py                   — play evaluation
  Layer 3: agent.py                    — decision
"""

from __future__ import annotations

import math
import random
import time
from functools import lru_cache
from typing import List, Optional, Tuple

from ..card import Card, Rank, effective_rank
from ..combo import Combo, ComboType
from ..combo_finder import ComboFinder
from ..combo_compare import can_beat
from ..constants import (MAX_BOMB_SIZE, MAX_CONSECUTIVE_PAIRS,
                         MAX_CONSECUTIVE_TRIPLES, STRAIGHT_LEN)
from ..deck import Deck
from ..game_state import GameState
from ..rules import RulesEngine
from ..score import calculate_result
from ..state_utils import clone_state, apply_play, start_new_trick, next_active_player, did_team_win
from .scorer import score_play, choose_best_play, teammate_context_score
from .opponent import CardCounter
from .sim_core import deal_unseen, playout
from .unified_scorer import Weights, score_candidate, TRACKER_COVER
from .hand_eval import estimate_rounds
from ..logging import ai_log
from .player_view import PlayerView, ResearchView
from .params import AIParams, DEFAULT_PARAMS


# ==================================================================
# Base agent
# ==================================================================

class BaseAgent:
    """Abstract base for all agents."""

    def choose_play(self, view: PlayerView) -> List[Card]:
        raise NotImplementedError


def _seq_runs(groups: int):
    """Yield ``(strength, [rank_value, ...])`` for legal sequence runs.

    A run may start with A counting LOW — the official smallest sequences
    (A-2-3-4-5, AA2233, AAA222) — and start 2 is legal too (2-3-4-5-6). The
    ``range(3, ...)`` loops these replace silently excluded both, so the
    candidate enumerators fed to MC never offered those plays.
    """
    for start in range(1, 15 - groups + 1):
        run = [14 if (start + i) == 1 else (start + i) for i in range(groups)]
        yield run[-1], run


def _enumerate_straight_flush_responses(hand: Tuple[Card, ...], table_combo: Combo,
                                        parser: ComboParser, level: int) -> List[Combo]:
    """The best SF strictly beating the table SF, capped to one candidate.

    Capped on purpose: MC/ISMCTS simulate every candidate; SF responses are
    rare and one option (highest end rank) is decision-sufficient.
    """
    return _sf_candidates_above(hand, table_combo, parser, level)[:1]


def _sf_candidates_above(hand: Tuple[Card, ...], table_combo: Combo,
                         parser: ComboParser, level: int) -> List[Combo]:
    """All straight flushes (any suit) strictly above table_combo, best first."""
    from ..card import Suit
    suits = (Suit.CLUBS, Suit.DIAMONDS, Suit.HEARTS, Suit.SPADES)
    length = table_combo.length
    t_eff = effective_rank(table_combo.main_rank, level)
    normals = [c for c in hand if not c.is_wild(level)]
    wilds = [c for c in hand if c.is_wild(level)]
    wild_count = len(wilds)

    results = []
    for suit in suits:
        for strength, run in _seq_runs(length):
            if strength <= table_combo.main_rank.value:
                continue
            subset = []
            missing = 0
            ok = True
            for rv in run:
                matches = [c for c in normals
                           if c.rank.value == rv and c.suit == suit]
                if matches:
                    subset.append(matches[0])
                elif suit == Suit.HEARTS and missing < wild_count:
                    missing += 1  # wild (always hearts) fills the gap
                else:
                    ok = False
                    break
            if not ok:
                continue
            parsed = parser.parse(subset + wilds[:missing])
            if parsed and parsed.combo_type == ComboType.STRAIGHT_FLUSH:
                if parsed.main_rank.value > table_combo.main_rank.value:
                    results.append(parsed)
    results.sort(key=lambda c: c.main_rank.value, reverse=True)
    return results


def _enumerate_responses(hand: Tuple[Card, ...], table_combo: Combo,
                         finder: ComboFinder, level: int) -> List[Combo]:
    """Enumerate ALL valid same-type responses + bomb option (+ SF options).

    Rule fidelity (江苏竞赛规则): a straight flush beats ALL normal bombs
    and every non-bomb combo, so SF candidates are appended for ANY table
    combo below SF. When the table combo IS a straight flush, only higher
    SFs are legal (rockets are validated by can_beat at play time).
    """
    from ..combo_parser import ComboParser
    parser = ComboParser(level)
    candidates = []
    ct = table_combo.combo_type
    wilds = [c for c in hand if c.is_wild(level)]
    normals = [c for c in hand if not c.is_wild(level)]

    if ct == ComboType.STRAIGHT_FLUSH:
        candidates.extend(_enumerate_straight_flush_responses(
            hand, table_combo, parser, level))
    elif ct.name == 'SINGLE':
        t_eff = effective_rank(table_combo.main_rank, level)
        count = 0
        for c in sorted(hand, key=lambda x: effective_rank(x.rank, level)):
            if effective_rank(c.rank, level) > t_eff:
                parsed = parser.parse([c])
                if parsed: candidates.append(parsed); count += 1
                if count >= 5: break  # limit: 5 singles max
    elif ct.name == 'PAIR':
        t_eff = effective_rank(table_combo.main_rank, level)
        by_rank: dict = {}
        for c in hand: by_rank.setdefault(c.rank, []).append(c)
        count = 0
        for rank, cards in sorted(by_rank.items(), key=lambda x: effective_rank(x[0], level)):
            if effective_rank(rank, level) > t_eff and len(cards) >= 2:
                parsed = parser.parse(list(cards[:2]))
                if parsed: candidates.append(parsed); count += 1
                if count >= 4: break
    elif ct.name == 'TRIPLE':
        t_eff = effective_rank(table_combo.main_rank, level)
        by_rank: dict = {}
        for c in hand: by_rank.setdefault(c.rank, []).append(c)
        count = 0
        for rank, cards in sorted(by_rank.items(), key=lambda x: effective_rank(x[0], level)):
            if effective_rank(rank, level) > t_eff and len(cards) >= 3:
                parsed = parser.parse(list(cards[:3]))
                if parsed: candidates.append(parsed); count += 1
                if count >= 3: break
    elif ct.name == 'TRIPLE_PAIR':
        t_eff = effective_rank(table_combo.main_rank, level)
        by_rank: dict = {}
        for c in hand: by_rank.setdefault(c.rank, []).append(c)
        for rank, cards in by_rank.items():
            if effective_rank(rank, level) > t_eff and len(cards) >= 3:
                # Need a pair of different rank for the side
                for r2, cs2 in by_rank.items():
                    if r2 != rank and len(cs2) >= 2:
                        parsed = parser.parse(list(cards[:3]) + list(cs2[:2]))
                        if parsed: candidates.append(parsed)
    elif ct.name in ('STRAIGHT', 'STRAIGHT_FLUSH'):
        if effective_rank(table_combo.main_rank, level) >= 15:
            pass  # level card or joker: no same-type response possible
        else:
            length = table_combo.length
            t_end = table_combo.main_rank.value
            for strength, run in _seq_runs(length):
                if strength <= t_end:
                    continue
                needed = 0; subset = []
                for rv in run:
                    matches = [c for c in normals if c.rank.value == rv]
                    if matches: subset.append(matches[0])
                    else: needed += 1
                if needed == len(wilds) and len(subset) + needed == length:
                    parsed = parser.parse(subset + wilds)
                    if parsed: candidates.append(parsed)
    elif ct.name == 'CONSECUTIVE_PAIRS':
        if effective_rank(table_combo.main_rank, level) >= 15:
            pass
        else:
            num_pairs = table_combo.length // 2
            t_end = table_combo.main_rank.value
            by_rank: dict = {}
            for c in normals: by_rank.setdefault(c.rank, []).append(c)
            for strength, run in _seq_runs(num_pairs):
                if strength <= t_end:
                    continue
                needed = 0; subset = []
                for rv in run:
                    cs = by_rank.get(Rank(rv), [])
                    available = min(len(cs), 2)
                    subset.extend(cs[:available])
                    needed += max(0, 2 - available)
                if needed == len(wilds):
                    parsed = parser.parse(subset + wilds)
                    if parsed: candidates.append(parsed)
    elif ct.name == 'CONSECUTIVE_TRIPLES':
        if effective_rank(table_combo.main_rank, level) >= 15:
            pass
        else:
            num_triples = table_combo.length // 3
            t_end = table_combo.main_rank.value
            by_rank: dict = {}
            for c in normals: by_rank.setdefault(c.rank, []).append(c)
            for strength, run in _seq_runs(num_triples):
                if strength <= t_end:
                    continue
                needed = 0; subset = []
                for rv in run:
                    cs = by_rank.get(Rank(rv), [])
                    available = min(len(cs), 3)
                    subset.extend(cs[:available])
                    needed += max(0, 3 - available)
                if needed == len(wilds):
                    parsed = parser.parse(subset + wilds)
                    if parsed: candidates.append(parsed)
    else:
        resp = finder.pick_response(table_combo)
        if resp: candidates.append(resp)

    # Straight flush beats every normal bomb and every non-bomb combo — add
    # SF candidates whenever the table combo is below SF (SF/rocket excluded).
    # SF outranks any single/bomb rank, so every found SF is legal here.
    if ct != ComboType.STRAIGHT_FLUSH and ct != ComboType.ROCKET:
        candidates.extend(_find_straight_flush_leads(hand, parser, level))

    # Add bomb (must be able to beat the table combo)
    bomb = finder._find_any_bomb()
    if bomb and can_beat(bomb, table_combo):
        candidates.append(bomb)
    return candidates


def _find_straight_flush_leads(hand: Tuple[Card, ...], parser: ComboParser,
                               level: int) -> List[Combo]:
    """Find the single best straight flush in hand (highest effective rank).

    Capped to one candidate on purpose: MC/ISMCTS simulate every candidate,
    and enumerating all SF windows (up to ~15) blows the decision time budget.
    One SF option is decision-sufficient — SF outranks everything below it,
    and the highest end is the hardest for opponents to top.
    """
    from ..card import Suit
    normals = [c for c in hand if not c.is_wild(level)]
    wilds = [c for c in hand if c.is_wild(level)]
    by_suit: dict = {}
    for c in normals:
        # Only jokers are unusable in a run: rank 2 is legal (2-3-4-5-6) and a
        # low Ace is legal (A-2-3-4-5), both handled by _seq_runs below.
        if c.rank not in (Rank.SMALL_JOKER, Rank.BIG_JOKER):
            by_suit.setdefault(c.suit, set()).add(c.rank.value)

    wild_count = len(wilds)
    best = None
    best_eff = -1

    for suit, ranks_present in by_suit.items():
        if len(ranks_present) + wild_count < 5:
            continue
        for _strength, run in _seq_runs(5):  # includes A-low and 2-start runs
            window = set(run)
            present = window & ranks_present
            missing = 5 - len(present)
            if missing > wild_count:
                continue
            subset = []
            for rv in sorted(window):
                matches = [c for c in normals
                           if c.rank.value == rv and c.suit == suit]
                if matches:
                    subset.append(matches[0])
            needed = 5 - len(subset)
            if needed > wild_count:
                continue
            parsed = parser.parse(subset + wilds[:needed])
            if parsed and parsed.combo_type == ComboType.STRAIGHT_FLUSH:
                eff = parsed.main_rank.value        # sequences rank naturally
                if eff > best_eff:
                    best, best_eff = parsed, eff
    return [best] if best else []


@lru_cache(maxsize=50_000)
def _leads_cached(level: int, key: Tuple[int, ...], lead_space: int):
    """Order-preserving cache for _generate_lead_candidates_uncached.

    The key keeps the hand's card ORDER: candidate selection depends on it
    (ties among equal ranks are resolved in hand order), so an id-sorted key
    could pick a different straight and silently change play. Profiling found
    17k calls costing 14.5s per 20 MC decisions (RESEARCH_NOTES 26).
    """
    hand = tuple(Card.from_id(i) for i in key)
    return tuple(_generate_lead_candidates_uncached(ComboFinder(hand, level),
                                                    hand, lead_space))


def _generate_lead_candidates(finder: ComboFinder, hand: Tuple[Card, ...],
                              lead_space: int = 0) -> List[Combo]:
    """Cached wrapper; see _generate_lead_candidates_uncached for the rules.

    A cached Combo may hold Card objects from an earlier, equal hand. That is
    safe here: Card and Combo are frozen value objects and every consumer
    matches cards by id (apply_play, choose_play, the validators). The golden
    decision trace (tools/golden_mc_trace.py) is the evidence that behaviour
    is unchanged.
    """
    import os
    if os.environ.get("GD_NOCACHE_LEADS"):
        return _generate_lead_candidates_uncached(finder, hand, lead_space)
    return list(_leads_cached(finder.level, tuple(c.id for c in hand),
                              int(lead_space or 0)))


def _generate_lead_candidates_uncached(finder: ComboFinder,
                                       hand: Tuple[Card, ...],
                                       lead_space: int = 0) -> List[Combo]:
    """Generate a diverse set of lead candidates WITHOUT calling find_all().

    ``lead_space`` = 0 keeps the historic caps, which are narrow: only the
    five LOWEST singles, five lowest pairs, three triples, and a single
    straight/consecutive-pair/consecutive-triple. Measured (section 19): that
    is 9.9 of 34.2 legal leads in an early-game hand (29% coverage), and in
    6.7% of positions a lead we cannot generate is a full level better.
    A positive value raises the caps (13 = every distinct rank playable as a
    single) and allows more than one straight family.
    """
    from ..combo_parser import ComboParser
    parser = ComboParser(finder.level)
    candidates: List[Combo] = []
    seen: set = set()
    caps = {"singles": 5, "pairs": 5, "triples": 3, "multi": False}
    if lead_space:
        n = int(lead_space)
        caps = {"singles": max(5, n), "pairs": max(5, n),
                "triples": max(3, n // 2), "multi": n >= 13}

    def add(c: Combo):
        key = (c.combo_type, c.main_rank, c.length)
        if key not in seen:
            seen.add(key)
            candidates.append(c)

    normals = [c for c in hand if not c.is_wild(finder.level)]
    wilds_list = [c for c in hand if c.is_wild(finder.level)]
    by_rank: dict = {}
    for c in hand:
        by_rank.setdefault(c.rank, []).append(c)

    # Singles: lowest ranks (up to caps["singles"])
    singles = sorted(hand, key=lambda c: (c.rank.value, c.suit.value))
    for c in singles[:caps["singles"]]:
        parsed = parser.parse([c])
        if parsed:
            add(parsed)

    # Pairs: all possible pairs (sorted by rank, up to caps["pairs"])
    pair_count = 0
    for rank, cards in sorted(by_rank.items(), key=lambda x: x[0].value):
        if len(cards) >= 2:
            parsed = parser.parse(list(cards[:2]))
            if parsed: add(parsed); pair_count += 1
            if pair_count >= caps["pairs"]: break

    # Triples: all (up to caps["triples"])
    triple_count = 0
    for rank, cards in sorted(by_rank.items(), key=lambda x: x[0].value):
        if len(cards) >= 3:
            parsed = parser.parse(list(cards[:3]))
            if parsed: add(parsed); triple_count += 1
            if triple_count >= caps["triples"]: break

    # Triple+pair: 三带二
    for rank, cards in sorted(by_rank.items(), key=lambda x: x[0].value):
        if len(cards) >= 3:
            for r2, cs2 in by_rank.items():
                if r2 != rank and len(cs2) >= 2:
                    parsed = parser.parse(list(cards[:3]) + list(cs2[:2]))
                    if parsed: add(parsed)

    # Straights: exactly 5 cards (官方规则 — no variable-length straights).
    # A-low and 2-start runs are legal (A-2-3-4-5, 2-3-4-5-6), so every rank
    # below a joker can sit in a window; the old loop dropped rank 2 and every
    # start below 3, which is why those plays never became candidates.
    # Rank index built once from by_rank (O(1) lookup per rank instead of a
    # linear scan of normals per window — profiling hotspot at ~90k scans).
    normals_by_rank = {rank: cards[0] for rank, cards in by_rank.items()
                       if rank not in (Rank.SMALL_JOKER, Rank.BIG_JOKER)}
    for length in (STRAIGHT_LEN,):
        found_straight = False
        for _strength, run in _seq_runs(length):
            needed = 0; subset = []
            for r_val in run:
                c = normals_by_rank.get(Rank(r_val))
                if c is not None: subset.append(c)
                else: needed += 1
            if needed == len(wilds_list) and len(subset) + needed == length:
                parsed = parser.parse(subset + wilds_list)
                if parsed and parsed.combo_type.name in ('STRAIGHT', 'STRAIGHT_FLUSH'):
                    add(parsed); found_straight = True
                    if not caps["multi"]:
                        break
        if found_straight and not caps["multi"]:
            break

    # Consecutive pairs (连对): 官方规则 caps 三连对 at exactly 3 pairs.
    for num_pairs in [MAX_CONSECUTIVE_PAIRS]:
        for _strength, run in _seq_runs(num_pairs):
            needed = 0; subset = []
            for r_val in run:
                cs = by_rank.get(Rank(r_val), [])
                available = min(len(cs), 2)
                subset.extend(cs[:available])
                needed += max(0, 2 - available)
            if needed <= len(wilds_list):
                total_cards = subset + wilds_list[:needed]
                parsed = parser.parse(total_cards)
                if parsed and parsed.combo_type.name == 'CONSECUTIVE_PAIRS':
                    add(parsed)
                    break
        else: continue
        break

    # Consecutive triples (钢板): 官方规则 caps 钢板 at exactly 2 triples.
    for num_triples in [MAX_CONSECUTIVE_TRIPLES]:
        for _strength, run in _seq_runs(num_triples):
            needed = 0; subset = []
            for r_val in run:
                cs = by_rank.get(Rank(r_val), [])
                available = min(len(cs), 3)
                subset.extend(cs[:available])
                needed += max(0, 3 - available)
            if needed <= len(wilds_list):
                total_cards = subset + wilds_list[:needed]
                parsed = parser.parse(total_cards)
                if parsed and parsed.combo_type.name == 'CONSECUTIVE_TRIPLES':
                    add(parsed)
                    break
        else: continue
        break

    # Bombs
    for rank, cards in sorted(by_rank.items(), key=lambda x: x[0].value):
        nc = len(cards)
        total = nc + len(wilds_list)
        if total >= 4:
            size = min(total, MAX_BOMB_SIZE)
            wild_need = max(0, size - nc)
            all_cards = list(cards[:size - wild_need]) + wilds_list[:wild_need]
            parsed = parser.parse(all_cards)
            if parsed and parsed.is_bomb:
                add(parsed)

    # Rocket
    big = [c for c in hand if c.rank == Rank.BIG_JOKER]
    small = [c for c in hand if c.rank == Rank.SMALL_JOKER]
    if len(big) >= 2 and len(small) >= 2:
        parsed = parser.parse(big[:2] + small[:2])
        if parsed:
            add(parsed)

    return candidates


class HeuristicAgent(BaseAgent):
    """Blind greedy decider — unified_scorer blind perspective.

    One formula (see unified_scorer.py): heuristic tempo via
    estimate_rounds + fixed bomb/team/control sub-structures scaled by
    the 6-knob Weights vector carried in AIParams.
    """

    def __init__(self, params: AIParams = DEFAULT_PARAMS, **kw):
        self.params = params
        self._w = Weights(
            tempo_weight=params.tempo_weight,
            bomb_discipline=params.bomb_discipline,
            team_support=params.team_support,
            control_preservation=params.control_preservation,
            pass_threshold=params.pass_threshold,
            sim_pass_prob=params.sim_pass_prob,
            partner_exit=getattr(params, "partner_exit", 0.0),
            coop_veto=getattr(params, "coop_veto", 0.0),
            lead_len_penalty=getattr(params, "lead_len_penalty", 0.0),
            lead_space=getattr(params, "lead_space", 0),
            structure_guard=getattr(params, "structure_guard", 0.0),
            opening_small_lead=getattr(params, "opening_small_lead", 0.0),
        )

    def _weights(self) -> Weights:
        return self._w

    def _decide(self, view: PlayerView, stochastic: bool) -> List[Card]:
        pid = view.player_id
        hand = view.my_hand
        table = view.table
        level = view.level
        w = self._weights()
        finder = ComboFinder(hand, level)

        # Generate candidates — use FAST methods only
        if table.is_empty or table.last_played_player == pid:
            candidates = _generate_lead_candidates(finder, hand,
                                                   int(w.lead_space or 0))
            table_combo = None
        else:
            candidates = []
            combo = finder.pick_response(table.current_combo)
            if combo:
                candidates.append(combo)
            # The bomb MUST be checked against the table combo. Without the
            # can_beat test this fast path offered any bomb in hand, so the
            # agent regularly played a bomb that could not beat the table's
            # (e.g. four 5s into five Ks) — the engine rejected it as
            # TOO_WEAK and coerced the move. Measured: 194 such warnings in
            # a 20-game match, all from this path. It also poisoned every
            # rollout that used the same policy as its inner agent.
            bomb = finder._find_any_bomb()
            if bomb and bomb not in candidates and can_beat(bomb, table.current_combo):
                candidates.append(bomb)
            table_combo = table.current_combo

        can_pass = (not table.is_empty and table.last_played_player != pid)

        # Public teammate context for the unified blind team structure.
        teammate = (pid + 2) % 4
        teammate_passed = any(
            actor == teammate and combo is None
            for actor, combo in (table.trick_history or []))
        context = {
            "player_id": pid,
            "last_played_player": table.last_played_player,
            "teammate_passed": teammate_passed,
            "finished_positions": view.finished_positions,
            # Public sizes for the cooperative-exit term (no hidden info).
            "my_size": len(hand),
            "partner_size": view.opponent_hand_size(teammate),
            "opp_min_size": min((view.opponent_hand_size(p)
                                 for p in view.active_players
                                 if p != pid and p != teammate), default=None),
            "is_lead": bool(table.is_empty or table.last_played_player == pid),
        }
        # Tracker-driven covering: when NO active opponent plausibly holds
        # a bomb, covering the trick is low-risk (public-info opponent
        # modeling; scaled with team_support).
        if view.tracker is not None and can_pass and w.team_support:
            probs = [view.tracker.prob_player_has_bomb(p_)
                     for p_ in view.active_players
                     if p_ != pid and p_ != teammate]
            if probs and max(probs) < 0.25:
                context["_cover_bonus"] = TRACKER_COVER * w.team_support

        scored = []
        hand_t = tuple(hand)
        # Cache the expensive before-hand tempo estimate once per decision
        rounds_before = estimate_rounds(hand_t, level)
        for c in candidates:
            used_ids = {x.id for x in c.cards}
            hand_after = tuple(x for x in hand if x.id not in used_ids)
            s = score_candidate(
                c, pid=pid, hand_before=hand_t, hand_after=hand_after,
                level=level, weights=w, perspective="blind",
                table_combo=table_combo,
                last_played_player=table.last_played_player,
                context=context, rounds_before=rounds_before)
            scored.append((c, s))

        best, best_score = max(scored, key=lambda t: t[1]) if scored \
            else (None, float("-inf"))

        # Cooperative veto (opt-in): when the partner is winning the trick and
        # is nearly out, do NOT out-trump them - let them keep the lead and
        # dump their hand. Two exceptions, both from the published rules:
        #   (a) the play would empty our own hand (going out beats everything);
        #   (b) an opponent is about to finish (<= 2 cards), so control matters
        #       more than courtesy.
        # This is a FILTER, not a score bonus: the soft version of the same
        # idea was swamped by the tempo term and did not generalise across
        # opponents (RESEARCH_NOTES 15).
        if w.coop_veto and can_pass and table.last_played_player == teammate:
            p_size = view.opponent_hand_size(teammate)
            opp_min = min((view.opponent_hand_size(p)
                           for p in view.active_players
                           if p != pid and p != teammate), default=99)
            if p_size <= w.coop_veto and opp_min > 2:
                finisher = next((c for c in candidates
                                 if len(c.cards) == len(hand)), None)
                if finisher is None:
                    return []
                best, best_score = finisher, float("inf")

        if best is None:
            # no legal response — must pass, not play an illegal single;
            # blind sims keep the forced hand[0] lead fallback
            if stochastic and not can_pass and hand:
                return [hand[0]]
            return []
        if best_score >= w.pass_threshold or not can_pass:
            return list(best.cards)
        if stochastic and random.random() > w.sim_pass_prob:
            # rollout diversity: below threshold, pass most of the time
            # (pre-refactor BlindAgent mechanism, semantics kept)
            return []
        return list(best.cards)

    def choose_play(self, view: PlayerView) -> List[Card]:
        t0 = time.time()
        pid = view.player_id
        ai_log(pid, "decision_start", view=view.to_json())

        best = self._decide(view, stochastic=False)

        elapsed = (time.time() - t0) * 1000
        ai_log(pid, "decision_end",
               choice=("pass" if not best else str([c.display for c in best])),
               elapsed_ms=round(elapsed, 1))
        return best


# ==================================================================
# BlindAgent — simulation-only variant of HeuristicAgent (unified blind
# perspective + stochastic pass for rollout diversity)
# ==================================================================

class BlindAgent(HeuristicAgent):
    """Blind agent for MC simulations — unified blind perspective.

    Same formula as HeuristicAgent (one blind implementation now, not
    two drifted copies); adds the stochastic pass-below-threshold
    mechanism for rollout diversity (sim_pass_prob semantics kept from
    the pre-refactor code: below threshold it passes with probability
    ``1 - sim_pass_prob``).
    """

    def choose_play(self, view: PlayerView) -> List[Card]:
        return self._decide(view, stochastic=True)


# ==================================================================
# MonteCarloAgent — sample + simulate
# ==================================================================

class MonteCarloAgent(BaseAgent):
    """Monte Carlo agent with opponent hand sampling and rollout simulation."""

    def score_candidates(self, view: PlayerView, candidates: List[Combo],
                         can_pass: bool = False) -> List[Tuple[Combo | None, float]]:
        """Score a pre-defined list of candidates. Returns [(candidate, win_rate), ...].

        None represents PASS. Used by the suggest API to evaluate specific plays.
        """
        import time
        t_start = time.time()
        pid = view.player_id
        counter = CardCounter(view.my_hand)
        for p in range(4):
            if p != pid:
                counter.set_opponent_hand_sizes({
                    p: view.opponent_hand_size(p) for p in range(4) if p != pid
                })
        for c in view.played_cards:
            counter._seen.add(c.id)

        all_candidates = list(candidates)
        if can_pass:
            all_candidates.append(None)

        results = []
        for candidate in all_candidates:
            if time.time() - t_start > self.time_limit_ms / 1000:
                break
            wins = 0
            sims = 0
            for _ in range(self.num_samples):
                if time.time() - t_start > self.time_limit_ms / 1000:
                    break
                if self._run_simulation(view, candidate, counter):
                    wins += 1
                sims += 1
            wr = wins / sims if sims > 0 else 0.0
            results.append((candidate, wr))

        return results

    def __init__(self, num_samples: int = 50, time_limit_ms: float = 3000,
                 params: AIParams = DEFAULT_PARAMS, config: dict = None):
        self.num_samples = num_samples
        self.time_limit_ms = time_limit_ms
        self.params = params
        self._config = config  # for simulation model selection

    def choose_play(self, view: PlayerView) -> List[Card]:
        t_start = time.time()
        pid = view.player_id
        hand = view.my_hand
        table = view.table
        level = view.level
        ai_log(pid, "decision_start",
               agent="MonteCarlo",
               hand_size=len(hand),
               num_samples=self.num_samples,
               time_limit_ms=self.time_limit_ms)
        finder = ComboFinder(hand, level)

        # Generate candidates — same enumeration as suggest endpoint
        if table.is_empty or table.last_played_player == pid:
            candidates = _generate_lead_candidates(finder, hand)
        else:
            candidates = _enumerate_responses(hand, table.current_combo, finder, level)

        can_pass = (not table.is_empty and table.last_played_player != pid)

        if not candidates and not can_pass:
            return []
        if not candidates:
            return []

        # Add "pass" as a candidate
        all_candidates = list(candidates)
        if can_pass:
            all_candidates.append(None)  # None = pass

        # Build card counter from current view
        counter = CardCounter(hand)
        for p in range(4):
            if p != pid:
                counter.set_opponent_hand_sizes({
                    p: view.opponent_hand_size(p) for p in range(4) if p != pid
                })
        for c in view.played_cards:
            counter._seen.add(c.id)

        # Score each candidate
        results = []
        timed_out = False
        for candidate in all_candidates:
            if candidate is None:
                results.append((None, 0.0))
                continue

            if time.time() - t_start > self.time_limit_ms / 1000:
                timed_out = True
                break

            wins = 0
            simulations = 0
            for _ in range(self.num_samples):
                if time.time() - t_start > self.time_limit_ms / 1000:
                    timed_out = True
                    break
                sim_result = self._run_simulation(
                    view, candidate, counter
                )
                if sim_result:
                    wins += 1
                simulations += 1

            win_rate = wins / simulations if simulations > 0 else 0.0
            results.append((candidate, win_rate))

        if not results:
            return []

        best = max(results, key=lambda r: r[1])
        best_wr = best[1]
        elapsed = (time.time() - t_start) * 1000
        choice_cards = [x.display for x in best[0].cards] if best[0] else []
        ai_log(pid, "decision_end",
               agent="MonteCarlo",
               candidates_scored=[{
                   "type": (c.combo_type.name if c else "PASS"),
                   "cards": [x.display for x in c.cards] if c else [],
                   "win_rate": round(wr, 3),
               } for c, wr in results],
               choice=(f"{best[0].combo_type.name}" if best[0] else "PASS"),
               choice_cards=choice_cards,
               choice_win_rate=round(best_wr, 3),
               elapsed_ms=round(elapsed, 1),
               timed_out=timed_out,
               samples_done=sum(1 for _ in results))
        if best[0] is None:
            return []
        return list(best[0].cards)

    def _run_simulation(
        self,
        view: PlayerView,
        my_play: Combo,
        counter: CardCounter,
    ) -> bool:
        """Run one simulation from the current state.

        Returns True if my team wins. The rollout is the canonical
        sim_core.playout (check order terminal → trick_end preserved;
        no deadline on this path, matching the pre-refactor loop).
        """
        my_id = view.player_id
        my_team = {0: 0, 1: 1, 2: 0, 3: 1}[my_id]
        sim_state = view.simulation_state()

        # Apply my play (or pass)
        if my_play is not None:
            apply_play(sim_state, my_id, my_play)
        else:
            sim_state.table.record_pass(my_id)
            sim_state.current_player = (my_id + 1) % 4

        if len(sim_state.finished_positions) >= 3:
            return did_team_win(sim_state, my_team)

        # Deal unseen cards using tracker (constrained sampling)
        if view.tracker is not None:
            sampled = view.tracker.sample_opponent_hands()
            deal_unseen(sim_state, my_id,
                        {p: tuple(sampled.get(p, [])) for p in range(4)})
        else:
            # Fallback: random deal
            my_card_ids = {c.id for c in view.my_hand}
            played_ids = {c.id for c in view.played_cards}
            pool = [Card.from_id(i) for i in range(108)
                    if i not in my_card_ids and i not in played_ids]
            random.shuffle(pool)
            idx = 0
            sampled = {}
            for pid in range(4):
                if pid == my_id:
                    continue
                size = view.opponent_hand_size(pid)
                sampled[pid] = tuple(pool[idx:idx + size])
                idx += size
            deal_unseen(sim_state, my_id, sampled)

        # Simulate remainder using configured simulation model
        sim_agent = self._make_sim_agent(my_id)
        agents = [sim_agent for _ in range(4)]

        def _policy(st, actor):
            agent = agents[actor]
            # InformedAgent needs full state; others use PlayerView
            if isinstance(agent, InformedAgent):
                return agent.choose_play_full(st, actor)
            return agent.choose_play(PlayerView(st, actor))

        return playout(sim_state, _policy, my_team) > 0.5

    def _make_sim_agent(self, player_id=None):
        """Create a simulation agent based on config."""
        from .registry import create_simulation_agent
        if self._config:
            return create_simulation_agent(self._config, player_id)
        return InformedAgent()


# ==================================================================
# InformedAgent — simulation-only, exploits known opponent hands, no tunable weights
# ==================================================================

class InformedAgent(BaseAgent):
    '''Informed agent for sims — thin adapter over InformedScorer.

    Pre-refactor this carried a THIRD drifted copy of the informed
    formula (own full-info scoring plus a team-rounds-potential term);
    it now delegates to the unified informed scorer so simulations and
    scoring share one semantics.
    '''

    def __init__(self, **kw):
        from .models.informed_scorer import InformedScorer
        self._scorer = InformedScorer()

    def choose_play(self, view: PlayerView) -> List[Card]:
        return self.choose_play_full(view.research_state, view.player_id)

    def choose_play_full(self, state: GameState, player_id: int) -> List[Card]:
        result = self._scorer.analyze(ResearchView(state, player_id))
        best = result.choice
        if best is None or best.combo_type == "PASS" or not best.card_ids:
            return []
        idset = set(best.card_ids)
        return [c for c in state.hands[player_id] if c.id in idset]


# ==================================================================
# Perfect-info helpers
# ==================================================================

def _remove_cards(hand: Tuple[Card, ...], cards: Tuple[Card, ...]) -> Tuple[Card, ...]:
    ids = {c.id for c in cards}
    return tuple(c for c in hand if c.id not in ids)


def estimate_rounds_for_player(state: GameState, player_id: int) -> int:
    """Fast round estimate: ~hand_size/2 (most combos are 2+ cards)."""
    return max(1, len(state.hands[player_id]) // 2)


def estimate_rounds_given_hand(hand: Tuple[Card, ...], state: GameState,
                               player_id: int = 0) -> int:
    """Fast round estimate for a specific hand."""
    return max(0, len(hand) // 2)


def _can_player_beat(state: GameState, player_id: int, combo: Combo,
                     finder: Optional[ComboFinder] = None) -> bool:
    """Check if a player can beat a given combo (full information).

    ``finder`` may be passed by callers that evaluate many candidates against
    the same unchanged hand (per-player cache within one decision) — building
    a ComboFinder was the dominant MC-simulation cost (73k builds per 12
    decisions in profiling).
    """
    if finder is None:
        finder = ComboFinder(state.hands[player_id], state.level)
    resp = finder.pick_response(combo)
    if resp and can_beat(resp, combo):
        return True
    bomb = finder._find_any_bomb()
    return bomb is not None and can_beat(bomb, combo)


# ==================================================================
# Legacy agents (kept for compatibility)
# ==================================================================

class RandomAgent(BaseAgent):
    """Random legal play — the project's noise floor.

    Registered as a decider so the benchmark can answer a question no other
    model can: does a model's choice carry information at all? A model that
    cannot beat uniform-random selection among legal plays is not "weak" but
    uninformative, and the two demand different fixes.
    """

    def __init__(self, params: AIParams = DEFAULT_PARAMS, pass_prob: float = 0.3,
                 **kw):
        self.pass_prob = float(pass_prob)

    def choose_play(self, view: PlayerView) -> List[Card]:
        hand = view.my_hand
        table = view.table
        pid = view.player_id
        finder = ComboFinder(hand, view.level)

        if table.is_empty or table.last_played_player == pid:
            combo = finder.pick_lead()
        else:
            combo = finder.pick_response(table.current_combo)
            if combo is None:
                return []
            if random.random() < self.pass_prob:
                return []
        if combo:
            return list(combo.cards)
        return []


class FirstPlayAgent(BaseAgent):
    """Always plays first found legal combo — for testing."""

    def __init__(self, params: AIParams = DEFAULT_PARAMS, **kw):
        pass

    def choose_play(self, view: PlayerView) -> List[Card]:
        hand = view.my_hand
        table = view.table
        pid = view.player_id
        finder = ComboFinder(hand, view.level)

        if table.is_empty or table.last_played_player == pid:
            combo = finder.pick_lead()
        else:
            combo = finder.pick_response(table.current_combo)
        if combo:
            return list(combo.cards)
        return []


class GreedyAgent(BaseAgent):
    """Plays the combo that uses the most cards."""

    def __init__(self, params: AIParams = DEFAULT_PARAMS, **kw):
        pass

    def choose_play(self, view: PlayerView) -> List[Card]:
        hand = view.my_hand
        table = view.table
        pid = view.player_id
        finder = ComboFinder(hand, view.level)

        if table.is_empty or table.last_played_player == pid:
            combos = _generate_lead_candidates(finder, hand)
            if combos:
                best = max(combos, key=lambda c: (c.length, c.main_rank))
                return list(best.cards)
            return []
        combo = finder.pick_response(table.current_combo)
        if combo:
            return list(combo.cards)
        return []

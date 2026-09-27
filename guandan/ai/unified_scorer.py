"""Unified candidate scorer — ONE formula, two information perspectives.

Clean-baseline philosophy: a single scoring formula whose sub-structures
are FIXED (derived constants, documented below) and whose magnitude is
controlled by a tiny weight vector (``Weights``, 6 knobs). Information
differences between agents are perspective hooks, not different formulas:

* ``informed`` (full-state inner model, the flagship path): exact tempo
  from card counts, counter analysis from the real four hands. Defaults
  reproduce the pre-refactor InformedScorer EXACTLY (golden fixture:
  tests/fixtures/golden_informed_scores.json).
* ``blind`` (public-info baseline): heuristic tempo via
  ``hand_eval.estimate_rounds``, team signals from public context and
  the tracker. Re-baselined after unification (approved).

Formula (all terms share one scale):

    score = W.tempo  * tempo_delta        (+ blind-only small usage bonus)
          + W.bomb   * bomb_structure     (lead / overuse / vs-bomb)
          + W.team   * team_structure     (counter analysis / support)
          + W.control* control_structure  (blind-only positional terms)

The PASS option is scored by ``score_pass`` with the same weights.
``Weights.pass_threshold`` is applied by ``choose_candidate``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..card import effective_rank
from ..combo import Combo
from .hand_eval import estimate_rounds

TEAMS = {0: 0, 1: 1, 2: 0, 3: 1}


@dataclass(frozen=True)
class Weights:
    """The six intelligence knobs of the whole system.

    Defaults preserve the flagship (informed inner) behaviour exactly;
    ``control_preservation`` only affects the blind perspective (the
    informed counter analysis already covers control spending).
    """

    tempo_weight: float = 5.0
    bomb_discipline: float = 1.0
    team_support: float = 1.0
    control_preservation: float = 1.0
    pass_threshold: float = 0.0
    sim_pass_prob: float = 0.15   # rollout diversity knob (mechanism)
    # Cooperative exit (0 = off, the historic behaviour). The round is decided
    # by who gets a player out FIRST, and pays 3 levels for 双上 - neither of
    # which the win/loss objective can see (measured: we convert 1.4% of
    # rounds into 双上 against the bot's 30.4%). This term adds two rules that
    # use only PUBLIC hand sizes: do not overcall a partner who is nearly out,
    # and when leading with such a partner, lead low so they can take over.
    partner_exit: float = 0.0
    # Hard "do not overcall the partner" veto, expressed as a partner
    # hand-size gate (0 = off). A FILTER, not a weight: the soft version lost
    # to the tempo term and did not generalise (RESEARCH_NOTES 15), and a
    # gating flag is what the published cooperation work uses (GuanZero,
    # arXiv:2402.13582). Only public information is needed.
    coop_veto: float = 0.0
    # Lead-length penalty (0 = off, the historic behaviour). Section 17.3
    # measured that we lead 3.24 cards per lead against the bot's 2.27, and a
    # decision-level diagnostic showed the driver is NOT the hand-count term
    # (our choice and the hand-count minimiser leave the same estimated number
    # of leads, 3.59 vs 3.57) but `control` (+0.99 per lead). This knob exists
    # to test the alternative hypothesis directly: LENGTH_LEAD_PENALTY per
    # extra card on our own lead, blind perspective only.
    lead_len_penalty: float = 0.0
    # Lead-space width (0 = the historic narrow table). The generator only
    # offered the five LOWEST singles/pairs and a single straight family,
    # i.e. 29% of the legal lead space in an early-game hand, and 6.7% of
    # positions had a strictly better lead we could not even propose
    # (section 19). Positive values raise those caps.
    lead_space: int = 0
    # Structure guard (0 = off): penalty per planned structure PARTIALLY
    # consumed while holding a full hand. Section 21 localised the entire
    # match deficit to the opening (56% of the damage happens within our first
    # four decisions of a round) and the tempo term cannot see it - it only
    # compares hand counts, which barely differ between very different plays.
    # This protects the STRUCTURAL FRAME of the hand, which the control term
    # does not cover (it protects Jokers/level cards only).
    structure_guard: float = 0.0
    # Opening small-lead preference (0 = off). Measured on 40 genuine
    # full-hand opening leads (section 24): the candidate with the highest
    # external value is a SINGLE in 62% of positions and a PAIR in 25%, while
    # our policy and the bot both open with TRIPLE_PAIR / CONSECUTIVE_PAIRS /
    # STRAIGHT. Section 18 tested a length penalty and it hurt, but that test
    # ran on 14-card truncated states - the structural blind spot - so the
    # opening regime is re-tested here, gated to hands of OPENING_MIN_CARDS+
    # cards.
    opening_small_lead: float = 0.0


# A hand at least this large counts as "opening" for the structure guard.
# 27 cards is the full hand; the guard stays on while the frame still matters.
OPENING_MIN_CARDS = 18
# The small-lead preference is narrowed to the ROUND'S FIRST LEAD or two.
# The drift sweep showed the un-narrowed version repairing the first four
# decisions (k=4: -0.262 -> -0.119) and then giving the gain back by k=32
# (-0.286 -> -0.414), i.e. the bonus was over-applied deeper into the round.
SMALL_LEAD_MIN_CARDS = 26


# Scale of the lead-length penalty experiment (kept out of the class so the
# weight stays a clean multiplier that can be A/B'd).
LEAD_LEN_UNIT = 1.0


# "Nearly out" hand size for the cooperative-exit term.
COOP_SHORT = 3


def _coop_delta(candidate: Combo, context: dict, pid: int) -> float:
    """Dimensionless cooperative-exit delta, scaled by ``partner_exit``.

    Public information only: hand SIZES, who leads the trick, whose turn it
    is. Nothing here reads an opponent's or the partner's actual cards.
    """
    partner = (pid + 2) % 4
    p_size = context.get("partner_size")
    partner_winning = context.get("last_played_player") == partner
    delta = 0.0
    if p_size is not None:
        urgency = COOP_SHORT + 1 - p_size      # 1..4 as the partner empties
        if urgency > 0:
            if partner_winning:
                # Playing now over-calls the partner: the shorter they are,
                # the more it costs (they were about to lead and dump).
                delta -= float(urgency)
            elif context.get("is_lead"):
                # Feed them: a low, small lead is the one they can most
                # likely beat, so prefer it over burning high cards or a
                # bomb on our own lead.
                if not candidate.is_bomb and candidate.length <= 2:
                    rank = float(getattr(candidate.main_rank, "value", 0))
                    delta += urgency * (1.0 - min(1.0, rank / 14.0))
                else:
                    delta -= 0.5 * float(urgency)
    # Independent of the partner: an opponent who is nearly out must not be
    # handed the lead, so prefer any play over a pass. (This must sit outside
    # the partner gate - nesting it there made the rule dead whenever the
    # partner was not also short, which a test caught.)
    opp = context.get("opp_min_size")
    if opp is not None and opp <= COOP_SHORT and not partner_winning:
        delta += 0.5 * float(COOP_SHORT + 1 - opp)
    return delta


DEFAULT_WEIGHTS = Weights()

# --- fixed sub-structures (derived constants, NOT tunable) --------------
# bomb structure — magnitudes from the pre-refactor informed defaults
BOMB_LEAD = -5.0        # leading with a bomb
BOMB_OVERUSE = -4.0     # bomb over a beatable non-bomb (wasting it)
BOMB_VS_BOMB = 2.0      # bomb answering a bomb (blind-only term)
# team structure — informed counter analysis (pre-refactor defaults)
TEAM_NO_COUNTER = 8.0
TEAM_TEAMMATE_COVER = 2.0
TEAM_OPPONENT_COUNTER = -3.0
# team pass structure (informed _score_pass)
PASS_TEAMMATE = 3.0
PASS_CONTROL = 2.0
PASS_NEUTRAL = 0.0
# blind team sub-structure (public info; small principled defaults so
# team_support actually tunes something for the baseline)
BLIND_PUSH_ENDGAME = 1.0      # per card when teammate already finished
BLIND_LEAD_SUPPORT = 1.0      # teammate owns the table → low follow
BLIND_BLOCK_COVER = 1.0       # opponent owns table & teammate passed
TRACKER_COVER = 2.0           # tracker-driven covering bonus (no opp bomb)
# control structure — blind positional terms (pre-refactor AIParams)
CONTROL_JOKER = -18.0         # per joker card led
CONTROL_RANK_CARD = -10.0     # per level card led
CONTROL_HIGH = -0.5           # K/A lead
CONTROL_LEAD = 1.0
CONTROL_FOLLOW = 1.0
USAGE_RATIO = 0.04            # blind-only per-card usage bonus (0.3/8)


def tempo_delta(hand_before: tuple, hand_after: tuple, level: int,
                perspective: str,
                rounds_before: Optional[float] = None) -> float:
    """Rounds-to-empty reduction. Informed counts exactly (len//2, the
    pre-refactor informed semantics); blind estimates via estimate_rounds.

    ``rounds_before`` lets callers cache the (expensive) before-hand
    estimate once per decision instead of once per candidate.
    """
    if perspective == "informed":
        return len(hand_before) // 2 - len(hand_after) // 2
    if rounds_before is None:
        rounds_before = estimate_rounds(hand_before, level)
    return rounds_before - estimate_rounds(hand_after, level)


def bomb_structure(candidate: Combo, table_combo: Optional[Combo],
                   hand_before: tuple, level: int, perspective: str,
                   has_non_bomb_response: Optional[bool] = None) -> float:
    """Bomb discipline sub-structure.

    informed: lead → -5; over a non-bomb combo with a real non-bomb
    response available → -4 (waste); vs a bomb → 0 (no term, as before).
    blind: same lead value; overuse via the round-delta heuristic (hand
    scan impossible); vs-bomb → +2 (pre-refactor blind bonus).
    """
    if not candidate.is_bomb:
        return 0.0
    if table_combo is None:
        return BOMB_LEAD
    if not table_combo.is_bomb:
        if has_non_bomb_response is not None:
            return BOMB_OVERUSE if has_non_bomb_response else 0.0
        # blind heuristic: a bomb that does not reduce rounds is waste
        hand_after = tuple(
            c for c in hand_before
            if c.id not in {x.id for x in candidate.cards})
        delta = (estimate_rounds(hand_before, level)
                 - estimate_rounds(hand_after, level))
        return 0.0 if delta > 0 else BOMB_OVERUSE
    return BOMB_VS_BOMB if perspective == "blind" else 0.0


def team_structure_informed(who_can_beat: Optional[int], pid: int) -> float:
    """Counter analysis against the real four hands. ``who_can_beat`` is
    the first seat (other than the player) that can beat the candidate,
    or None when nobody can."""
    if who_can_beat is None:
        return TEAM_NO_COUNTER
    if TEAMS[who_can_beat] == TEAMS[pid]:
        return TEAM_TEAMMATE_COVER
    return TEAM_OPPONENT_COUNTER


def team_structure_blind(candidate: Combo, table_combo: Optional[Combo],
                         last_played_player: int, pid: int, level: int,
                         context: Optional[dict] = None) -> float:
    """Public-info team signals (scaled by W.team_support at call site)."""
    ctx = context or {}
    teammate = (pid + 2) % 4
    finished = ctx.get("finished_positions") or []
    score = 0.0
    if teammate in finished:
        factor = 0.5 if candidate.is_bomb else 1.0
        score += BLIND_PUSH_ENDGAME * candidate.length * factor
    if table_combo is None:
        return score
    if last_played_player == teammate and not candidate.is_bomb:
        eff = effective_rank(candidate.main_rank, level)
        score += BLIND_LEAD_SUPPORT * max(0.0, 16.0 - eff) / 16.0
    if (last_played_player >= 0 and last_played_player != teammate
            and ctx.get("teammate_passed") and not candidate.is_bomb):
        score += BLIND_BLOCK_COVER
    if (ctx.get("_cover_bonus") and last_played_player >= 0
            and last_played_player != teammate and not candidate.is_bomb):
        score += ctx["_cover_bonus"]
    return score


def control_structure(candidate: Combo, table_combo: Optional[Combo],
                      level: int) -> float:
    """Blind-only positional/control terms (pre-refactor AIParams values)."""
    score = 0.0
    if table_combo is None:
        score += CONTROL_LEAD
        rv = effective_rank(candidate.main_rank, level)
        rank_card_count = sum(1 for c in candidate.cards
                              if c.rank == candidate.main_rank)
        if rv >= 16:
            score += CONTROL_JOKER * max(1, rank_card_count)
        elif rv == 15:
            score += CONTROL_RANK_CARD * max(1, rank_card_count)
        elif rv >= 13:
            score += CONTROL_HIGH
    else:
        if not candidate.is_bomb:
            score += CONTROL_FOLLOW
    return score


def score_terms(candidate: Combo, *, pid: int, hand_before: tuple,
                hand_after: tuple, level: int, weights: Weights,
                perspective: str, table_combo: Optional[Combo] = None,
                last_played_player: int = -1, context: Optional[dict] = None,
                who_can_beat: Optional[int] = None,
                has_non_bomb_response: Optional[bool] = None,
                rounds_before: Optional[float] = None) -> dict:
    """Per-term contributions to :func:`score_candidate`'s total.

    Keys: tempo, bomb, team, and (blind only) usage, control. The terms are
    the SAME expressions in the SAME order as the total, so a UI that shows
    this breakdown is explaining the actual computation rather than a
    post-hoc narrative — and the two cannot drift, because
    ``score_candidate`` is defined as the sum of this dict.
    """
    terms = {
        "tempo": weights.tempo_weight * tempo_delta(
            hand_before, hand_after, level, perspective,
            rounds_before=rounds_before),
    }
    if perspective == "blind":
        terms["usage"] = USAGE_RATIO * weights.tempo_weight * candidate.length
        terms["bomb"] = weights.bomb_discipline * bomb_structure(
            candidate, table_combo, hand_before, level, perspective,
            has_non_bomb_response)
        terms["team"] = weights.team_support * team_structure_blind(
            candidate, table_combo, last_played_player, pid, level, context)
        terms["control"] = weights.control_preservation * control_structure(
            candidate, table_combo, level)
        if weights.partner_exit and context:
            terms["coop"] = weights.partner_exit * _coop_delta(candidate,
                                                              context, pid)
        if weights.lead_len_penalty and context.get("is_lead"):
            terms["lead_len"] = (-weights.lead_len_penalty * LEAD_LEN_UNIT
                                 * max(0, candidate.length - 1))
        if (weights.opening_small_lead
                and context.get("is_lead")
                and len(hand_before) >= SMALL_LEAD_MIN_CARDS
                and not candidate.is_bomb
                and candidate.length <= 2):
            terms["opening_lead"] = weights.opening_small_lead
        if (weights.structure_guard
                and len(hand_before) >= OPENING_MIN_CARDS):
            from .hand_plan import broken_structures, plan_hand
            plan = plan_hand(tuple(hand_before), level)
            breaks = broken_structures(candidate, plan)
            if breaks:
                terms["structure"] = -weights.structure_guard * breaks
    else:  # informed
        terms["bomb"] = weights.bomb_discipline * bomb_structure(
            candidate, table_combo, hand_before, level, perspective,
            has_non_bomb_response)
        terms["team"] = weights.team_support * team_structure_informed(
            who_can_beat, pid)
    return terms


def score_candidate(candidate: Combo, *, pid: int, hand_before: tuple,
                    hand_after: tuple, level: int, weights: Weights,
                    perspective: str, table_combo: Optional[Combo] = None,
                    last_played_player: int = -1, context: Optional[dict] = None,
                    who_can_beat: Optional[int] = None,
                    has_non_bomb_response: Optional[bool] = None,
                    rounds_before: Optional[float] = None) -> float:
    """Score one candidate play. Higher = better.

    Defined as the sum of :func:`score_terms`, so the term breakdown shown
    to a user can never disagree with the score it explains.
    """
    return sum(score_terms(
        candidate, pid=pid, hand_before=hand_before, hand_after=hand_after,
        level=level, weights=weights, perspective=perspective,
        table_combo=table_combo, last_played_player=last_played_player,
        context=context, who_can_beat=who_can_beat,
        has_non_bomb_response=has_non_bomb_response,
        rounds_before=rounds_before).values())


def score_pass(*, pid: int, table_combo: Optional[Combo],
               last_played_player: int, perspective: str, weights: Weights,
               teammate_can_beat: Optional[bool] = None,
               partner_finished: bool = False) -> float:
    """Score the PASS option with the same weight vector."""
    if perspective == "informed":
        if table_combo is None:
            return PASS_NEUTRAL
        partner = (pid + 2) % 4
        if not partner_finished and teammate_can_beat:
            return PASS_TEAMMATE
        if last_played_player >= 0 and TEAMS.get(last_played_player) == TEAMS[pid]:
            return PASS_CONTROL
        return PASS_NEUTRAL
    # blind: neutral baseline (pre-refactor blind pass behaviour)
    return 0.0


def choose_candidate(scored: list, weights: Weights, can_pass: bool):
    """Pick the best from ``[(candidate, score), ...]``; None = pass.

    Pass also emerges here when the best score is below
    ``weights.pass_threshold`` and passing is legal.
    """
    if not scored:
        return None
    best_cand, best_score = max(scored, key=lambda t: t[1])
    if can_pass and best_cand is not None \
            and best_score < weights.pass_threshold:
        return None
    return best_cand

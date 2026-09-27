"""Unified AI parameters — the 6-knob weight vector + logging.

Clean-baseline refactor: the pre-refactor AIParams carried 17 scattered
knobs (bomb/positional/teammate weights) duplicated by three more
hard-coded scorer config dicts. All intelligence knobs now live in ONE
weight vector consumed by ai/unified_scorer.py; see that module for the
fixed sub-structures the knobs scale.

Old saved config.json keys are ignored automatically (from_dict filters
unknown fields); the config panel regenerates the new schema.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class AIParams:
    """Tunable parameters for AI decision-making (unified 6 knobs)."""

    # Unified weight vector (ai/unified_scorer.py). Defaults keep the
    # blind decider near its pre-refactor scale; the informed inner model
    # carries its own defaults (tempo 5.0) in its TestableModel config.
    tempo_weight: float = 8.0
    bomb_discipline: float = 1.0
    team_support: float = 1.0
    control_preservation: float = 1.0
    pass_threshold: float = 0.0

    # Simulation agent: pass-below-threshold mechanism (rollout diversity;
    # effective pass probability below threshold is 1 - sim_pass_prob)
    sim_pass_prob: float = 0.15

    # Cooperative exit (0 = off): weight of the public-information term that
    # stops us overcalling a partner who is nearly out and prefers feeding
    # them a low lead. The round pays 3 levels for 双上, which a win/loss
    # objective cannot see (see docs/RESEARCH_NOTES.md section 13).
    partner_exit: float = 0.0

    # Hard "do not overcall the partner" VETO, as a partner hand-size gate:
    # 0 = off, N>0 = when the partner is winning the trick with <= N cards,
    # prune every response that would out-trump them, unless the play would
    # empty our own hand or an opponent is about to finish (<=2 cards).
    # A veto is deliberately a candidate FILTER, not a score bonus: the soft
    # version (partner_exit) lost to the tempo term and did not generalise
    # across opponents (RESEARCH_NOTES 15). This mirrors the hand-defined
    # cooperation flags of GuanZero (arXiv:2402.13582).
    coop_veto: float = 0.0

    # Lead-length penalty (0 = off): deducts per card beyond the first on our
    # own lead, blind perspective. Exists to test the measured lead-size
    # asymmetry (we lead 3.24 cards/lead, the bot 2.27) against the
    # control-preservation term that currently drives the big leads.
    lead_len_penalty: float = 0.0

    # Lead-space width (0 = the historic narrow candidate table). The lead
    # generator offered only the five lowest singles/pairs and one straight
    # family - 29% of the legal lead space in an early hand - and in 6.7% of
    # positions the better lead was outside it (RESEARCH_NOTES 19).
    lead_space: int = 0

    # Structure guard (0 = off): penalty per planned structure partially
    # consumed while opening a full hand. Targets the deficit localised in
    # section 21 (56% of a round's damage happens in our first four
    # decisions); the tempo term cannot see it.
    structure_guard: float = 0.0

    # Opening small-lead preference (0 = off): bonus for a single/pair lead
    # while holding a full hand (>= OPENING_MIN_CARDS). Measured motivation in
    # RESEARCH_NOTES 24: the externally-best opening lead is a single or a pair
    # in 87% of sampled positions, while our policy opens with big structures.
    opening_small_lead: float = 0.0

    # Logging
    log_level: str = "INFO"
    log_file_enabled: bool = True
    log_console_enabled: bool = True

    def to_dict(self) -> dict:
        return {f: getattr(self, f) for f in self.__dataclass_fields__}

    @classmethod
    def from_dict(cls, d: dict) -> AIParams:
        # None values (null in saved JSON) would override the dataclass
        # defaults and later break numeric comparisons — skip them.
        # Unknown (pre-refactor) keys are ignored: old config.json files
        # load cleanly and the panel regenerates the new schema.
        return cls(**{k: v for k, v in d.items()
                      if k in cls.__dataclass_fields__ and v is not None})


# Default instance
DEFAULT_PARAMS = AIParams()

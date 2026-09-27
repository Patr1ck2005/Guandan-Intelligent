"""Every knob declared on AIParams must actually reach the Weights vector.

This exists because of a repeat offence. In round 3 the registry factory
silently dropped `fusion_depth` / `exact_below_cards`, so an A/B compared two
identical arms; a dedicated test was added for the registry hop. In round 14
the SAME class of bug appeared one hop further in: `lead_space` was added to
AIParams and to Weights, but BlindAgent.__init__ did not forward it into the
Weights(...) construction, so `AIParams(lead_space=13)` produced an agent
whose weights said 0. A whole panel ran bit-identical before the cause was
found - silence, again, looked like a null result.

The invariant here is general rather than per-knob: for EVERY field name the
two dataclasses share, a non-default value on AIParams must be visible on the
agent's weights. That closes the hop for all present and future knobs.
"""

from __future__ import annotations

import dataclasses

from guandan.ai.agent import BlindAgent
from guandan.ai.params import AIParams
from guandan.ai.unified_scorer import Weights


def _shared_fields():
    a = {f.name for f in dataclasses.fields(AIParams)}
    w = {f.name for f in dataclasses.fields(Weights)}
    return sorted(a & w)


def _probe_value(field):
    f = next(f for f in dataclasses.fields(Weights) if f.name == field)
    if f.type in (int, "int"):
        return 13
    return 3.5


def test_there_is_something_to_check():
    shared = _shared_fields()
    assert "lead_space" in shared, shared
    assert len(shared) >= 8, shared


def test_every_shared_knob_is_forwarded_to_weights():
    missing = []
    for field in _shared_fields():
        val = _probe_value(field)
        agent = BlindAgent(params=AIParams(**{field: val}))
        got = getattr(agent._w, field)
        if got != val:
            missing.append(f"{field}: AIParams={val} -> weights={got}")
    assert not missing, (
        "these knobs are declared on AIParams but never reach Weights - they "
        "are silent no-ops and any A/B over them compares identical arms:\n  "
        + "\n  ".join(missing))


def test_defaults_are_consistent_across_the_two_types():
    """A default that differs between AIParams and Weights is a trap: the
    schema advertises one value and the scorer uses another."""
    agent = BlindAgent(params=AIParams())
    diffs = []
    for field in _shared_fields():
        a = getattr(AIParams(), field)
        w = getattr(agent._w, field)
        if a != w:
            diffs.append(f"{field}: AIParams={a} weights={w}")
    assert not diffs, diffs

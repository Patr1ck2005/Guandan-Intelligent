"""No declared parameter may be a silent no-op.

An external A/B run measured two identical arms because
`MCDecider(exact_below_cards=...)` was declared in the schema but the mc
factory never forwarded it: the key was accepted, stored, shown in the UI,
and ignored. A knob that silently does nothing is worse than a missing one -
it produces confident measurements of nothing.

This test drives every mc parameter through the REAL registry factory (the
path a saved config.json takes) and asserts the constructed decider actually
reflects it.
"""

from __future__ import annotations

import pytest

from guandan.ai.registry import create_agent_for_player


def _cfg(**params):
    return {
        "decider": {"default_model": "mc", "model_params": {"mc": params}},
        "inner_model": {"default_model": "informed", "model_params": {}},
        "enumerator": {"default_model": "full", "model_params": {}},
    }


@pytest.mark.parametrize("value", [1, 7, 33])
def test_num_samples_is_forwarded(value):
    agent = create_agent_for_player(_cfg(num_samples=value), 0)
    assert agent.num_samples == value


@pytest.mark.parametrize("value", [250, 4321])
def test_time_limit_is_forwarded(value):
    agent = create_agent_for_player(_cfg(time_limit_ms=value), 0)
    assert agent.time_limit_ms == value


def test_crn_flag_is_forwarded():
    assert create_agent_for_player(_cfg(crn_enabled="False"), 0).crn_enabled is False
    assert create_agent_for_player(_cfg(crn_enabled="True"), 0).crn_enabled is True


def test_two_stage_and_refine_top_k_are_forwarded():
    agent = create_agent_for_player(_cfg(two_stage="True", refine_top_k=3), 0)
    assert agent.two_stage is True
    assert agent.refine_top_k == 3


def test_selector_is_forwarded():
    agent = create_agent_for_player(
        _cfg(selector="sequential_halving"), 0)
    assert agent.selector == "sequential_halving"


def test_reward_is_forwarded():
    assert create_agent_for_player(_cfg(reward="graded"), 0).reward == "graded"
    assert create_agent_for_player(_cfg(reward="binary"), 0).reward == "binary"


@pytest.mark.parametrize("depth", [1, 3])
def test_fusion_depth_is_forwarded(depth):
    agent = create_agent_for_player(_cfg(fusion_depth=depth), 0)
    assert agent.fusion_depth == depth


@pytest.mark.parametrize("cards", [8, 12])
def test_exact_below_cards_is_forwarded(cards):
    """The exact one: this was declared but never forwarded, so an external
    A/B of the exact leaf silently compared a configuration with itself."""
    agent = create_agent_for_player(_cfg(exact_below_cards=cards), 0)
    assert agent.exact_below_cards == cards


def test_exact_time_limit_is_forwarded():
    agent = create_agent_for_player(_cfg(exact_time_limit_ms=750), 0)
    assert agent._exact_ms == 750


def test_every_declared_mc_param_is_covered_by_this_file():
    """Guard against the same bug class returning: the schema's mc params and
    the ones this file exercises must not drift apart."""
    from guandan.ai.registry import get_schema
    schema = get_schema()
    mc = schema["decider"]["models"]["mc"]["params"]
    declared = set(mc)
    checked = {
        "num_samples", "time_limit_ms", "crn_enabled", "two_stage",
        "refine_top_k", "selector", "reward", "fusion_depth",
        "exact_below_cards", "exact_time_limit_ms",
        # reference params, forwarded via _make_inner_agent / enumerator
        "sampler", "inner", "enumerator",
    }
    missing = declared - checked
    assert not missing, (
        f"mc declares params that no forwarding test covers: {sorted(missing)} "
        f"- add them to this file AND to the registry factory")

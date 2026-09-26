"""Registry robustness: a bad config must degrade, never crash.

Regression: create_agent_for_player's unknown-enumerator fallback logged via
``ai_log(..., message=...)``, but GameLogger._emit already takes a positional
``message``, so the call raised TypeError — the code path that exists to keep
a game playable was itself the crash. It now logs ``detail=``.
"""

from __future__ import annotations


def _cfg(decider="mc", **params):
    return {
        "decider": {"default_model": decider,
                    "model_params": {decider: params}},
        "inner_model": {"default_model": "informed", "model_params": {}},
        "enumerator": {"default_model": "full", "model_params": {}},
    }


def test_unknown_enumerator_falls_back_instead_of_raising():
    from guandan.ai.registry import create_agent_for_player
    agent = create_agent_for_player(_cfg("mc", enumerator="no_such_enum"), 0)
    assert agent is not None


def test_unknown_inner_model_falls_back_instead_of_raising():
    from guandan.ai.registry import create_agent_for_player
    agent = create_agent_for_player(_cfg("mc", inner="no_such_inner"), 0)
    assert agent is not None


def test_unknown_sampler_falls_back_instead_of_raising():
    from guandan.ai.registry import create_agent_for_player
    agent = create_agent_for_player(_cfg("mc", sampler="no_such_sampler"), 0)
    assert agent is not None


def test_unknown_decider_falls_back_instead_of_raising():
    from guandan.ai.registry import create_agent_for_player
    agent = create_agent_for_player(_cfg("no_such_decider"), 0)
    assert agent is not None


def test_ai_log_accepts_detail_but_not_message():
    """Documents the logging contract the fallbacks must respect."""
    import pytest
    from guandan.logging import ai_log
    ai_log(0, "config_warning", detail="ok")
    with pytest.raises(TypeError):
        ai_log(0, "config_warning", message="collides with _emit(message=)")

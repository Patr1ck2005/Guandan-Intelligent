"""External (third-party) bot adapters.

These adapters let the Eval Lab pit our agents against bots that were
written for a *different* engine, so evaluation stops being purely
internal. Nothing in here participates in our own algorithm comparison by
default — an external bot is an opponent, not a member of the decider
family.

Adapters are deliberately defensive: every failure inside the vendored
bot is converted into a counted fallback, never an exception that could
take down a match.
"""

from .danlm_bot import (  # noqa: F401
    BOT_PROFILES,
    DanLMBotAgent,
    SUPPORTED_BOTS,
    describe_bots,
)

__all__ = [
    "DanLMBotAgent",
    "BOT_PROFILES",
    "SUPPORTED_BOTS",
    "describe_bots",
]

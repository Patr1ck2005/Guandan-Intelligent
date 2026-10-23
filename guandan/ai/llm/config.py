"""LLM configuration dataclass with environment variable loading."""

from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from urllib.parse import urlsplit
import re

PROVIDERS = {
    "deepseek": {"api_base_url": "https://api.deepseek.com/v1", "model": "deepseek-reasoner", "api_key_env": "DEEPSEEK_API_KEY"},
    "bai": {"api_base_url": "https://api.b.ai/v1", "model": "deepseek-v4.1-flash", "api_key_env": "BAI_API_KEY"},
    "custom": {"api_base_url": "", "model": "", "api_key_env": "LLM_API_KEY"},
}


def public_config(value):
    """Remove secrets before returning or persisting public settings."""
    if isinstance(value, dict):
        return {k: public_config(v) for k, v in value.items()
                if str(k).lower() not in {"api_key", "authorization", "access_token", "secret"}}
    if isinstance(value, (list, tuple)):
        return [public_config(v) for v in value]
    return value


@dataclass
class LLMConfig:
    """Centralized configuration for the LLM agent.

    Missing provider preserves legacy DeepSeek profiles. UI defaults are B.AI.
    Credentials are resolved server-side from api_key_env and never serialized.
    """

    provider: str = "deepseek"
    api_base_url: str = ""
    api_key_env: str = ""
    api_key: str = field(default="", repr=False, compare=False)
    model: str = ""
    reasoning_effort: str = "high"
    mode: str = "candidate"
    max_candidates: int = 200
    candidate_order: str = "natural"
    temperature: float = 0.6
    max_tokens: int = 8192
    stream: bool = True
    timeout_s: float = 60.0    # total deadline, including retries
    max_retries: int = 1
    fallback_agent: str = "heuristic"
    track_tokens: bool = True
    use_cache: bool = True

    def __post_init__(self):
        if self.provider not in PROVIDERS:
            raise ValueError("Unknown LLM provider")
        for key, value in PROVIDERS[self.provider].items():
            if not getattr(self, key):
                setattr(self, key, value)
        if not self.model or not self.api_base_url:
            raise ValueError("Custom provider requires base URL and model")
        u = urlsplit(self.api_base_url)
        if u.scheme not in ("http", "https") or not u.netloc or u.username or u.password or u.query or u.fragment:
            raise ValueError("Base URL must be HTTP(S) without credentials or query")
        self.api_base_url = self.api_base_url.rstrip("/")
        if self.provider != "custom" and not self.api_base_url.endswith("/v1"):
            self.api_base_url += "/v1"
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.api_key_env):
            raise ValueError("Invalid credential environment variable name")
        for key in ("use_cache", "stream", "track_tokens"):
            if isinstance(getattr(self, key), str):
                setattr(self, key, getattr(self, key).lower() == "true")
        if self.mode not in ("candidate", "free"):
            raise ValueError("Unknown LLM mode")
        if self.reasoning_effort not in ("none", "low", "high", "max"):
            raise ValueError("Invalid reasoning effort")
        self.max_tokens = max(128, min(32768, int(self.max_tokens)))
        self.max_candidates = max(1, min(500, int(self.max_candidates)))
        self.timeout_s = max(0.01, min(60.0, float(self.timeout_s)))
        self.max_retries = max(0, min(1, int(self.max_retries)))
        if not self.api_key:
            self.api_key = load_api_key(self.api_key_env)

    def public(self):
        return public_config(asdict(self))


def load_api_key(env_name="DEEPSEEK_API_KEY") -> str:
    """Load credentials from the process environment or the existing dotenv flow."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
        raise ValueError("Invalid credential environment variable name")
    key = os.environ.get(env_name, "")
    if not key:
        # Try loading from .env file (fallback for non-Flask usage)
        try:
            from dotenv import load_dotenv as _load
            _load()
            key = os.environ.get(env_name, "")
        except ImportError:
            pass
    return key


DEFAULT_LLM_CONFIG = LLMConfig()

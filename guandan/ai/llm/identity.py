"""Stable public identity for evaluation grouping, independent of display labels."""
import hashlib
import json
from .config import LLMConfig, public_config


def profile_identity(profile):
    if not isinstance(profile, dict) or profile.get("id") != "llm":
        return None
    values = public_config({**profile, **(profile.get("params") or {})})
    if 'profile' in values:
        selected={k:values.get(k) for k in ('profile','model','speed','profile_revision')}
        digest=hashlib.sha256(json.dumps(selected,sort_keys=True).encode()).hexdigest()[:10]
        return f"llm:{values['profile']}/{values.get('model')}@{digest}"
    params = {k: v for k, v in values.items() if k in LLMConfig.__dataclass_fields__}
    # Resolve defaults without loading credentials just to produce a label.
    config = LLMConfig(**params, api_key="identity-only").public()
    digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:10]
    return f"llm:{config['provider']}/{config['model']}@{digest}"

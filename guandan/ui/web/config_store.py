"""Validate a complete candidate before changing memory or persistent settings."""
import copy
import json
import os
import tempfile

from ...ai.llm.config import public_config


def merged_config(current, changes):
    if not isinstance(changes, dict):
        raise ValueError("配置须为对象")
    result = copy.deepcopy(current)
    changes = public_config(changes)
    for section in ("decider", "inner_model", "enumerator"):
        if section in changes:
            if not isinstance(changes[section], dict):
                raise ValueError(f"{section} 须为对象")
            result[section] = changes[section]
    if "players" in changes:
        if not isinstance(changes["players"], dict):
            raise ValueError("players 须为对象")
        for pid, cfg in changes["players"].items():
            try:
                p = int(pid)
            except (ValueError, TypeError):
                raise ValueError("无效玩家编号") from None
            if p not in range(4):
                raise ValueError("玩家编号须为 0–3")
            if cfg is not None:
                if not isinstance(cfg, dict) or not isinstance(cfg.get("params") or {}, dict):
                    raise ValueError("玩家配置和参数须为对象")
                result.setdefault("players", {})[p] = cfg
    from ...ai.registry import get_schema
    schema = get_schema()
    for section in ("decider", "inner_model", "enumerator"):
        value = result.get(section, {})
        models = schema.get(section, {}).get("models", {})
        if value.get("default_model") and value["default_model"] not in models:
            raise ValueError("未知模型")
        params = value.get("model_params", {})
        if not isinstance(params, dict) or any(not isinstance(v, dict) for v in params.values()):
            raise ValueError("模型参数须为对象")
    for cfg in result.get("players", {}).values():
        if cfg.get("decider") and cfg["decider"] not in schema["decider"]["models"]:
            raise ValueError("未知玩家模型")
    # Preserve the existing null-parameter compatibility, but reject NaN JSON.
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if v is not None}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value
    result = clean(result)
    json.dumps(result, allow_nan=False)
    return result


def atomic_save(path, value):
    fd, name = tempfile.mkstemp(dir=str(path.parent), suffix=".json.tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(name, path)

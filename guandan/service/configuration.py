"""Effective execution settings, frozen at the start of a resource or task."""
import copy
import hashlib
from .storage import dumps
from .compute import MC_FAST


def version(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()[:16]


def execution_config(store):
    from ..ai.registry import get_schema
    schema=get_schema()
    saved=store.setting('admin_default_config',{})
    config=copy.deepcopy(MC_FAST)
    for category in ('decider','inner_model','enumerator'):
        models=config.setdefault(category,{}).setdefault('model_params',{})
        for model,params in saved.get(category,{}).get('model_params',{}).items():
            if model=='llm' or model not in schema[category]['models']:
                continue
            allowed=schema[category]['models'][model]['params']
            clean={k:v for k,v in params.items() if k in allowed}
            models.setdefault(model,{}).update(clean)
    return config


def task_metadata(operation,configuration=None):
    from ..eval.store import CURRENT_RULES_VERSION
    value=dict(operation=operation,rules_version=CURRENT_RULES_VERSION,snapshot_version=1)
    if configuration is not None:
        value.update(configuration=configuration,configuration_version=version(configuration))
    return value

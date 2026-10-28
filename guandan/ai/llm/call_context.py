"""Optional service accounting hooks; local/library callers remain compatible."""
from contextvars import ContextVar

current_call = ContextVar('guandan_llm_call', default=None)


def cache_namespace():
    call = current_call.get()
    return call.namespace if call else 'local'

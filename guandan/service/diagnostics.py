"""Structured service diagnostics with an explicit non-sensitive field allowlist."""
import json
import logging
from contextvars import ContextVar
from ..runtime import private_runtime

request_context=ContextVar('request_diagnostics',default=None)
FIELDS={'request_id','user_id','room_id','state_revision','task_id','call_id','operation',
        'status','queue_ms','compute_ms','network_ms','commit_ms','elapsed_ms','error_code'}


def emit(event,**fields):
    safe={k:v for k,v in fields.items() if k in FIELDS and isinstance(v,(str,int,float,bool,type(None)))}
    logging.getLogger('guandan.service').info(json.dumps(dict(event=event,**safe),ensure_ascii=False))


def cpu_initialize():
    private_runtime.set(True)

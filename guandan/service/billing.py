"""Explicit funding, trusted profiles, and atomic daily logical-call quotas."""
import hashlib
import os
import re
import time
import uuid
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit
from contextlib import contextmanager

from ..ai.llm.config import LLMConfig
from ..ai.llm.transport import LLMClientError
from ..ai.llm.call_context import current_call
from .storage import dumps

DEFAULT_PROFILES = {
    'bai': dict(label='B.AI', provider='bai', api_base_url='https://api.b.ai/v1',
                api_key_env='BAI_API_KEY', models=['deepseek-v4.1-flash']),
    'deepseek': dict(label='DeepSeek 官方', provider='deepseek', api_base_url='https://api.deepseek.com/v1',
                     api_key_env='DEEPSEEK_API_KEY', models=['deepseek-reasoner', 'deepseek-chat']),
}


class QuotaError(LLMClientError):
    category = 'quota'


def day_key():
    # Asia/Singapore has fixed UTC+08; works on Windows without tzdata dependency.
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def validate_profiles(value):
    if not isinstance(value, dict) or not 1 <= len(value) <= 12:
        raise ValueError('服务配置须为 1–12 个服务')
    clean = {}
    for key, profile in value.items():
        if not re.fullmatch(r'[a-z0-9_-]{1,32}', key) or not isinstance(profile, dict):
            raise ValueError('服务标识无效')
        if set(profile) - {'label', 'provider', 'api_base_url', 'api_key_env', 'models'}:
            raise ValueError('未知服务配置字段')
        models = profile.get('models')
        if not isinstance(models, list) or not 1 <= len(models) <= 20 or any(
                not isinstance(m, str) or not 1 <= len(m) <= 120 for m in models):
            raise ValueError('模型白名单无效')
        cfg = LLMConfig(provider=profile.get('provider', 'custom'),
                        api_base_url=profile.get('api_base_url', ''),
                        api_key_env=profile.get('api_key_env', ''), model=models[0],
                        api_key='validation-only')
        url = urlsplit(cfg.api_base_url)
        if url.scheme != 'https' or url.port not in (None, 443):
            raise ValueError('公共服务只允许 HTTPS 443 模型端点')
        clean[key] = dict(label=str(profile.get('label', key))[:60], provider=cfg.provider,
                          api_base_url=cfg.api_base_url, api_key_env=cfg.api_key_env, models=models)
    return clean


def profiles(store):
    return store.setting('profiles', DEFAULT_PROFILES)


def validate_selection(store, value):
    if not isinstance(value, dict) or set(value) - {'profile', 'model', 'funding', 'speed'}:
        raise ValueError('只能选择站点公布的服务、模型、付费来源和档位')
    chosen = profiles(store).get(value.get('profile'))
    if not chosen or value.get('model') not in chosen['models']:
        raise ValueError('服务或模型不在白名单内')
    if value.get('funding') not in ('site', 'personal'):
        raise ValueError('请明确选择站点额度或个人 Key')
    if value.get('speed', 'standard') not in ('standard', 'quick'):
        raise ValueError('未知推理档位')
    return dict(value, speed=value.get('speed', 'standard'))


class Call:
    def __init__(self, store, user, selection, namespace, room=None, task=None):
        self.store, self.user, self.selection = store, user, selection
        self.namespace, self.room, self.task = namespace, room, task
        self.id = None
        self._slot = None
        self.sent_at = None
        from .configuration import version
        self.profile_version = version(profiles(store).get(selection['profile'], {}))

    def begin(self, config):
        if self.id:
            raise QuotaError('同一调用上下文不能重复发起请求')
        from .scheduler import current_job, WorkCancelled
        active = current_job.get()
        try:
            if active:
                jobs,tid=active
                queued=time.monotonic()
                jobs.llm_slots.acquire(jobs.priorities.get(tid,1),lambda:jobs.is_running(tid))
                self._slot=jobs.llm_slots
                with self.store.connect(write=True) as db:
                    db.execute('UPDATE tasks SET queue_ms=queue_ms+? WHERE id=?',((time.monotonic()-queued)*1000,tid))
            self._begin(config)
        except WorkCancelled:
            self.release()
            raise QuotaError('任务已取消或中断') from None
        except BaseException:
            self.release()
            raise

    def release(self):
        if self._slot is not None:
            self._slot.release()
            self._slot = None

    def _begin(self, config):
        day = day_key()
        source = self.selection['funding']
        with self.store.connect(write=True) as db:
            from .configuration import version
            if version(profiles(self.store).get(self.selection['profile'], {})) != self.profile_version:
                raise QuotaError('服务配置已变化，请重新发起任务')
            account = db.execute('SELECT active FROM users WHERE id=?', (self.user,)).fetchone()
            if not account or not account['active']:
                raise QuotaError('账号已停用')
            if self.task:
                task = db.execute('SELECT status FROM tasks WHERE id=?', (self.task,)).fetchone()
                if not task or task['status'] != 'running':
                    raise QuotaError('任务已取消或中断')
            if source == 'site':
                per_user, total = db.execute(
                    "SELECT coalesce(sum(user_id=?),0),count(*) FROM calls WHERE day=? AND source='site'",
                    (self.user, day)).fetchone()
                if per_user >= 20 or total >= 200:
                    raise QuotaError('今日站点调用额度已用完（个人 20 次 / 全站 200 次）')
            self.id = uuid.uuid4().hex
            from .configuration import task_metadata
            configuration={k:getattr(config,k) for k in ('provider','model','reasoning_effort','max_tokens',
                'temperature','timeout_s','max_retries','mode','candidate_order','max_candidates','stream')}
            configuration['profile']=self.selection['profile']
            configuration['profile_version']=self.profile_version
            self.sent_at=time.monotonic()
            db.execute('INSERT INTO calls(id,user_id,room_id,task_id,day,source,profile,model,status,started,configuration) '
                       'VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       (self.id, self.user, self.room, self.task, day, source,
                        self.selection['profile'], config.model, 'started', time.time(),dumps(task_metadata('llm_call',configuration))))

    def finish(self, response, error):
        try:
            self._finish(response, error)
        finally:
            self.release()

    def _finish(self, response, error):
        if not self.id:
            return
        with self.store.connect(write=True) as db:
            if self.task and self.sent_at is not None:
                db.execute('UPDATE tasks SET network_ms=network_ms+? WHERE id=?',
                           ((time.monotonic()-self.sent_at)*1000,self.task))
            db.execute('UPDATE calls SET status=?,ended=?,usage=?,model=coalesce(?,model),error=? WHERE id=?',
                       ('failed' if error else 'complete', time.time(),
                        dumps(response.get('usage') or {}) if response else None,
                        response.get('model') if response else None, error, self.id))
        from .diagnostics import emit
        emit('model_call_finished',call_id=self.id,user_id=self.user,room_id=self.room,task_id=self.task,
             status='failed' if error else 'complete',error_code=error,
             network_ms=(time.monotonic()-self.sent_at)*1000 if self.sent_at else None)


@contextmanager
def funded_call(store, vault, uid, selection, room=None, task=None):
    selection = validate_selection(store, selection)
    profile = profiles(store)[selection['profile']]
    if selection['funding'] == 'personal':
        key, revision = vault.get(store, uid, selection['profile'])
    else:
        key = os.environ.get(profile['api_key_env'], '')
        if not key:
            raise ValueError('此服务未配置站点 Key；不会自动切换付费来源')
        revision = hashlib.sha256(key.encode()).hexdigest()
    cfg = LLMConfig(provider=profile['provider'], api_base_url=profile['api_base_url'],
                    api_key_env=profile['api_key_env'], api_key=key, model=selection['model'],
                    reasoning_effort='high' if selection['speed'] == 'standard' else 'low',
                    max_tokens=8192, timeout_s=60, max_retries=1)
    call = Call(store, uid, selection,
                f'{uid}:{selection["funding"]}:{selection["profile"]}:{revision}', room, task)
    token = current_call.set(call)
    try:
        yield cfg
    finally:
        call.release()
        cfg.api_key = ''
        current_call.reset(token)


def usage(store, uid):
    rows = store.all('SELECT source,status,usage,started,ended,model,profile,room_id,task_id '
                     'FROM calls WHERE user_id=? AND day=? ORDER BY started DESC', (uid, day_key()))
    total = store.one("SELECT count(*) AS n FROM calls WHERE day=? AND source='site'", (day_key(),))['n']
    personal = sum(r['source'] == 'site' for r in rows)
    import json
    for row in rows:
        row['usage'] = json.loads(row['usage']) if row['usage'] else None
    return dict(day=day_key(), timezone='Asia/Singapore', site_remaining=max(0, min(20-personal, 200-total)),
                per_user_limit=20, site_limit=200, calls=rows, cost_usd=None)

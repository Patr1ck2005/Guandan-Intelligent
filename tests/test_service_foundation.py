import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from guandan.service.storage import Store
from guandan.service import accounts
from guandan.service.vault import Vault
from guandan.service.billing import Call, QuotaError, validate_selection, funded_call
from guandan.service.jobs import Jobs, BusyError


@pytest.fixture
def foundation(tmp_path):
    store = Store(tmp_path / 'app.sqlite')
    Vault.initialize(tmp_path / 'master.key')
    vault = Vault(tmp_path / 'master.key')
    user = accounts.redeem(store, accounts.invite(store), 'player', 'a-long-test-password')
    return store, vault, user


def test_invite_one_use_and_session_revocation(foundation):
    store, _, user = foundation
    token = accounts.invite(store)
    accounts.redeem(store, token, 'second', 'another-password')
    with pytest.raises(ValueError):
        accounts.redeem(store, token, 'third', 'another-password')
    assert accounts.load_user(store, user.get_id())
    accounts.update_account(store, user.id, password='replacement-password')
    assert accounts.load_user(store, user.get_id()) is None
    assert accounts.authenticate(store, user.name, 'a-long-test-password') is None
    assert accounts.authenticate(store, user.name, 'replacement-password')


def test_encrypted_keys_are_owner_bound_and_never_in_public_config(foundation):
    store, vault, user = foundation
    vault.put(store, user.id, 'bai', 'test-personal-secret-1234')
    row = store.one('SELECT * FROM credentials')
    assert 'test-personal-secret' not in json.dumps(row)
    assert vault.get(store, user.id, 'bai')[0] == 'test-personal-secret-1234'
    with pytest.raises(ValueError):
        vault.get(store, 'other-user', 'bai')
    selected = dict(profile='bai', model='deepseek-v4.1-flash', funding='personal')
    with funded_call(store, vault, user.id, selected) as cfg:
        assert cfg.api_key == 'test-personal-secret-1234'
        assert cfg.api_key not in json.dumps(cfg.public())
    vault.revoke(store, user.id, 'bai')
    with pytest.raises(ValueError):
        with funded_call(store, vault, user.id, selected):
            pass


def test_quota_is_atomic_and_failed_sent_calls_count(foundation):
    store, _, user = foundation
    selected = dict(profile='bai', model='deepseek-v4.1-flash', funding='site')
    from guandan.ai.llm.config import LLMConfig
    Config=lambda:LLMConfig(provider='bai',api_key='test-only')
    def send(_):
        call = Call(store, user.id, selected, 'ns')
        try:
            call.begin(Config())
            call.finish(None, 'timeout')
            return True
        except QuotaError:
            return False
    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(send, range(40))) == 20
    assert store.one('SELECT count(*) n FROM calls')['n'] == 20
    assert store.one("SELECT count(*) n FROM calls WHERE status='failed'")['n'] == 20


def test_address_injection_and_implicit_funding_rejected(foundation):
    store, _, _ = foundation
    for selection in (
        dict(profile='bai', model='deepseek-v4.1-flash'),
        dict(profile='bai', model='deepseek-v4.1-flash', funding='site', api_base_url='https://attacker'),
        dict(profile='bai', model='unapproved', funding='site')):
        with pytest.raises(ValueError):
            validate_selection(store, selection)


def test_cache_namespace_isolated_by_user_and_replacement(foundation):
    from guandan.ai.llm.cache import LLMResponseCache
    store, vault, user = foundation
    selected = dict(profile='bai', model='deepseek-v4.1-flash', funding='personal')
    keys = []
    for uid in (user.id, 'second', user.id):
        vault.put(store, uid, 'bai', 'same-secret-key')
        with funded_call(store, vault, uid, selected) as cfg:
            keys.append(LLMResponseCache.request_key(cfg, ['same-prompt']))
    assert len(set(keys)) == 3
    assert store.one('SELECT count(*) n FROM calls')['n'] == 0


def test_task_ownership_limits_and_cancellation(foundation):
    store, _, user = foundation
    jobs = Jobs(store, capacity=3)
    entered, release = threading.Event(), threading.Event()
    committed = []
    def work(tid):
        entered.set()
        release.wait(3)
        return {'answer': 'done'}
    try:
        tid = jobs.submit(user.id, 'llm', work, callback=lambda result, tid: committed.append(result))
        assert entered.wait(1)
        with pytest.raises(BusyError):
            jobs.submit(user.id, 'llm', work)
        assert jobs.get('stranger', tid) is None
        assert not jobs.cancel('stranger', tid)
        assert jobs.cancel(user.id, tid)
        release.set()
    finally:
        release.set()
        jobs.close()
    assert not committed
    assert jobs.get(user.id, tid)['status'] == 'cancelled'


def test_site_quota_is_global_across_owners(foundation):
    from guandan.service.billing import day_key
    store,_,user=foundation
    with store.connect(write=True) as db:
        for n in range(199):
            db.execute('INSERT INTO calls(id,user_id,day,source,profile,model,status,started) VALUES (?,?,?,?,?,?,?,?)',
                       (str(n),'other-owner',day_key(),'site','bai','deepseek-v4.1-flash','failed',0))
    from guandan.ai.llm.config import LLMConfig
    Config=lambda:LLMConfig(provider='bai',api_key='test-only')
    selection=dict(profile='bai',model=Config().model,funding='site')
    def attempt(_):
        try: Call(store,user.id,selection,'ns').begin(Config());return 1
        except QuotaError:return 0
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(attempt,range(8)))==1


def test_cpu_worker_recycles_between_tasks(foundation):
    store,_,_=foundation
    jobs=Jobs(store,cpu_max_tasks=2)
    try:
        first=jobs.process(os.getpid)
        assert jobs.process(os.getpid)==first
        assert jobs.process(os.getpid)!=first
    finally:jobs.close()

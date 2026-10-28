"""Bounded work queues: one CPU process, two LLM calls, one LLM task per user."""
import json
import multiprocessing
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from .storage import dumps
from .scheduler import CPUQueue, current_job, WorkCancelled, MaintenanceYield,FairSlots


class BusyError(ValueError):
    pass


class Jobs:
    def __init__(self, store, capacity=32, cpu_max_tasks=128, resources=None):
        self.resources=resources
        self.store, self.capacity = store, capacity
        self.cpu_max_tasks = cpu_max_tasks
        self.lock = threading.RLock()
        self.pending = {}
        self.orchestrators = ThreadPoolExecutor(capacity, thread_name_prefix='job')
        self.llm_slots = FairSlots(2)
        self.priorities = {}
        self.cpu_queue = CPUQueue(self._execute_work, capacity)
        self.pool = None
        self.process_lock = threading.Lock()
        self.closed = False
        self.last_cleanup = 0
        store.interrupt_pending()

    def submit(self, owner, kind, function, *, room=None, revision=None, callback=None,
               priority=1, commit_lock=None, metadata=None):
        if kind not in ('cpu', 'llm'):
            raise ValueError('Unknown task kind')
        with self.lock:
            account=self.store.one('SELECT active FROM users WHERE id=?',(owner,))
            if account is not None and not account['active']:
                raise BusyError('账号已停用')
            if self.pending:
                # A completed response is already observable before its worker
                # finishes diagnostics. It must immediately admit a follow-up.
                # Cancelled workers remain reserved until actual I/O has ended.
                marks=','.join('?' for _ in self.pending)
                finished=self.store.all("SELECT id FROM tasks WHERE id IN ("+marks+
                    ") AND status IN ('complete','failed')",tuple(self.pending))
                for row in finished:
                    self.pending.pop(row['id'],None)
                    self.priorities.pop(row['id'],None)
            if time.time()-self.last_cleanup>300:
                self.expire()
                self.last_cleanup=time.time()
            if self.closed or len(self.pending) >= self.capacity:
                raise BusyError('计算队列已满，请稍后重试')
            owned = [v for v in self.pending.values() if v[0] == owner]
            if kind == 'llm' and any(v[1] == 'llm' for v in owned):
                raise BusyError('你已有一个模型任务在等待或运行')
            if len(owned) >= 4:
                raise BusyError('你的等待任务已达上限')
            tid = uuid.uuid4().hex
            from .configuration import task_metadata
            details=task_metadata('unspecified') if metadata is None else dict(metadata)
            from .diagnostics import request_context
            if request_context.get():
                details['request_id']=request_context.get()
            with self.store.connect(write=True) as db:
                db.execute('INSERT INTO tasks(id,owner,room_id,revision,kind,status,created,metadata) VALUES (?,?,?,?,?,?,?,?)',
                           (tid, owner, room, revision, kind, 'queued', time.time(),dumps(details)))
            self.pending[tid] = (owner, kind)
            self.priorities[tid] = priority
            self.orchestrators.submit(self._run, tid, function, callback, commit_lock or threading.RLock())
            return tid

    def _run(self, tid, function, callback, commit_lock):
        context = current_job.set((self, tid))
        from ..runtime import current_resources
        resource_token=current_resources.set(self.resources)
        from .diagnostics import private_runtime,emit
        privacy_token=private_runtime.set(True)
        try:
            with self.store.connect(write=True) as db:
                updated = db.execute("UPDATE tasks SET status='running',started=? WHERE id=? AND status='queued'",
                                     (time.time(), tid)).rowcount
            if not updated:
                return
            try:
                result = function(tid)
                # Cancellation never commits a computed move or answer.
                # Lock the domain before the DB transaction: callers must never
                # wait for a domain lock while holding SQLite's write lock.
                commit_started=time.monotonic()
                with commit_lock, self.store.connect(write=True) as db:
                    status = db.execute('SELECT status FROM tasks WHERE id=?',(tid,)).fetchone()['status']
                    if status != 'running':
                        return
                    if callback:
                        result = callback(result, tid)
                    db.execute("UPDATE tasks SET status='complete',ended=?,result=?,commit_ms=? WHERE id=? AND status='running'",
                               (time.time(), dumps(result),(time.monotonic()-commit_started)*1000, tid))
            except Exception as exc:
                # Exception strings may contain URLs/headers/credentials. Return bounded categories only.
                category = getattr(exc, 'category', 'calculation:'+type(exc).__name__)
                if isinstance(exc,TimeoutError):
                    category='cpu_timeout'
                if isinstance(exc, ValueError):
                    category = 'invalid_request'
                with self.store.connect(write=True) as db:
                    db.execute("UPDATE tasks SET status='failed',ended=?,error=? WHERE id=? AND status='running'",
                               (time.time(), category, tid))
        finally:
            try:
                row=self.store.one('SELECT owner,room_id,revision,status,queue_ms,compute_ms,network_ms,commit_ms,metadata,error FROM tasks WHERE id=?',(tid,))
                if row:
                    metadata=json.loads(row.pop('metadata') or '{}')
                    emit('task_finished',task_id=tid,user_id=row.pop('owner'),state_revision=row.pop('revision'),
                         error_code=row.pop('error'),request_id=metadata.get('request_id'),**row)
            finally:
                # A failing diagnostics read must not retain a user's queue slot.
                private_runtime.reset(privacy_token)
                current_resources.reset(resource_token)
                current_job.reset(context)
                with self.lock:
                    self.pending.pop(tid, None)
                    self.priorities.pop(tid, None)

    def process(self, function, *args, timeout=12, task=None, idle_only=False):
        row = self.store.one('SELECT owner FROM tasks WHERE id=?',(task,)) if task else None
        owner = row['owner'] if row else 'internal'
        future = self.cpu_queue.submit(owner,self.priorities.get(task,1),task,function,args,timeout,idle_only)
        while True:
            from concurrent.futures import TimeoutError as FutureTimeout
            try:
                return future.result(timeout=.2)
            except FutureTimeout:
                if future.done():
                    raise
                if task and not self.is_running(task):
                    future.cancel()
                    raise WorkCancelled()

    def is_running(self, tid):
        row = self.store.one('SELECT status FROM tasks WHERE id=?',(tid,))
        return bool(row and row['status']=='running')

    def _execute_work(self, work):
        if work.task and not self.is_running(work.task):
            raise WorkCancelled()
        if work.task:
            with self.store.connect(write=True) as db:
                db.execute('UPDATE tasks SET queue_ms=queue_ms+? WHERE id=?',
                           ((time.monotonic()-work.queued_at)*1000,work.task))
        with self.process_lock:
            started=time.monotonic()
            try:
                return self._process(work.function,*work.args,timeout=work.timeout,task=work.task,
                                     idle_only=work.idle_only)
            finally:
                if work.task:
                    with self.store.connect(write=True) as db:
                        db.execute('UPDATE tasks SET compute_ms=compute_ms+? WHERE id=?',
                                   ((time.monotonic()-started)*1000,work.task))

    def _process(self, function, *args, timeout=12, task=None, idle_only=False):
        # Only called from the serial CPU dispatch executor. A timed-out process
        # is terminated before its replacement, so CPU work never accumulates.
        if self.pool is None:
            # Desktop-sized algorithm caches accumulate across unrelated tables.
            # Recycle only between tasks, without changing scoring or killing an active decision.
            from .diagnostics import cpu_initialize
            self.pool = multiprocessing.get_context('spawn').Pool(1,maxtasksperchild=self.cpu_max_tasks,initializer=cpu_initialize)
        try:
            result=self.pool.apply_async(function,args)
            deadline=time.monotonic()+timeout
            while True:
                try:
                    return result.get(timeout=min(.5,max(.001,deadline-time.monotonic())))
                except multiprocessing.TimeoutError:
                    if idle_only and self.cpu_queue.active_tables:
                        raise MaintenanceYield()
                    row=self.store.one('SELECT status FROM tasks WHERE id=?',(task,)) if task else None
                    if time.monotonic()>=deadline or (task and (not row or row['status']!='running')):
                        raise
        except (multiprocessing.TimeoutError, EOFError, BrokenPipeError, MaintenanceYield) as exc:
            self.pool.terminate()
            self.pool.join()
            self.pool = None
            if isinstance(exc,MaintenanceYield):
                raise
            raise TimeoutError('CPU work exceeded its deadline') from None

    def get(self, owner, tid):
        row = self.store.one('SELECT * FROM tasks WHERE id=? AND owner=?', (tid, owner))
        if row:
            row['result'] = json.loads(row['result']) if row['result'] else None
            row['queued_ms'] = round(row['queue_ms']+1000 * ((row['started'] or row['ended'] or time.time()) - row['created']))
        return row

    def cancel(self, owner, tid):
        with self.lock, self.store.connect(write=True) as db:
            row = db.execute('SELECT * FROM tasks WHERE id=? AND owner=?', (tid, owner)).fetchone()
            if not row:
                return False
            db.execute("UPDATE tasks SET status='cancelled',ended=? WHERE id=? AND status IN ('queued','running')",
                       (time.time(), tid))
            return True

    def expire(self,now=None):
        """Expire bulky results only; ownership, receipts and billing remain."""
        with self.store.connect(write=True) as db:
            db.execute("UPDATE tasks SET result=NULL,result_expired=1 WHERE ended<? AND result IS NOT NULL "
                       "AND status IN ('complete','failed','cancelled','interrupted')",((now or time.time())-86400,))

    def close(self):
        if self.closed:
            return
        self.closed = True
        with self.store.connect(write=True) as db:
            for tid in list(self.pending):
                db.execute("UPDATE tasks SET status='interrupted',ended=? WHERE id=? AND status IN ('queued','running')",(time.time(),tid))
        self.cpu_queue.close()
        self.orchestrators.shutdown(wait=True, cancel_futures=True)
        if self.pool:
            self.pool.terminate()
            self.pool.join()

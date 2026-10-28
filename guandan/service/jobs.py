"""Bounded work queues: one CPU process, two LLM calls, one LLM task per user."""
import json
import multiprocessing
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from .storage import dumps


class BusyError(ValueError):
    pass


class Jobs:
    def __init__(self, store, capacity=32, cpu_max_tasks=128):
        self.store, self.capacity = store, capacity
        self.cpu_max_tasks = cpu_max_tasks
        self.lock = threading.RLock()
        self.pending = {}
        self.cpu = ThreadPoolExecutor(1, thread_name_prefix='cpu-dispatch')
        self.llm = ThreadPoolExecutor(2, thread_name_prefix='llm')
        self.pool = None
        self.process_lock = threading.Lock()
        self.closed = False
        store.interrupt_pending()

    def submit(self, owner, kind, function, *, room=None, revision=None, callback=None):
        if kind not in ('cpu', 'llm'):
            raise ValueError('Unknown task kind')
        with self.lock:
            if self.closed or len(self.pending) >= self.capacity:
                raise BusyError('计算队列已满，请稍后重试')
            owned = [v for v in self.pending.values() if v[0] == owner]
            if kind == 'llm' and any(v[1] == 'llm' for v in owned):
                raise BusyError('你已有一个模型任务在等待或运行')
            if len(owned) >= 4:
                raise BusyError('你的等待任务已达上限')
            tid = uuid.uuid4().hex
            with self.store.connect(write=True) as db:
                db.execute('INSERT INTO tasks(id,owner,room_id,revision,kind,status,created) VALUES (?,?,?,?,?,?,?)',
                           (tid, owner, room, revision, kind, 'queued', time.time()))
            self.pending[tid] = (owner, kind)
            (self.llm if kind == 'llm' else self.cpu).submit(self._run, tid, function, callback)
            return tid

    def _run(self, tid, function, callback):
        try:
            with self.store.connect(write=True) as db:
                updated = db.execute("UPDATE tasks SET status='running',started=? WHERE id=? AND status='queued'",
                                     (time.time(), tid)).rowcount
            if not updated:
                return
            try:
                result = function(tid)
                # Cancellation never commits a computed move or answer.
                status = self.store.one('SELECT status FROM tasks WHERE id=?', (tid,))['status']
                if status != 'running':
                    return
                if callback:
                    result = callback(result, tid)
                with self.store.connect(write=True) as db:
                    db.execute("UPDATE tasks SET status='complete',ended=?,result=? WHERE id=? AND status='running'",
                               (time.time(), dumps(result), tid))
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
            with self.lock:
                self.pending.pop(tid, None)

    def process(self, function, *args, timeout=12, task=None):
        with self.process_lock:
            return self._process(function, *args, timeout=timeout, task=task)

    def _process(self, function, *args, timeout=12, task=None):
        # Only called from the serial CPU dispatch executor. A timed-out process
        # is terminated before its replacement, so CPU work never accumulates.
        if self.pool is None:
            # Desktop-sized algorithm caches accumulate across unrelated tables.
            # Recycle only between tasks, without changing scoring or killing an active decision.
            self.pool = multiprocessing.get_context('spawn').Pool(1,maxtasksperchild=self.cpu_max_tasks)
        try:
            result=self.pool.apply_async(function,args)
            deadline=time.monotonic()+timeout
            while True:
                try:
                    return result.get(timeout=min(.5,max(.001,deadline-time.monotonic())))
                except multiprocessing.TimeoutError:
                    row=self.store.one('SELECT status FROM tasks WHERE id=?',(task,)) if task else None
                    if time.monotonic()>=deadline or (task and (not row or row['status']!='running')):
                        raise
        except (multiprocessing.TimeoutError, EOFError, BrokenPipeError):
            self.pool.terminate()
            self.pool.join()
            self.pool = None
            raise TimeoutError('CPU work exceeded its deadline') from None

    def get(self, owner, tid):
        row = self.store.one('SELECT * FROM tasks WHERE id=? AND owner=?', (tid, owner))
        if row:
            row['result'] = json.loads(row['result']) if row['result'] else None
            row['queued_ms'] = round(1000 * ((row['started'] or time.time()) - row['created']))
        return row

    def cancel(self, owner, tid):
        with self.lock, self.store.connect(write=True) as db:
            row = db.execute('SELECT * FROM tasks WHERE id=? AND owner=?', (tid, owner)).fetchone()
            if not row:
                return False
            db.execute("UPDATE tasks SET status='cancelled',ended=? WHERE id=? AND status IN ('queued','running')",
                       (time.time(), tid))
            return True

    def close(self):
        self.closed = True
        self.cpu.shutdown(wait=True, cancel_futures=True)
        self.llm.shutdown(wait=True, cancel_futures=True)
        if self.pool:
            self.pool.terminate()
            self.pool.join()

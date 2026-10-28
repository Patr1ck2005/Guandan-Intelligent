"""Bounded CPU execution, distinct from logical job orchestration."""
from concurrent.futures import Future
from collections import defaultdict, deque
from contextvars import ContextVar
from dataclasses import dataclass
import threading
import time

current_job = ContextVar('service_job', default=None)


class WorkCancelled(Exception):
    category = 'cancelled'


class MaintenanceYield(Exception):
    """Retry an uncommitted pure CPU unit after tables become idle."""


class FairSlots:
    """Priority/FIFO admission for actual HTTP calls; one task per owner upstream."""
    def __init__(self,capacity=2):
        self.capacity=capacity
        self.active=0
        self.waiting=[]
        self.sequence=0
        self.condition=threading.Condition()

    def acquire(self,priority,running):
        with self.condition:
            self.sequence+=1
            ticket=(priority,self.sequence)
            self.waiting.append(ticket)
            try:
                while True:
                    if not running():raise WorkCancelled()
                    if self.active<self.capacity and ticket==min(self.waiting):
                        self.active+=1
                        return
                    self.condition.wait(.2)
            finally:
                self.waiting.remove(ticket)
                self.condition.notify_all()

    def release(self):
        with self.condition:
            if self.active<=0:raise RuntimeError('HTTP admission released twice')
            self.active-=1
            self.condition.notify_all()


@dataclass
class Work:
    owner: str
    priority: int
    task: str | None
    function: object
    args: tuple
    timeout: float
    future: Future
    idle_only: bool = False
    queued_at: float = 0


class CPUQueue:
    """One execution thread; round robin owners within each priority class.

    Logical jobs wait on Futures, so a multi-decision evaluation releases the
    CPU between decisions. Priority is table=0, interactive=1, batch=2.
    """
    def __init__(self, execute, capacity=32):
        self.execute = execute
        self.capacity = capacity
        self.condition = threading.Condition()
        self.queues = defaultdict(lambda: defaultdict(deque))
        self.owners = defaultdict(deque)
        self.closed = False
        self.active_tables = False
        self.thread = threading.Thread(target=self._run, name='cpu-execution', daemon=True)
        self.thread.start()

    def submit(self, owner, priority, task, function, args, timeout, idle_only=False):
        future = Future()
        with self.condition:
            if self.closed:
                raise WorkCancelled()
            count = sum(len(q) for groups in self.queues.values() for q in groups.values())
            if count >= self.capacity:
                raise RuntimeError('CPU queue full')
            if not self.queues[priority][owner]:
                self.owners[priority].append(owner)
            self.queues[priority][owner].append(Work(owner,priority,task,function,args,timeout,future,idle_only,time.monotonic()))
            self.condition.notify_all()
        return future

    def set_active_tables(self, active):
        with self.condition:
            self.active_tables = active
            self.condition.notify_all()

    def _next(self):
        for priority in sorted(self.owners):
            ring = self.owners[priority]
            for _ in range(len(ring)):
                owner = ring.popleft()
                queue = self.queues[priority][owner]
                work = queue[0]
                if work.idle_only and self.active_tables:
                    ring.append(owner)
                    continue
                queue.popleft()
                if queue:
                    ring.append(owner)
                else:
                    del self.queues[priority][owner]
                return work

    def _run(self):
        while True:
            with self.condition:
                work = self._next()
                while work is None and not self.closed:
                    self.condition.wait()
                    work = self._next()
                if self.closed:
                    return
            if not work.future.running() and not work.future.set_running_or_notify_cancel():
                continue
            try:
                result = self.execute(work)
                work.future.set_result(result)
            except MaintenanceYield:
                with self.condition:
                    if not self.queues[work.priority][work.owner]:
                        self.owners[work.priority].append(work.owner)
                    self.queues[work.priority][work.owner].append(work)
            except BaseException as exc:
                work.future.set_exception(exc)

    def close(self):
        with self.condition:
            self.closed = True
            for groups in self.queues.values():
                for queue in groups.values():
                    for work in queue:
                        work.future.cancel()
            self.queues.clear()
            self.owners.clear()
            self.condition.notify_all()
        self.thread.join(15)

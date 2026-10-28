"""Small single-process sliding-window limiter with bounded memory."""
import threading
import time
from collections import deque


class Limiter:
    def __init__(self):
        self.items = {}
        self.lock = threading.Lock()

    def allow(self, key, limit, seconds):
        now = time.monotonic()
        with self.lock:
            if len(self.items) > 4096:
                self.items = {k: v for k, v in self.items.items() if v and now-v[-1] < 3600}
                if len(self.items) > 4096:
                    return False
            queue = self.items.setdefault(key, deque())
            while queue and queue[0] <= now-seconds:
                queue.popleft()
            if len(queue) >= limit:
                return False
            queue.append(now)
            return True

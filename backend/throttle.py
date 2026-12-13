"""Bounded one-minute quotas for a single MVP API process."""

from collections import OrderedDict
from threading import Lock
from time import monotonic

from backend.errors import Problem


class Limiter:
    def __init__(self):
        self.clock = monotonic
        self.lock = Lock()
        self.windows = OrderedDict()

    def check(self, kind: str, value: str, limit: int):
        key = (kind, value)
        with self.lock:
            now = self.clock()
            end, count = self.windows.get(key, (now + 60, 0))
            if now >= end:
                end, count = now + 60, 0
            if count >= limit:
                raise Problem(429, "rate_limited")
            self.windows[key] = (end, count + 1)
            self.windows.move_to_end(key)
            if len(self.windows) > 10000:
                self.windows.popitem(last=False)

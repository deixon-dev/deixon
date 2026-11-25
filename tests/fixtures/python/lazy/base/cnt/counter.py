"""Lazy-check fixture (base): a worker thread and the caller bump one counter. Both hold the lock. Read statically only."""
import threading
import time


class Counter:
    def __init__(self):
        self.lock = threading.Lock()
        self.count = 0
        self._worker = threading.Thread(target=self._work)

    def _work(self):
        with self.lock:
            v = self.count
            time.sleep(0)
            self.count = v + 1

    def bump(self):
        with self.lock:
            v = self.count
            time.sleep(0)
            self.count = v + 1

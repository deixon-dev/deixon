"""lock-order-cycle with a try-lock: a cycle that needs a non-blocking acquisition cannot deadlock."""

import threading


class Pipe(object):
    def __init__(self):
        self._outer_lock = threading.Lock()
        self._inner_lock = threading.Lock()
        self._side_lock = threading.Lock()
        self.queue = []

    def good_try_queue(self):
        # outer -> inner, but inner is only tried: this edge never blocks
        with self._outer_lock:
            if self._inner_lock.acquire(False):
                try:
                    self.queue.append(1)
                finally:
                    self._inner_lock.release()

    def good_write(self):
        # inner -> outer, blocking
        with self._inner_lock:
            with self._outer_lock:
                self.queue.pop()

    def good_try_keyword(self):
        # outer -> side, tried with blocking=False
        with self._outer_lock:
            if self._side_lock.acquire(blocking=False):
                self.queue.append(2)
                self._side_lock.release()

    def good_side(self):
        # side -> outer, blocking
        with self._side_lock:
            self._take_outer()

    def _take_outer(self):
        with self._outer_lock:
            self.queue.append(3)

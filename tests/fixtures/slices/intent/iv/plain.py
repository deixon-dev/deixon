"""Caller-only races on classes with and without thread-safety intent, and a cross-context race on a
class with none."""

import threading


class Counter(object):
    """Counts things. Not thread-safe."""

    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = max(self.n, 0) + 1

    def reset(self):
        self.n = 0


class Claimed(object):
    """A registry that is safe to use from multiple threads."""

    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = max(self.n, 0) + 1

    def reset(self):
        self.n = 0


class Locked(object):
    def __init__(self):
        self._lock = threading.Lock()
        self.n = 0

    def bump(self):
        self.n = max(self.n, 0) + 1

    def reset(self):
        with self._lock:
            self.n = 0


class Box(object):
    def __init__(self):
        self.items = []

    def add(self, x):
        self.items.append(x)

    def drain(self):
        while self.items:
            self.items.pop()

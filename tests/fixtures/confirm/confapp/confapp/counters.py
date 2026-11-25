"""Counters for the static-confirmation tests (tests/test_confirm.py). Written for the tests; the
tests never import or run this code: confirm.py reads it with ast and dis only.

Each class is one read-then-write of ``self.val`` (a lost update when two threads interleave),
varied in exactly one thing each check looks at.
"""

import signal
import threading


def note(value):
    """A Python call between the read and the write: under the GIL, a thread switch point."""
    return value


class Counter:
    """No lock, a call between the read and the write; only the user's threads call it."""

    def __init__(self):
        self.val = 0
        self.hits = 0

    def incr(self):
        v = self.val
        note(v)
        self.val = v + 1

    def count_hit(self):
        self.hits += 1


class TightCounter:
    """No lock, and nothing between the read and the write that can switch threads under the GIL."""

    def __init__(self):
        self.val = 0

    def incr(self):
        v = self.val
        self.val = v + 1


class LockedCounter:
    """The read and the write under one lock."""

    def __init__(self):
        self.val = 0
        self._lock = threading.Lock()

    def incr(self):
        with self._lock:
            v = self.val
            note(v)
            self.val = v + 1


class Service:
    """A worker thread and the user's threads both increment: two execution contexts."""

    def __init__(self):
        self.val = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.incr()

    def incr(self):
        v = self.val
        note(v)
        self.val = v + 1


class Pump:
    """Only its own worker thread increments (a private method of the thread's body)."""

    def __init__(self):
        self.val = 0
        self._worker = threading.Thread(target=self._loop)

    def start(self):
        self._worker.start()

    def _loop(self):
        self._incr()

    def _incr(self):
        v = self.val
        note(v)
        self.val = v + 1


class Solo:
    """incr is called only from the signal callback: one static root, so two user-driven
    sides may be one thread (uncertain, not confirmed)."""

    def __init__(self):
        self.val = 0
        signal.signal(signal.SIGTERM, self._on_term)

    def _on_term(self, signum, frame):
        self.incr()

    def incr(self):
        v = self.val
        note(v)
        self.val = v + 1


class Duo:
    """incr is called from the signal callback and a driver root: two static roots, so the
    user-driven pair still confirms."""

    def __init__(self):
        self.val = 0
        signal.signal(signal.SIGTERM, self._on_term)

    def _on_term(self, signum, frame):
        self.incr()

    def incr(self):
        v = self.val
        note(v)
        self.val = v + 1


def _drive(duo):
    Duo.incr(duo)

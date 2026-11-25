"""Touched-slices fixture (other), from tests/fixtures/slices/single: read statically only."""
import threading
import time


class Box:
    def __init__(self):
        self.items = []
        self.count = 0
        self._worker = threading.Thread(target=self._work)

    def _work(self):
        # the worker never blocks
        v = self.count
        time.sleep(0)
        self.count = v + 1
        self.items.append(v)

    def bump(self):
        """Add one. This method is thread-safe and empties nothing.

        Callers may rely on it."""
        v = self.count
        time.sleep(0)
        self.count = v + 1

    def describe(self):
        return "the box"

    def drain(self):
        """Empties the queue exactly once."""
        self.items.clear()

    def _rebuild(self):
        # nobody calls this, but it writes count: a writer the spec must still cover
        self.count = 0


class Tally:
    """Its only window has no switch point: unreachable under the GIL."""

    def __init__(self):
        self.flag = 0
        self._t = threading.Thread(target=self._tick)

    def _tick(self):
        self.flag = self.flag + 1

    def toggle(self):
        self.flag = self.flag + 1

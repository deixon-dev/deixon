"""Code for tests/test_confirm_fixes.py. Written for the tests; the tests never import or run it:
confirm.py reads it with ast and dis only.

``Gate.offer`` is a check-then-act whose early-return arm writes the checked state (as a client's
``_call`` does: ``async_object.set_exception(...); return False``): the pause window starts at the check,
not at that write. ``Pool.stop`` pops a worker on the line before the ``worker.join()`` its step is
anchored at (a pool's ``stop``).
"""

import threading


class Gate:
    """A worker thread closes the gate; the user's threads offer items."""

    def __init__(self):
        self.state = "open"
        self.queue = []
        self._worker = threading.Thread(target=self._close)

    def start(self):
        self._worker.start()

    def _close(self):
        self.state = "closed"

    def _reject(self):
        self.state = "rejected"

    def offer(self, item):
        if self.state == "closed":
            self._reject()
            return False
        self.queue.append(item)
        return True


class Pool:
    """The user's thread stops the pool; a ticker thread beats, or grows the pool."""

    def __init__(self):
        self.running = True
        self.beats = 0
        self.workers = []
        self._ticker = threading.Thread(target=self._tick)

    def start(self):
        self._ticker.start()

    def _tick(self):
        self._beat()
        self._grow()

    def _beat(self):
        self.beats += 1

    def _grow(self):
        self.workers.append(object())

    def stop(self):
        self.running = False
        worker = self.workers.pop()
        worker.join()

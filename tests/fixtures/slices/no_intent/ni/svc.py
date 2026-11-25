"""Fixture for tests/test_ranking_no_intent.py. Never imported or run by the tests: read statically only.

- ``Plain.x`` is written by two caller-context functions and the class shows no
  thread-safety intent: a NO_INTENT-demoted caller-caller candidate, demoted x0.5
  (x0.25 before).
- ``Guarded.y`` is written under a lock by one function and plainly by another: the
  class shows intent (the lock), so no demotion and no lift.
- ``Worker.z`` is written by a thread the class starts and by a caller-context
  function: a cross-context candidate, never lifted.
"""
import threading


class Plain:
    def __init__(self):
        self.x = 0

    def set_a(self):
        self.x = 1

    def set_b(self):
        self.x = 2


class Guarded:
    def __init__(self):
        self._lock = threading.Lock()
        self.y = 0

    def set_locked(self):
        with self._lock:
            self.y = 1

    def set_plain(self):
        self.y = 2


class Worker:
    def __init__(self):
        self.z = 0
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run)
        self._thread.start()

    def _run(self):
        self.z = 1

    def reset(self):
        self.z = 0

"""A one-shot flag on a real ``threading.Condition``: the shape of a client library's ``AsyncResult``.

The ``with self._condition:`` lines carry step markers. On Python 3.14 a ``with`` line
yields a second line event when its block exits, with the lock still held.
"""

import threading


class Flag:
    def __init__(self):
        self._condition = threading.Condition()
        self.value = None
        self.is_set = False

    def set(self, value):
        with self._condition:  # @step set
            self.value = value
            self.is_set = True
            self._condition.notify_all()

    def wait(self, timeout=2.0):
        with self._condition:  # @step wait
            if not self.is_set:
                self._condition.wait(timeout)
            return self.value


class Lock:
    """Several methods share fragments, as a client library's ``Lock`` does: ``self.node = None`` and
    ``self._reset()`` appear first in ``__init__``, then again in ``_inner_release``."""

    def __init__(self):
        self.node = None
        self.is_acquired = False
        self._reset()

    def _reset(self):
        self.node = None

    def acquire(self):
        self.is_acquired = True
        self.node = "lock-0001"

    def _inner_release(self):
        if not self.is_acquired:
            return False
        self.node = None
        self.is_acquired = False
        self._reset()
        return True

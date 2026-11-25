"""A lost wakeup, in the shape of a client library's earlier AsyncResult (written for the tests)."""
import threading


class Result:
    def __init__(self, fixed=False):
        self._cond = threading.Condition()
        self._ready = False
        self._fixed = fixed

    def set(self):
        with self._cond:
            self._ready = True
            if self._fixed != "broken":     # broken: never notifies, so wait() hangs in every order
                self._cond.notify_all()

    def wait(self):
        with self._cond:
            if not (self._fixed is True and self._ready):
                self._cond.wait()
        return self._ready

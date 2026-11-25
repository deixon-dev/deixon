"""A lost wakeup in the shape of a client library's earlier AsyncResult.wait() (written for the tests):
wait() calls Condition.wait without first checking whether the value is already set."""
import threading


class Result:
    def __init__(self):
        self._cond = threading.Condition()
        self._ready = False

    def set(self):
        with self._cond:
            self._ready = True
            self._cond.notify_all()

    def wait(self):
        with self._cond:
            self._cond.wait()
        return self._ready

"""wait-without-predicate-loop: positives and negatives."""

import threading


def make_condition():
    return threading.Condition()


class Result(object):
    def __init__(self, condition_factory):
        self._cond = condition_factory()
        self._ready = False

    def bad_factory_wait(self, timeout=None):
        with self._cond:
            if not self._ready:
                self._cond.wait(timeout)
        return self._ready

    def good_factory_wait(self, timeout=None):
        with self._cond:
            while not self._ready:
                self._cond.wait(timeout)
        return self._ready


class Handler(object):
    def async_result(self):
        return Result(threading.Condition)


class Direct(object):
    def __init__(self):
        self.cond = threading.Condition()
        self.made = make_condition()
        self.event = threading.Event()
        self.lock = threading.RLock()
        self.items = []

    def bad_plain_wait(self):
        with self.cond:
            self.cond.wait()
            return self.items.pop()

    def bad_helper_made_wait(self):
        with self.made:
            if not self.items:
                self.made.wait(1.0)

    def good_while_wait(self):
        with self.cond:
            while not self.items:
                self.cond.wait()
            return self.items.pop()

    def good_wait_for(self):
        with self.cond:
            self.cond.wait_for(lambda: self.items)
            return self.items.pop()

    def good_event_wait(self):
        self.event.wait()

    def good_not_a_condition(self, thing):
        thing.wait()


def bad_local_wait():
    cond = threading.Condition()
    with cond:
        cond.wait(0.1)

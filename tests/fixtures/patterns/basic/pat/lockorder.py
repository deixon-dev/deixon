"""lock-order-cycle: positives and negatives."""

import threading


class Bank(object):
    def __init__(self):
        self._accounts_lock = threading.Lock()
        self._audit_lock = threading.Lock()
        self.log = []

    def bad_transfer(self):
        with self._accounts_lock:
            with self._audit_lock:
                self.log.append("t")

    def bad_audit(self):
        with self._audit_lock:
            self._touch_accounts()

    def _touch_accounts(self):
        with self._accounts_lock:
            self.log.append("a")


class Ordered(object):
    def __init__(self):
        self._first_lock = threading.Lock()
        self._second_lock = threading.Lock()
        self.log = []

    def good_one(self):
        with self._first_lock:
            with self._second_lock:
                self.log.append(1)

    def good_two(self):
        self._first_lock.acquire()
        try:
            self._inner()
        finally:
            self._first_lock.release()

    def _inner(self):
        with self._second_lock:
            self.log.append(2)

    def good_reentrant(self):
        with self._first_lock:
            with self._first_lock:
                self.log.append(3)

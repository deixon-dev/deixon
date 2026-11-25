"""A tiny vault (atomicity-drift-py: the lock is released between check and write)."""

import threading

MAX = 2


class Vault:
    def __init__(self):
        self.bal = 0
        self.open = True
        self._lock = threading.Lock()

    def deposit(self):
        if self.bal < MAX:
            self.bal += 1

    def withdraw(self):
        with self._lock:
            n = self.bal
        self._audit(n)
        if self.bal > 0:
            self.bal = n - 1

    def query(self):
        if self.open:
            return self.bal

    def _audit(self, n):
        pass

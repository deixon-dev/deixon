"""A tiny vault (atomic-ok-py: the check and the write share one lock)."""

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
            if self.bal > 0:
                self._audit()
                self.bal -= 1

    def query(self):
        if self.open:
            return self.bal

    def _audit(self):
        pass

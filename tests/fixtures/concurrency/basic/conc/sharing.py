import threading


class Res:
    """Only the caller context touches it: ``take`` reads then writes ``held``; ``note`` only
    writes; ``bump`` reads then writes under a lock."""

    def __init__(self):
        self.held = False
        self._lock = threading.Lock()
        self.last = None
        self.safe = 0

    def take(self):
        if self.held:
            return False
        self.held = True
        return True

    def note(self, v):
        self.last = v

    def bump(self):
        with self._lock:
            self.safe = self.safe + 1

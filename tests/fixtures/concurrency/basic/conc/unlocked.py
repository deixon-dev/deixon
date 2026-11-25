import threading


class Unlocked:
    """The same without the lock: the thread writes ``count``, the caller reads it."""

    def __init__(self):
        self.count = 0

    def start(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        self.count = 5

    def peek(self):
        return self.count

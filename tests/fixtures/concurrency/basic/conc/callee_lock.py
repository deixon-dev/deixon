import threading


class Covered:
    """``_inc`` takes no lock itself, but every call site holds ``self._lock``: not a candidate."""

    def __init__(self):
        self._lock = threading.Lock()
        self.n = 0

    def start(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        with self._lock:
            self._inc()

    def add(self):
        with self._lock:
            self._inc()

    def _inc(self):
        self.n = self.n + 1

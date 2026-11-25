import threading


class Mixed:
    """As ``Covered``, plus one call site without the lock: the intersection is empty."""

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

    def add_unlocked(self):
        self._inc()

    def _inc(self):
        self.n = self.n + 1

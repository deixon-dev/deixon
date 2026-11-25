import threading


class Locked:
    """Both contexts write ``count`` under ``self._lock``: not a candidate."""

    def __init__(self):
        self._lock = threading.Lock()
        self.count = 0

    def start(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        with self._lock:
            self.count += 1

    def bump(self):
        with self._lock:
            self.count += 1

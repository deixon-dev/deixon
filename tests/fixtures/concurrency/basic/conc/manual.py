import threading


class Manual:
    """Linear acquire()/release() pairs, including try/finally."""

    def __init__(self):
        self._lock = threading.Lock()
        self.v = 0

    def start(self):
        threading.Thread(target=self._run).start()

    def _run(self):
        self._lock.acquire()
        try:
            self.v = 1
        finally:
            self._lock.release()

    def get(self):
        self._lock.acquire()
        v = self.v
        self._lock.release()
        return v + self.v

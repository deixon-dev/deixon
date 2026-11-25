"""Fixture for tests/test_slices_ranking.py. Never imported or run by the tests: read statically only.

- ``host`` and ``port`` are configuration: set only by caller-context setters (plain stores, no read
  first), read by the worker thread. A race on them is a stale read, not a lost update.
- ``mode`` is written by ``start`` AFTER the thread it starts: not configuration.
- ``timeout`` is written by ``_configure``, which ``start`` calls after the start: not configuration.
- ``retries`` is set by a plain caller-context store, but from another class (``Tuner.tune``): an
  operation on the engine, not its own configuration.
- ``status`` has one writer, on the worker thread.
- ``pending`` is a counter: six writer functions in two contexts, read-modify-write, and one write
  (``_drop``, on the worker) outside the lock the other five hold.
"""
import threading


def connect(host, port):
    return (host, port)


class Engine:
    def __init__(self):
        self._lock = threading.Lock()
        self.host = "localhost"
        self.port = 0
        self.mode = "idle"
        self.timeout = 1
        self.retries = 0
        self.status = "new"
        self.pending = 0
        self._thread = None

    # ---- configuration
    def set_host(self, host):
        self.host = host

    def set_port(self, port):
        self.port = port

    def start(self):
        self._thread = threading.Thread(target=self._run)
        self._thread.start()
        self.mode = "running"
        self._configure()

    def _configure(self):
        self.timeout = 5

    # ---- the worker thread
    def _run(self):
        while self.mode != "stopped":
            connect(self.host, self.port + self.timeout + self.retries)
            self.status = "connected"
            self._ack()
            self._nack()
            self._drop()

    def _ack(self):
        with self._lock:
            self.pending -= 1

    def _nack(self):
        with self._lock:
            self.pending -= 1

    def _drop(self):
        v = self.pending
        connect(v, 0)                 # a call between the read and the write: the GIL can switch here
        self.pending = v - 1

    # ---- caller-context writers of the counter
    def send(self):
        with self._lock:
            self.pending += 1

    def resend(self):
        with self._lock:
            self.pending += 1

    def reset(self):
        with self._lock:
            self.pending = 0

    def get_status(self):
        return self.status


class Tuner:
    def tune(self, engine: Engine):
        engine.retries = 3

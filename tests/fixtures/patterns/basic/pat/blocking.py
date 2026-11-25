"""blocking-under-lock: a blocking call made while holding a lock that another context also takes."""
import os
import queue
import select
import socket
import threading
import time


class Dispatcher:
    def __init__(self):
        self._lock = threading.Lock()
        self._queue = queue.Queue()
        self._watches = set()
        self._t = threading.Thread(target=self.bad_dispatch_loop)

    def start(self):
        self._t.start()

    def bad_dispatch_loop(self):
        while True:
            with self._lock:
                event = self._queue.get()
                self._handle(event)

    def _handle(self, event):
        self._watches.discard(event)

    def schedule(self, watch):
        with self._lock:
            self._watches.add(watch)
            self._queue.put(watch)

    def good_get_outside(self):
        event = self._queue.get()
        with self._lock:
            self._handle(event)

    def good_nowait(self):
        with self._lock:
            try:
                return self._queue.get(block=False)
            except queue.Empty:
                return None

    def good_timeout_zero(self):
        with self._lock:
            return self._queue.get(timeout=0)


class Poller:
    def __init__(self):
        self._lock = threading.RLock()
        self._snapshot = None
        self._t = threading.Thread(target=self._run)

    def start(self):
        self._t.start()

    def _run(self):
        while True:
            with self._lock:
                self._snapshot = 1
                self._pause()

    def _pause(self):
        time.sleep(1.0)

    def snapshot(self):
        with self._lock:
            return self._snapshot

    def good_sleep_zero(self):
        with self._lock:
            time.sleep(0)


class Pipeline:
    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition()
        self._shared = threading.Condition(self._lock)
        self._items = []
        self._t = threading.Thread(target=self.bad_consume)

    def start(self):
        self._t.start()

    def bad_consume(self):
        with self._lock:
            with self._cond:
                while not self._items:
                    self._cond.wait()

    def push(self, x):
        with self._lock:
            self._items.append(x)
        with self._cond:
            self._cond.notify()

    def good_same_condition(self):
        with self._cond:
            while not self._items:
                self._cond.wait()

    def good_condition_over_the_lock(self):
        with self._lock:
            while not self._items:
                self._shared.wait()


class Gate:
    def __init__(self):
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._t = threading.Thread(target=self._open)

    def start(self):
        self._t.start()

    def _open(self):
        with self._lock:
            self._ready.set()

    def bad_wait_ready(self):
        with self._lock:
            self._ready.wait()

    def good_wait_unlocked(self):
        self._ready.wait()
        with self._lock:
            pass


class Reader:
    def __init__(self, fd):
        self._lock = threading.Lock()
        self._fd = fd
        self._sock = socket.socket()
        self._buf = []
        self._t = threading.Thread(target=self._pump)

    def start(self):
        self._t.start()

    def _pump(self):
        with self._lock:
            self._buf.append(1)

    def bad_read(self):
        with self._lock:
            return os.read(self._fd, 1024)

    def bad_recv(self):
        with self._lock:
            return self._sock.recv(1024)

    def bad_select(self):
        with self._lock:
            select.select([self._fd], [], [])


class Solo:
    """Only the caller context takes this lock: no other context waits for it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._q = queue.Queue()

    def good_only_callers(self):
        with self._lock:
            return self._q.get()

    def put(self, x):
        with self._lock:
            self._q.put(x)


class Twice:
    """The thread runs the public method too: its only other taker is that same path, not another waiter."""

    def __init__(self):
        self._lock = threading.Lock()
        self._t = threading.Thread(target=self._loop)

    def start(self):
        self._t.start()

    def _loop(self):
        while True:
            self.good_same_path()

    def good_same_path(self):
        with self._lock:
            time.sleep(1.0)

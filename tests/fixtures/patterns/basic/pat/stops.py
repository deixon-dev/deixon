"""stop-without-join: a stop that signals threads and then tears down state they use, without joining them."""
import threading


class Emitter(threading.Thread):
    def __init__(self, source):
        super().__init__()
        self._stopped = threading.Event()
        self._source = source
        self._buffer = []

    def run(self):
        while not self._stopped.is_set():
            self._buffer.append(self._source.read())

    def bad_stop(self):
        self._stopped.set()
        self._source.close()

    def good_stop_joined(self):
        self._stopped.set()
        self.join()
        self._source.close()

    def good_stop_signal_only(self):
        self._stopped.set()

    def good_teardown_before_signal(self):
        self._buffer.clear()
        self._stopped.set()


class Worker(threading.Thread):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.running = True

    def run(self):
        while self.running:
            self.owner.handlers.get("x")

    def stop(self):
        self.running = False


class Hub:
    def __init__(self):
        self.handlers = {}
        self.names = {}
        self._workers = set()

    def add(self):
        w = Worker(self)
        self._workers.add(w)
        w.start()

    def bad_shutdown(self):
        for w in self._workers:
            w.stop()
        self.handlers.clear()

    def good_shutdown(self):
        for w in self._workers:
            w.stop()
            w.join()
        self.handlers.clear()

    def good_unused_state(self):
        for w in self._workers:
            w.stop()
        self.names.clear()


class Conn:
    def poll(self):
        return 1


class Service:
    def __init__(self):
        self._stop = threading.Event()
        self._conn = Conn()
        self._t = threading.Thread(target=self._loop)

    def start(self):
        self._t.start()

    def _loop(self):
        while not self._stop.is_set():
            self._conn.poll()

    def _signal(self):
        self._stop.set()

    def bad_close(self):
        self._signal()
        self._conn = None

    def good_close(self):
        self._signal()
        self._t.join()
        self._conn = None


class Locked:
    """The teardown and every use by the thread hold one lock: no torn use."""

    def __init__(self):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._res = Conn()
        self._t = threading.Thread(target=self._loop)

    def start(self):
        self._t.start()

    def _loop(self):
        while not self._stop.is_set():
            with self._lock:
                if self._res is not None:
                    self._res.poll()

    def good_locked_teardown(self):
        self._stop.set()
        with self._lock:
            self._res = None


class Helper(threading.Thread):
    def run(self):
        return None


class Relay:
    """The stop joins a helper thread, not the pump it signalled."""

    def __init__(self):
        self._stop = threading.Event()
        self._helper = Helper()
        self._sink = Conn()
        self._t = threading.Thread(target=self._pump)

    def start(self):
        self._t.start()
        self._helper.start()

    def _pump(self):
        while not self._stop.is_set():
            self._sink.poll()

    def bad_stop(self):
        self._stop.set()
        self._helper.join()
        self._sink = None

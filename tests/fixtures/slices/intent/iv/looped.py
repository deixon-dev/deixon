"""An event loop that runs queued callables on its own thread, and two clients it drives: one with no
thread-safety intent (a caller-vs-loop race is a sharing question), one that takes a lock."""

import threading


class EventLoop(object):
    """The user runs ``run()`` on one thread of their choosing: the loop's thread."""

    def __init__(self):
        self._ready = []

    def add_callback(self, callback):
        self._ready.append(callback)

    def run(self):
        while True:
            for callback in list(self._ready):
                callback()


class Client(object):
    def __init__(self, loop: EventLoop):
        self._loop = loop
        self.state = 0

    def poke(self):
        self.state = max(self.state, 0) + 1

    def connect(self):
        self._loop.add_callback(self._on_open)

    def _on_open(self):
        self.state = max(self.state, 0) + 10


class Guarded(object):
    def __init__(self, loop: EventLoop):
        self._loop = loop
        self._lock = threading.Lock()
        self.state = 0

    def poke(self):
        self.state = max(self.state, 0) + 1

    def reset(self):
        with self._lock:
            self.state = 0

    def connect(self):
        self._loop.add_callback(self._on_open)

    def _on_open(self):
        self.state = max(self.state, 0) + 10


class Claimant(object):
    def __init__(self, loop: EventLoop):
        self._loop = loop
        self.state = 0

    def poke(self):
        """Safe to call from any thread."""
        self.state = max(self.state, 0) + 1

    def connect(self):
        self._loop.add_callback(self._on_open)

    def _on_open(self):
        self.state = max(self.state, 0) + 10


class Noted(object):
    """Its one thread-safety claim is on a method the caller's racing write does not go through."""

    def __init__(self, loop: EventLoop):
        self._loop = loop
        self.state = 0

    def poke(self):
        self.state = max(self.state, 0) + 1

    def connect(self):
        """Thread-safe: only queues work to the loop."""
        self._loop.add_callback(self._on_open)

    def _on_open(self):
        self.state = max(self.state, 0) + 10

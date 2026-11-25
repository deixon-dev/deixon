"""join-own-thread: positives and negatives."""

import threading


class Loop(object):
    """A user callback runs on the loop thread; a stop that joins that thread is reachable from it."""

    def __init__(self):
        self._thread = None
        self._on_message = None
        self._running = False

    def set_on_message(self, func):
        self._on_message = func

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._main)
        self._thread.start()

    def _main(self):
        while self._running:
            self._dispatch()

    def _dispatch(self):
        cb = self._on_message
        if cb:
            cb(self)

    def bad_stop(self):
        self._running = False
        self._thread.join()
        self._thread = None

    def bad_guarded_stop(self):
        # a call from the loop thread itself skips the cleanup: _thread stays set
        if threading.current_thread() is not self._thread:
            self._thread.join()
            self._thread = None

    def good_guarded_stop(self):
        if threading.current_thread() is not self._thread:
            self._thread.join()
        self._thread = None


class Worker(object):
    """The worker's own code path reaches the method that joins it."""

    def __init__(self):
        self._t = None
        self._done = False

    def begin(self):
        self._t = threading.Thread(target=self._loop)
        self._t.start()

    def _loop(self):
        while not self._done:
            if self._failed():
                self._shutdown()

    def _failed(self):
        return self._done

    def _shutdown(self):
        self._done = True
        self.bad_join()

    def bad_join(self):
        self._t.join()


class Registered(object):
    """A callback is installed but none reaches the join: the trigger is unconfirmed with audited sites."""

    def __init__(self):
        self._thread = None
        self.handlers = {}

    def on_event(self, name, func):
        self.handlers[name] = func

    def start(self):
        self._thread = threading.Thread(target=self._main)
        self._thread.start()

    def _main(self):
        hdl = self.handlers.get('ev')
        if hdl is not None:
            hdl(self)

    def setup(self):
        self.on_event('ev', self._logger)

    def _logger(self, loop):
        print('tick')

    def bad_stop(self):
        self._thread.join()


class Plain(object):
    """Nothing on the thread reaches the join, and the thread runs no foreign code."""

    def __init__(self):
        self._worker = None
        self.result = None
        self.names = []

    def go(self):
        self._worker = threading.Thread(target=self._work)
        self._worker.start()

    def _work(self):
        self.result = 1

    def good_wait(self):
        self._worker.join()
        return ", ".join(self.names)

"""callback-under-lock: positives and negatives."""

import threading


class Emitter(object):
    def __init__(self):
        self._lock = threading.Lock()
        self._listeners = []
        self._on_close = None
        self.count = 0

    def add_listener(self, listener):
        with self._lock:
            self._listeners.append(listener)

    def set_on_close(self, func):
        self._on_close = func

    def bad_emit(self, event):
        with self._lock:
            for listener in self._listeners:
                listener(event)

    def bad_close(self):
        with self._lock:
            self._notify_close()

    def _notify_close(self):
        if self._on_close is not None:
            self._on_close()

    def bad_with_param(self, func):
        with self._lock:
            self.count += 1
            return func(self.count)

    def good_emit(self, event):
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            listener(event)

    def good_param_after(self, func):
        with self._lock:
            self.count += 1
            n = self.count
        return func(n)

    def good_own_method(self):
        with self._lock:
            self._helper()

    def _helper(self):
        self.count += 1


class Retry(object):
    def __call__(self, func):
        return func()


class Client(object):
    def __init__(self, retry=None):
        self._lock = threading.Lock()
        self.retry = Retry()
        if retry is not None:
            self.retry = retry

    def good_project_callable(self):
        with self._lock:
            return self.retry(len)


class Loop(object):
    """Queues callables and runs them later, on its own thread: ``add_callback`` hands its argument off."""

    def __init__(self):
        self._pending = []

    def add_callback(self, callback):
        self._pending.append(callback)

    def run_once(self):
        for callback in list(self._pending):
            callback()


class Resolver(object):
    """Negative: ``_dispatch_result`` is passed to ``add_callback`` under the mutex, not called there, so the
    user's ``on_done`` runs on the loop with no lock held."""

    def __init__(self, loop: Loop, on_done):
        self._loop = loop
        self._on_done = on_done
        self._mutex = threading.Lock()
        self._result = None

    def resolve(self):
        with self._mutex:
            self._loop.add_callback(self._dispatch_result)

    def _dispatch_result(self):
        self._on_done(self._result)


class Runner(object):
    def run(self, func):
        return func()


class Guarded(object):
    """Positive: ``Runner.run`` calls its parameter at once, so ``_fire`` runs under the lock."""

    def __init__(self, on_change):
        self._runner = Runner()
        self._on_change = on_change
        self._lock = threading.Lock()

    def change(self):
        with self._lock:
            self._runner.run(self._fire)

    def _fire(self):
        self._on_change()


class Scheduler(object):
    def __init__(self, wheel):
        self._wheel = wheel

    def defer(self, func):
        self._wheel.schedule(func)


class Watcher(object):
    """Negative: ``_fire`` is passed to ``Scheduler.defer``, which forwards it without calling it, so it does not
    run under the lock held at the site."""

    def __init__(self, sched: Scheduler, on_event):
        self._sched = sched
        self._on_event = on_event
        self._lock = threading.Lock()

    def watch(self):
        with self._lock:
            self._sched.defer(self._fire)

    def _fire(self):
        self._on_event()

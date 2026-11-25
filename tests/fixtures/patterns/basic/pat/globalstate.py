"""process-global-state: positives and negatives."""

import locale
import os
import signal
import socket
import threading
import warnings
from concurrent.futures import ThreadPoolExecutor
from warnings import catch_warnings


def _encode(value):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return str(value)


class Publisher(object):
    """Encodes on the caller's thread and on its own sender thread: two contexts reach ``_encode``."""

    def __init__(self):
        self._thread = threading.Thread(target=self._send_loop)

    def publish(self, value):
        return _encode(value)

    def _send_loop(self):
        _encode(1)


class Pool(object):
    """Safe to call from multiple threads."""

    def bad_configure(self):
        locale.setlocale(locale.LC_ALL, "C")
        os.environ["POOL_MODE"] = "fast"

    def bad_quiet(self):
        with catch_warnings():
            return 1


class Plain(object):
    """Negative: no thread, no lock, no claim; only the caller's thread reaches these. Not thread-safe."""

    def good_setlocale(self):
        locale.setlocale(locale.LC_ALL, "C")

    def good_chdir(self, path):
        os.chdir(path)


class Spawner(object):
    def __init__(self):
        self._worker = threading.Thread(target=self._work)

    def _work(self):
        signal.signal(signal.SIGTERM, lambda *a: None)
        socket.setdefaulttimeout(5)

    def good_main_signal(self):
        signal.signal(signal.SIGINT, lambda *a: None)


class Shadow(object):
    """Negative: a local object named like the module is not the stdlib API. Thread-safe."""

    def good_local_name(self):
        warnings = Filters()
        warnings.simplefilter("ignore")


class Filters(object):
    def simplefilter(self, how):
        self.how = how


class Batch(object):
    """Hands each item to an executor with several workers: two ``_one`` calls run at once."""

    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=4)

    def run(self, items):
        for i in items:
            self._pool.submit(self._one, i)

    def _one(self, i):
        os.chdir("/tmp")


class Serial(object):
    """Negative: one worker runs the tasks one at a time, and nothing else reaches ``_one``."""

    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=1)

    def run(self, items):
        for i in items:
            self._pool.submit(self._one, i)

    def _one(self, i):
        os.chdir("/tmp")

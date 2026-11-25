import multiprocessing
import multiprocessing.connection
import threading
import time
from contextlib import contextmanager


@contextmanager
def shield(res):
    res.lock.acquire()
    try:
        yield res
    finally:
        res.lock.release()


class Res:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = 0


def watcher(res):
    with shield(res):
        res.data += 1


def run_worker(res):
    res.data += 2


class Pool:
    def __init__(self, res):
        self.res = res
        self.t = threading.Thread(target=watcher, args=(res,))
        self.t.start()
        self.p = multiprocessing.Process(target=run_worker, args=(res,))
        self.p.start()

    def bad_stop(self):
        with shield(self.res):
            self.p.terminate()
            self.p.join()

    def good_stop(self):
        self.p.terminate()
        self.p.join()

    def bad_push(self, channel, item):
        with shield(self.res):
            channel.send(item)

    def good_bare(self, channel, item):
        channel.send(item)

    def bad_sleep(self):
        with shield(self.res):
            time.sleep(1)

    def good_sleep(self):
        time.sleep(1)

    def bad_pipe(self, reader: multiprocessing.connection.Connection):
        with shield(self.res):
            reader.recv()

    def good_pipe(self, reader: multiprocessing.connection.Connection):
        reader.recv()

    def bad_via(self):
        with shield(self.res):
            sleeper()


def sleeper():
    time.sleep(1)


class Sender:
    def send(self, item):
        pass


class TypedPool:
    def __init__(self, res):
        self.res = res
        self.sender = Sender()

    def good_push(self, item):
        with shield(self.res):
            self.sender.send(item)


@contextmanager
def pshield(res):
    res.lock.acquire()
    try:
        yield res
    finally:
        res.lock.release()


def p_watch(res):
    with pshield(res):
        res.data += 3


class PPool:
    def __init__(self, res):
        self.res = res
        self.p = multiprocessing.Process(target=p_watch, args=(res,))
        self.p.start()

    def bad_push(self, channel, item):
        with pshield(self.res):
            channel.send(item)


@contextmanager
def pshield2(res):
    res.lock.acquire()
    try:
        yield res
    finally:
        res.lock.release()


def p_loop(res):
    with pshield2(res):
        time.sleep(1)


class PLoop:
    def __init__(self, res):
        self.res = res
        for _ in range(2):
            p = multiprocessing.Process(target=p_loop, args=(res,))
            p.start()

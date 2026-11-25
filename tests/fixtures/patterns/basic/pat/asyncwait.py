"""sync-lock-across-await and thread-local-across-await."""
import asyncio
import contextvars
import threading
from contextlib import contextmanager

_current = contextvars.ContextVar("current", default=None)


def make_lock():
    return threading.Lock()


class Sink:
    def __init__(self):
        self._lock = make_lock()                    # a thread lock, through a project factory
        self._alock = asyncio.Lock()                # the right primitive on a loop
        self._block = asyncio.Lock()
        self._busy = threading.local()

    @contextmanager
    def _guard(self):
        """Fail fast when this thread already holds the lock (a _protected_lock)."""
        if getattr(self._busy, "flag", False):
            raise RuntimeError("deadlock avoided")
        self._busy.flag = True
        try:
            with self._lock:
                yield
        finally:
            self._busy.flag = False

    async def _drain(self):
        return None

    def write(self, msg):
        with self._guard():
            print(msg)

    async def bad_flush(self):
        with self._lock:
            await self._drain()

    async def bad_complete(self):
        with self._guard():
            await self._drain()

    async def bad_acquire(self):
        self._lock.acquire()
        try:
            await self._drain()
        finally:
            self._lock.release()

    async def bad_mark(self):
        self._busy.flag = True
        await self._drain()
        self._busy.flag = False

    async def good_async_lock(self):
        async with self._alock:
            await self._drain()

    async def good_async_acquire(self):
        await self._block.acquire()
        try:
            await self._drain()
        finally:
            self._block.release()

    async def good_released(self):
        with self._lock:
            n = 1
        await self._drain()
        return n

    async def good_released_acquire(self):
        self._lock.acquire()
        self._lock.release()
        await self._drain()

    async def good_flag_before(self):
        self._busy.flag = True
        self._busy.flag = False
        await self._drain()

    async def good_contextvar(self):
        token = _current.set(self)
        await self._drain()
        _current.reset(token)

    def good_sync_generator(self):
        with self._lock:
            yield 1

    def good_plain(self):
        with self._lock:
            return 1


class Completer:
    def __init__(self, sink):
        self.sink = sink

    def __await__(self):
        with self.sink._lock:
            yield from self.sink._drain().__await__()


class Core:
    def __init__(self):
        self.core_lock = threading.RLock()


async def bad_untyped(core):
    with core.core_lock:
        await asyncio.sleep(1)


def complete():
    return Completer(Sink())

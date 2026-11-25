"""Small hand-written shapes of client-library races, for the GIL-reachability analysis (dxshim.gil).

Each shape marks its interleaving points with ``# @step <name>``; tests/test_gil_reachability.py
replays a schedule over them with the real DeterministicScheduler and asks, for each forced
pause, whether CPython with the GIL could produce it.
"""

import collections
import functools
import queue
import threading
import time


# 1. a Lock._inner_release: two adjacent attribute stores ------------------------------

class Lock:
    def __init__(self):
        self.is_acquired = True
        self.node = "A-node"

    def release(self):
        self.is_acquired = False        # @step release
        self.node = None                # @step store_node
        return True

    def acquire(self):
        if not self.is_acquired:        # @step check
            self.node = "B-node"
            self.is_acquired = True
            return True
        return False


class SwitchyLock(Lock):
    """The same release with ``time.sleep(1e-6)`` between the stores, which blocks with the GIL dropped:
    the stress test's positive control, showing the stress sees an orphan whenever a switch
    lands between the stores."""

    def release(self):
        self.is_acquired = False
        time.sleep(1e-6)
        self.node = None
        return True


def orphaned(lock) -> bool:
    return lock.is_acquired and lock.node is None


# 2. an AsyncResult._do_callbacks racing SequentialThreadingHandler.stop ----------------

_STOP = object()


class Handler:
    def __init__(self):
        self.completion_queue = queue.Queue()
        self._running = False
        self._state_change = threading.Lock()
        self._workers = []

    @property
    def running(self):
        return self._running

    def start(self):
        with self._state_change:
            if self._running:
                return
            t = threading.Thread(target=self._worker, args=(self.completion_queue,), daemon=True)
            t.start()
            self._workers.append(t)
            self._running = True

    @staticmethod
    def _worker(q):
        while True:
            f = q.get()
            if f is _STOP:
                break
            f()

    def stop(self):
        with self._state_change:
            if not self._running:                       # @step stopcheck
                return
            self._running = False
            self.completion_queue.put(_STOP)
            while self._workers:
                worker = self._workers.pop()
                worker.join()                           # @step stopjoin
            self.completion_queue = queue.Queue()       # @step stopclear


class Result:
    def __init__(self, handler):
        self._handler = handler
        self._callbacks = []
        self.value = None

    def rawlink(self, cb):
        self._callbacks.append(cb)

    def set(self, value):
        self.value = value
        self._do_callbacks()

    def _do_callbacks(self):
        for callback in self._callbacks:
            if self._handler.running:                   # @step set
                self._handler.completion_queue.put(     # @step setput
                    functools.partial(callback, self))
            else:
                functools.partial(callback, self)()


# 3. the double-completion race: append, then read the write socket -------------------------

class Conn:
    def __init__(self):
        self._write_sock = object()


class Client:
    def __init__(self):
        self._queue = collections.deque()
        self._conn = Conn()
        self.completions = []

    def call(self, req):
        self._queue.append(req)                         # @step append
        ws = self._conn._write_sock                     # @step wake
        if ws is None:
            self.completions.append((req, "call saw the connection closed"))

    def close(self):
        self._conn._write_sock = None                   # @step close
        while self._queue:
            req = self._queue.popleft()
            self.completions.append((req, "close drained it"))


# 4. a KazooClient._call: state checks, then the append ------------------------------

AUTH_FAILED, CLOSED, EXPIRED, CONNECTED = "AUTH_FAILED", "CLOSED", "EXPIRED_SESSION", "CONNECTED"


class CallClient:
    def __init__(self):
        self._state = CONNECTED
        self._queue = collections.deque()
        self.errors = []
        self.dropped = None

    def _call(self, request):
        if self._state == AUTH_FAILED:                  # @step callcheck
            self.errors.append((request, "auth failed"))
            return False
        elif self._state == CLOSED:
            self.errors.append((request, "closed"))
            return False
        elif self._state == EXPIRED:
            self.errors.append((request, "expired"))
            return False
        self._queue.append(request)                     # @step enqueue
        return True

    def close(self):
        self._state = CLOSED                            # @step closestate
        q, self._queue = self._queue, collections.deque()
        self.dropped = list(q)


# 5. a loop back-edge: the pause at the top of a while body --------------------------------

class Box:
    def __init__(self):
        self.box = None
        self.got = None

    def consume(self):
        while True:
            item = self.box                             # @step top
            if item is not None:
                self.got = item
                return item

    def produce(self):
        self.box = 1                                    # @step put


# 6. a RESUME at function entry is the only switch point near the pause -------------------

class Flag:
    def __init__(self):
        self.flag = 0
        self.x = 0
        self.seen = None

    def run(self):
        self.flag = 1
        self.step()

    def step(self):
        self.x = 1                                      # @step inner

    def watch(self):
        self.seen = (self.flag, self.x)                 # @step watch
        self.x = 2


# 7. iterate a deque, then clear it: the only switch points lie inside the loop ------------

class Outbox:
    """``drain`` marks every queued item lost, then clears the queue; ``put`` appends. An item put
    between the loop and ``clear()`` is dropped silently (neither marked nor kept). GIL CPython has
    no switch point after the loop's last FOR_ITER and before the C ``clear()`` returns, and a put
    at the switch points inside the loop (the back-edge, ``_mark``'s RESUME) mutates the deque the
    loop iterates. ``iterate`` picks what the loop walks: the queue itself, or a separate list
    the putter never touches (the control)."""

    def __init__(self, items=(), iterate="queue"):
        self.queue = collections.deque(items)
        self.other = list(items)
        self.iterate = iterate
        self.lost = []

    def drain(self):
        self.closed = True                              # @step close
        if self.iterate == "queue":
            for item in self.queue:
                self._mark(item)
        else:
            for item in self.other:
                self._mark(item)
        self.queue.clear()                              # @step clear

    def _mark(self, item):
        self.lost.append(item)

    def put(self, item):
        self.queue.append(item)                         # @step put


def dropped(box, item) -> bool:
    return item not in box.lost and item not in box.queue

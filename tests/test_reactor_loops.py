"""A hand-written reactor in the textbook
shape is a project loop (``concurrency.py`` header, "Project event loops"; by structure, names never decide).

The shape: a ``Reactor`` class with a ``selectors.DefaultSelector()``; ``add_reader(sock, cb, *args)`` storing
``(cb, args)`` (or ``cb``) as the selector's ``data``; ``call_later`` pushing ``(when, seq, cb, args)``, or a handle
object, onto a ``heapq`` list; ``call_soon`` appending to a deque or a list; and a ``while self._running:`` loop that
pops due timers and calls them, runs the ready callbacks, and dispatches ``for key, mask in sel.select(t): cb, args =
key.data; cb(*args)``. Sessions register bound methods (``loop.add_reader(sock, self._on_readable)``,
``loop.call_later(t, self._expire)``), also through a loop attribute with no class (resolved by interface).

Before this change only the deque of ``(cb, args)`` was followed: a heap element unpacked from ``heapq.heappop``, a
selector's ``data``, a tuple loop target over a swapped-out list (``for cb, args in ready``) and a handle object's
stored callable (``handle._run()`` -> ``self._callback(*self._args)``) were not drains.

Each coverage test fails on an engine without this support and passes now; the four ``test_control_*`` tests
pass on both.
Fixtures are written to ``tmp_path`` and read statically, never run."""

import textwrap
from pathlib import Path

import pytest

from deixon_engine.confirm import _Code, _project_callback_fns, _project_loop_of
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices


def _write(root, files):
    files = {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/app/__init__.py": "", **files}
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


def _facts(root, files):
    return concurrency_facts(_write(root, files))


def _loops(facts):
    return {k: v for k, v in facts.project_loops.items() if k.startswith("loop:")}


def _cand(facts, state):
    cs = [c for c in facts.loop_candidates if c.state == state]
    return cs[0] if len(cs) == 1 else None


# ----------------------------------------------------------------------------- fixtures

# a heap of (when, seq, cb, args), selector data = (cb, args), a deque of (cb, args)
REACTOR = """\
    import collections
    import heapq
    import itertools
    import selectors
    import time


    class Reactor:
        def __init__(self):
            self._selector = selectors.DefaultSelector()
            self._timers = []
            self._seq = itertools.count()
            self._ready = collections.deque()
            self._running = False

        def add_reader(self, sock, callback, *args):
            self._selector.register(sock, selectors.EVENT_READ, (callback, args))

        def remove_reader(self, sock):
            self._selector.unregister(sock)

        def call_soon(self, callback, *args):
            self._ready.append((callback, args))

        def call_later(self, delay, callback, *args):
            heapq.heappush(self._timers, (time.monotonic() + delay, next(self._seq), callback, args))

        def stop(self):
            self._running = False

        def run(self):
            self._running = True
            while self._running:
                now = time.monotonic()
                while self._timers and self._timers[0][0] <= now:
                    _, _, cb, args = heapq.heappop(self._timers)
                    cb(*args)
                while self._ready:
                    cb, args = self._ready.popleft()
                    cb(*args)
                timeout = None
                if self._timers:
                    timeout = max(0.0, self._timers[0][0] - time.monotonic())
                for key, mask in self._selector.select(timeout):
                    cb, args = key.data
                    cb(*args)
"""

# the session: the loop arrives typed by its one call site (Server) or, with UNTYPED, from the application only
SESSION = """\
    class Session:
        def __init__(self, loop, sock):
            self.loop = loop
            self.sock = sock
            self.buffer = []
            self.closed = False

        def start(self, idle):
            self.loop.add_reader(self.sock, self._on_readable)
            self.loop.call_later(idle, self._expire)

        def _on_readable(self):
            data = self.sock.recv(4096)
            self.buffer.append(data)
            self.loop.call_soon(self._flush)

        def _flush(self):
            self.sock.send(b"".join(self.buffer))
            self.buffer = []

        def _expire(self):
            self.closed = True
            self.buffer = None
            self.loop.remove_reader(self.sock)
"""

SERVER = """\
    import socket

    from pkg.loop.reactor import Reactor
    from pkg.app.session import Session


    class Server:
        def __init__(self, port):
            self.loop = Reactor()
            self.lsock = socket.socket()
            self.lsock.bind(("", port))
            self.loop.add_reader(self.lsock, self._accept)

        def _accept(self):
            conn, _ = self.lsock.accept()
            Session(self.loop, conn).start(30)

        def serve(self):
            self.loop.run()
"""

# handle objects (``_run`` / ``cancel``) on a heap of (when, seq, handle) and a deque; selector data = cb, called as
# ``callback = key.data; callback(...)``; the loop's users get it from the application (an untyped attribute)
EVENTS = """\
    import collections
    import heapq
    import itertools
    import selectors
    import time


    class Handle:
        def __init__(self, callback, args):
            self._callback = callback
            self._args = args
            self.cancelled = False

        def cancel(self):
            self.cancelled = True
            self._callback = None

        def _run(self):
            try:
                self._callback(*self._args)
            except Exception as exc:
                print("callback failed", exc)


    class TimerHandle(Handle):
        def __init__(self, when, callback, args):
            super().__init__(callback, args)
            self.when = when


    class EventLoop:
        def __init__(self):
            self._selector = selectors.DefaultSelector()
            self._scheduled = []
            self._ready = collections.deque()
            self._counter = itertools.count()
            self._stopping = False

        def call_soon(self, callback, *args):
            handle = Handle(callback, args)
            self._ready.append(handle)
            return handle

        def call_at(self, when, callback, *args):
            timer = TimerHandle(when, callback, args)
            heapq.heappush(self._scheduled, (when, next(self._counter), timer))
            return timer

        def call_later(self, delay, callback, *args):
            return self.call_at(time.monotonic() + delay, callback, *args)

        def add_reader(self, fileobj, callback):
            self._selector.register(fileobj, selectors.EVENT_READ, data=callback)

        def remove_reader(self, fileobj):
            self._selector.unregister(fileobj)

        def stop(self):
            self._stopping = True

        def run_forever(self):
            while not self._stopping:
                self._run_once()

        def _run_once(self):
            timeout = 0 if self._ready else 1.0
            for key, mask in self._selector.select(timeout):
                callback = key.data
                callback(key.fileobj, mask)
            now = time.monotonic()
            while self._scheduled and self._scheduled[0][0] <= now:
                _, _, timer = heapq.heappop(self._scheduled)
                if not timer.cancelled:
                    self._ready.append(timer)
            for _ in range(len(self._ready)):
                handle = self._ready.popleft()
                if not handle.cancelled:
                    handle._run()
"""

CONNECTION = """\
    class Connection:
        def __init__(self, loop, sock, idle):
            self.loop = loop
            self.sock = sock
            self.pending = []
            self.timer = None
            self.idle = idle

        def start(self):
            self.loop.add_reader(self.sock, self.on_read)
            self.timer = self.loop.call_later(self.idle, self.on_idle)

        def on_read(self, sock, mask):
            self.pending.append(sock.recv(1024))
            if self.timer is not None:
                self.timer.cancel()
            self.timer = self.loop.call_later(self.idle, self.on_idle)
            self.loop.call_soon(self.drain)

        def drain(self):
            while self.pending:
                self.sock.send(self.pending.pop(0))

        def on_idle(self):
            self.timer = None
            self.loop.remove_reader(self.sock)
            self.pending = None
"""

# a list swapped out each turn (``for cb, args in ready``), a heap of (deadline, seq, timer) moved to a local list,
# selector data written by ``modify``; ``key.data(...)`` called directly
MINI = """\
    import heapq
    import selectors
    import time


    class Timer:
        def __init__(self, deadline, fn, args):
            self.deadline = deadline
            self.fn = fn
            self.args = args
            self.dead = False

        def cancel(self):
            self.dead = True

        def fire(self):
            self.fn(*self.args)


    class IOLoop:
        def __init__(self):
            self.sel = selectors.DefaultSelector()
            self.timers = []
            self.pending = []
            self.seq = 0
            self.running = False

        def watch(self, sock, events, cb):
            try:
                self.sel.modify(sock, events, cb)
            except KeyError:
                self.sel.register(sock, events, cb)

        def soon(self, cb, *args):
            self.pending.append((cb, args))

        def at(self, deadline, fn, *args):
            self.seq += 1
            t = Timer(deadline, fn, args)
            heapq.heappush(self.timers, (deadline, self.seq, t))
            return t

        def run_until_complete(self, done):
            self.running = True
            while self.running and not done():
                ready, self.pending = self.pending, []
                for cb, args in ready:
                    cb(*args)
                now = time.time()
                due = []
                while self.timers and self.timers[0][0] <= now:
                    due.append(heapq.heappop(self.timers))
                for _, _, t in due:
                    if not t.dead:
                        t.fire()
                for key, mask in self.sel.select(0.05):
                    key.data(mask)
"""

PEER = """\
    import time

    from pkg.loop.mini import IOLoop


    class Peer:
        def __init__(self, ioloop: IOLoop, sock):
            self.ioloop = ioloop
            self.sock = sock
            self.outbox = []

        def open(self):
            self.ioloop.watch(self.sock, 1, self.handle_io)
            self.ioloop.at(time.time() + 10, self.ping)

        def handle_io(self, mask):
            self.outbox.append(self.sock.recv(512))
            self.ioloop.soon(self.flush)

        def flush(self):
            for chunk in self.outbox:
                self.sock.send(chunk)
            self.outbox = []

        def ping(self):
            self.outbox.append(b"ping")
"""

R = "loop:pkg.loop.reactor.Reactor"
E = "loop:pkg.loop.events.EventLoop"
M = "loop:pkg.loop.mini.IOLoop"


def _reactor(root):
    return _facts(root, {"pkg/loop/reactor.py": REACTOR, "pkg/app/session.py": SESSION, "pkg/app/server.py": SERVER})


# ----------------------------------------------------------------------------- 1. heap of (when, seq, cb, args)

def test_a_heap_of_when_seq_callback_args_is_drained(tmp_path):
    facts = _reactor(tmp_path)
    loop = _loops(facts)[R]
    assert loop["drains"]["pkg.loop.reactor.Reactor._timers"] == ["pkg.loop.reactor.Reactor.run"]
    assert "pkg.loop.reactor.Reactor.call_later" in loop["handoff_methods"]
    assert "pkg.app.session.Session._expire" in loop["callbacks"]
    assert any(h["slot"] == "pkg.loop.reactor.Reactor._timers" and h["targets"] == ["pkg.app.session.Session._expire"]
               for h in loop["handoffs"])


# ----------------------------------------------------------------------------- 2. selector data = (cb, args)

def test_selector_data_is_a_drained_slot(tmp_path):
    facts = _reactor(tmp_path)
    loop = _loops(facts)[R]
    assert loop["drains"]["pkg.loop.reactor.Reactor._selector"] == ["pkg.loop.reactor.Reactor.run"]
    assert "pkg.loop.reactor.Reactor.add_reader" in loop["handoff_methods"]
    assert {"pkg.app.server.Server._accept", "pkg.app.session.Session._on_readable"} <= set(loop["callbacks"])


def test_sessions_bound_methods_are_one_loop_ordering_candidates(tmp_path):
    """``_expire`` (a timer) sets ``buffer = None`` while ``_flush`` (call_soon from a read callback) joins it: two
    runs of one loop, the textbook ordering bug. Before this change only ``_flush`` was a callback, so no pair."""
    facts = _reactor(tmp_path)
    c = _cand(facts, "pkg.app.session.Session.buffer")
    assert c is not None and c.project_loop == R and c.one_loop and not c.caller_only and c.gil == "no-window"
    assert {"pkg.app.session.Session._expire", "pkg.app.session.Session._flush",
            "pkg.app.session.Session._on_readable"} <= set(c.callbacks)
    assert "pkg.app.session.Session._flush" in c.readers


# ----------------------------------------------------------------------------- 3. handles; data = cb; by interface

def _events(root):
    return _facts(root, {"pkg/loop/events.py": EVENTS, "pkg/app/conn.py": CONNECTION})


def test_handle_objects_with_run_and_cancel_are_element_slots_of_the_loop(tmp_path):
    facts = _events(tmp_path)
    loop = _loops(facts)[E]
    assert loop["drains"]["pkg.loop.events.Handle._callback"] == ["pkg.loop.events.EventLoop._run_once"]
    assert {"pkg.loop.events.EventLoop.call_soon", "pkg.loop.events.EventLoop.call_at",
            "pkg.loop.events.EventLoop.call_later"} <= set(loop["handoff_methods"])
    assert {"pkg.app.conn.Connection.drain", "pkg.app.conn.Connection.on_idle"} <= set(loop["callbacks"])


def test_selector_data_callback_through_an_untyped_loop_attribute(tmp_path):
    facts = _events(tmp_path)
    loop = _loops(facts)[E]
    assert loop["drains"]["pkg.loop.events.EventLoop._selector"] == ["pkg.loop.events.EventLoop._run_once"]
    assert "pkg.app.conn.Connection.on_read" in loop["callbacks"]
    (rv,) = loop["receivers"]
    assert rv["attribute"] == "pkg.app.conn.Connection.loop" and rv["confidence"] == "structure+interface"
    assert {"add_reader", "call_later", "call_soon"} <= set(rv["handoff_uses"])
    c = _cand(facts, "pkg.app.conn.Connection.pending")
    assert c is not None and c.one_loop and c.confidence == "structure+interface"
    assert {"pkg.app.conn.Connection.drain", "pkg.app.conn.Connection.on_idle",
            "pkg.app.conn.Connection.on_read"} <= set(c.callbacks)


SERVE = """\
    from pkg.loop.events import EventLoop
    from pkg.app.conn import Connection


    def serve(sock):
        loop = EventLoop()
        Connection(loop, sock, 5).start()
        loop.run_forever()
"""


def test_a_handles_stored_callable_runs_on_its_own_not_inside_the_drain(tmp_path):
    """The call of ``self._callback`` inside ``Handle._run`` is each stored callable's own run: the drain's run does
    not include the callbacks' accesses (else every callback item would pair with the drain itself). Here the handle
    is typed and the loop passed by its one call site, so the call graph has ``_run_once`` -> ``Handle._run`` and a
    dispatch edge from ``Handle._run`` to the stored callables; the drain's run must cut that edge."""
    facts = _facts(tmp_path, {"pkg/loop/events.py": EVENTS.replace("handle = self._ready.popleft()",
                                                                   "handle: Handle = self._ready.popleft()"),
                              "pkg/app/conn.py": CONNECTION, "pkg/app/serve.py": SERVE})
    c = _cand(facts, "pkg.app.conn.Connection.pending")
    assert c is not None and set(c.callbacks) == {"pkg.app.conn.Connection.drain", "pkg.app.conn.Connection.on_idle",
                                                  "pkg.app.conn.Connection.on_read"}
    # a handle cancelled by a callback between the loop's pops: the drain's read of ``cancelled`` is ordered
    h = _cand(facts, "pkg.loop.events.Handle.cancelled")
    assert h is not None and h.one_loop and "<drain>" in h.callbacks


# ----------------------------------------------------------------------------- 4. swapped list; local timer list

def test_a_swapped_list_and_a_local_list_of_popped_timers_are_drained(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/mini.py": MINI, "pkg/app/peer.py": PEER})
    loop = _loops(facts)[M]
    assert set(loop["drains"]) == {"pkg.loop.mini.IOLoop.pending", "pkg.loop.mini.IOLoop.sel",
                                   "pkg.loop.mini.Timer.fn"}
    assert set(loop["callbacks"]) == {"pkg.app.peer.Peer.flush", "pkg.app.peer.Peer.handle_io",
                                      "pkg.app.peer.Peer.ping"}
    c = _cand(facts, "pkg.app.peer.Peer.outbox")
    assert c is not None and c.one_loop and set(c.callbacks) == set(loop["callbacks"])


# one due alarm per pass, popped in a function the while loop calls; the heap element is a local tuple
ALARMS = """\
    import heapq
    import itertools
    import time


    class SelectLoop:
        def __init__(self):
            self._alarms = []
            self._tie = itertools.count()

        def alarm(self, seconds, callback):
            handle = (time.time() + seconds, next(self._tie), callback)
            heapq.heappush(self._alarms, handle)
            return handle

        def remove_alarm(self, handle):
            self._alarms.remove(handle)
            heapq.heapify(self._alarms)

        def run(self):
            while True:
                self._loop()

        def _loop(self):
            if self._alarms and self._alarms[0][0] <= time.time():
                tm, _tie, alarm_callback = heapq.heappop(self._alarms)
                alarm_callback()
            else:
                time.sleep(0.01)
"""

BLINKER = """\
    from pkg.loop.alarms import SelectLoop


    class Blinker:
        def __init__(self, loop: SelectLoop):
            self.loop = loop
            self.on = False
            self.handle = None

        def start(self):
            self.handle = self.loop.alarm(0.5, self.toggle)
            self.loop.alarm(5, self.stop)

        def toggle(self):
            self.on = not self.on
            self.handle = self.loop.alarm(0.5, self.toggle)

        def stop(self):
            self.loop.remove_alarm(self.handle)
            self.on = False
"""


def test_one_popped_alarm_per_pass_from_a_local_tuple_is_drained(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/alarms.py": ALARMS, "pkg/app/blink.py": BLINKER})
    loop = _loops(facts)["loop:pkg.loop.alarms.SelectLoop"]
    assert loop["drains"] == {"pkg.loop.alarms.SelectLoop._alarms": ["pkg.loop.alarms.SelectLoop._loop"]}
    assert set(loop["callbacks"]) == {"pkg.app.blink.Blinker.stop", "pkg.app.blink.Blinker.toggle"}
    c = _cand(facts, "pkg.app.blink.Blinker.on")
    assert c is not None and c.one_loop and set(c.callbacks) == {"pkg.app.blink.Blinker.stop",
                                                                 "pkg.app.blink.Blinker.toggle"}


# ----------------------------------------------------------------------------- 5. confirm and the proposal text

def test_confirm_resolves_the_reactor_and_its_callbacks(tmp_path):
    index = _write(tmp_path, {"pkg/loop/reactor.py": REACTOR, "pkg/app/session.py": SESSION,
                              "pkg/app/server.py": SERVER})
    code = _Code(index, concurrency_facts(index))
    for name in ("pkg.loop.reactor.Reactor", R):
        cid, info, how = _project_loop_of(code, name)
        assert cid == R, (name, how)
    cid, info, _ = _project_loop_of(code, R)
    assert info["callbacks"]
    cbs = _project_callback_fns(code, info)
    assert {"pkg.app.session.Session._expire", "pkg.app.session.Session._flush"} <= set(cbs)
    assert "call_later" in cbs["pkg.app.session.Session._expire"]


def test_the_proposal_names_the_callbacks_and_the_loop_tag(tmp_path):
    index = _write(tmp_path, {"pkg/loop/reactor.py": REACTOR, "pkg/app/session.py": SESSION,
                              "pkg/app/server.py": SERVER})
    props = propose_slices(index, root=tmp_path, patterns=None, history_root=None, facts=concurrency_facts(index))
    p = next(p for p in props if "pkg.app.session.Session.buffer" in p.state)
    assert any(s.label.startswith(f"one event loop: project loop {R}") for s in p.signals)
    assert "`\\* @loop pkg.loop.reactor.Reactor: <threads>`" in p.why
    assert "callback `Session._flush`" in p.why and "use after close" in p.why


# ----------------------------------------------------------------------------- controls

DATA_HEAP = """\
    import heapq
    import itertools
    import selectors
    import time


    class JobQueue:
        def __init__(self):
            self._heap = []
            self._seq = itertools.count()
            self._sel = selectors.DefaultSelector()
            self.done = []
            self._running = True

        def submit(self, when, job, *args):
            heapq.heappush(self._heap, (when, next(self._seq), job, args))

        def watch(self, sock, tag):
            self._sel.register(sock, selectors.EVENT_READ, (tag, None))

        def run(self):
            while self._running:
                now = time.monotonic()
                while self._heap and self._heap[0][0] <= now:
                    _, _, job, args = heapq.heappop(self._heap)
                    self.done.append((job, args))
                for key, mask in self._sel.select(0.1):
                    tag, _ = key.data
                    self.done.append(tag)


    class Client:
        def __init__(self, q: JobQueue):
            self.q = q
            self.results = []

        def go(self):
            self.q.submit(time.monotonic(), self.on_job)
            self.q.watch(None, self.on_job)

        def on_job(self):
            self.results.append(1)
"""

ONCE = """\
    import heapq
    import selectors


    class Hooks:
        def __init__(self):
            self._cbs = []
            self._heap = []
            self._sel = selectors.DefaultSelector()

        def at_exit(self, cb, *args):
            self._cbs.append((cb, args))

        def later(self, prio, cb, *args):
            heapq.heappush(self._heap, (prio, cb, args))

        def on_ready(self, sock, cb):
            self._sel.register(sock, selectors.EVENT_READ, (cb, ()))

        def shutdown(self):
            for cb, args in self._cbs:
                cb(*args)
            for key, mask in self._sel.select(0):
                cb, args = key.data
                cb(*args)


    class Service:
        def __init__(self, hooks: Hooks):
            self.hooks = hooks
            self.open = True
            self.hooks.at_exit(self.close)
            self.hooks.on_ready(None, self.flush)

        def close(self):
            self.open = False

        def flush(self):
            if self.open:
                self.open = None
"""

THREAD_SUBCLASS = """\
    import collections
    import heapq
    import itertools
    import threading
    import time


    class LoopThread(threading.Thread):
        def __init__(self):
            super().__init__(daemon=True)
            self._ready = collections.deque()
            self._timers = []
            self._seq = itertools.count()
            self._running = True

        def call_soon(self, callback, *args):
            self._ready.append((callback, args))

        def call_later(self, delay, callback, *args):
            heapq.heappush(self._timers, (time.monotonic() + delay, next(self._seq), callback, args))

        def run(self):
            while self._running:
                while self._timers and self._timers[0][0] <= time.monotonic():
                    _, _, cb, args = heapq.heappop(self._timers)
                    cb(*args)
                while self._ready:
                    cb, args = self._ready.popleft()
                    cb(*args)
                time.sleep(0.01)


    class Counter:
        def __init__(self, loop: LoopThread):
            self.loop = loop
            self.n = 0

        def bump(self):
            self.n += 1
            self.loop.call_later(1, self.reset)

        def reset(self):
            self.n = 0

        def kick(self):
            self.loop.call_soon(self.bump)
"""

# the reactor is a plain class whose ``run`` a thread runs; ``reset`` is reached by a timer (heap) and, with
# ALSO_THREAD, also as a Thread target
TARGET_THREAD = """\
    import collections
    import heapq
    import itertools
    import threading
    import time


    class Reactor:
        def __init__(self):
            self._ready = collections.deque()
            self._timers = []
            self._seq = itertools.count()
            self._running = True

        def call_soon(self, callback, *args):
            self._ready.append((callback, args))

        def call_later(self, delay, callback, *args):
            heapq.heappush(self._timers, (time.monotonic() + delay, next(self._seq), callback, args))

        def run(self):
            while self._running:
                while self._timers and self._timers[0][0] <= time.monotonic():
                    _, _, cb, args = heapq.heappop(self._timers)
                    cb(*args)
                while self._ready:
                    cb, args = self._ready.popleft()
                    cb(*args)
                time.sleep(0.01)


    class Counter:
        def __init__(self):
            self.loop = Reactor()
            self.n = 0
            self.t = threading.Thread(target=self.loop.run)
            self.t.start(){also}

        def bump(self):
            self.n += 1
            self.loop.{how}

        def reset(self):
            self.n = 0

        def kick(self):
            self.loop.call_soon(self.bump)
"""


ONE_SHOT = """\
    import heapq


    class Deferred:
        def __init__(self):
            self._h = []

        def later(self, prio, cb):
            heapq.heappush(self._h, (prio, cb))

        def fire_next(self):
            _, cb = heapq.heappop(self._h)
            cb()


    class User:
        def __init__(self, d: Deferred):
            self.d = d
            self.x = 0

        def go(self):
            self.d.later(1, self.a)
            self.d.later(2, self.b)
            self.d.fire_next()

        def a(self):
            self.x = 1

        def b(self):
            self.x = 2
"""


def test_control_a_popped_callable_no_while_loop_reaches_is_no_loop(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/oneshot.py": ONE_SHOT})
    assert not _loops(facts) and not facts.loop_candidates


def test_control_a_heap_and_selector_data_never_called_are_no_loop(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/jobs.py": DATA_HEAP})
    assert not _loops(facts) and not facts.loop_candidates


def test_control_callbacks_called_once_outside_a_while_loop_are_no_loop(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/hooks.py": ONCE})
    assert not _loops(facts) and not facts.loop_candidates


def test_control_a_reactor_on_a_thread_subclass_keeps_the_thread_rules(tmp_path):
    """A drain reached from a ``threading.Thread`` subclass's ``run`` is that thread's: no project loop."""
    facts = _facts(tmp_path, {"pkg/loop/bg.py": THREAD_SUBCLASS})
    assert not _loops(facts) and not facts.loop_candidates


def test_a_heap_timer_on_a_thread_target_loop_is_judged_as_a_deque_callback_was(tmp_path):
    """A reactor whose ``run`` is a ``Thread`` target: the heap timer ``reset`` gets exactly what a deque callback
    gets (the rules before this change, measured on the same loop with ``call_soon(self.reset)``; before it the heap timer is
    no callback, so this coverage test fails there)."""
    heap = _facts(tmp_path / "heap", {"pkg/loop/t.py": TARGET_THREAD.format(also="", how="call_later(1, self.reset)")})
    deque = _facts(tmp_path / "deque", {"pkg/loop/t.py": TARGET_THREAD.format(also="", how="call_soon(self.reset)")})
    ch, cd = _cand(heap, "pkg.loop.t.Counter.n"), _cand(deque, "pkg.loop.t.Counter.n")
    assert ch is not None and cd is not None
    assert (ch.one_loop, ch.caller_only, ch.callbacks, ch.readers, ch.writers, ch.gil) == \
        (cd.one_loop, cd.caller_only, cd.callbacks, cd.readers, cd.writers, cd.gil)


def test_a_heap_callback_also_run_as_a_thread_target_keeps_the_thread_rules(tmp_path):
    """A callback also run as a thread, for the new shape: ``reset`` is a timer callback and also a ``threading.Thread`` target, so ``n`` is no
    ordering candidate (the thread rules stand)."""
    also = "\n            self.t2 = threading.Thread(target=self.reset)\n            self.t2.start()"
    facts = _facts(tmp_path, {"pkg/loop/t.py": TARGET_THREAD.format(also=also, how="call_later(1, self.reset)")})
    assert _cand(facts, "pkg.loop.t.Counter.n") is None
    # and the same reactor without the thread does pair them (the control is live, not vacuous)
    plain = _facts(tmp_path / "plain",
                   {"pkg/loop/t.py": TARGET_THREAD.format(also="", how="call_later(1, self.reset)")})
    assert "pkg.loop.t.Counter.reset" in _loops(plain)["loop:pkg.loop.t.Reactor"]["callbacks"]


# ----------------------------------------------------------------------------- confirm, end to end (TLC)

ORDER = r"""---- MODULE Order ----
EXTENDS Integers
\* @loop pkg.loop.reactor.Reactor: Cbs
VARIABLES
    \* @code pkg.app.session.Session.buffer
    buffer,
    \* @ghost
    err,
    pc
vars == <<buffer, err, pc>>
Cbs == {1, 2}
Init == buffer = "list" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "flush" ELSE "expire"]
\* @at pkg/app/session.py: self.sock.send(b"".join(self.buffer)) within Session._flush
Flush(t) == t = 1 /\ pc[t] = "flush" /\ err' = (buffer = "none") /\ buffer' = "list" /\ pc' = [pc EXCEPT ![t] = "done"]
\* @at pkg/app/session.py: self.buffer = None within Session._expire
Expire(t) == t = 2 /\ pc[t] = "expire" /\ buffer' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Flush(t) \/ Expire(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
====
"""


def test_confirm_accepts_the_reactor_tag_for_a_timer_and_a_ready_callback(tmp_path):
    """``\\* @loop pkg.loop.reactor.Reactor`` on an expire-before-flush counterexample: ``_expire`` (a heap timer)
    and ``_flush`` (a ready callback) are callables handed to the loop, so the tag passes and the ordering is
    confirmed. Without this support ``_expire`` is no callback of the loop and the tag is not accepted for it."""
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import confirm_counterexample
    index = _write(tmp_path, {"pkg/loop/reactor.py": REACTOR, "pkg/app/session.py": SESSION,
                              "pkg/app/server.py": SERVER})
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir()
    (d / "Order.tla").write_text(ORDER)
    (d / "Order.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoErr\n")
    run = run_tlc(d / "Order.tla", d / "Order.cfg")
    assert run.outcome == "invariant", (run.outcome, run.message)
    c = confirm_counterexample(index, run, d / "Order.tla", d / "Order.cfg", runtime="unknown",
                               facts=concurrency_facts(index), library=[])
    lc = [e for e in c.effects if e.kind == "loop"]
    assert len(lc) == 1 and lc[0].status == "pass" and lc[0].detail.get("project_loop") == R, \
        [(x.status, x.reason) for x in lc]
    assert "pkg.app.session.Session._expire is a callable handed to the loop" in lc[0].reason, lc[0].reason
    assert c.verdict == "confirmed", (c.verdict, c.reasons)

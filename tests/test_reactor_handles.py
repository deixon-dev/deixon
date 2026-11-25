"""Three reactor shapes the textbook reactor support left out, each
a project loop now (``concurrency.py`` header, "Project event loops"; by structure, names never decide).

1. *Selector data that maps events to handles*: ``register(f, ev, {EVENT_READ: h, EVENT_WRITE: None})``, or a local
   dict filled with ``data[ev] = h`` (also a ``dict(key.data)`` / ``key.data.copy()`` copy given to ``modify``), drained
   through ``key.data[ev]`` / ``key.data.get(ev)``; also when ``select()``'s result is bound on one path and ``[]`` on
   the other.
2. *Handle objects that keep their callable in a less direct way*: ``self._cb, self._args = cb, args`` in the
   constructor (a tuple assignment), and a run method that calls it through a local (``fn = self._cb; fn(*args)``;
   ``fn, a = self._cb, self._args``). A ``__slots__`` handle with ``self.cb = cb`` and ``self.cb(*self.args)`` was
   already followed before this change (``test_a_slots_handle_with_a_direct_call_was_already_followed``): ``__slots__`` hides
   nothing from the facts.
3. *Handles flowing between containers in one pass*: one local takes a handle from the selector (``t = key.data``),
   from the timer heap (``heapq.heappop``) and from the ready deque, each appended to the deque and the deque drained
   by ``for _ in range(len(self._ready)): t = self._ready.popleft(); t.run()`` in ``step()``, whose ``while`` loop is
   in ``forever()`` / ``until()``.

Each coverage test fails on an engine without this support and passes now; the ``test_control_*`` tests pass on
both. Fixtures are written to ``tmp_path`` and read statically, never run (the end-to-end test runs TLC on a spec)."""

import textwrap
from pathlib import Path

import pytest

from deixon_engine.confirm import _Code, _project_callback_fns, _project_loop_of
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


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


# ----------------------------------------------------------------------------- 1. selector data: handles by event

# a handle per event in a local dict (``data[ev] = watch``, never in the display), drained by ``key.data[ev]``
POLLER = """\
    import selectors


    class Watch:
        def __init__(self, fn, args):
            self.fn = fn
            self.args = args
            self.dead = False

        def fire(self):
            self.fn(*self.args)


    class Poller:
        def __init__(self):
            self._sel = selectors.DefaultSelector()
            self._stop = False

        def _set(self, sock, which, watch):
            try:
                key = self._sel.get_key(sock)
            except KeyError:
                table = {selectors.EVENT_READ: None, selectors.EVENT_WRITE: None}
                table[which] = watch
                self._sel.register(sock, which, table)
                return
            table = dict(key.data)
            table[which] = watch
            self._sel.modify(sock, key.events | which, table)

        def watch_read(self, sock, fn, *args):
            self._set(sock, selectors.EVENT_READ, Watch(fn, args))

        def watch_write(self, sock, fn, *args):
            self._set(sock, selectors.EVENT_WRITE, Watch(fn, args))

        def halt(self):
            self._stop = True

        def serve(self):
            while not self._stop:
                for key, mask in self._sel.select(1.0):
                    for which in (selectors.EVENT_READ, selectors.EVENT_WRITE):
                        w = key.data[which]
                        if w is not None and mask & which and not w.dead:
                            w.fire()
"""

PEER = """\
    class Peer:
        def __init__(self, poller, sock):
            self.poller = poller
            self.sock = sock
            self.outbox = []
            poller.watch_read(sock, self.on_input)

        def on_input(self):
            data = self.sock.recv(1024)
            if not data:
                self.outbox = None
                return
            self.outbox.append(data)
            self.poller.watch_write(self.sock, self.on_output)

        def on_output(self):
            self.sock.send(b"".join(self.outbox))
            self.outbox.clear()
"""

# a callable per event in a dict display and a ``.copy()``; ``key.data.get(ev)``; ``ready = []`` when nothing is
# registered
HUB = """\
    import selectors
    import time


    class Hub:
        def __init__(self):
            self.sel = selectors.DefaultSelector()
            self.alive = True

        def on(self, sock, ev, fn):
            try:
                key = self.sel.get_key(sock)
            except KeyError:
                self.sel.register(sock, ev, {ev: fn})
                return
            fns = key.data.copy()
            fns[ev] = fn
            self.sel.modify(sock, key.events | ev, fns)

        def loop(self):
            while self.alive:
                if self.sel.get_map():
                    ready = self.sel.select(0.5)
                else:
                    time.sleep(0.5)
                    ready = []
                for key, mask in ready:
                    for ev in (selectors.EVENT_READ, selectors.EVENT_WRITE):
                        fn = key.data.get(ev)
                        if fn is not None and mask & ev:
                            fn()
"""

LINK = """\
    import selectors


    class Link:
        def __init__(self, hub, sock):
            self.hub = hub
            self.sock = sock
            self.pending = b""
            hub.on(sock, selectors.EVENT_READ, self.readable)

        def readable(self):
            self.pending += self.sock.recv(100)
            self.hub.on(self.sock, selectors.EVENT_WRITE, self.writable)

        def writable(self):
            n = self.sock.send(self.pending)
            self.pending = self.pending[n:]
"""

P = "loop:pkg.loop.poller.Poller"
H = "loop:pkg.loop.hub.Hub"


def test_handles_by_event_in_selector_data_are_element_slots_of_the_loop(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/poller.py": POLLER, "pkg/app/peer.py": PEER})
    loop = _loops(facts)[P]
    assert loop["drains"] == {"pkg.loop.poller.Watch.fn": ["pkg.loop.poller.Poller.serve"]}
    assert {"pkg.loop.poller.Poller.watch_read", "pkg.loop.poller.Poller.watch_write"} <= set(loop["handoff_methods"])
    assert loop["callbacks"] == ["pkg.app.peer.Peer.on_input", "pkg.app.peer.Peer.on_output"]
    c = _cand(facts, "pkg.app.peer.Peer.outbox")
    assert c is not None and c.project_loop == P and c.one_loop and not c.caller_only and c.gil == "no-window"
    assert c.callbacks == ["pkg.app.peer.Peer.on_input", "pkg.app.peer.Peer.on_output"]


def test_callables_by_event_through_get_and_a_copied_dict_are_drained(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/hub.py": HUB, "pkg/app/link.py": LINK})
    loop = _loops(facts)[H]
    assert loop["drains"] == {"pkg.loop.hub.Hub.sel": ["pkg.loop.hub.Hub.loop"]}
    assert loop["callbacks"] == ["pkg.app.link.Link.readable", "pkg.app.link.Link.writable"]
    assert loop["receivers"] and loop["receivers"][0]["confidence"] == "structure+interface"
    c = _cand(facts, "pkg.app.link.Link.pending")
    assert c is not None and c.project_loop == H and c.one_loop


def test_callable_and_args_pairs_by_event_unpacked_from_selector_data(tmp_path):
    """``{ev: (fn, args)}`` and ``fn, args = key.data[ev]``: the textbook reactor's ``(cb, args)`` data, one pair per event."""
    hub = HUB.replace("def on(self, sock, ev, fn):", "def on(self, sock, ev, fn, *args):") \
        .replace("{ev: fn}", "{ev: (fn, args)}").replace("fns[ev] = fn", "fns[ev] = (fn, args)") \
        .replace("fn = key.data.get(ev)\n                        if fn is not None and mask & ev:\n                            fn()",
                 "if ev in key.data and mask & ev:\n                            fn, args = key.data[ev]\n"
                 "                            fn(*args)")
    assert "fn(*args)" in hub and "(fn, args)}" in hub
    facts = _facts(tmp_path, {"pkg/loop/hub.py": hub, "pkg/app/link.py": LINK})
    loop = _loops(facts)[H]
    assert loop["drains"] == {"pkg.loop.hub.Hub.sel": ["pkg.loop.hub.Hub.loop"]}
    assert loop["callbacks"] == ["pkg.app.link.Link.readable", "pkg.app.link.Link.writable"]


# ----------------------------------------------------------------------------- 2. handles keeping the callable

HANDLE = """\
    import heapq
    import itertools
    import time


    class Job:
        __slots__ = ("cb", "args", "off")

        def __init__(self, cb, args):
            {init}
            self.off = False

        def go(self):
            {run}


    class TimedJob(Job):
        __slots__ = ("due", "n")

        def __init__(self, due, n, cb, args):
            super().__init__(cb, args)
            self.due = due
            self.n = n

        def __lt__(self, other):
            return (self.due, self.n) < (other.due, other.n)


    class Clock:
        def __init__(self):
            self._heap = []
            self._ids = itertools.count()
            self._on = True

        def after(self, delay, cb, *args):
            j = TimedJob(time.monotonic() + delay, next(self._ids), cb, args)
            heapq.heappush(self._heap, j)
            return j

        def run(self):
            while self._on:
                if self._heap:
                    j = heapq.heappop(self._heap)
                    if not j.off:
                        j.go()


    class Lease:
        def __init__(self, clock):
            self.clock = clock
            self.holder = None
            clock.after(5, self.expire)
            clock.after(1, self.renew)

        def renew(self):
            if self.holder is not None:
                self.holder = self.holder + "!"

        def expire(self):
            self.holder = None
"""
C = "loop:pkg.loop.clock.Clock"
SHAPES = {
    "tuple-init": ("self.cb, self.args = cb, args", "self.cb(*self.args)"),
    "local-call": ("self.cb = cb\n            self.args = args", "fn = self.cb\n            fn(*self.args)"),
    "unpacked-call": ("self.cb = cb\n            self.args = args", "fn, a = self.cb, self.args\n            fn(*a)"),
    "tuple-init-local-call": ("self.cb, self.args = cb, args", "fn = self.cb\n            fn(*self.args)"),
}


def _clock(root, init, run):
    return _facts(root, {"pkg/loop/clock.py": HANDLE.format(init=init, run=run)})


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_a_handle_keeping_its_callable_less_directly_is_an_element_slot(tmp_path, shape):
    facts = _clock(tmp_path, *SHAPES[shape])
    loop = _loops(facts)[C]
    assert loop["drains"] == {"pkg.loop.clock.Job.cb": ["pkg.loop.clock.Clock.run"]}
    assert loop["callbacks"] == ["pkg.loop.clock.Lease.expire", "pkg.loop.clock.Lease.renew"]
    c = _cand(facts, "pkg.loop.clock.Lease.holder")
    assert c is not None and c.one_loop and c.callbacks == ["pkg.loop.clock.Lease.expire", "pkg.loop.clock.Lease.renew"]


def test_a_slots_handle_with_a_direct_call_was_already_followed(tmp_path):
    """A slots handle (``__slots__``, ``self.cb = cb``, ``self.cb(*self.args)``, a subclass on a heap)
    was a loop before this change too: it is kept, not new. The ``go`` call is its own run (the textbook reactor's cut)."""
    facts = _clock(tmp_path, "self.cb = cb\n            self.args = args", "self.cb(*self.args)")
    loop = _loops(facts)[C]
    assert loop["callbacks"] == ["pkg.loop.clock.Lease.expire", "pkg.loop.clock.Lease.renew"]


# ----------------------------------------------------------------------------- 3. one pass, three containers

CORE = """\
    import collections
    import heapq
    import itertools
    import selectors
    import time


    class Task:
        def __init__(self, func, args):
            self.func = func
            self.args = args
            self.skip = False

        def execute(self):
            self.func(*self.args)


    class Delayed(Task):
        def __init__(self, at, seq, func, args):
            super().__init__(func, args)
            self.at = at
            self.seq = seq

        def __lt__(self, other):
            return (self.at, self.seq) < (other.at, other.seq)


    class Core{base}:
        def __init__(self):
            self._sel = selectors.DefaultSelector()
            self._pending = collections.deque()
            self._delayed = []
            self._seq = itertools.count()
            self._halt = False

        def soon(self, func, *args):
            t = Task(func, args)
            self._pending.append(t)
            return t

        def later(self, delay, func, *args):
            t = Delayed(time.monotonic() + delay, next(self._seq), func, args)
            heapq.heappush(self._delayed, t)
            return t

        def readable(self, sock, func, *args):
            self._sel.register(sock, selectors.EVENT_READ, Task(func, args))

        def step(self, timeout=None):
            for key, mask in self._sel.select(timeout):
                t = key.data
                if not t.skip:
                    self._pending.append(t)
            now = time.monotonic()
            while self._delayed and self._delayed[0].at <= now:
                t = heapq.heappop(self._delayed)
                self._pending.append(t)
            for _ in range(len(self._pending)):
                t = self._pending.popleft()
                if not t.skip:
                    t.execute()
    {drivers}
"""
DRIVERS = """
        def forever(self):
            while not self._halt:
                self.step(0.1)

        def until(self, pred):
            while not pred():
                self.step(0.05)
"""
CLIENT = """\
    class Client:
        def __init__(self, core, sock):
            self.core = core
            self.sock = sock
            self.buf = []
            core.readable(sock, self.on_data)
            core.later(10, self.on_timeout)

        def on_data(self):
            self.buf.append(self.sock.recv(100))
            self.core.soon(self.flush)

        def flush(self):
            self.sock.send(b"".join(self.buf))
            self.buf = []

        def on_timeout(self):
            self.buf = None
"""
K = "loop:pkg.loop.core.Core"


def _core(root, base="", drivers=DRIVERS, client=CLIENT):
    return _write(root, {"pkg/loop/core.py": CORE.format(base=base, drivers=drivers),
                         "pkg/app/client.py": client})


def test_handles_from_selector_heap_and_deque_drained_in_one_pass(tmp_path):
    facts = concurrency_facts(_core(tmp_path))
    loop = _loops(facts)[K]
    assert loop["drains"] == {"pkg.loop.core.Task.func": ["pkg.loop.core.Core.step"]}
    assert {"pkg.loop.core.Core.soon", "pkg.loop.core.Core.later", "pkg.loop.core.Core.readable"} \
        <= set(loop["handoff_methods"])
    assert loop["callbacks"] == ["pkg.app.client.Client.flush", "pkg.app.client.Client.on_data",
                                 "pkg.app.client.Client.on_timeout"]
    c = _cand(facts, "pkg.app.client.Client.buf")
    assert c is not None and c.project_loop == K and c.one_loop and not c.caller_only and c.gil == "no-window"
    assert c.callbacks == ["pkg.app.client.Client.flush", "pkg.app.client.Client.on_data",
                           "pkg.app.client.Client.on_timeout"]


def test_confirm_resolves_the_core_and_its_callbacks(tmp_path):
    index = _core(tmp_path)
    code = _Code(index, concurrency_facts(index))
    for name in ("pkg.loop.core.Core", K):
        cid, info, how = _project_loop_of(code, name)
        assert cid == K, (name, how)
    cbs = _project_callback_fns(code, _project_loop_of(code, K)[1])
    assert {"pkg.app.client.Client.flush", "pkg.app.client.Client.on_timeout"} <= set(cbs)


# ----------------------------------------------------------------------------- controls

# selector data of handles by event, read but never run: nothing is handed to a loop
COUNTER = """\
    import selectors


    class Watch:
        def __init__(self, fn):
            self.fn = fn

        def fire(self):
            self.fn()


    class Counter:
        def __init__(self):
            self._sel = selectors.DefaultSelector()
            self.seen = 0
            self.on = True

        def watch(self, sock, fn):
            table = {selectors.EVENT_READ: None, selectors.EVENT_WRITE: None}
            table[selectors.EVENT_READ] = Watch(fn)
            self._sel.register(sock, selectors.EVENT_READ, table)

        def count(self):
            while self.on:
                for key, mask in self._sel.select(1.0):
                    w = key.data[selectors.EVENT_READ]
                    if w is not None:
                        self.seen += 1


    class User:
        def __init__(self, counter, sock):
            self.n = 0
            counter.watch(sock, self.a)
            counter.watch(sock, self.b)

        def a(self):
            self.n += 1

        def b(self):
            self.n = 0
"""


def test_control_a_dict_of_handles_never_drained_is_no_loop(tmp_path):
    facts = _facts(tmp_path, {"pkg/loop/counter.py": COUNTER})
    assert not _loops(facts) and not facts.loop_candidates


def test_the_dict_control_is_live_when_the_handle_it_reads_is_run(tmp_path):
    """The control above is not vacuous: the same code running the handle it reads is a loop (coverage of these shapes)."""
    fired = _facts(tmp_path, {"pkg/loop/counter.py": COUNTER.replace("self.seen += 1", "w.fire()")})
    assert _loops(fired)["loop:pkg.loop.counter.Counter"]["callbacks"] == ["pkg.loop.counter.User.a",
                                                                         "pkg.loop.counter.User.b"]


def test_control_a_for_range_drain_no_while_loop_reaches_is_no_loop(tmp_path):
    """``step()`` drains the deque in a ``for`` over a range, but only a public ``tick()`` calls it, once: no while loop
    of the loop's own code runs it, so it is no loop (the while-loop precision rule)."""
    tick = "\n        def tick(self):\n            self.step(0)\n"
    facts = concurrency_facts(_core(tmp_path, drivers=tick))
    assert not _loops(facts) and not facts.loop_candidates


def test_control_the_reactor_on_a_thread_subclass_keeps_the_thread_rules(tmp_path):
    """The same reactor whose while loop is a ``threading.Thread`` subclass's ``run`` is that thread's."""
    run = "\n        def run(self):\n            while not self._halt:\n                self.step(0.1)\n"
    src = CORE.replace("    import collections\n", "    import collections\n    import threading\n", 1)
    index = _write(tmp_path, {"pkg/loop/core.py": src.format(base="(threading.Thread)", drivers=run),
                              "pkg/app/client.py": CLIENT})
    facts = concurrency_facts(index)
    assert not _loops(facts) and not facts.loop_candidates


# ----------------------------------------------------------------------------- confirm, end to end (TLC)

ORDER = r"""---- MODULE Order ----
EXTENDS Integers
\* @loop pkg.loop.core.Core: Cbs
VARIABLES
    \* @code pkg.app.client.Client.buf
    buf,
    \* @ghost
    err,
    pc
vars == <<buf, err, pc>>
Cbs == {1, 2}
Init == buf = "list" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "flush" ELSE "expire"]
\* @at pkg/app/client.py: self.sock.send(b"".join(self.buf)) within Client.flush
Flush(t) == t = 1 /\ pc[t] = "flush" /\ err' = (buf = "none") /\ buf' = "list" /\ pc' = [pc EXCEPT ![t] = "done"]
\* @at pkg/app/client.py: self.buf = None within Client.on_timeout
Expire(t) == t = 2 /\ pc[t] = "expire" /\ buf' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Flush(t) \/ Expire(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
====
"""


def test_confirm_accepts_the_core_tag_for_a_timer_and_a_ready_callback(tmp_path):
    """``\\* @loop pkg.loop.core.Core`` on a timeout-before-flush counterexample: ``on_timeout`` (a heap timer, moved
    to the ready deque) and ``flush`` (a ready callback) are callables handed to the loop, so the tag passes and the
    ordering is confirmed. Without this support there is no project loop and the tag is not accepted."""
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import confirm_counterexample
    index = _core(tmp_path)
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir()
    (d / "Order.tla").write_text(ORDER)
    (d / "Order.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoErr\n")
    run = run_tlc(d / "Order.tla", d / "Order.cfg")
    assert run.outcome == "invariant", (run.outcome, run.message)
    c = confirm_counterexample(index, run, d / "Order.tla", d / "Order.cfg", runtime="unknown",
                               facts=concurrency_facts(index), library=[])
    lc = [e for e in c.effects if e.kind == "loop"]
    assert len(lc) == 1 and lc[0].status == "pass" and lc[0].detail.get("project_loop") == K, \
        [(x.status, x.reason) for x in lc]
    assert "pkg.app.client.Client.on_timeout is a callable handed to the loop" in lc[0].reason, lc[0].reason
    assert c.verdict == "confirmed", (c.verdict, c.reasons)

"""Project event loops, phase 2: ``@loop`` accepts a PROJECT event loop, and confirm
judges its callbacks by one-loop rules that may raise and relabel but never refute.

    1  ``\\* @loop <dotted class path>: <threads>`` names a project loop the facts detect by structure
       (``project_loops``); a declared step must be a callable handed to it, code only such callables call, or code
       the application's callbacks may call; a step that runs only on another OS thread is a ``mismatch``; a class
       that is no detected loop is ``uncertain`` naming why.
    2  a pause BETWEEN whole callbacks is possible (an ordering); a pause INSIDE one synchronous callback is
       ``uncertain``, depending on the loop's question, never ``refuted`` (part 4). A function a thread
       context also reaches keeps the thread rules (part 3).
    3  (``test_phase2_replay_1e82.py``) replay calls the callbacks in the trace's order on one thread.
    4  kinds (``SslConnect``, ``LocksEvent``): a one-loop failure reached in a plain serial order
       of whole calls the application makes is ``deterministic``; one that needs the loop's choice of a callback's
       place, or a task paused at an await inside its call, stays ``ordering``.

Every case runs real TLC over a module written here and ``confirm_counterexample`` over a small package (the code
is never imported)."""

import textwrap
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

LOOP = '''\
"""A project event loop: callbacks run whole, one at a time, on the loop's thread."""
import collections
import threading


class Loop:
    def __init__(self):
        self._callbacks = collections.deque()
        self._lock = threading.Lock()
        self._running = False

    def add_callback(self, callback):
        with self._lock:
            self._callbacks.append(callback)

    def start(self):
        self._running = True
        while self._running:
            while self._callbacks:
                cb = self._callbacks.popleft()
                cb()

    def stop(self):
        self._running = False
'''

CONN = '''\
"""Application code whose callbacks run on the loop."""
import threading

from r20pl.loop import Loop


class Conn:
    def __init__(self, loop: Loop):
        self.loop = loop
        self.closed = False
        self.buf = []
        self.n = 0
        self.ticks = 0
        self.t = threading.Thread(target=self.pump)
        self.t.start()
        self.t2 = threading.Thread(target=self.on_tick)
        self.t2.start()

    def open(self):
        self.loop.add_callback(self.on_read)
        self.loop.add_callback(self.on_data)
        self.loop.add_callback(self.on_close)
        self.loop.add_callback(self.on_tick)

    def on_read(self):
        if not self.closed:
            data = self.fetch()
            self.buf.append(data)
        self.n = self.n + 1

    def on_data(self):
        self.buf.append(b"y")

    def on_tick(self):
        v = self.ticks
        self.ticks = v + 1

    def fetch(self):
        return b"x"

    def on_close(self):
        self.closed = True
        self.buf = None

    def pump(self):
        self.n = self.n + 1
'''

# tornado.locks.Event: wait() hands out the current future, clear() replaces it unconditionally
LOCKS = '''\
"""Event (tornado 4.x shape) and a two-call SSL connect (tornado iostream shape)."""


class Future:
    def __init__(self):
        self._done = False

    def done(self):
        return self._done

    def set_result(self, value):
        self._done = True


class Event:
    def __init__(self):
        self._future = Future()

    def set(self):
        if not self._future.done():
            self._future.set_result(None)

    def clear(self):
        self._future = Future()

    def wait(self):
        return self._future


class Stream:
    def __init__(self):
        self.closed = False
        self.hs = None

    def connect(self, fail):
        if fail:
            self.closed = True
            return None
        self.registered = True

    def handshake_done(self):
        self.hs = None


class SSLStream(Stream):
    def connect(self, fail):
        Stream.connect(self, fail)
        return self.wait_for_handshake()

    def wait_for_handshake(self):
        self.hs = "pending"
        return self.hs


class Counter:
    def __init__(self):
        self.n = 0

    async def incr_slow(self):
        import asyncio
        w = self.n
        await asyncio.sleep(0)
        self.n = w + 1
'''


def spec(name: str, tag: str, body: str) -> str:
    return f"---- MODULE {name} ----\nEXTENDS Integers\n{tag}\n{textwrap.dedent(body)}\n====\n"


INSIDE = r'''
VARIABLES
    \* @code r20pl.conn.Conn.closed
    closed,
    \* @code r20pl.conn.Conn.buf
    buf,
    \* @ghost
    err,
    pc
vars == <<closed, buf, err, pc>>
Cbs == {1, 2}
Init == closed = FALSE /\ buf = "list" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "check" ELSE "close"]
\* @at r20pl/conn.py: if not self.closed: within Conn.on_read
Check(t) == t = 1 /\ pc[t] = "check" /\ pc' = [pc EXCEPT ![t] = IF closed THEN "done" ELSE "append"]
            /\ UNCHANGED <<closed, buf, err>>
\* @at r20pl/conn.py: self.buf.append(data) within Conn.on_read
Append(t) == t = 1 /\ pc[t] = "append" /\ err' = (buf = "none") /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<closed, buf>>
\* @at r20pl/conn.py: self.closed = True within Conn.on_close
Close(t) == t = 2 /\ pc[t] = "close" /\ closed' = TRUE /\ buf' = "none" /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Check(t) \/ Append(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
'''

ORDER = r'''
VARIABLES
    \* @code r20pl.conn.Conn.buf
    buf,
    \* @ghost
    err,
    pc
vars == <<buf, err, pc>>
Cbs == {1, 2}
Init == buf = "list" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "data" ELSE "close"]
\* @at r20pl/conn.py: self.buf.append(b"y") within Conn.on_data
Data(t) == t = 1 /\ pc[t] = "data" /\ err' = (buf = "none") /\ buf' = buf /\ pc' = [pc EXCEPT ![t] = "done"]
\* @at r20pl/conn.py: self.closed = True within Conn.on_close
Close(t) == t = 2 /\ pc[t] = "close" /\ buf' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Data(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
'''

THREADY = r'''
VARIABLES
    \* @code r20pl.conn.Conn.n
    n,
    pc
vars == <<n, pc>>
Cbs == {1, 2}
Init == n = 0 /\ pc = [t \in Cbs |-> "go"]
\* @at r20pl/conn.py: self.n = self.n + 1 within Conn.on_read
Read(t) == t = 1 /\ pc[t] = "go" /\ n' = n + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
\* @at r20pl/conn.py: self.n = self.n + 1 within Conn.pump
Pump(t) == t = 2 /\ pc[t] = "go" /\ n' = n + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Read(t) \/ Pump(t)) \/ Done
Spec == Init /\ [][Next]_vars
NotTwo == n < 2
'''

# a lost update inside ``on_tick``, a callback that a threading.Thread also runs (a cross-thread entry)
TICK = r'''
VARIABLES
    \* @code r20pl.conn.Conn.ticks
    ticks,
    \* @ghost
    tmp,
    pc
vars == <<ticks, tmp, pc>>
Cbs == {1, 2}
Init == ticks = 0 /\ tmp = [t \in Cbs |-> 0] /\ pc = [t \in Cbs |-> "read"]
\* @at r20pl/conn.py: v = self.ticks within Conn.on_tick
Read(t) == pc[t] = "read" /\ tmp' = [tmp EXCEPT ![t] = ticks] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED ticks
\* @at r20pl/conn.py: self.ticks = v + 1 within Conn.on_tick
Write(t) == pc[t] = "write" /\ ticks' = tmp[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Read(t) \/ Write(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoLost == (\A t \in Cbs : pc[t] = "done") => ticks = 2
'''

# LocksEvent, on the fixture's Event: W waits, C clears then sets; one coroutine is enough
EVENT = r'''
CONSTANT MaxF
VARIABLES
    \* @code r20pl.locks.Event._future
    future,
    \* @code r20pl.locks.Future._done
    done,
    \* @ghost
    held,
    pc
vars == <<future, done, held, pc>>
Tasks == {"W", "C"}
Init == future = 0 /\ done = {} /\ held = -1 /\ pc = [t \in Tasks |-> IF t = "W" THEN "wait" ELSE "clear"]
\* @at r20pl/locks.py: return self._future within Event.wait
Wait(t) == t = "W" /\ pc[t] = "wait" /\ held' = future /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<future, done>>
\* @at r20pl/locks.py: self._future = Future() within Event.clear
Clear(t) == t = "C" /\ pc[t] = "clear" /\ future < MaxF /\ future' = future + 1 /\ pc' = [pc EXCEPT ![t] = "set"]
            /\ UNCHANGED <<done, held>>
\* @at r20pl/locks.py: if not self._future.done(): within Event.set
Set(t) == t = "C" /\ pc[t] = "set" /\ done' = done \cup {future} /\ pc' = [pc EXCEPT ![t] = "done"]
          /\ UNCHANGED <<future, held>>
Done == /\ \A t \in Tasks : pc[t] = "done"
        /\ UNCHANGED vars
Next == (\E t \in Tasks : Wait(t) \/ Clear(t) \/ Set(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoLostWakeup == (pc["C"] = "done" /\ pc["W"] = "done") => held \in done
'''

# SslConnect, on the fixture's SSLStream: the application's ONE synchronous connect() fails at once
# and still leaves a pending handshake future; the loop task never needs to move
SSL = r'''
VARIABLES
    \* @code r20pl.locks.Stream.closed
    closed,
    \* @code r20pl.locks.Stream.hs
    hs,
    \* @code r20pl.locks.Stream.registered
    registered,
    pc
vars == <<closed, hs, registered, pc>>
Tasks == {1, 2}
Init == closed = FALSE /\ hs = "none" /\ registered = FALSE /\ pc = [t \in Tasks |-> IF t = 1 THEN "connect" ELSE "loop"]
\* @at r20pl/locks.py: if fail: within Stream.connect
ConnectFails(t) == t = 1 /\ pc[t] = "connect" /\ closed' = TRUE /\ pc' = [pc EXCEPT ![t] = "waitforhandshake"]
                   /\ UNCHANGED <<hs, registered>>
\* @at r20pl/locks.py: if fail: within Stream.connect
ConnectPending(t) == t = 1 /\ pc[t] = "connect" /\ registered' = TRUE /\ pc' = [pc EXCEPT ![t] = "waitforhandshake"]
                     /\ UNCHANGED <<closed, hs>>
\* @at r20pl/locks.py: self.hs = "pending" within SSLStream.wait_for_handshake
WaitForHandshake(t) == t = 1 /\ pc[t] = "waitforhandshake" /\ hs' = "pending" /\ pc' = [pc EXCEPT ![t] = "done"]
                       /\ UNCHANGED <<closed, registered>>
\* @at r20pl/locks.py: self.hs = None within Stream.handshake_done
Handshake(t) == t = 2 /\ pc[t] = "loop" /\ pc[1] = "done" /\ registered /\ ~closed /\ hs' = "none"
                /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<closed, registered>>
\* @saturation
Done == pc[1] = "done" /\ (pc[2] = "done" \/ closed) /\ UNCHANGED vars
Next == (\E t \in Tasks : ConnectFails(t) \/ ConnectPending(t) \/ WaitForHandshake(t) \/ Handshake(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoStranded == ~(pc[1] = "done" /\ closed /\ hs = "pending")
'''

# control: a lost update that needs a task paused at its await (a genuine one-loop ordering)
AWAIT = r'''
VARIABLES
    \* @code r20pl.locks.Counter.n
    n,
    \* @ghost
    tmp,
    pc
vars == <<n, tmp, pc>>
Tasks == {1, 2}
Init == n = 0 /\ tmp = [t \in Tasks |-> 0] /\ pc = [t \in Tasks |-> "read"]
\* @at r20pl/locks.py: w = self.n within Counter.incr_slow
Read(t) == pc[t] = "read" /\ tmp' = [tmp EXCEPT ![t] = n] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED n
\* @at r20pl/locks.py: self.n = w + 1 within Counter.incr_slow
Write(t) == pc[t] = "write" /\ n' = tmp[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Read(t) \/ Write(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoLost == (\A t \in Tasks : pc[t] = "done") => n = 2
'''

PL = r"\* @loop r20pl.loop.Loop: Cbs"
SPECS = {
    "Inside": (PL, INSIDE, "INVARIANT NoErr"),
    "Order": (PL, ORDER, "INVARIANT NoErr"),
    "Thready": (PL, THREADY, "INVARIANT NotTwo"),
    "Tick": (PL, TICK, "INVARIANT NoLost"),
    "Unknown": (r"\* @loop r20pl.conn.Conn: Cbs", ORDER, "INVARIANT NoErr"),
    "Event": (r"\* @loop L: Tasks", EVENT, "CONSTANT MaxF = 2\nINVARIANT NoLostWakeup"),
    "Ssl": (r"\* @loop L: Tasks", SSL, "INVARIANT NoStranded"),
    "Await": (r"\* @loop L: Tasks", AWAIT, "INVARIANT NoLost"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("round20pl") / "r20"
    pkg = root / "r20pl"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "loop.py").write_text(LOOP)
    (pkg / "conn.py").write_text(CONN)
    (pkg / "locks.py").write_text(LOCKS)
    for name, (tag, body, cfg) in SPECS.items():
        (d / f"{name}.tla").write_text(spec(name, tag, body))
        (d / f"{name}.cfg").write_text(f"SPECIFICATION Spec\n{cfg}\n")
    return root


@pytest.fixture(scope="module")
def facts_(app):
    index = build_index(app)
    return index, concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, facts_, name, runtime="unknown"):
    index, facts = facts_
    d = app / "r20pl" / ".deixon"
    if name not in _RUNS:
        run = run_tlc(d / f"{name}.tla", d / f"{name}.cfg")
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    return confirm_counterexample(index, _RUNS[name], d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime,
                                  facts=facts, library=[])


def loop_checks(c):
    return [e for e in c.effects if e.kind == "loop"]


def switches(c):
    return [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch"]


QUESTION = "Are `Loop`'s callbacks and `Loop.add_callback` called only from the loop's thread?"


# ----------------------------------------------------------------------------- 1: the tag names a project loop

def test_the_fixture_loop_is_a_detected_project_loop(facts_):
    _, facts = facts_
    info = facts.project_loops["loop:r20pl.loop.Loop"]
    assert {"r20pl.conn.Conn.on_close", "r20pl.conn.Conn.on_data"} <= set(info["callbacks"]), info
    assert info["question"] == QUESTION


def test_a_project_loop_tag_is_accepted_for_its_callbacks(app, facts_):
    c = confirm(app, facts_, "Order")
    lc = loop_checks(c)
    assert len(lc) == 1 and lc[0].status == "pass" and lc[0].detail.get("project_loop") == "loop:r20pl.loop.Loop", \
        [(x.status, x.reason) for x in lc]
    assert "r20pl.conn.Conn.on_data is a callable handed to the loop" in lc[0].reason, lc[0].reason
    assert any("callbacks of one project event loop (@loop r20pl.loop.Loop" in a for a in c.assumptions), c.assumptions
    assert any(d.startswith(QUESTION) for d in c.depends_on), c.depends_on
    ctx = [ch for p in c.preemptions for ch in p.checks if ch.kind == "contexts"]
    assert ctx and all(ch.status == "pass" and ch.detail.get("project_loop") for ch in ctx), [ch.reason for ch in ctx]
    assert c.verdict == "confirmed", c.reasons


def test_a_step_that_runs_only_on_another_thread_is_a_mismatch(app, facts_):
    c = confirm(app, facts_, "Thready")
    assert c.verdict == "mismatch", (c.verdict, c.reasons)
    bad = [x for x in loop_checks(c) if x.status == "mismatch"]
    assert bad and "r20pl.conn.Conn.pump" in bad[0].reason and "thread:r20pl.conn.Conn.pump" in bad[0].reason, \
        [x.reason for x in loop_checks(c)]


def test_a_class_that_is_no_detected_loop_is_uncertain_naming_why(app, facts_):
    c = confirm(app, facts_, "Unknown")
    lc = loop_checks(c)
    assert lc and lc[0].status == "uncertain" and "do not detect it as a project event loop" in lc[0].reason \
        and "r20pl.loop.Loop" in lc[0].reason, [x.reason for x in lc]
    assert c.verdict == "uncertain"


# ----------------------------------------------------------------------------- 2: between, inside, cross-thread

def test_a_pause_between_whole_callbacks_is_possible(app, facts_):
    c = confirm(app, facts_, "Order", runtime="cpython-gil")
    sw = switches(c)
    assert sw and all(ch.status == "pass" and ch.detail.get("model") == "project-loop" for ch in sw), \
        [(ch.status, ch.reason) for ch in sw]
    assert c.verdict == "confirmed"


@pytest.mark.parametrize("runtime", ["unknown", "cpython-gil", "cpython-free-threaded"])
def test_a_pause_inside_a_callback_is_uncertain_on_the_loop_question_never_refuted(app, facts_, runtime):
    c = confirm(app, facts_, "Inside", runtime=runtime)
    assert c.verdict == "uncertain", (c.verdict, c.reasons)
    assert set(c.by_runtime.values()) <= {"uncertain"}, c.by_runtime
    inside = [ch for ch in switches(c) if ch.detail.get("inside_callback")]
    assert inside, [(ch.status, ch.reason) for ch in switches(c)]
    for ch in inside:
        assert ch.status == "uncertain" and ch.detail.get("switch") is None, (ch.status, ch.reason)
        assert ch.detail.get("loop_question") == QUESTION and QUESTION in ch.reason, ch.reason
        assert "pause inside one synchronous callback" in ch.reason and "does not refute" in ch.reason, ch.reason
    assert not [ch for p in c.preemptions for ch in p.checks if ch.status in ("refuted", "depends")]
    assert any(d.startswith(QUESTION) for d in c.depends_on), c.depends_on
    assert c.kind is None


def test_a_cross_thread_callback_keeps_the_thread_rules(app, facts_):
    """``on_tick`` is handed to the loop AND is a threading.Thread target: a pause inside it is judged by the thread
    rules (a lost update with no switch point: the GIL's verdict), not turned into the loop's uncertain."""
    g = confirm(app, facts_, "Tick", runtime="cpython-gil")
    sw = switches(g)
    assert sw and all(ch.detail.get("model") == "threads" and not ch.detail.get("inside_callback") for ch in sw), \
        [(ch.detail, ch.reason) for ch in sw]
    assert any("judged by the thread rules although the threads are declared on @loop" in ch.reason for ch in sw), \
        [ch.reason for ch in sw]
    ctx = [ch for p in g.preemptions for ch in p.checks if ch.kind == "contexts"]
    assert ctx and all("project_loop_thread_rules" in ch.detail for ch in ctx), [ch.reason for ch in ctx]
    c = confirm(app, facts_, "Tick", runtime="cpython-free-threaded")
    assert c.verdict == "confirmed" and c.kind == "race", (c.verdict, c.kind, c.kind_reason)


# ----------------------------------------------------------------------------- 4: kinds

def test_a_one_loop_failure_in_a_plain_order_of_application_calls_is_deterministic(app, facts_):
    """``f = ev.wait(); ev.clear(); ev.set()``: one coroutine is enough (was ``ordering``)."""
    c = confirm(app, facts_, "Event")
    assert c.verdict == "confirmed", c.reasons
    assert c.kind == "deterministic", (c.kind, c.kind_reason)
    assert "plain serial order of whole calls reaches it" in c.kind_reason, c.kind_reason


def test_one_synchronous_call_that_fails_alone_is_deterministic(app, facts_):
    """One synchronous ``SSLStream.connect`` calls ``Stream.connect`` then ``wait_for_handshake``; the
    loop task never moves. The kind no longer calls them "separate calls" with "an await between the two calls"."""
    c = confirm(app, facts_, "Ssl")
    assert c.verdict == "confirmed", c.reasons
    assert c.kind == "deterministic", (c.kind, c.kind_reason)
    assert "only thread 1 moves" in c.kind_reason, c.kind_reason
    assert "an await between the two calls" not in c.kind_reason, c.kind_reason


def test_control_a_genuine_one_loop_ordering_at_an_await_stays_ordering(app, facts_):
    c = confirm(app, facts_, "Await")
    assert c.verdict == "confirmed", c.reasons
    assert c.kind == "ordering", (c.kind, c.kind_reason)


def test_control_two_callbacks_the_loop_orders_stay_ordering(app, facts_):
    c = confirm(app, facts_, "Order")
    assert c.kind == "ordering", (c.kind, c.kind_reason)
    assert "callbacks the loop invokes" in c.kind_reason, c.kind_reason

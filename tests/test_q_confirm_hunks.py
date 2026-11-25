"""Deployment questions, steps 1-2, confirm changes H1-H5: confirm reads the typed answers.

    H1  ``python_runtime`` is a dependency only when the GIL and free-threaded verdicts differ.
    H2  a project ``@loop``'s ``library_usage`` is parsed (``deploy.model.usage_kind``): loop/both is the assumption,
        none/threads makes the declaration ``uncertain``, anything else stays a dependency naming F2.
    H3  the same for an asyncio ``@loop``.
    H4  the project loop's answer (``project_loops[cid]["answer"]``): yes drops the loop question and lets
        a pause inside one synchronous callback be refuted; no makes the declaration ``uncertain``.
    H5  F2 (b): a derived ``lifecycle`` False refutes a close/stop step on the user's own threads.

Every case runs real TLC over a module written here and ``confirm_counterexample`` over a small package (the code
is never imported); answers are recorded through ``QuestionAnswers`` and read back through the facts or
``mcp.server._sharing_answers``, as the tools do. Each answered case sits beside its control: the same fixture with
NO answer keeps its verdict and its question ids.
"""

import shutil
import textwrap
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

EL = {"action": "accept", "request_id": "t-1", "client": "pytest", "client_version": "0", "at": 0.0}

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

from qh.loop import Loop


class Conn:
    def __init__(self, loop: Loop):
        self.loop = loop
        self.closed = False
        self.buf = []
        self.ticks = 0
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

    def send(self, data):
        self.buf.append(data)
'''

AIO = '''\
"""Coroutines of one asyncio loop."""
import asyncio


class Counter:
    def __init__(self):
        self.n = 0

    async def incr_slow(self):
        w = self.n
        await asyncio.sleep(0)
        self.n = w + 1
'''

POOL = '''\
"""A public object with a close method, used from the user's own threads."""


class Pool:
    def __init__(self):
        self.closed = False
        self.items = []

    def put(self, x):
        if not self.closed:
            self.items.append(x)

    def close(self):
        self.closed = True
        self.items = None
'''

CODE = {"qh/__init__.py": "", "qh/loop.py": LOOP, "qh/conn.py": CONN, "qh/aio.py": AIO, "qh/pool.py": POOL}

# a pause inside one synchronous callback (on_read's check, then its append), with on_close between
INSIDE = r'''
VARIABLES
    \* @code qh.conn.Conn.closed
    closed,
    \* @code qh.conn.Conn.buf
    buf,
    \* @ghost
    err,
    pc
vars == <<closed, buf, err, pc>>
Cbs == {1, 2}
Init == closed = FALSE /\ buf = "list" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "check" ELSE "close"]
\* @at qh/conn.py: if not self.closed: within Conn.on_read
Check(t) == t = 1 /\ pc[t] = "check" /\ pc' = [pc EXCEPT ![t] = IF closed THEN "done" ELSE "append"]
            /\ UNCHANGED <<closed, buf, err>>
\* @at qh/conn.py: self.buf.append(data) within Conn.on_read
Append(t) == t = 1 /\ pc[t] = "append" /\ err' = (buf = "none") /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<closed, buf>>
\* @at qh/conn.py: self.closed = True within Conn.on_close
Close(t) == t = 2 /\ pc[t] = "close" /\ closed' = TRUE /\ buf' = "none" /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Check(t) \/ Append(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
'''

# two whole callbacks the loop orders: on_data after on_close
ORDER = r'''
VARIABLES
    \* @code qh.conn.Conn.buf
    buf,
    \* @ghost
    err,
    pc
vars == <<buf, err, pc>>
Cbs == {1, 2}
Init == buf = "list" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "data" ELSE "close"]
\* @at qh/conn.py: self.buf.append(b"y") within Conn.on_data
Data(t) == t = 1 /\ pc[t] = "data" /\ err' = (buf = "none") /\ buf' = buf /\ pc' = [pc EXCEPT ![t] = "done"]
\* @at qh/conn.py: self.closed = True within Conn.on_close
Close(t) == t = 2 /\ pc[t] = "close" /\ buf' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Data(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
'''

# the same, but thread 1's step is Conn.send: code the application's callbacks may call (the caller context)
SEND = ORDER.replace(r'self.buf.append(b"y") within Conn.on_data', "self.buf.append(data) within Conn.send")

# a lost update inside on_tick, which a threading.Thread also runs: GIL and free-threaded verdicts differ
TICK = r'''
VARIABLES
    \* @code qh.conn.Conn.ticks
    ticks,
    \* @ghost
    tmp,
    pc
vars == <<ticks, tmp, pc>>
Cbs == {1, 2}
Init == ticks = 0 /\ tmp = [t \in Cbs |-> 0] /\ pc = [t \in Cbs |-> "read"]
\* @at qh/conn.py: v = self.ticks within Conn.on_tick
Read(t) == pc[t] = "read" /\ tmp' = [tmp EXCEPT ![t] = ticks] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED ticks
\* @at qh/conn.py: self.ticks = v + 1 within Conn.on_tick
Write(t) == pc[t] = "write" /\ ticks' = tmp[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Read(t) \/ Write(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoLost == (\A t \in Cbs : pc[t] = "done") => ticks = 2
'''

# two asyncio tasks lose an update across an await
AWAIT = r'''
VARIABLES
    \* @code qh.aio.Counter.n
    n,
    \* @ghost
    tmp,
    pc
vars == <<n, tmp, pc>>
Tasks == {1, 2}
Init == n = 0 /\ tmp = [t \in Tasks |-> 0] /\ pc = [t \in Tasks |-> "read"]
\* @at qh/aio.py: w = self.n within Counter.incr_slow
Read(t) == pc[t] = "read" /\ tmp' = [tmp EXCEPT ![t] = n] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED n
\* @at qh/aio.py: self.n = w + 1 within Counter.incr_slow
Write(t) == pc[t] = "write" /\ n' = tmp[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Read(t) \/ Write(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoLost == (\A t \in Tasks : pc[t] = "done") => n = 2
'''

# put's check, then close, then put's append: a close concurrent with a use, on the user's own threads
CLOSE = r'''
VARIABLES
    \* @code qh.pool.Pool.closed
    closed,
    \* @code qh.pool.Pool.items
    items,
    \* @ghost
    err,
    pc
vars == <<closed, items, err, pc>>
Th == {1, 2}
Init == closed = FALSE /\ items = "list" /\ err = FALSE /\ pc = [t \in Th |-> IF t = 1 THEN "check" ELSE "close"]
\* @at qh/pool.py: if not self.closed: within Pool.put
Check(t) == t = 1 /\ pc[t] = "check" /\ pc' = [pc EXCEPT ![t] = IF closed THEN "done" ELSE "append"]
            /\ UNCHANGED <<closed, items, err>>
\* @at qh/pool.py: self.items.append(x) within Pool.put
Append(t) == t = 1 /\ pc[t] = "append" /\ err' = (items = "none") /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<closed, items>>
\* @at qh/pool.py: self.closed = True within Pool.close
Close(t) == t = 2 /\ pc[t] = "close" /\ closed' = TRUE /\ items' = "none" /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED err
\* @saturation
Done == (\A t \in Th : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Th : Check(t) \/ Append(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
'''

# control for H5: thread 2's step is in put too (not a close-like method)
PUTPUT = CLOSE.replace("self.closed = True within Pool.close", "if not self.closed: within Pool.put")

PL = r"\* @loop qh.loop.Loop: Cbs"
SPECS = {
    "Inside": (PL, INSIDE, "INVARIANT NoErr"),
    "Order": (PL, ORDER, "INVARIANT NoErr"),
    "Send": (PL, SEND, "INVARIANT NoErr"),
    "Tick": (PL, TICK, "INVARIANT NoLost"),
    "Await": (r"\* @loop L: Tasks", AWAIT, "INVARIANT NoLost"),
    "Close": ("", CLOSE, "INVARIANT NoErr"),
    "PutPut": ("", PUTPUT, "INVARIANT NoErr"),
}
LOOP_ID = "loop:qh.loop.Loop"
QUESTION = "Are `Loop`'s callbacks and `Loop.add_callback` called only from the loop's thread?"


def _module(name: str, tag: str, body: str) -> str:
    return f"---- MODULE {name} ----\nEXTENDS Integers\n{tag}\n{textwrap.dedent(body)}\n====\n"


@pytest.fixture(scope="module")
def specs(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("qhspecs")
    for name, (tag, body, cfg) in SPECS.items():
        (d / f"{name}.tla").write_text(_module(name, tag, body))
        (d / f"{name}.cfg").write_text(f"SPECIFICATION Spec\n{cfg}\n")
    return d


_RUNS: dict = {}


def _run(specs: Path, name: str):
    if name not in _RUNS:
        run = run_tlc(specs / f"{name}.tla", specs / f"{name}.cfg")
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    return _RUNS[name]


def _root(base: Path, answers: dict | None = None) -> Path:
    """A fresh package root, with typed answers recorded the way ``answer_question`` records them."""
    base.mkdir(parents=True, exist_ok=True)
    for rel, text in CODE.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    if answers:
        from deixon_engine.deploy.answers import QuestionAnswers
        qa = QuestionAnswers(base)
        for subject, answer in answers.items():
            qa.record(subject, "q", answer, via="elicitation", elicitation=dict(EL))
    return base


class _World:
    def __init__(self, root: Path):
        self.root = root
        self.index = build_index(str(root))
        self.facts = concurrency_facts(self.index)

    def confirm(self, specs, name, runtime="unknown", answers=None, deployment=None):
        return confirm_counterexample(self.index, _run(specs, name), specs / f"{name}.tla", specs / f"{name}.cfg",
                                      runtime=runtime, facts=self.facts, answers=answers, deployment=deployment,
                                      library=[])


@pytest.fixture(scope="module")
def plain(tmp_path_factory) -> _World:
    return _World(_root(tmp_path_factory.mktemp("qh") / "plain"))


def _library(usage: str | None):
    from deixon_engine.deploy.model import DeploymentModel, Value
    m = DeploymentModel.library("qh")
    if usage is not None:
        m.values["library_usage"] = Value(usage, "answered in the test", "answered")
    return m


def loop_checks(c):
    return [e for e in c.effects if e.kind == "loop"]


def switches(c):
    return [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch"]


def ids(c) -> list:
    """The question ids a confirmation names: what a person is asked next."""
    return sorted({str(ch.detail.get(k)) for p in c.preemptions for ch in p.checks for k in ("question", "loop_question")
                   if ch.detail.get(k)})


# ----------------------------------------------------------------------------- H1: python_runtime only when it matters

def test_h1_runtime_dependency_only_when_the_runtimes_disagree(specs, plain):
    agree = plain.confirm(specs, "Order")
    assert agree.by_runtime["cpython-gil"] == agree.by_runtime["cpython-free-threaded"], agree.by_runtime
    assert not any(d.startswith("python_runtime") for d in agree.depends_on), agree.depends_on
    # control: where they differ, the runtime question stays
    differ = plain.confirm(specs, "Tick")
    assert differ.by_runtime["cpython-gil"] != differ.by_runtime["cpython-free-threaded"], differ.by_runtime
    assert any(d.startswith("python_runtime: which Python runs the code") for d in differ.depends_on), \
        differ.depends_on
    # control: a runtime asked is never a dependency
    assert not any(d.startswith("python_runtime") for d in plain.confirm(specs, "Tick", runtime="cpython-gil")
                   .depends_on)


# ----------------------------------------------------------------------------- H2: a project loop's library_usage

def test_h2_project_loop_usage_is_parsed(specs, plain):
    base = plain.confirm(specs, "Send")
    lc = loop_checks(base)
    assert lc and lc[0].status == "pass" and "synchronous code the application's callbacks may call" in lc[0].reason, \
        [(x.status, x.reason) for x in lc]
    dep = [d for d in base.depends_on if d.startswith("library_usage:")]
    assert dep and "(answer_question usage:<object>)" in dep[0], base.depends_on
    # loop: the assumption, no dependency
    c = plain.confirm(specs, "Send", deployment=_library("from an asyncio event loop"))
    assert any("as answered ('from an asyncio event loop'), is taken to include calls from callbacks" in a
               for a in c.assumptions), c.assumptions
    assert not any(d.startswith("library_usage:") for d in c.depends_on), c.depends_on
    assert c.verdict == base.verdict
    # one thread only: the declaration does not match how applications use it
    c = plain.confirm(specs, "Send", deployment=_library("one thread only"))
    lc = loop_checks(c)
    assert lc and lc[0].status == "uncertain" and "does not include calls from callbacks" in lc[0].reason \
        and lc[0].detail.get("usage") == "one thread only", [(x.status, x.reason) for x in lc]
    assert not any("as answered" in a for a in c.assumptions), c.assumptions
    assert c.verdict == "uncertain", (c.verdict, c.reasons)
    # an answer that says none of these stays a dependency, naming the answer
    c = plain.confirm(specs, "Send", deployment=_library("a web app"))
    dep = [d for d in c.depends_on if d.startswith("library_usage:")]
    assert dep and dep[0].endswith("; the answer 'a web app' does not say"), c.depends_on
    assert c.verdict == base.verdict


def test_h2_control_no_usage_answer_changes_nothing(specs, plain):
    base = plain.confirm(specs, "Send")
    c = plain.confirm(specs, "Send", deployment=_library(None))
    assert (c.verdict, ids(c), c.by_runtime) == (base.verdict, ids(base), base.by_runtime)
    assert [x.status for x in loop_checks(c)] == [x.status for x in loop_checks(base)] == ["pass"]


# ----------------------------------------------------------------------------- H3: an asyncio loop's library_usage

def test_h3_asyncio_loop_usage_is_parsed(specs, plain):
    base = plain.confirm(specs, "Await", runtime="cpython-free-threaded")
    assert base.verdict == "confirmed", base.reasons
    assert any(d.startswith("library_usage:") for d in base.depends_on), base.depends_on
    c = plain.confirm(specs, "Await", runtime="cpython-free-threaded", deployment=_library("asyncio tasks"))
    assert c.verdict == "confirmed" and not any(d.startswith("library_usage:") for d in c.depends_on)
    assert any("is taken to include calls from tasks of one event loop" in a for a in c.assumptions), c.assumptions
    c = plain.confirm(specs, "Await", runtime="cpython-free-threaded",
                      deployment=_library("from several threads at once"))
    bad = [x for x in loop_checks(c) if x.status == "uncertain"]
    assert bad and "does not include calls from several tasks of one event loop" in bad[0].reason \
        and bad[0].detail.get("usage") == "from several threads at once", [(x.status, x.reason) for x in loop_checks(c)]
    assert c.verdict != "confirmed", (c.verdict, c.reasons)
    # control: no usage answer
    c = plain.confirm(specs, "Await", runtime="cpython-free-threaded", deployment=_library(None))
    assert (c.verdict, ids(c)) == (base.verdict, ids(base))
    assert [x.status for x in loop_checks(c)] == ["pass"]


# ----------------------------------------------------------------------------- H4: the project loop's answer

@pytest.fixture(scope="module")
def loop_yes(tmp_path_factory) -> _World:
    return _World(_root(tmp_path_factory.mktemp("qh") / "yes", {LOOP_ID: True}))


@pytest.fixture(scope="module")
def loop_no(tmp_path_factory) -> _World:
    return _World(_root(tmp_path_factory.mktemp("qh") / "no", {LOOP_ID: False}))


def test_h4_control_unanswered_loop_keeps_its_question(specs, plain):
    assert "answer" not in plain.facts.project_loops[LOOP_ID]
    c = plain.confirm(specs, "Inside")
    assert c.verdict == "uncertain", (c.verdict, c.reasons)
    assert QUESTION in ids(c) and any(d.startswith(QUESTION) for d in c.depends_on), (ids(c), c.depends_on)
    inside = [ch for ch in switches(c) if ch.detail.get("inside_callback")]
    assert inside and all(ch.status == "uncertain" and not ch.detail.get("answered") for ch in inside)


def test_h4_answered_yes_refutes_a_pause_inside_one_callback(specs, plain, loop_yes):
    assert loop_yes.facts.project_loops[LOOP_ID]["answer"]["only_loop_thread"] is True
    c = loop_yes.confirm(specs, "Inside")
    inside = [ch for ch in switches(c) if ch.detail.get("inside_callback")]
    assert inside and all(ch.status == "refuted" and ch.detail.get("answered") for ch in inside), \
        [(ch.status, ch.reason) for ch in switches(c)]
    assert "its callbacks run only on the loop's thread (answered by" in inside[0].reason, inside[0].reason
    assert c.verdict == "refuted", (c.verdict, c.reasons)
    assert not any(d.startswith(QUESTION) for d in c.depends_on), c.depends_on
    assert any(a.startswith("project event loop qh.loop.Loop: its callbacks and hand-offs are called only from the "
                            "loop's thread (answered by") for a in c.assumptions), c.assumptions
    # control: a pause BETWEEN whole callbacks stays possible after the answer
    o = loop_yes.confirm(specs, "Order")
    assert o.verdict == plain.confirm(specs, "Order").verdict == "confirmed", o.reasons


def test_h4_answered_no_makes_the_declaration_uncertain(specs, loop_no):
    assert loop_no.facts.project_loops[LOOP_ID]["answer"]["only_loop_thread"] is False
    c = loop_no.confirm(specs, "Order")
    lc = loop_checks(c)
    assert lc and lc[0].status == "uncertain" and "are called from other threads too" in lc[0].reason \
        and "the thread rules apply" in lc[0].reason, [(x.status, x.reason) for x in lc]
    assert c.verdict == "uncertain", (c.verdict, c.reasons)


# ----------------------------------------------------------------------------- H5: F2 (b), the lifecycle answer

def _sharing(world: _World):
    from deixon_engine.mcp.server import _sharing_answers
    return _sharing_answers(str(world.root), world.index)[0]


def test_h5_control_no_answer_the_close_depends_on_the_sharing_question(specs, plain):
    c = plain.confirm(specs, "Close", runtime="cpython-free-threaded", answers=_sharing(plain))
    ctx = [ch for p in c.preemptions for ch in p.checks if ch.kind == "contexts"]
    assert ctx and {ch.status for ch in ctx} == {"depends"}, [(ch.status, ch.reason) for ch in ctx]
    assert c.verdict == plain.confirm(specs, "Close", runtime="cpython-free-threaded").verdict


# ``mcp.server._sharing_answers`` merges F2's derived records only when some ``usage:`` answer exists, so each case
# answers the object's usage as ``threads`` (shared: yes, a contexts PASS without H5) beside its lifecycle answer
THREADS = {"usage:qh.pool.Pool": "threads"}


def test_h5_lifecycle_no_refutes_the_close_step(specs, tmp_path):
    w = _World(_root(tmp_path / "life-no", {**THREADS, "lifecycle:qh.pool.Pool": False}))
    answers = _sharing(w)
    rec = answers["qh.pool.Pool"]
    assert rec["lifecycle"] is False and rec["shared"] is True, rec
    c = w.confirm(specs, "Close", runtime="cpython-free-threaded", answers=answers)
    ref = [ch for p in c.preemptions for ch in p.checks if ch.kind == "contexts" and ch.status == "refuted"]
    assert ref and ref[0].reason.startswith("qh.pool.Pool.close runs on the user's own threads") \
        and "lifecycle:qh.pool.Pool" in ref[0].reason, [ch.reason for p in c.preemptions for ch in p.checks]
    assert ref[0].detail["question"] == "lifecycle:qh.pool.Pool"
    assert c.verdict == "refuted", (c.verdict, c.reasons)


def test_h5_control_lifecycle_yes_or_unanswered_keeps_the_usage_verdict(specs, tmp_path):
    only = _World(_root(tmp_path / "usage-only", dict(THREADS)))
    base = only.confirm(specs, "Close", runtime="cpython-free-threaded", answers=_sharing(only))
    ctx = [ch for p in base.preemptions for ch in p.checks if ch.kind == "contexts"]
    assert ctx and {ch.status for ch in ctx} == {"pass"}, [(ch.status, ch.reason) for ch in ctx]
    assert base.verdict == "confirmed", base.reasons
    yes = _World(_root(tmp_path / "life-yes", {**THREADS, "lifecycle:qh.pool.Pool": True}))
    c = yes.confirm(specs, "Close", runtime="cpython-free-threaded", answers=_sharing(yes))
    assert (c.verdict, ids(c)) == (base.verdict, ids(base)), (c.verdict, c.reasons)


def test_h5_control_lifecycle_no_without_a_close_step_refutes_nothing(specs, tmp_path):
    """The lifecycle answer is about close/stop/...: the same race with the interrupting step in put, not close,
    keeps the usage answer's pass."""
    w = _World(_root(tmp_path / "life-no", {**THREADS, "lifecycle:qh.pool.Pool": False}))
    c = w.confirm(specs, "PutPut", runtime="cpython-free-threaded", answers=_sharing(w))
    ctx = [ch for p in c.preemptions for ch in p.checks if ch.kind == "contexts"]
    assert ctx and {ch.status for ch in ctx} == {"pass"}, [(ch.status, ch.reason) for ch in ctx]


# ----------------------------------------------------------------------------- the whole: no answers, no change

@pytest.mark.parametrize("name", sorted(SPECS))
def test_control_with_no_answers_verdicts_and_ids_are_unchanged(specs, plain, tmp_path, name):
    """A second root with an EMPTY answers store (and an F2 sharing read of it) confirms each spec exactly as the
    plain root does: verdict, per-runtime verdicts, kinds and the question ids."""
    other = _World(_root(tmp_path / "empty"))
    (other.root / ".deixon").mkdir(exist_ok=True)
    for runtime in ("unknown", "cpython-gil", "cpython-free-threaded"):
        a = plain.confirm(specs, name, runtime=runtime)
        b = other.confirm(specs, name, runtime=runtime, answers=_sharing(other))
        assert (a.verdict, a.by_runtime, a.kind, ids(a)) == (b.verdict, b.by_runtime, b.kind, ids(b)), (name, runtime)

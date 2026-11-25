"""One asyncio event loop as an execution model in static confirmation.

Real, deterministic asyncio defects (``await logger.complete()`` holds Core.lock, a
threading.Lock, across an await, so a sibling coroutine's ``contextualize()`` blocks the loop's only thread; the
``threading.local`` re-entry flag set across the same await drops a sibling's log) that ``confirm`` could only call
uncertain: coroutines were judged by thread rules, a task suspended at an await was "no blocking call ... an
abstraction artefact", ``AwaitableCompleter.__await__`` was reached by no context, and a store into a
``threading.local`` was no write. Now:

    1  ``\\* @loop <name>: <threads>`` declares tasks of one event loop; confirm checks it against the code (every
       step coroutine code or code a coroutine may call; none only on another OS thread): a contradiction is a
       mismatch naming the step, an accepted one an assumption (depends on library_usage for caller code).
    2  between declared tasks the asyncio switch rules apply; a pause at no suspension point refutes only when the
       failure needs it (``_pause_needed``).
    3  a task suspended at an await is parked iff another task of the loop is parked in a synchronous blocking call
       (the loop's thread is blocked); an awaited wait (``await ev.wait()``) blocks no thread.
    4  the kind of a confirmed one-loop failure is ordering (or deterministic), never race.
    5  facts: ``await x`` / ``x.__await__()`` reach ``__await__`` (and a public function's returned awaitable is a
       caller entry); an attribute store on a ``threading.local()`` is a write, marked ``threadlocal:<attr>``, never
       a cross-thread race candidate.

Every case runs real TLC over a small module written here and ``confirm_counterexample`` over it as a package (the
code is never imported).
"""

import json
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.repro import FindingLog, FindingRefused

CODE = '''"""One-loop shapes (tests/test_asyncio_confirm_093c.py)."""
import asyncio
import threading
from contextlib import contextmanager


class Core:
    def __init__(self):
        self.lock = threading.Lock()


class Logger:
    """A logger's ``await logger.complete()``: the awaitable holds Core.lock (a thread lock) across an await."""

    def __init__(self):
        self._core = Core()
        self.ctx = 0

    def complete(self):
        logger = self

        class Awaitable:
            def __await__(self):
                with logger._core.lock:
                    yield from logger._pending().__await__()

        return Awaitable()

    async def _pending(self):
        await asyncio.sleep(0)

    def contextualize(self):
        with self._core.lock:
            self.ctx = 1


class Gate:
    def __await__(self):
        yield


async def pass_gate():
    await Gate()


class Handler:
    """A handler's ``_protected_lock``: a threading.local flag set across the coroutine's await."""

    def __init__(self):
        self._lock = threading.Lock()
        self._flag = threading.local()
        self.out = []

    @contextmanager
    def _protected_lock(self):
        if getattr(self._flag, "on", False):
            raise RuntimeError("deadlock avoided")
        self._flag.on = True
        try:
            with self._lock:
                yield
        finally:
            self._flag.on = False

    async def complete_async(self):
        with self._protected_lock():
            await self._sink_complete()

    async def _sink_complete(self):
        await asyncio.sleep(0)

    def emit(self, msg):
        with self._protected_lock():
            self.out.append(msg)


class Counter:
    def __init__(self):
        self.n = 0

    async def incr(self):
        v = self.n
        self.n = v + 1

    async def incr_slow(self):
        w = self.n
        await asyncio.sleep(0)
        self.n = w + 1


class Worker:
    """A coroutine and a threading.Thread target writing one attribute."""

    def __init__(self):
        self.k = 0
        self.t = threading.Thread(target=self.run)
        self.t.start()

    def run(self):
        self.k = self.k + 1

    async def bump(self):
        self.k = self.k + 1


class Waiter:
    def __init__(self):
        self.fut = None
        self.ev = asyncio.Event()

    async def wait_fut(self):
        await self.fut

    async def wait_ev(self):
        await self.ev.wait()
'''

DEADLOCK = r'''---- MODULE LoopDeadlock ----
EXTENDS Naturals
VARIABLES
    \* @code r9loop.app.Core.lock
    lock,
    \* @ghost
    loop,
    pc
vars == <<lock, loop, pc>>
LOOPTAG
Tasks == {1, 2}
Init == lock = 0 /\ loop = 0 /\ pc = [t \in Tasks |-> IF t = 1 THEN "take" ELSE "enter"]
\* @at r9loop/app.py: with logger._core.lock:
Take(t) == t = 1 /\ pc[t] = "take" /\ loop = 0 /\ lock = 0 /\ lock' = t /\ loop' = t
           /\ pc' = [pc EXCEPT ![t] = "suspend"]
\* @at r9loop/app.py: await asyncio.sleep(0) within Logger._pending
Suspend(t) == t = 1 /\ pc[t] = "suspend" /\ loop = t /\ loop' = 0 /\ pc' = [pc EXCEPT ![t] = "resume"]
              /\ UNCHANGED lock
\* @at r9loop/app.py: await asyncio.sleep(0) within Logger._pending
Resume(t) == t = 1 /\ pc[t] = "resume" /\ loop = 0 /\ loop' = t /\ pc' = [pc EXCEPT ![t] = "release"]
             /\ UNCHANGED lock
\* @at r9loop/app.py: yield from logger._pending().__await__()
Release(t) == t = 1 /\ pc[t] = "release" /\ lock' = 0 /\ loop' = 0 /\ pc' = [pc EXCEPT ![t] = "done"]
\* @at r9loop/app.py: with self._core.lock: within Logger.contextualize
Enter(t) == t = 2 /\ pc[t] = "enter" /\ loop = 0 /\ loop' = t /\ pc' = [pc EXCEPT ![t] = "acquire"] /\ UNCHANGED lock
\* @at r9loop/app.py: with self._core.lock: within Logger.contextualize
Acquire(t) == t = 2 /\ pc[t] = "acquire" /\ loop = t /\ lock = 0 /\ loop' = 0 /\ pc' = [pc EXCEPT ![t] = "done"]
              /\ UNCHANGED lock
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Take(t) \/ Suspend(t) \/ Resume(t) \/ Release(t) \/ Enter(t) \/ Acquire(t)) \/ Done
Spec == Init /\ [][Next]_vars
====
'''

# task 1 suspends at an await nothing resolves; task 2 waits on an asyncio Event (an awaited wait: no thread blocked)
PARK = r'''---- MODULE LoopPark ----
EXTENDS Naturals
VARIABLES
    \* @ghost
    loop,
    pc
vars == <<loop, pc>>
LOOPTAG
Tasks == {1, 2}
Init == loop = 0 /\ pc = [t \in Tasks |-> IF t = 1 THEN "fut" ELSE "ev"]
\* @at r9loop/app.py: await self.fut
Fut(t) == t = 1 /\ pc[t] = "fut" /\ loop = 0 /\ pc' = [pc EXCEPT ![t] = "futdone"] /\ UNCHANGED loop
\* @at r9loop/app.py: await self.fut
FutDone(t) == t = 1 /\ pc[t] = "futdone" /\ FALSE /\ UNCHANGED vars
\* @at r9loop/app.py: await self.ev.wait()
Ev(t) == t = 2 /\ pc[t] = "ev" /\ loop = 0 /\ pc' = [pc EXCEPT ![t] = "evdone"] /\ UNCHANGED loop
\* @at r9loop/app.py: await self.ev.wait()
EvDone(t) == t = 2 /\ pc[t] = "evdone" /\ FALSE /\ UNCHANGED vars
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Fut(t) \/ FutDone(t) \/ Ev(t) \/ EvDone(t)) \/ Done
Spec == Init /\ [][Next]_vars
====
'''

REENTRY = r'''---- MODULE LoopReentry ----
EXTENDS Naturals
VARIABLES
    \* @code r9loop.app.Handler._flag
    acquired,
    \* @ghost
    err,
    \* @ghost
    loop,
    pc
vars == <<acquired, err, loop, pc>>
LOOPTAG
Tasks == {1, 2}
Init == acquired = FALSE /\ err = FALSE /\ loop = 0 /\ pc = [t \in Tasks |-> IF t = 1 THEN "protect" ELSE "log"]
\* @at r9loop/app.py: with self._protected_lock(): within Handler.complete_async
Protect(t) == t = 1 /\ pc[t] = "protect" /\ loop = 0 /\ ~acquired /\ acquired' = TRUE /\ loop' = t
              /\ pc' = [pc EXCEPT ![t] = "suspend"] /\ UNCHANGED err
\* @at r9loop/app.py: await asyncio.sleep(0) within Handler._sink_complete
Suspend(t) == t = 1 /\ pc[t] = "suspend" /\ loop = t /\ loop' = 0 /\ pc' = [pc EXCEPT ![t] = "resume"]
              /\ UNCHANGED <<acquired, err>>
\* @at r9loop/app.py: await asyncio.sleep(0) within Handler._sink_complete
Resume(t) == t = 1 /\ pc[t] = "resume" /\ loop = 0 /\ acquired' = FALSE /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<err, loop>>
\* @at r9loop/app.py: with self._protected_lock(): within Handler.emit
Log(t) == t = 2 /\ pc[t] = "log" /\ loop = 0 /\ (IF acquired THEN err' = TRUE ELSE UNCHANGED err)
          /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<acquired, loop>>
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Protect(t) \/ Suspend(t) \/ Resume(t) \/ Log(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
====
'''


def lost(name: str, method: str, read: str, write: str) -> str:
    return rf'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code r9loop.app.Counter.n
    n,
    \* @ghost
    tmp,
    pc
vars == <<n, tmp, pc>>
LOOPTAG
Tasks == {{1, 2}}
Init == n = 0 /\ tmp = [t \in Tasks |-> 0] /\ pc = [t \in Tasks |-> "read"]
\* @at r9loop/app.py: {read} within Counter.{method}
Read(t) == pc[t] = "read" /\ tmp' = [tmp EXCEPT ![t] = n] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED n
\* @at r9loop/app.py: {write} within Counter.{method}
Write(t) == pc[t] = "write" /\ n' = tmp[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Read(t) \/ Write(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoLost == (\A t \in Tasks : pc[t] = "done") => n = 2
====
'''


# thread 1 runs the coroutine Worker.bump, thread 2 the threading.Thread target Worker.run
THREADED = r'''---- MODULE LoopThreaded ----
EXTENDS Naturals
VARIABLES
    \* @code r9loop.app.Worker.k
    k,
    pc
vars == <<k, pc>>
LOOPTAG
Tasks == {1, 2}
Init == k = 0 /\ pc = [t \in Tasks |-> "go"]
\* @at r9loop/app.py: self.k = self.k + 1 within Worker.bump
Bump(t) == t = 1 /\ pc[t] = "go" /\ k' = k + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
\* @at r9loop/app.py: self.k = self.k + 1 within Worker.run
Run(t) == t = 2 /\ pc[t] = "go" /\ k' = k + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Bump(t) \/ Run(t)) \/ Done
Spec == Init /\ [][Next]_vars
NotTwo == k < 2
====
'''

SPECS = {
    "LoopDeadlock": (DEADLOCK, "SPECIFICATION Spec\n", "deadlock"),
    "LoopPark": (PARK, "SPECIFICATION Spec\n", "deadlock"),
    "LoopReentry": (REENTRY, "SPECIFICATION Spec\nINVARIANT NoErr\n", "invariant"),
    "LoopLost": (lost("LoopLost", "incr", "v = self.n", "self.n = v + 1"),
                 "SPECIFICATION Spec\nINVARIANT NoLost\n", "invariant"),
    "LoopLostAwait": (lost("LoopLostAwait", "incr_slow", "w = self.n", "self.n = w + 1"),
                      "SPECIFICATION Spec\nINVARIANT NoLost\n", "invariant"),
    "LoopThreaded": (THREADED, "SPECIFICATION Spec\nINVARIANT NotTwo\n", "invariant"),
}
TAG = r"\* @loop L: Tasks"


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("oneloop") / "r9"
    pkg = root / "r9loop"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "app.py").write_text(CODE)
    for name, (text, cfg, _) in SPECS.items():
        for suffix, tag in (("", TAG), ("NoTag", "")):
            (d / f"{name}{suffix}.tla").write_text(text.replace(f"MODULE {name} ", f"MODULE {name}{suffix} ")
                                                   .replace("LOOPTAG", tag))
            (d / f"{name}{suffix}.cfg").write_text(cfg)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name, tagged=True, runtime="unknown", tag=None):
    spec_name = name + ("" if tagged else "NoTag")
    d = app / "r9loop" / ".deixon"
    spec, cfg = d / f"{spec_name}.tla", d / f"{spec_name}.cfg"
    if tag is not None:
        spec = d / f"{name}Custom.tla"
        spec.write_text(SPECS[name][0].replace(f"MODULE {name} ", f"MODULE {name}Custom ").replace("LOOPTAG", tag))
        cfg = d / f"{name}Custom.cfg"
        cfg.write_text(SPECS[name][1])
    key = (spec_name, tag)
    if key not in _RUNS:
        run = run_tlc(spec, cfg, deadlock=SPECS[name][2] == "deadlock")
        assert run.outcome == SPECS[name][2], (name, run.outcome, run.message)
        _RUNS[key] = run
    return confirm_counterexample(index, _RUNS[key], spec, cfg, runtime=runtime, facts=facts, library=[])


def reasons(c) -> str:
    return " | ".join(c.reasons)


def checks(c, kind):
    return [e for e in c.effects if e.kind == kind]


# ----------------------------------------------------------------------------- 5: the facts

def test_await_reaches_dunder_await_and_a_returned_awaitable_is_a_caller_entry(facts):
    aw = "r9loop.app.Logger.complete.Awaitable.__await__"
    assert "caller" in facts.contexts_reaching(aw), facts.contexts_reaching(aw)
    calls = facts.functions[aw]["calls"]
    assert any("r9loop.app.Logger._pending" in c["targets"] and "__await__" in c["text"] for c in calls), calls
    gate = facts.functions["r9loop.app.pass_gate"]["calls"]
    assert any(c["targets"] == ["r9loop.app.Gate.__await__"] and c["text"].startswith("await ") for c in gate), gate


def test_a_store_on_a_threading_local_is_a_threadlocal_write_never_a_race_candidate(facts):
    accs = facts.functions["r9loop.app.Handler._protected_lock"]["accesses"]
    tl = [a for a in accs if a["rw"] == "write" and a["state"] == "r9loop.app.Handler._flag"]
    assert tl and all(a["via"] == "threadlocal:on" for a in tl), accs
    assert not [c for c in facts.candidates if c.state == "r9loop.app.Handler._flag"]


def test_a_plain_generators_yield_is_no_asyncio_switch_point(facts):
    """A @contextmanager's yield hands a value to its caller on the same thread: at most a maybe under asyncio."""
    code = facts._engine.code("r9loop.app.Handler._protected_lock")
    code.classify("asyncio")
    assert not code.kind["asyncio"] and any("not a coroutine" in m for m in code.maybe["asyncio"].values())
    aw = facts._engine.code("r9loop.app.Logger.complete.Awaitable.__await__")
    aw.classify("asyncio")
    assert "await/yield" in aw.kind["asyncio"].values()


# ----------------------------------------------------------------------------- 1, 3, 4: a lock held across an await

def test_one_loop_deadlock_is_confirmed_with_the_loop_assumption(app, index, facts):
    c = confirm(app, index, facts, "LoopDeadlock")
    assert c.verdict == "confirmed", reasons(c)
    assert any("threads 1, 2 are assumed to run as tasks on one event loop (@loop L)" in a for a in c.assumptions), \
        c.assumptions
    assert any(d.startswith("library_usage:") for d in c.depends_on), c.depends_on
    park = next(e for e in checks(c, "deadlock") if "thread 1" in e.reason)
    assert park.status == "pass" and "blocked in `with self._core.lock`" in park.reason \
        and "by task 2" in park.reason and "suspended at line" in park.reason, park.reason
    sw = [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch"]
    assert sw and all(ch.detail.get("model") == "asyncio" for ch in sw), [ch.reason for ch in sw]


def test_without_the_tag_the_deadlock_stays_an_abstraction_artefact(app, index, facts):
    c = confirm(app, index, facts, "LoopDeadlock", tagged=False)
    assert c.verdict == "uncertain", reasons(c)
    assert "thread 1 is parked at r9loop/app.py" in reasons(c) and "abstraction artefact" in reasons(c)


def test_one_loop_kind_is_ordering_and_report_follows_r30(app, index, facts, tmp_path):
    c = confirm(app, index, facts, "LoopDeadlock")
    assert c.kind in ("ordering", "deterministic"), (c.kind, c.kind_reason)
    if c.kind == "ordering":
        assert "interleave only at their awaits" in c.kind_reason or "TLC still reaches" in c.kind_reason, c.kind_reason
    log = FindingLog(tmp_path)
    log.record_confirmation(c)
    status = "bug" if c.kind == "ordering" else "deterministic defect"
    f = log.report(title="t", status=status, subject="LoopDeadlock", property="deadlock", catalogue="deadlock",
                   confirmation_id=c.id)
    assert f["kind"] == c.kind and f["gil_reachable"] == "n/a", f
    if c.kind == "ordering":
        with pytest.raises(FindingRefused, match="its kind is ordering"):
            log.report(title="t2", status="deterministic defect", subject="LoopDeadlock", property="deadlock",
                       catalogue="deadlock", confirmation_id=c.id)


def test_control_a_task_parked_at_an_await_with_no_thread_blocked_stays_uncertain(app, index, facts):
    """Task 2 waits in ``await self.ev.wait()``: a blocking call, but awaited, so the loop's thread runs on and task 1
    (``await self.fut``) is not shown stuck by it."""
    c = confirm(app, index, facts, "LoopPark")
    assert c.verdict == "uncertain", reasons(c)
    t1 = next(e for e in checks(c, "deadlock") if "thread 1" in e.reason)
    assert t1.status == "uncertain" and "abstraction artefact" in t1.reason, t1.reason
    t2 = next(e for e in checks(c, "deadlock") if "thread 2" in e.reason)
    assert t2.status == "pass", t2.reason


# ----------------------------------------------------------------------------- 1: the declaration is checked

def test_control_a_loop_tag_on_a_thread_target_is_a_mismatch(app, index, facts):
    c = confirm(app, index, facts, "LoopThreaded", runtime="cpython-free-threaded")
    assert c.verdict == "mismatch", (c.verdict, reasons(c))
    bad = [e for e in checks(c, "loop") if e.status == "mismatch"]
    assert bad and "thread 2" in bad[0].reason and "Worker.run" in bad[0].reason \
        and "another OS thread" in bad[0].reason, [e.reason for e in checks(c, "loop")]
    assert not any("assumed to run as tasks on one event loop" in a for a in c.assumptions)


def test_an_unreadable_or_wrong_tag_is_uncertain_never_trusted(app, index, facts):
    c = confirm(app, index, facts, "LoopDeadlock", tag=r"\* @loop L: Nope(1)")
    assert c.verdict == "uncertain" and "@loop L tag lists" in reasons(c), reasons(c)
    c = confirm(app, index, facts, "LoopDeadlock", tag=r"\* @loop L: 1, 9")
    assert c.verdict == "uncertain" and "names thread 9" in reasons(c), reasons(c)


# ----------------------------------------------------------------------------- 2: the switch rules

def test_declared_tasks_cannot_lose_an_update_without_an_await(app, index, facts):
    """Read and write with no await between: two tasks of one loop cannot interleave there. The asyncio rule refutes,
    and only through TLC's necessity test."""
    c = confirm(app, index, facts, "LoopLost", runtime="cpython-free-threaded")
    assert c.verdict == "refuted", (c.verdict, reasons(c))
    sw = [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch" and ch.status == "refuted"]
    assert sw and sw[0].detail.get("model") == "asyncio" and sw[0].detail.get("pause_needed") is True, \
        [ch.reason for ch in sw]
    assert "tasks of one event loop (@loop L" in sw[0].reason


def test_without_the_tag_the_same_lost_update_gets_thread_rules(app, index, facts):
    c = confirm(app, index, facts, "LoopLost", tagged=False, runtime="cpython-free-threaded")
    assert c.verdict != "refuted", reasons(c)
    assert all(ch.detail.get("model") != "asyncio" for p in c.preemptions for ch in p.checks if ch.kind == "switch")


def test_declared_tasks_lose_an_update_across_an_await(app, index, facts):
    c = confirm(app, index, facts, "LoopLostAwait", runtime="cpython-free-threaded")
    assert c.verdict == "confirmed", reasons(c)
    sw = [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch"]
    assert sw and all(ch.status == "pass" and ch.detail.get("model") == "asyncio" for ch in sw), \
        [ch.reason for ch in sw]
    assert c.kind == "ordering", c.kind_reason


# ----------------------------------------------------------------------------- 5d: the threading.local flag

def test_the_reentry_flag_is_shared_by_tasks_of_one_loop(app, index, facts):
    c = confirm(app, index, facts, "LoopReentry")
    assert c.verdict == "confirmed", reasons(c)
    w = [e for e in checks(c, "effects") if e.detail.get("variable") == "acquired"]
    assert w and w[0].status == "pass" and w[0].detail.get("threadlocal") and "event loop L" in w[0].reason, \
        [e.reason for e in w]


def test_without_the_tag_a_threading_local_write_is_not_shared_across_threads(app, index, facts):
    c = confirm(app, index, facts, "LoopReentry", tagged=False)
    assert c.verdict == "uncertain", reasons(c)
    assert "holds a threading.local" in reasons(c) and "thread(s) 2 also use acquired" in reasons(c), reasons(c)


def test_confirmations_round_trip_as_json(app, index, facts):
    c = confirm(app, index, facts, "LoopDeadlock")
    d = json.loads(json.dumps(c.to_dict(), default=str))
    assert any(e["kind"] == "loop" and e["status"] == "pass" for e in d["effects"])

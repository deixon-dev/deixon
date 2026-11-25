"""Under ``\\* @loop`` the switch check used to refute real one-loop interleavings with "asyncio: no switch point
between them". The trace's window runs from the paused step's last mapped access to the next step's first,
and it left out the suspension the task really pauses at:

    - on the paused step's own line, before the step's later accesses (``done_set, _ = yield from asyncio.wait(...)``,
      then ``self._pending_tasks.intersection(done_set)``);
    - on the next step's own line, after its first access (a multi-line call's arguments are read, then it suspends);
    - inside a delegated coroutine (``ret = yield from self._metadata_update(...)``).

Now (``confirm.py``, the asyncio switch rules):

    1  a suspension on the paused (or next) step's own ``@at`` line is the pause's switch point when the task's
       accesses on the far side of it do not conflict with the interrupting steps; a delegation counts when the
       callee is coroutine code that may suspend; an unresolvable callee is uncertain, never refuted; a callee that
       provably never suspends is no suspension point;
    2  otherwise the finding-level check-to-use span decides (as ``_finding_gil`` does for threads), with suspension
       points in place of the GIL's switch points: refuted only when no check-to-use span can suspend.

Every case runs real TLC over a small module written here and ``confirm_counterexample`` over it as a package (the
code is never imported).
"""

import ast

import pytest

import deixon_engine.confirm as confirm_mod
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""One-loop switch shapes (tests/test_asyncio_switch_2521.py)."""
import asyncio


class Thing:
    def __init__(self, loop=None, extra=None):
        self._loop = loop


class Box:
    def __init__(self, client=None):
        self.count = 0
        self.flag = False
        self.seen = False
        self.items = []
        self.obj = None
        self.lock = asyncio.Lock()
        self.fut = None
        self.client = client

    async def ready(self):
        await asyncio.sleep(0)

    @asyncio.coroutine
    def legacy_ready(self):
        yield from asyncio.sleep(0)

    async def ready_with(self, items):
        await asyncio.sleep(0)

    async def no_suspend(self):
        return len(self.items)

    async def deep_no_suspend(self):
        return await self.no_suspend()

    async def set_flag(self):
        self.flag = True

    async def set_flag_and_items(self):
        self.flag = True
        self.items = [2]

    # -- the paused step's own line suspends; its mapped write follows the suspension
    async def own_await(self):
        await self.ready()
        self.count = len(self.items)
        self.seen = self.flag

    @asyncio.coroutine
    def own_yield_from(self):
        yield from self.legacy_ready()
        self.count = len(self.items)
        self.seen = self.flag

    async def own_async_with(self):
        async with self.lock:
            self.count = len(self.items)
            self.seen = self.flag

    async def own_unresolved(self):
        await self.client.send()
        self.count = len(self.items)
        self.seen = self.flag

    async def own_no_suspend(self):
        await self.deep_no_suspend()
        self.count = len(self.items)
        self.seen = self.flag

    # -- the next step's own line suspends after its first access (a multi-line call's argument)
    async def next_line(self):
        self.count = 1
        await self.ready_with(
            self.count)
        self.seen = self.flag

    # -- check, then use: a lazy initialisation. The use's statement starts on a line with no state access, reads
    # ``self.items`` on its next line and then awaits: the trace's window (the check to that first access) holds no
    # await, the statement does
    async def lazy_await(self):
        if self.obj is None:
            made = Thing(
                self.items,
                await self.ready())
            self.obj = made

    @asyncio.coroutine
    def lazy_yield_from(self):
        if self.obj is None:
            made = Thing(
                self.items,
                (yield from self.legacy_ready()))
            self.obj = made

    async def lazy_unresolved(self):
        if self.obj is None:
            made = Thing(
                self.items,
                await self.client.send())
            self.obj = made

    async def lazy_no_suspend(self):
        if self.obj is None:
            made = Thing(
                self.items,
                await self.deep_no_suspend())
            self.obj = made

    # -- a suspension before the check does not help: the check-to-use span has none
    async def lazy_await_first(self):
        await self.ready()
        if self.obj is None:
            self.obj = Thing()

    async def lazy_plain(self):
        if self.obj is None:
            self.obj = Thing()

    async def init_once(self):
        if self.obj is None:
            self.obj = Thing()

    async def child(self):
        self.flag = True

    async def spawn(self):
        task = asyncio.ensure_future(self.child())
        return task

    async def spawn_and_wait(self):
        await self.child()

    # -- two steps on ONE line, finer than line order. The first statement reads flag, the
    # second suspends (a delegation to fetch, which provably suspends) then writes count, the third only reads
    # items. The trace's window (count's write to the next step's first access, both on this line) runs
    # backwards through the line's instructions: no path in one iteration, so undecided, never refuted.
    async def fetch(self):
        await asyncio.sleep(0)
        return 1

    async def relay(self):
        _ = self.flag; self.count = await self.fetch(); _ = self.items
        self.seen = self.flag


class Sync:
    """A metadata synchroniser: the next step's own line delegates (``ret = await self.update(...)``),
    and the access the paused task makes there is inside the callee, which suspends before returning."""

    def __init__(self):
        self.topics = frozenset()
        self.fut = None
        self.resolved = None

    async def synchronizer(self):
        await asyncio.sleep(0)
        topics = self.topics
        if self.fut is None:
            self.fut = Thing()
        ret = await self.update(topics)
        self.resolved = ret

    async def update(self, topics):
        f = self.fut
        await asyncio.sleep(0)
        return topics, f

    async def add_topic(self, name):
        self.topics = self.topics | {name}
        if self.fut is None:
            self.fut = Thing()
'''


def wake(name: str, method: str, a: str, b: str, setter: str = "set_flag") -> str:
    """Task 1 runs A then B (B observes flag); task 2 sets flag once task 1 has run A. The failure needs task 1
    paused between A and B."""
    return rf'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code r12loop.app.Box.count
    count,
    \* @code r12loop.app.Box.flag
    flag,
    \* @code r12loop.app.Box.seen
    seen,
    pc
vars == <<count, flag, seen, pc>>
\* @loop L: Tasks
Tasks == {{1, 2}}
Init == count = 0 /\ flag = FALSE /\ seen = FALSE /\ pc = [t \in Tasks |-> IF t = 1 THEN "a" ELSE "x"]
\* @at r12loop/app.py: {a} within Box.{method}
A(t) == t = 1 /\ pc[t] = "a" /\ count' = 1 /\ pc' = [pc EXCEPT ![t] = "b"] /\ UNCHANGED <<flag, seen>>
\* @at r12loop/app.py: {b} within Box.{method}
B(t) == t = 1 /\ pc[t] = "b" /\ count >= 0 /\ seen' = flag /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<count, flag>>
\* @at r12loop/app.py: self.flag = True within Box.{setter}
X(t) == t = 2 /\ pc[t] = "x" /\ pc[1] # "a" /\ flag' = TRUE /\ pc' = [pc EXCEPT ![t] = "done"]
        /\ UNCHANGED <<count, seen>>
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : A(t) \/ B(t) \/ X(t)) \/ Done
Spec == Init /\ [][Next]_vars
NotSeen == ~seen
====
'''


def lazy(name: str, method: str, use: str) -> str:
    """Task 1 checks ``self.obj is None`` (C), then creates (U, at ``use``); task 2 runs ``init_once`` whole once
    task 1 has checked. Two creations break the invariant: the failure needs task 1 paused between its check and its
    use."""
    return rf'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code r12loop.app.Box.obj
    obj,
    \* @code r12loop.app.Box.items
    items,
    \* @ghost
    made,
    \* @ghost
    tmp,
    pc
vars == <<obj, items, made, tmp, pc>>
\* @loop L: Tasks
Tasks == {{1, 2}}
Init == obj = 0 /\ items = 0 /\ made = 0 /\ tmp = 0 /\ pc = [t \in Tasks |-> IF t = 1 THEN "c" ELSE "x"]
\* @at r12loop/app.py: if self.obj is None: within Box.{method}
C(t) == t = 1 /\ pc[t] = "c" /\ tmp' = obj /\ pc' = [pc EXCEPT ![t] = "u"] /\ UNCHANGED <<obj, items, made>>
\* @at r12loop/app.py: {use} within Box.{method}
U(t) == t = 1 /\ pc[t] = "u" /\ items = 0 /\ (IF tmp = 0 THEN obj' = 1 /\ made' = made + 1 ELSE UNCHANGED <<obj, made>>)
        /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<items, tmp>>
\* @at r12loop/app.py: if self.obj is None: within Box.init_once
X(t) == t = 2 /\ pc[t] = "x" /\ pc[1] # "c" /\ (IF obj = 0 THEN obj' = 1 /\ made' = made + 1 ELSE UNCHANGED <<obj, made>>)
        /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<items, tmp>>
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : C(t) \/ U(t) \/ X(t)) \/ Done
Spec == Init /\ [][Next]_vars
OneMade == made <= 1
====
'''


SYNC = r'''---- MODULE SyncStale ----
EXTENDS Naturals
VARIABLES
    \* @code r12loop.app.Sync.topics
    topics,
    \* @code r12loop.app.Sync.fut
    fut,
    \* @ghost
    snap,
    \* @ghost
    bad,
    pc
vars == <<topics, fut, snap, bad, pc>>
\* @loop L: Tasks
Tasks == {1, 2}
Init == topics = 0 /\ fut = 0 /\ snap = 0 /\ bad = FALSE /\ pc = [t \in Tasks |-> IF t = 1 THEN "wake" ELSE "x"]
\* @at r12loop/app.py: await asyncio.sleep(0) within Sync.synchronizer
Wake(t) == t = 1 /\ pc[t] = "wake" /\ snap' = topics /\ fut' = 1 /\ pc' = [pc EXCEPT ![t] = "finish"]
           /\ UNCHANGED <<topics, bad>>
\* @at r12loop/app.py: ret = await self.update(topics) within Sync.synchronizer
Finish(t) == t = 1 /\ pc[t] = "finish" /\ fut >= 0 /\ bad' = (snap # topics) /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<topics, fut, snap>>
\* @at r12loop/app.py: self.topics = self.topics | {name} within Sync.add_topic
AddTopic(t) == t = 2 /\ pc[t] = "x" /\ pc[1] # "wake" /\ topics' = topics + 1 /\ fut' = 1
               /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<snap, bad>>
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : Wake(t) \/ Finish(t) \/ AddTopic(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoStale == ~bad
====
'''

WAKE = {
    "OwnAwait": ("own_await", "await self.ready()", "self.seen = self.flag", "set_flag"),
    "OwnYieldFrom": ("own_yield_from", "yield from self.legacy_ready()", "self.seen = self.flag", "set_flag"),
    "OwnAsyncWith": ("own_async_with", "async with self.lock:", "self.seen = self.flag", "set_flag"),
    "OwnUnresolved": ("own_unresolved", "await self.client.send()", "self.seen = self.flag", "set_flag"),
    "OwnNoSuspend": ("own_no_suspend", "await self.deep_no_suspend()", "self.seen = self.flag", "set_flag"),
    "OwnConflict": ("own_await", "await self.ready()", "self.seen = self.flag", "set_flag_and_items"),
    "NextLine": ("next_line", "self.count = 1", "await self.ready_with(", "set_flag"),
}
LAZY = {
    "LazyAwait": ("lazy_await", "made = Thing("),
    "LazyYieldFrom": ("lazy_yield_from", "made = Thing("),
    "LazyUnresolved": ("lazy_unresolved", "made = Thing("),
    "LazyNoSuspend": ("lazy_no_suspend", "made = Thing("),
    "LazyAwaitFirst": ("lazy_await_first", "self.obj = Thing()"),
    "LazyPlain": ("lazy_plain", "self.obj = Thing()"),
}


def relay(name: str) -> str:
    """Task 1 runs A then B, both @at relay's shared line (A: the count statement, B: the flag-read
    statement); task 2 sets flag once task 1 has run A. The failure needs task 1 paused between A and B, whose
    window runs backwards through the line's instructions (undecided). B also models count's write: its region
    (the line to the function's exit) covers both statements' writes."""
    return rf'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code r12loop.app.Box.count
    count,
    \* @code r12loop.app.Box.flag
    flag,
    \* @code r12loop.app.Box.seen
    seen,
    pc
vars == <<count, flag, seen, pc>>
\* @loop L: Tasks
Tasks == {{1, 2}}
Init == count = 0 /\ flag = FALSE /\ seen = FALSE /\ pc = [t \in Tasks |-> IF t = 1 THEN "a" ELSE "x"]
\* @at r12loop/app.py: self.count = await self.fetch() within Box.relay
A(t) == t = 1 /\ pc[t] = "a" /\ count' = 1 /\ pc' = [pc EXCEPT ![t] = "b"] /\ UNCHANGED <<flag, seen>>
\* @at r12loop/app.py: _ = self.flag within Box.relay
B(t) == t = 1 /\ pc[t] = "b" /\ count' = count + 1 /\ seen' = flag /\ pc' = [pc EXCEPT ![t] = "done"]
        /\ UNCHANGED <<flag>>
\* @at r12loop/app.py: self.flag = True within Box.set_flag
X(t) == t = 2 /\ pc[t] = "x" /\ pc[1] # "a" /\ flag' = TRUE /\ pc' = [pc EXCEPT ![t] = "done"]
        /\ UNCHANGED <<count, seen>>
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : A(t) \/ B(t) \/ X(t)) \/ Done
Spec == Init /\ [][Next]_vars
NotSeen == ~seen
====
'''


CFG = {"wake": "SPECIFICATION Spec\nINVARIANT NotSeen\n", "lazy": "SPECIFICATION Spec\nINVARIANT OneMade\n"}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("switchloop") / "r12"
    pkg = root / "r12loop"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "app.py").write_text(CODE)
    for name, (m, a, b, setter) in WAKE.items():
        (d / f"{name}.tla").write_text(wake(name, m, a, b, setter))
        (d / f"{name}.cfg").write_text(CFG["wake"])
    for name, (m, use) in LAZY.items():
        (d / f"{name}.tla").write_text(lazy(name, m, use))
        (d / f"{name}.cfg").write_text(CFG["lazy"])
    (d / "SyncStale.tla").write_text(SYNC)
    (d / "SyncStale.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoStale\n")
    (d / "RelaySameLine.tla").write_text(relay("RelaySameLine"))
    (d / "RelaySameLine.cfg").write_text(CFG["wake"])
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name):
    d = app / "r12loop" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    if name not in _RUNS:
        run = run_tlc(spec, cfg)
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    return confirm_counterexample(index, _RUNS[name], spec, cfg, runtime="cpython-free-threaded", facts=facts,
                                  library=[])


def switches(c) -> list:
    return [(p.thread, p.step, ch) for p in c.preemptions for ch in p.checks if ch.kind == "switch"]


def paused(c, thread="1"):
    """The switch check of task 1's pause (the one the failure needs)."""
    sw = [ch for t, _, ch in switches(c) if t == thread]
    assert sw, [(t, s, ch.reason) for t, s, ch in switches(c)]
    return sw


def why(c) -> str:
    return " | ".join(c.reasons) + " || " + " | ".join(ch.reason for _, _, ch in switches(c))


# ----------------------------------------------------------------------------- 1: a suspension on the step's own line

@pytest.mark.parametrize("name,form", [("OwnAwait", "await self.ready()"),
                                       ("OwnYieldFrom", "yield from self.legacy_ready()"),
                                       ("OwnAsyncWith", "async with")])
def test_a_suspension_on_the_paused_steps_own_line_is_its_switch_point(app, index, facts, name, form):
    """The step's @at line suspends (here an await of a coroutine that suspends,
    a ``yield from`` of a generator-based coroutine, an ``async with``), and its mapped write follows the suspension,
    so the trace's window (that write to the next step's read) holds no suspension. Was refuted; now confirmed."""
    c = confirm(app, index, facts, name)
    assert c.verdict == "confirmed", why(c)
    sw = paused(c)
    assert all(ch.status == "pass" and ch.detail.get("model") == "asyncio" for ch in sw), why(c)
    r = sw[0].reason
    assert "the task suspends on the paused step's own line" in r and form in r, r
    assert sw[0].detail.get("own_line") == "suspends", sw[0].detail


def test_an_undecided_window_gets_the_same_own_line_rescue(app, index, facts):
    """The pause's window runs backwards through the shared line's instructions (no path in one
    iteration: undecided, never refuted), but the paused step's own line provably suspends (the fetch delegation)
    with nothing conflicting after it, so the interrupting step can run there. Was uncertain (the rescue only
    consulted on refuted windows); now confirmed."""
    c = confirm(app, index, facts, "RelaySameLine")
    assert c.verdict == "confirmed", why(c)
    sw = paused(c)
    assert all(ch.status == "pass" and ch.detail.get("model") == "asyncio" for ch in sw), why(c)
    r = sw[0].reason
    assert "no path from the first access to the second in one iteration" in r, r
    assert "the task suspends on the paused step's own line" in r, r
    assert sw[0].detail.get("own_line") == "suspends", sw[0].detail


def test_a_delegation_to_a_suspending_coroutine_is_named_as_such(app, index, facts):
    c = confirm(app, index, facts, "OwnYieldFrom")
    r = paused(c)[0].reason
    assert "a delegation: r12loop.app.Box.legacy_ready suspends at line" in r, r
    assert "asyncio.sleep" in r, r


def test_a_suspension_on_the_next_steps_own_line_after_its_first_access(app, index, facts):
    """The next step's @at line is a multi-line call whose argument (its first access)
    is read before the task suspends."""
    c = confirm(app, index, facts, "NextLine")
    assert c.verdict == "confirmed", why(c)
    r = paused(c)[0].reason
    assert paused(c)[0].status == "pass" and "the task suspends on the next step's own line" in r, r


def test_an_unresolvable_callee_on_the_own_line_is_uncertain_never_refuted(app, index, facts):
    c = confirm(app, index, facts, "OwnUnresolved")
    assert c.verdict == "uncertain", why(c)
    sw = paused(c)
    assert sw[0].status == "uncertain", sw[0].reason
    assert "self.client.send" in sw[0].reason and "not known" in sw[0].reason, sw[0].reason


def test_conflicting_accesses_after_the_suspension_do_not_make_it_the_switch_point(app, index, facts):
    """The interrupting task also writes ``items``, which the paused task reads after its own line's suspension: a
    switch there is not the counterexample's order, so the own-line rule does not apply (the finding span decides:
    no check-to-use span, uncertain)."""
    c = confirm(app, index, facts, "OwnConflict")
    sw = paused(c)
    assert sw[0].status == "uncertain", sw[0].reason
    assert "suspends on the paused step's own line" not in sw[0].reason, sw[0].reason
    assert c.verdict != "refuted", why(c)


def test_a_delegation_that_never_suspends_is_no_switch_point(app, index, facts):
    """``await self.deep_no_suspend()`` runs to completion without yielding to the loop (it awaits another coroutine
    that only returns): the own-line rule does not claim a switch point there."""
    c = confirm(app, index, facts, "OwnNoSuspend")
    sw = paused(c)
    assert sw[0].status != "pass" and "suspends on the paused step's own line" not in sw[0].reason, sw[0].reason
    assert c.verdict != "confirmed", why(c)


# ----------------------------------------------------------------------------- 2/3: the finding's check-to-use span

@pytest.mark.parametrize("name", ["LazyAwait", "LazyYieldFrom"])
def test_a_check_and_use_across_a_suspending_line_is_real(app, index, facts, name):
    c = confirm(app, index, facts, name)
    assert c.verdict == "confirmed", why(c)
    assert all(ch.status == "pass" for ch in paused(c)), why(c)


def test_control_a_check_then_use_with_no_suspension_stays_refuted(app, index, facts):
    """``if self.obj is None: self.obj = Thing()`` with no await: two tasks of one loop cannot interleave between
    the check and the use. Refuted, through the finding's span and TLC's necessity test."""
    c = confirm(app, index, facts, "LazyPlain")
    assert c.verdict == "refuted", why(c)
    sw = [ch for ch in paused(c) if ch.status == "refuted"]
    assert sw and sw[0].detail.get("model") == "asyncio" and sw[0].detail.get("pause_needed") is True, why(c)
    assert sw[0].detail.get("finding_span") == "refuted", sw[0].detail
    assert "no suspension point lies anywhere in thread 1's check-to-use span" in sw[0].reason, sw[0].reason


def test_control_a_check_then_use_across_a_never_suspending_delegation_stays_refuted(app, index, facts):
    c = confirm(app, index, facts, "LazyNoSuspend")
    assert c.verdict == "refuted", why(c)
    sw = [ch for ch in paused(c) if ch.status == "refuted"]
    assert sw and sw[0].detail.get("finding_span") == "refuted", why(c)


def test_a_check_then_use_across_an_unresolvable_await_is_uncertain(app, index, facts):
    c = confirm(app, index, facts, "LazyUnresolved")
    assert c.verdict == "uncertain", why(c)
    assert any(ch.status == "uncertain" and "self.client.send" in ch.reason for ch in paused(c)), why(c)


def test_an_access_inside_a_delegated_callee_is_placed_after_its_suspension(app, index, facts):
    """The paused task wrote ``fut`` before the pause (the interrupting task reads
    it), and its next conflicting access is inside ``await self.update(topics)``, a delegation that suspends. That
    access was placed at the call, before the suspension, so "no schedule exposes the state between the two effects"
    refuted a real stale resolution. The callee's access is pinned to the line's last instruction: the torn-state
    span holds the suspension, and nothing is refuted."""
    c = confirm(app, index, facts, "SyncStale")
    assert c.verdict != "refuted", why(c)
    sw = paused(c)
    assert all(ch.status != "refuted" for ch in sw), why(c)
    assert not any("exposes the state between its two effects" in ch.reason for ch in sw), why(c)


# ----------------------------------------------------------------------------- the pieces

def _code(index, facts):
    return confirm_mod._Code(index, facts)


def _await_node(facts, q: str, text: str):
    fn = facts._engine.e.fns[q]
    return next(n for n in ast.walk(fn.node) if isinstance(n, (ast.Await, ast.YieldFrom)) and text in ast.unparse(n))


def test_suspends_resolves_delegations(index, facts):
    code = _code(index, facts)
    q = "r12loop.app.Box"
    ok = confirm_mod._suspends(code, f"{q}.own_await", _await_node(facts, f"{q}.own_await", "self.ready()"))
    assert ok[0] is True and "asyncio.sleep" in ok[1], ok
    no = confirm_mod._suspends(code, f"{q}.own_no_suspend",
                               _await_node(facts, f"{q}.own_no_suspend", "self.deep_no_suspend()"))
    assert no[0] is False and "never suspends" in no[1], no
    unk = confirm_mod._suspends(code, f"{q}.own_unresolved",
                                _await_node(facts, f"{q}.own_unresolved", "self.client.send()"))
    assert unk[0] is None, unk
    assert confirm_mod._may_suspend(code, f"{q}.deep_no_suspend")[0] is False


def test_a_coroutine_created_but_not_awaited_runs_nothing_at_its_call(index, facts):
    """``start_pending_task(self._proc_fetch_request(...))`` was read as running the fetch
    task's body (its writes) in the routine, which fed a torn-state refutation. A coroutine runs where it is awaited,
    and a constructor's writes initialise the object it creates."""
    code = _code(index, facts)
    q = "r12loop.app.Box"

    def region(m):
        lo, hi = code.lines_of(f"{q}.{m}")
        return {(s, rw) for _, _, s, rw, _ in confirm_mod._region_access_list(code, [(f"{q}.{m}", lo, hi + 1)])}

    assert (f"{q}.flag", "write") not in region("spawn"), region("spawn")
    assert (f"{q}.flag", "write") in region("spawn_and_wait"), region("spawn_and_wait")
    assert not any(s.endswith("Thing._loop") and rw == "write" for s, rw in region("lazy_plain")), region("lazy_plain")

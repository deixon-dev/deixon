"""Two defects in static confirmation.

1     The model had task 1 run ``connect()`` and later, separately,
      ``release`` (``_release_acquired``). ``_call_boundary`` took the two steps for ONE call because the call graph
      says ``connect`` can reach ``_release_acquired`` (through ``_create_connection``, at a later line). So no call
      boundary was seen, and the asyncio switch check refuted a real lost wake-up. Reachability is not the same
      invocation. Now (``_call_step``, ``_call_stack``) two consecutive steps of a task are one call only when the
      path the model has the task take shows it:
        - the same function at a later line;
        - the first step's OWN line calls into the second's function (``await self._helper()``, then a step inside
          ``_helper``);
        - a return to a frame the model entered earlier.
      Anything else is a call boundary: uncertain, never refuted.

2     A one-loop confirmation kept kind ``race``. Two causes:
        - The loop check (``_loop_check``) rejected the write task's done callback (``writer.add_done_callback(
          self.__reset_writer)``, with ``writer: "asyncio.Task[None]"``) as "another OS thread". So the spec left
          it out of ``@loop``, and the one-loop race-to-ordering rule, which needs every thread on the loop, did not
          apply.
        - The whole-calls kind check held a loop task inside its call across its awaits, where the loop really
          does run other tasks. That said "race" even with nothing outside the loop.
      Now a done callback of a task or future the code shows is asyncio's runs on the loop (``_loop_callback``).
      Labels at which a loop task may suspend inside its call count as call boundaries for the kind check
      (``_loop_suspend_labels``).

Every case runs real TLC over a small module written here, and ``confirm_counterexample`` over it. The code is never
imported.
"""

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Call-step and loop-callback shapes (tests/test_confirm_2a9a.py)."""
import asyncio


class Chan:
    def __init__(self):
        self.paused = False
        self.buffered = False
        self.note = 0

    # -- 1: connect() can REACH release() through _create() at a later line, but the model has the task make a
    # separate release() call
    async def connect(self):
        self.paused = True
        await self._create()

    async def _create(self):
        if self.buffered:
            self.release()

    def release(self):
        self.paused = False

    # -- the other direction: toggle() calls pause() (at an earlier line), but the model has the task call pause()
    # and then, separately, toggle()
    def pause(self):
        self.paused = True

    def toggle(self):
        self.pause()
        self.paused = False

    # -- one call through a callee: the step's own line calls the helper, and the next step is inside it
    async def outer(self):
        await self._helper()
        self.note = 2

    async def _helper(self):
        self.note = 1
        self.paused = True
        self.paused = False

    # -- the interrupting task: data arriving while paused is buffered
    async def deliver(self):
        if self.paused:
            self.buffered = True


class Resp:
    """2: a write task's done callback (a response's __reset_writer) and the task that awaits."""

    def __init__(self):
        self.closed = False
        self.used = False
        self.started = False

    def set_writer(self, writer: "asyncio.Task[None]") -> None:
        writer.add_done_callback(self._reset)

    def _reset(self, _=None):
        self.closed = True

    async def run(self):
        self.started = True
        await asyncio.sleep(0)
        self.used = True
'''


def chan_spec(name: str, a: str, a_fn: str, b: str, b_fn: str) -> str:
    """Task 1 runs A (``paused`` TRUE) then B (FALSE); task 2 buffers when it sees ``paused``
    (tests/test_call_boundary_fb1c.py's shape). The property is checked once task 1 is done, so B is in the
    trace, as ``release`` was in the original model."""
    return rf'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code r14c.app.Chan.paused
    paused,
    \* @code r14c.app.Chan.buffered
    buffered,
    pc
vars == <<paused, buffered, pc>>
\* @loop L: Tasks
Tasks == {{1, 2}}
Init == paused = FALSE /\ buffered = FALSE /\ pc = [t \in Tasks |-> IF t = 1 THEN "a" ELSE "x"]
\* @at r14c/app.py: {a} within Chan.{a_fn}
A(t) == t = 1 /\ pc[t] = "a" /\ paused' = TRUE /\ pc' = [pc EXCEPT ![t] = "b"] /\ UNCHANGED buffered
\* @at r14c/app.py: {b} within Chan.{b_fn}
B(t) == t = 1 /\ pc[t] = "b" /\ paused' = FALSE /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED buffered
\* @at r14c/app.py: if self.paused: within Chan.deliver
X(t) == t = 2 /\ pc[t] = "x" /\ buffered' = paused /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED paused
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : A(t) \/ B(t) \/ X(t)) \/ Done
Spec == Init /\ [][Next]_vars
NothingBuffered == pc[1] = "done" => ~buffered
====
'''


def resp_spec(name: str, loop: str, prop: str) -> str:
    """Task 1 (``run``) starts, awaits, then uses; thread 2 is the write task's done callback, which closes once task
    1 has started. ``loop``: the threads declared on the loop."""
    return rf'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code r14c.app.Resp.started
    started,
    \* @code r14c.app.Resp.closed
    closed,
    \* @code r14c.app.Resp.used
    used,
    pc
vars == <<started, closed, used, pc>>
\* @loop L: LoopTasks
LoopTasks == {loop}
Threads == {{1, 2}}
Init == started = FALSE /\ closed = FALSE /\ used = FALSE /\ pc = [t \in Threads |-> IF t = 1 THEN "send" ELSE "reset"]
\* @at r14c/app.py: self.started = True within Resp.run
Send(t) == t = 1 /\ pc[t] = "send" /\ started' = TRUE /\ pc' = [pc EXCEPT ![t] = "use"] /\ UNCHANGED <<closed, used>>
\* @at r14c/app.py: self.used = True within Resp.run
Use(t) == t = 1 /\ pc[t] = "use" /\ used' = TRUE /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<started, closed>>
\* @at r14c/app.py: self.closed = True within Resp._reset
Reset(t) == t = 2 /\ pc[t] = "reset" /\ started /\ closed' = TRUE /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED <<started, used>>
\* @saturation
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Threads : Send(t) \/ Use(t) \/ Reset(t)) \/ Done
Spec == Init /\ [][Next]_vars
Prop == {prop}
====
'''


CHAN = {
    # 1: connect() then a separate release(); connect() reaches release() only through _create() (a later line)
    "Reachable": ("self.paused = True", "connect", "self.paused = False", "release"),
    # control: one call through a callee: outer's own line awaits _helper(), the next step is inside _helper
    "ThroughCallee": ("await self._helper()", "outer", "self.paused = False", "_helper"),
    # 1, upward: toggle() calls pause() at an earlier line, but the model never had the task inside toggle()
    "ReachableUp": ("self.paused = True", "pause", "self.paused = False", "toggle"),
}
# "closed => used" fails only when the callback runs between run()'s two steps (at its await): ordering;
# "~(closed /\ used)" fails in every order: deterministic
RESP = {
    "RespAll": ("{1, 2}", "closed => used"),
    "RespTaskOnly": ("{1}", "closed => used"),
    "RespEveryOrder": ("{1, 2}", "~(closed /\\ used)"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("callstep") / "r14"
    pkg = root / "r14c"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "app.py").write_text(CODE)
    for name, (a, af, b, bf) in CHAN.items():
        (d / f"{name}.tla").write_text(chan_spec(name, a, af, b, bf))
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT NothingBuffered\n")
    for name, (loop, prop) in RESP.items():
        (d / f"{name}.tla").write_text(resp_spec(name, loop, prop))
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT Prop\n")
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name, runtime="cpython-free-threaded"):
    d = app / "r14c" / ".deixon"
    s, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    if name not in _RUNS:
        run = run_tlc(s, cfg)
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    return confirm_counterexample(index, _RUNS[name], s, cfg, runtime=runtime, facts=facts, library=[])


def switches(c, thread="1"):
    sw = [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch" and p.thread == thread]
    assert sw, [(p.thread, ch.kind, ch.reason) for p in c.preemptions for ch in p.checks]
    return sw


def why(c) -> str:
    return (f"{c.verdict} {c.kind} | " + " | ".join(c.reasons + c.uncertain) + " || "
            + " | ".join(ch.reason for p in c.preemptions for ch in p.checks if ch.kind in ("switch", "contexts"))
            + f" || kind: {c.kind_reason}")


# ------------------------------------------------------------------------------------------------------- 1

@pytest.mark.parametrize("runtime", ["cpython-gil", "cpython-free-threaded", "unknown"])
def test_reachable_but_separate_calls_are_a_call_boundary_never_refuted(app, index, facts, runtime):
    """``connect()`` can reach ``release()`` through ``_create()`` at a later line. The model has
    the task make a separate ``release()`` call, so that path is not the one taken. Between the two calls the
    caller's code may await, so the result is uncertain and names the boundary. Before the call-step rule no boundary was
    seen: the steps were taken as one call. This small shape was then uncertain only through an instruction-level
    artefact of the window ("no path ... in one iteration"). The original shape was refuted, and so is the upward shape
    below."""
    c = confirm(app, index, facts, "Reachable", runtime)
    assert c.verdict != "refuted", why(c)
    sw = switches(c)
    assert all(ch.status != "refuted" for ch in sw), why(c)
    hit = [ch for ch in sw if ch.detail.get("call_boundary")]
    assert hit and hit[0].status == "uncertain" and hit[0].detail.get("model") == "asyncio", why(c)
    r = hit[0].reason
    assert "a call boundary" in r and "r14c.app.Chan.connect" in r and "r14c.app.Chan.release" in r, r
    assert "only through its call at line" in r and "not from the step's own line" in r, r


@pytest.mark.parametrize("runtime", ["cpython-gil", "cpython-free-threaded", "unknown"])
def test_a_caller_that_may_call_the_first_function_is_no_proof_of_one_call(app, index, facts, runtime):
    """``toggle()`` calls ``pause()`` at an earlier line, and the model has the task call ``pause()``, then
    ``toggle()``. The model never put the task inside ``toggle()`` before ``pause()``, so the two steps are separate
    calls: uncertain, naming the boundary. Was refuted ("no switch point between them ... no schedule of one event
    loop exposes the state between its two effects")."""
    c = confirm(app, index, facts, "ReachableUp", runtime)
    assert c.verdict != "refuted", why(c)
    sw = switches(c)
    assert all(ch.status != "refuted" for ch in sw), why(c)
    hit = [ch for ch in sw if ch.detail.get("call_boundary")]
    assert hit and hit[0].status == "uncertain", why(c)
    r = hit[0].reason
    assert "r14c.app.Chan.pause" in r and "r14c.app.Chan.toggle" in r, r
    assert "the model never had the task in that call" in r, r


def test_one_call_through_a_callee_stays_one_call(app, index, facts):
    """Control. The step's own line is ``await self._helper()``, and the task's next step is inside ``_helper``. The
    same invocation, with no suspension between the two effects (``_helper`` never suspends), so the result is
    refuted. No call boundary is claimed."""
    c = confirm(app, index, facts, "ThroughCallee")
    assert c.verdict == "refuted", why(c)
    sw = switches(c)
    assert any(ch.status == "refuted" and ch.detail.get("model") == "asyncio" for ch in sw), why(c)
    assert not any(ch.detail.get("call_boundary") for ch in sw), why(c)


def test_call_step_follows_the_model_not_the_call_graph(index, facts):
    """``_call_step`` and ``_call_boundary`` on their own:
        - forward in one function, or into a callee from the step's own line, is one call;
        - into a function reached only through another call site is a boundary;
        - a return to a frame the model entered is one call, but without that frame it is a boundary."""
    import deixon_engine.confirm as cm
    code = cm._Code(index, facts)
    f = "r14c.app.Chan."
    c_lo, _ = code.lines_of(f + "connect")
    r_lo, _ = code.lines_of(f + "release")
    o_lo, _ = code.lines_of(f + "outer")
    h_lo, _ = code.lines_of(f + "_helper")
    # connect's first line writes paused; release()'s body line; reachable through _create() at connect's next line
    assert "only through its call at line" in cm._call_boundary(code, (f + "connect", c_lo + 1), (f + "release", r_lo + 1))
    # the call line itself leads there: one call
    assert cm._call_boundary(code, (f + "connect", c_lo + 2), (f + "release", r_lo + 1)) is None
    # outer's own line awaits _helper: one call, a frame deeper
    assert cm._call_boundary(code, (f + "outer", o_lo + 1), (f + "_helper", h_lo + 2)) is None
    # back into outer after _helper: one call only when the model put the task in outer's frame first
    stack = cm._call_stack(code, [(f + "outer", o_lo + 1), (f + "_helper", h_lo + 1)])
    assert stack == [(f + "outer", o_lo + 1), (f + "_helper", h_lo + 1)], stack
    assert cm._call_boundary(code, (f + "_helper", h_lo + 1), (f + "outer", o_lo + 2), stack) is None
    assert "the model never had the task in that call" in cm._call_boundary(
        code, (f + "_helper", h_lo + 1), (f + "outer", o_lo + 2))


# ------------------------------------------------------------------------------------------------------- 2

def test_a_done_callback_of_an_asyncio_task_is_a_step_of_the_loop(app, index, facts):
    """``writer.add_done_callback(self._reset)`` with ``writer: "asyncio.Task[None]"``. asyncio runs a task's done
    callbacks on its loop, so the callback may be declared a task of the loop and the declaration is accepted,
    naming the registration. Was a mismatch ("runs only on callback:...: another OS thread, not a task of the
    loop")."""
    c = confirm(app, index, facts, "RespAll")
    assert c.verdict == "confirmed", why(c)
    loop = [a for a in c.assumptions if "@loop L" in a]
    assert loop and "threads 1, 2 are assumed to run as tasks on one event loop" in loop[0], c.assumptions
    assert "done callback of an asyncio task or future" in loop[0] and "add_done_callback()" in loop[0], loop[0]
    assert "annotated" in loop[0], loop[0]


def test_a_confirmed_one_loop_failure_is_ordering(app, index, facts):
    """The failure needs the callback to run while task 1 is suspended at its await. Holding task 1
    inside its call across the await (the old whole calls) left no violation, so the kind was "race". A loop
    task's call spans its awaits, so the label after the await is a call boundary for the kind check. The violation
    is reached with whole calls; every thread is a task of one loop, so the kind is ordering, never a race."""
    c = confirm(app, index, facts, "RespAll")
    assert c.verdict == "confirmed", why(c)
    assert c.kind == "ordering", why(c)
    assert "may suspend inside its call" in c.kind_reason and "use (" in c.kind_reason, c.kind_reason


def test_a_mixed_context_schedule_dependent_failure_is_a_race(app, index, facts):
    """RespTaskOnly: the callback is left out of the loop declaration as a spec author once had to, so the contexts
    are mixed (caller and callback) and the one-loop relabel does not apply. The violation is reached with whole
    calls but not with one thread alone: two execution contexts in this schedule."""
    c = confirm(app, index, facts, "RespTaskOnly")
    assert c.verdict == "confirmed", why(c)
    assert c.kind == "race", why(c)
    assert "a race that needs no thread switch inside a call" in c.kind_reason, c.kind_reason


def test_a_one_loop_failure_in_every_order_needing_the_loops_callback_is_ordering(app, index, facts):
    """Every order of whole calls fails, with the loop task's await taken as a boundary — but one thread alone
    does not reach it, and the plain serial order that does includes a callback the loop invokes, whose place in
    the order is the loop's, not one caller's ("fails in every order" alone is not deterministic)."""
    c = confirm(app, index, facts, "RespEveryOrder")
    assert c.verdict == "confirmed", why(c)
    assert c.kind == "ordering", why(c)
    assert "whose place in the order is the loop's" in c.kind_reason, c.kind_reason

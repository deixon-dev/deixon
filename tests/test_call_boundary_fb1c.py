"""A refutation across the application's call boundary. A spec modelled the application as one task whose consecutive steps were two
separate public calls, ``pause_reading()`` then ``resume_reading()``. Under ``\\* @loop`` the switch check refuted:
"asyncio: no switch point between them ... window to line 938 of SSHChannel.resume_reading". It searched the
library's code between the two calls, but between two calls the application's own code runs, and it can await
anything. The claim (a peer CLOSE while paused leaves the channel open) was real.

Now (``confirm.py``, ``_call_boundary`` and ``pause_boundary``): a pause of a task of one loop at a call boundary of
the code under test is uncertain, naming the boundary, never refuted:

    - the step's region (its ``@at`` to the task's next location) leaves one call: the two locations are in
      functions neither of which calls the other, or in one function with the second line not after the first (a
      loop iteration or a second call, which a static reading cannot tell apart);
    - or the model puts the task back at a label a thread starts at (its step returned to its caller);
    - and a finding-level check-to-use span that leaves one call is never "free of suspensions".

Only a window wholly inside one call invocation may still be refuted (the one-loop span and necessity tests). Every
case runs real TLC over a small module written here and ``confirm_counterexample`` over it (the code is never
imported).
"""

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Call-boundary shapes (tests/test_call_boundary_fb1c.py)."""


class Chan:
    def __init__(self):
        self.paused = False
        self.buffered = False
        self.obj = None
        self.note = 0

    # -- two public calls with nothing between them in the library (asyncssh pause_reading / resume_reading)
    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    # -- the same two effects inside ONE call, with no suspension between them
    async def both(self):
        self.paused = True
        self.paused = False

    # -- one function called twice: the second call's line comes before the first call's
    def set_paused(self, value):
        if not value:
            self.paused = False
            return
        self.paused = True

    # -- one function called twice, the second call's line after the first's: only the model says it is a new call
    def flip(self, on):
        if on:
            self.paused = True
        if not on:
            self.paused = False

    # -- a check in one call and its use in the next: the caller may suspend between ``check()`` and ``use()``
    def check(self):
        return self.obj is None

    def use(self):
        self.note = 1
        self.obj = object()

    async def init_once(self):
        if self.obj is None:
            self.obj = object()

    # -- the interrupting task: data arriving while paused is buffered
    async def deliver(self):
        if self.paused:
            self.buffered = True
'''


def spec(name: str, a: str, a_fn: str, b: str, b_fn: str) -> str:
    """Task 1 runs A (``paused`` TRUE) then B (FALSE); task 2 buffers when it sees ``paused``. The failure (data
    buffered) needs task 1 paused between A and B, and task 2 reads what A wrote: a torn state, if A and B were one
    call with no suspension."""
    return rf'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES
    \* @code r13cb.app.Chan.paused
    paused,
    \* @code r13cb.app.Chan.buffered
    buffered,
    pc
vars == <<paused, buffered, pc>>
\* @loop L: Tasks
Tasks == {{1, 2}}
Init == paused = FALSE /\ buffered = FALSE /\ pc = [t \in Tasks |-> IF t = 1 THEN "a" ELSE "x"]
\* @at r13cb/app.py: {a} within Chan.{a_fn}
A(t) == t = 1 /\ pc[t] = "a" /\ paused' = TRUE /\ pc' = [pc EXCEPT ![t] = "b"] /\ UNCHANGED buffered
\* @at r13cb/app.py: {b} within Chan.{b_fn}
B(t) == t = 1 /\ pc[t] = "b" /\ paused' = FALSE /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED buffered
\* @at r13cb/app.py: if self.paused: within Chan.deliver
X(t) == t = 2 /\ pc[t] = "x" /\ buffered' = paused /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED paused
\* @saturation
Done == (\A t \in Tasks : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Tasks : A(t) \/ B(t) \/ X(t)) \/ Done
Spec == Init /\ [][Next]_vars
NothingBuffered == ~buffered
====
'''


# The task calls ``flip(False)`` (Off, the later line), then ``flip(True)`` (On, the earlier line), and is then back at
# the label it started at, before calling ``flip(False)`` again. The pause that matters is after On, before the
# second Off: forward in one function by the code alone, but a new call by the model.
BACK_TO_START = r'''---- MODULE BackToStart ----
EXTENDS Naturals
VARIABLES
    \* @code r13cb.app.Chan.paused
    paused,
    \* @code r13cb.app.Chan.buffered
    buffered,
    pc
vars == <<paused, buffered, pc>>
\* @loop L: Tasks
Tasks == {1, 2}
Init == paused = FALSE /\ buffered = FALSE /\ pc = [t \in Tasks |-> IF t = 1 THEN "off" ELSE "x"]
\* @at r13cb/app.py: self.paused = False within Chan.flip
Off(t) == t = 1 /\ pc[t] = "off" /\ paused' = FALSE /\ pc' = [pc EXCEPT ![t] = "on"] /\ UNCHANGED buffered
\* @at r13cb/app.py: self.paused = True within Chan.flip
On(t) == t = 1 /\ pc[t] = "on" /\ paused' = TRUE /\ pc' = [pc EXCEPT ![t] = "off"] /\ UNCHANGED buffered
\* @at r13cb/app.py: if self.paused: within Chan.deliver
X(t) == t = 2 /\ pc[t] = "x" /\ buffered' = paused /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED paused
Next == \E t \in Tasks : Off(t) \/ On(t) \/ X(t)
Spec == Init /\ [][Next]_vars
NothingBuffered == ~buffered
====
'''


# Task 1 checks ``self.obj is None`` in one call (C), then calls ``use()``: M (its first line), U (the creation). Task 2
# creates the object once task 1 is inside ``use()``. The trace's pause (M to U) is inside one call with no
# suspension, but the check-to-use span (C to U) runs through the caller's code between the two calls.
ACROSS = r'''---- MODULE CheckUseAcross ----
EXTENDS Naturals
VARIABLES
    \* @code r13cb.app.Chan.obj
    obj,
    \* @ghost
    made,
    \* @ghost
    tmp,
    pc
vars == <<obj, made, tmp, pc>>
\* @loop L: Tasks
Tasks == {1, 2}
Init == obj = 0 /\ made = 0 /\ tmp = 0 /\ pc = [t \in Tasks |-> IF t = 1 THEN "c" ELSE "x"]
\* @at r13cb/app.py: return self.obj is None within Chan.check
C(t) == t = 1 /\ pc[t] = "c" /\ tmp' = obj /\ pc' = [pc EXCEPT ![t] = "m"] /\ UNCHANGED <<obj, made>>
\* @at r13cb/app.py: self.note = 1 within Chan.use
M(t) == t = 1 /\ pc[t] = "m" /\ pc' = [pc EXCEPT ![t] = "u"] /\ UNCHANGED <<obj, made, tmp>>
\* @at r13cb/app.py: self.obj = object() within Chan.use
U(t) == t = 1 /\ pc[t] = "u" /\ (IF tmp = 0 THEN obj' = 1 /\ made' = made + 1 ELSE UNCHANGED <<obj, made>>)
        /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp
\* @at r13cb/app.py: if self.obj is None: within Chan.init_once
X(t) == t = 2 /\ pc[t] = "x" /\ pc[1] = "u" /\ (IF obj = 0 THEN obj' = 1 /\ made' = made + 1 ELSE UNCHANGED <<obj, made>>)
        /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED tmp
\* @saturation
Done == pc[1] = "done" /\ UNCHANGED vars
Next == (\E t \in Tasks : C(t) \/ M(t) \/ U(t) \/ X(t)) \/ Done
Spec == Init /\ [][Next]_vars
OneMade == made <= 1
====
'''


SPECS = {
    # two separate public calls of the caller task
    "TwoCalls": ("self.paused = True", "pause", "self.paused = False", "resume"),
    # control: the same two effects inside one call, no suspension between them
    "OneCall": ("self.paused = True", "both", "self.paused = False", "both"),
    # a second call of one function, at an earlier line
    "SecondCall": ("self.paused = True", "set_paused", "self.paused = False", "set_paused"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("callboundary") / "r13"
    pkg = root / "r13cb"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "app.py").write_text(CODE)
    for name, (a, af, b, bf) in SPECS.items():
        (d / f"{name}.tla").write_text(spec(name, a, af, b, bf))
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT NothingBuffered\n")
    (d / "BackToStart.tla").write_text(BACK_TO_START)
    (d / "BackToStart.cfg").write_text("SPECIFICATION Spec\nINVARIANT NothingBuffered\n")
    (d / "CheckUseAcross.tla").write_text(ACROSS)
    (d / "CheckUseAcross.cfg").write_text("SPECIFICATION Spec\nINVARIANT OneMade\n")
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name, runtime="cpython-free-threaded"):
    d = app / "r13cb" / ".deixon"
    s, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    if name not in _RUNS:
        run = run_tlc(s, cfg)
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    return confirm_counterexample(index, _RUNS[name], s, cfg, runtime=runtime, facts=facts, library=[])


def paused(c, thread="1"):
    sw = [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch" and p.thread == thread]
    assert sw, [(p.thread, ch.kind, ch.reason) for p in c.preemptions for ch in p.checks]
    return sw


def why(c) -> str:
    return " | ".join(c.reasons) + " || " + " | ".join(ch.reason for p in c.preemptions for ch in p.checks
                                                     if ch.kind == "switch")


@pytest.mark.parametrize("runtime", ["cpython-gil", "cpython-free-threaded", "unknown"])
def test_two_calls_of_a_caller_task_are_a_call_boundary_never_refuted(app, index, facts, runtime):
    """``pause()`` then ``resume()``, two public calls with nothing between them in the library. The
    caller's code between them may await: uncertain, naming the boundary. Was refuted ("no switch point between
    them ... no schedule of one event loop exposes the state between its two effects")."""
    c = confirm(app, index, facts, "TwoCalls", runtime)
    assert c.verdict != "refuted", why(c)
    sw = paused(c)
    assert all(ch.status != "refuted" for ch in sw), why(c)
    hit = [ch for ch in sw if ch.detail.get("call_boundary")]
    assert hit and hit[0].status == "uncertain" and hit[0].detail.get("model") == "asyncio", why(c)
    r = hit[0].reason
    assert "a call boundary" in r and "r13cb.app.Chan.pause" in r and "r13cb.app.Chan.resume" in r, r
    assert "caller's code" in r and "may suspend" in r, r


def test_a_second_call_of_one_function_is_a_call_boundary(app, index, facts):
    """The task's next step is at an earlier line of the same function: a loop iteration or a second call, which a
    static reading cannot tell apart. Uncertain, never refuted."""
    c = confirm(app, index, facts, "SecondCall")
    assert c.verdict != "refuted", why(c)
    hit = [ch for ch in paused(c) if ch.detail.get("call_boundary")]
    assert hit and hit[0].status == "uncertain", why(c)
    assert "a loop iteration or a second call" in hit[0].reason, hit[0].reason


def test_a_return_to_the_start_label_is_a_call_boundary(app, index, facts):
    """The code alone reads one forward path (``flip``: the True line before the False line), but the model puts the
    task back at the label it starts at ('off'): its call returned to its caller, and the next step is another call.
    (Before the call-boundary rule the switch check said "no schedule of one event loop exposes the state"; only TLC's necessity
    re-check, which cannot run when a thread starts at the paused-at label, kept the verdict from refuting.)"""
    c = confirm(app, index, facts, "BackToStart")
    assert c.verdict != "refuted", why(c)
    hit = [ch for ch in paused(c) if ch.detail.get("call_boundary")]
    assert hit and hit[0].status == "uncertain", why(c)
    assert "back at label 'off', where a thread starts" in hit[0].reason, hit[0].reason


def test_a_check_to_use_span_across_two_calls_is_never_refuted(app, index, facts):
    """The trace's pause (``use()``'s first line to its creation) is inside one call with no suspension, but the
    finding's check-to-use span runs from ``check()`` to ``use()``, through the caller's code between the calls, which
    may suspend: the interrupting write can land there with the same effect. Uncertain, naming the boundary. (Before
    the call-boundary rule the span was "free of suspensions"; only TLC's necessity re-check kept the verdict from refuting.)"""
    c = confirm(app, index, facts, "CheckUseAcross")
    assert c.verdict != "refuted", why(c)
    sw = paused(c)
    assert all(ch.status != "refuted" for ch in sw), why(c)
    hit = [ch for ch in sw if ch.status == "uncertain" and ch.detail.get("finding_span") == "uncertain"]
    assert hit and "a call boundary" in hit[0].reason and "r13cb.app.Chan.check" in hit[0].reason, why(c)
    assert not any(ch.detail.get("call_boundary") for ch in sw), why(c)


def test_control_a_window_inside_one_call_with_no_suspension_stays_refuted(app, index, facts):
    """The same two effects inside one ``async def`` with no await between them: tasks of one loop cannot interleave
    there. Refuted, through the one-loop finding span and TLC's necessity test; no call boundary is claimed."""
    c = confirm(app, index, facts, "OneCall")
    assert c.verdict == "refuted", why(c)
    sw = [ch for ch in paused(c) if ch.status == "refuted"]
    assert sw and sw[0].detail.get("model") == "asyncio" and sw[0].detail.get("pause_needed") is True, why(c)
    assert sw[0].detail.get("finding_span") == "refuted", sw[0].detail
    assert not any(ch.detail.get("call_boundary") for ch in paused(c)), why(c)


def test_call_boundary_helper(index, facts):
    """``_call_boundary`` on its own: one invocation (forward in one function, a call into a callee) is no boundary;
    unrelated functions and a backward line in one function are."""
    import deixon_engine.confirm as cm
    code = cm._Code(index, facts)
    f = "r13cb.app.Chan."
    lo, _ = code.lines_of(f + "both")
    assert cm._call_boundary(code, (f + "both", lo + 1), (f + "both", lo + 2)) is None
    assert cm._call_boundary(code, (f + "pause", 1), None) is None
    assert "separate calls" in cm._call_boundary(code, (f + "pause", 10), (f + "resume", 13))
    s_lo, _ = code.lines_of(f + "set_paused")
    assert "second call" in cm._call_boundary(code, (f + "set_paused", s_lo + 4), (f + "set_paused", s_lo + 2))

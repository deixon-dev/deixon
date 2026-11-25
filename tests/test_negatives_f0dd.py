"""Wrong-direction negatives on every path: a check
may refute only when it holds on every path and for every way the failure can occur; otherwise ``uncertain``, with
the reason.

    1.   ``confirm``: a per-runtime ``cpython-gil`` verdict was ``refuted`` by a switch check on a pause
         the failure does not need (thread 2 between its moot ``if self._closed and not _anyway`` test and
         ``self._closed = True``; both threads run ``_cleanup`` anyway). A switch check now refutes only when TLC,
         re-checking the model with every such pause ruled out, finds no violation; and each runtime's reasons
         are stored (``by_runtime_reasons``).
    2.   ``confirm``: the locks check read a held region lexically: ``_recv_event`` was "held from serve:428 until
         serve:431" although the thread took the branch that leaves the ``with`` block. A lock is held throughout
         only if it is held on every control-flow path from the pause to where it can end.
    3.   ``_python2_evidence`` cited a ``print`` statement inside a docstring of a file that does not parse
         (``async`` used as a name).

The package is written here and never imported: confirm.py reads it with ast and dis. TLC runs for real.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import _python2_evidence, confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CONN = '''"""Every-path cases (tests/test_negatives_f0dd.py). Never imported or run by the tests."""


class Conn:
    def __init__(self):
        self.closed = False
        self.disconnects = 0

    def close(self):
        self.cleanup()

    def cleanup(self, anyway=True):
        if self.closed and not anyway:
            return
        self.closed = True
        self.disconnects += 1

    def shut(self):
        if self.closed:
            return
        self.closed = True
        self.disconnects += 1
'''

PUMP = '''"""Branch-release cases (tests/test_negatives_f0dd.py). Never imported or run by the tests."""

import threading


class Pump:
    def __init__(self):
        self._event = threading.Condition()
        self._recvlock = threading.Lock()
        self.ready = False
        self.closed = False
        self.msgs = []

    def start(self):
        threading.Thread(target=self.serve_all).start()

    def wait_result(self):
        while not self.ready:
            self.serve()

    def serve_all(self):
        while not self.closed:
            self.serve()

    def serve(self):
        with self._event:
            if not self._recvlock.acquire(False):
                return self._event.wait()
        data = self.msgs.pop()
        self._recvlock.release()
        self.ready = True
        with self._event:
            self._event.notify_all()

    def serve_held(self):
        with self._event:
            if not self._recvlock.acquire(False):
                return self._event.wait()
            data = self.msgs.pop()
            self._recvlock.release()
            self.ready = True
        with self._event:
            self._event.notify_all()
'''

# Two threads each run Enter (reads closed), Mark (closed := TRUE) and Disc (disconnects + 1). ``Forced`` makes
# the one behaviour TLC prints the one the reported trace had: thread "b" paused between Enter and Mark, where the
# code has no switch point. The unforced cfg is the model the confirmation is about: the forced behaviour is one of
# its behaviours, so the forced run's trace is a counterexample of it too.
CLOSE_SPEC = r'''---- MODULE {name} ----
EXTENDS Naturals, Sequences

CONSTANT Forced

VARIABLES
    \* @code everypathapp.conn.Conn.closed
    closed,
    \* @code everypathapp.conn.Conn.disconnects
    disc,
    \* @ghost
    sched,
    pc

Threads == {{"a", "b"}}
vars == <<closed, disc, sched, pc>>

Init == /\ closed = FALSE
        /\ disc = 0
        /\ sched = <<"a", "b", "a", "a", "b", "b">>
        /\ pc = [t \in Threads |-> "enter"]

Turn(t) == /\ Forced => (sched /= <<>> /\ Head(sched) = t)
           /\ sched' = IF sched = <<>> THEN sched ELSE Tail(sched)

\* @at everypathapp/conn.py: {enter} within Conn.{fn}
Enter(t) == /\ pc[t] = "enter"
            /\ Turn(t)
            /\ {guard}
            /\ UNCHANGED <<closed, disc>>

\* @at everypathapp/conn.py: self.closed = True within Conn.{fn}
Mark(t) == /\ pc[t] = "mark"
           /\ Turn(t)
           /\ closed' = TRUE
           /\ pc' = [pc EXCEPT ![t] = "disc"]
           /\ UNCHANGED disc

\* @at everypathapp/conn.py: self.disconnects += 1 within Conn.{fn}
Disc(t) == /\ pc[t] = "disc"
           /\ Turn(t)
           /\ disc' = disc + 1
           /\ pc' = [pc EXCEPT ![t] = "done"]
           /\ UNCHANGED closed

Next == \E t \in Threads : Enter(t) \/ Mark(t) \/ Disc(t)

Spec == Init /\ [][Next]_vars

TypeOK == /\ closed \in BOOLEAN /\ disc \in 0..2 /\ Len(sched) <= 6
          /\ \A i \in 1..Len(sched) : sched[i] \in Threads
          /\ pc \in [Threads -> {{"enter", "mark", "disc", "done"}}]

DiscOnce == disc <= 1
====
'''

CLOSE_CASES = {
    # the test is moot (anyway is True), so both threads clean up whatever closed says
    "Moot": dict(fn="cleanup", enter="self.cleanup()", guard='pc\' = [pc EXCEPT ![t] = IF closed \\/ ~closed '
                 'THEN "mark" ELSE "mark"]'),
    # control: the test decides (a double close()), so a second cleanup needs the pause the GIL forbids
    "Real": dict(fn="shut", enter="if self.closed:", guard='pc\' = [pc EXCEPT ![t] = IF closed THEN "done" '
                 'ELSE "mark"]'),
}
CLOSE_CASES["Moot"]["fn_enter"] = "close"

SERVE_SPEC = r'''---- MODULE {name} ----
EXTENDS Naturals

CONSTANTS Threads, Replies

VARIABLES
    \* @code everypathapp.pump.Pump._recvlock
    recvlock,
    \* @code everypathapp.pump.Pump._event
    cond,
    \* @code everypathapp.pump.Pump.ready
    is_ready,
    \* @code everypathapp.pump.Pump.msgs
    msgs,
    pc

vars == <<recvlock, cond, is_ready, msgs, pc>>
W == 1
S == 2
Thr == 1..Threads
Top(t) == IF t = W THEN "check" ELSE "loop"

Init == /\ recvlock = 0
        /\ cond = [t \in Thr |-> "idle"]
        /\ is_ready = FALSE
        /\ msgs = Replies
        /\ pc = [t \in Thr |-> Top(t)]

\* @at everypathapp/pump.py: while not self.ready: within Pump.wait_result
Check(t) == /\ t = W
            /\ pc[t] = "check"
            /\ pc' = [pc EXCEPT ![t] = IF is_ready THEN "done" ELSE "enter"]
            /\ UNCHANGED <<recvlock, cond, is_ready, msgs>>

\* @at everypathapp/pump.py: while not self.closed: within Pump.serve_all
Loop(t) == /\ t = S
           /\ pc[t] = "loop"
           /\ pc' = [pc EXCEPT ![t] = "enter"]
           /\ UNCHANGED <<recvlock, cond, is_ready, msgs>>

\* @at everypathapp/pump.py: if not self._recvlock.acquire(False): within Pump.{fn}
Enter(t) == /\ pc[t] = "enter"
            /\ IF recvlock = 0
                  THEN /\ recvlock' = t
                       /\ pc' = [pc EXCEPT ![t] = "poll"]
                       /\ UNCHANGED cond
                  ELSE /\ cond' = [cond EXCEPT ![t] = "waiting"]
                       /\ pc' = [pc EXCEPT ![t] = "wake"]
                       /\ UNCHANGED recvlock
            /\ UNCHANGED <<is_ready, msgs>>

\* @at everypathapp/pump.py: return self._event.wait() within Pump.{fn}
Wake(t) == /\ pc[t] = "wake"
           /\ cond[t] = "notified"
           /\ cond' = [cond EXCEPT ![t] = "idle"]
           /\ pc' = [pc EXCEPT ![t] = Top(t)]
           /\ UNCHANGED <<recvlock, is_ready, msgs>>

\* @at everypathapp/pump.py: data = self.msgs.pop() within Pump.{fn}
Poll(t) == /\ pc[t] = "poll"
           /\ msgs > 0
           /\ msgs' = msgs - 1
           /\ pc' = [pc EXCEPT ![t] = "release"]
           /\ UNCHANGED <<recvlock, cond, is_ready>>

\* @at everypathapp/pump.py: self._recvlock.release() within Pump.{fn}
Release(t) == /\ pc[t] = "release"
              /\ recvlock' = 0
              /\ pc' = [pc EXCEPT ![t] = "dispatch"]
              /\ UNCHANGED <<cond, is_ready, msgs>>

\* @at everypathapp/pump.py: self.ready = True within Pump.{fn}
Dispatch(t) == /\ pc[t] = "dispatch"
               /\ is_ready' = TRUE
               /\ pc' = [pc EXCEPT ![t] = "notify"]
               /\ UNCHANGED <<recvlock, cond, msgs>>

\* @at everypathapp/pump.py: self._event.notify_all() within Pump.{fn}
Notify(t) == /\ pc[t] = "notify"
             /\ cond' = [u \in Thr |-> IF cond[u] = "waiting" THEN "notified" ELSE cond[u]]
             /\ pc' = [pc EXCEPT ![t] = Top(t)]
             /\ UNCHANGED <<recvlock, is_ready, msgs>>

\* @saturation
Done == /\ pc[W] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Thr : Check(t) \/ Loop(t) \/ Enter(t) \/ Wake(t) \/ Poll(t)
                          \/ Release(t) \/ Dispatch(t) \/ Notify(t)
        \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ recvlock \in {{0}} \cup Thr /\ is_ready \in BOOLEAN /\ msgs \in 0..Replies
          /\ cond \in [Thr -> {{"idle", "waiting", "notified"}}]
          /\ pc \in [Thr -> {{"check", "loop", "enter", "wake", "poll", "release", "dispatch", "notify", "done"}}]
====
'''

SERVE_CFG = "SPECIFICATION Spec\nCONSTANT Threads = 2\nCONSTANT Replies = 1\nINVARIANT TypeOK\nCHECK_DEADLOCK TRUE\n"


def close_spec(name: str) -> str:
    c = CLOSE_CASES[name]
    text = CLOSE_SPEC.format(name=name, fn=c["fn"], enter=c["enter"], guard=c["guard"])
    if "fn_enter" in c:                     # Enter sits on the call in close(); its region runs into cleanup()
        text = text.replace(f"{c['enter']} within Conn.{c['fn']}", f"{c['enter']} within Conn.{c['fn_enter']}")
    return text


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("round7") / "r7"
    pkg = root / "everypathapp"
    (pkg / ".deixon").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "conn.py").write_text(CONN)
    (pkg / "pump.py").write_text(PUMP)
    d = pkg / ".deixon"
    for name in CLOSE_CASES:
        (d / f"{name}.tla").write_text(close_spec(name))
        (d / f"{name}_forced.cfg").write_text("SPECIFICATION Spec\nCONSTANT Forced = TRUE\nINVARIANT TypeOK\nINVARIANT DiscOnce\n")
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nCONSTANT Forced = FALSE\nINVARIANT TypeOK\nINVARIANT DiscOnce\n")
    for name, fn in (("Serve", "serve"), ("ServeHeld", "serve_held")):
        (d / f"{name}.tla").write_text(SERVE_SPEC.format(name=name, fn=fn))
        (d / f"{name}.cfg").write_text(SERVE_CFG)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name, runtime="cpython-gil", run_cfg=None):
    d = app / "everypathapp" / ".deixon"
    run_cfg = run_cfg or f"{name}.cfg"
    if (name, run_cfg) not in _RUNS:
        _, run, _ = check_module_spec(index, ("everypathapp",), d / f"{name}.tla", d / run_cfg, None, falsify=False)
        assert run.outcome in ("invariant", "deadlock"), (name, run.outcome, run.message[:300])
        _RUNS[(name, run_cfg)] = run
    return confirm_counterexample(index, _RUNS[(name, run_cfg)], d / f"{name}.tla", d / f"{name}.cfg",
                                  runtime=runtime, facts=facts)


def checks(conf, kind):
    return [c for p in conf.preemptions for c in p.checks if c.kind == kind]


def gil_blocked(conf):
    """The switch checks whose window the GIL cannot switch in (before the every-way gate)."""
    return [c for c in checks(conf, "switch") if c.detail.get("switch") is False]


# ----------------------------------------------------------------------------- a pause the failure does not need

def test_the_forced_trace_pauses_where_the_gil_cannot_switch(app, index, facts):
    """The premise: both cases' traces pause thread b between Enter and Mark, a window with no switch point, and the
    finding-level logic would refute it: a check of closed, and its use, with no switch point between."""
    for name in CLOSE_CASES:
        c = confirm(app, index, facts, name, run_cfg=f"{name}_forced.cfg")
        assert [x[1] for x in c.schedule].count("enter") == 2
        blocked = gil_blocked(c)
        assert blocked, (name, [x.reason for x in checks(c, "switch")])
        assert any("pause_needed" in x.detail for x in blocked), name


def test_a_pause_the_failure_does_not_need_does_not_refute(app, index, facts):
    """The GIL cannot switch between the moot test and the store, but both threads
    clean up anyway, so the failure happens on another schedule: uncertain on the GIL, never refuted."""
    c = confirm(app, index, facts, "Moot", runtime="cpython-gil", run_cfg="Moot_forced.cfg")
    assert c.verdict != "refuted", c.reasons
    blocked = gil_blocked(c)
    assert blocked
    for sw in blocked:
        assert sw.status == "uncertain" and sw.detail["pause_needed"] is False, sw.reason
        assert sw.detail["would_refute"] == "refuted"
        assert "does not need this pause" in sw.reason and "TLC still reaches a violation of DiscOnce" in sw.reason
    u = confirm(app, index, facts, "Moot", runtime="unknown", run_cfg="Moot_forced.cfg")
    assert u.by_runtime["cpython-gil"] != "refuted", u.by_runtime


def test_control_a_pause_the_failure_needs_still_refutes(app, index, facts):
    """A real check-then-set (`if self.closed: return; self.closed = True`) needs the pause the GIL
    forbids: with it ruled out TLC finds no double cleanup. Still refuted on the GIL, and it says why."""
    c = confirm(app, index, facts, "Real", runtime="cpython-gil", run_cfg="Real_forced.cfg")
    assert c.verdict == "refuted", c.reasons
    sw = [x for x in gil_blocked(c) if x.status == "refuted"]
    assert sw and sw[0].detail["pause_needed"] is True
    assert "TLC finds no violation of DiscOnce" in sw[0].reason
    free = confirm(app, index, facts, "Real", runtime="cpython-free-threaded", run_cfg="Real_forced.cfg")
    assert free.verdict != "refuted"


def test_each_runtime_keeps_its_reasons(app, index, facts):
    """by_runtime said only "refuted": the record now keeps, per runtime, the checks behind the verdict, each naming
    its pause."""
    u = confirm(app, index, facts, "Real", runtime="unknown", run_cfg="Real_forced.cfg")
    assert u.by_runtime == {"cpython-gil": "refuted", "cpython-free-threaded": "confirmed"}, u.by_runtime
    r = u.by_runtime_reasons
    assert set(r) == {"unknown", "cpython-gil", "cpython-free-threaded"}
    assert r["cpython-free-threaded"] == []
    assert r["cpython-gil"] and all(x.startswith("switch refuted: thread ") for x in r["cpython-gil"]), r
    assert any("paused after enter" in x and "TLC finds no violation" in x for x in r["cpython-gil"])
    assert "by_runtime_reasons" in u.to_dict()
    m = confirm(app, index, facts, "Moot", runtime="unknown", run_cfg="Moot_forced.cfg")
    assert any("does not need this pause" in x for x in m.by_runtime_reasons["cpython-gil"])


# ----------------------------------------------------------------------------- locks held on every path

def test_a_lock_released_on_a_branch_does_not_refute(app, index, facts):
    """Thread 1 took the acquire-success branch and left `with self._event`, but the locks check
    read lines 'acquire .. wait' as held. Not held on every path: uncertain, naming the release.

    Also on 3.12, whose `with` exception handler ends in a JUMP_BACKWARD: the switch window must not run through it
    (exception edges are not normal flow), or the pause seems to end after the release and the check sees no lock."""
    for rt in ("cpython-gil", "cpython-free-threaded"):
        c = confirm(app, index, facts, "Serve", runtime=rt)
        lk = checks(c, "locks")
        assert not [x for x in lk if x.status == "refuted"], [x.reason for x in lk]
        unsure = [x for x in lk if x.status == "uncertain" and "released" in x.detail]
        assert unsure, [x.reason for x in lk]
        assert "leaving the `with` block opened at line" in unsure[0].reason
        assert "not on every path" in unsure[0].reason
        assert c.verdict != "refuted"


def test_control_a_lock_held_on_every_path_still_refutes(app, index, facts):
    """The same trace over code that stays inside the `with` on both branches: the lock is held on every path, so the
    thread that needs it would block: refuted, as before."""
    c = confirm(app, index, facts, "ServeHeld", runtime="cpython-gil")
    lk = [x for x in checks(c, "locks") if x.status == "refuted"]
    assert lk and "would block on everypathapp.pump.Pump._event" in lk[0].reason, [x.reason for x in checks(c, "locks")]
    assert c.verdict == "refuted"


def test_the_path_query_names_the_release(facts):
    eng = facts._engine
    lines = PUMP.splitlines()

    def at(fn, text):
        start = lines.index(f"    def {fn}(self):")
        return next(i for i, x in enumerate(lines, 1) if i > start and x.strip() == text)

    for fn, held_everywhere in (("serve", False), ("serve_held", True)):
        a = at(fn, "if not self._recvlock.acquire(False):")
        ends = (at(fn, "return self._event.wait()"), at(fn, "data = self.msgs.pop()"))
        held, why = eng.held_on_paths(f"everypathapp.pump.Pump.{fn}", a, ends)
        assert ("everypathapp.pump.Pump._event" in held) is held_everywhere, (fn, held, why)
        assert ("everypathapp.pump.Pump._event" in why) is not held_everywhere, (fn, why)


# ----------------------------------------------------------------------------- replay

def test_a_docstring_print_in_a_file_that_does_not_parse_is_not_python2_evidence(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "helpers.py").write_text('"""Helpers.\n\nExample::\n\n    print "hello"\n"""\n\nasync = None\n\n\n'
                                    'def f(x):\n    return x\n')
    index = build_index(tmp_path)
    assert _python2_evidence(SimpleNamespace(index=index)) is None
    # control: the same print statement as code is still evidence
    (pkg / "old.py").write_text('def g():\n    print "hello"\n')
    index = build_index(tmp_path)
    ev = _python2_evidence(SimpleNamespace(index=index))
    assert ev is not None and "pkg/old.py:2" in ev and "helpers.py" not in ev

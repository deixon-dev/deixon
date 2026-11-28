"""GIL negatives at finding level: a negative stands only when
the failure needs the pause that makes the trace unreachable, in the replay as in ``confirm``.

    1.   the replay's torn-state rule (``dxshim.gil._torn``) called a lost update "free-threaded only":
         thread 2 read ``last_print_n``, written just before the pause, but the lost update
         needs only an ``update()`` anywhere in ``__iter__``'s loop, whose back-edge is a switch point. The torn
         rule now asks for no switch point in the model's whole window of the pause, and every finding-level
         negative of the replay is re-checked by TLC with its pauses ruled out (``repro._gate_gil_on_need``).
    2.   ``del cls.monitor`` / ``cls.monitor = None``: the window is call-free, but the replay
         called it uncertain (the pause is after the thread's last scheduled step) and ``confirm`` confirmed it on
         the GIL (its tail rule moved the pause past the final label's own line). Both now give the GIL negative,
         and only through TLC's necessity test.

Also: ``confirm._pause_needed`` read an invariant broken by the very step its ACTION_CONSTRAINT forbids as "still
violated" (TLC checks invariants on such states; it only stops exploring there).

Replay cases run the deterministic scheduler and real TLC over a small module written here; the static case
runs ``confirm_counterexample`` over the same file as a package (never imported by confirm).
"""

import importlib.util
import sys
import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import _pause_needed, confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.repro import NEED_UNCHECKED, SHIMS, reproduce
from deixon_engine.tla.text import load_module

if str(SHIMS) not in sys.path:
    sys.path.insert(0, str(SHIMS))

from dxshim import gil as G  # noqa: E402
from dxshim.scheduler import DeterministicScheduler  # noqa: E402

GIL_ON = getattr(sys, "_is_gil_enabled", lambda: True)()
OPCODE_EVENTS = sys.implementation.name == "cpython" and (3, 13) <= sys.version_info[:2] <= (3, 14)
needs_gil_cpython = pytest.mark.skipif(not (GIL_ON and OPCODE_EVENTS),
                                       reason="the replay analysis is for GIL CPython 3.13/3.14 (opcode events)")


@pytest.fixture(autouse=True)
def _replay_env(monkeypatch):
    # these tests exercise the replay machinery, the one path on which running code stays
    # allowed (everything else is static-only)
    monkeypatch.setenv("DEIXON_REPLAY", "1")

CODE = '''"""GIL-negative shapes (tests/test_neg_b485.py)."""


class Counter:
    """A progress bar's __iter__: a local copy of n, a loop, then end-of-loop stores; update() reads last first."""

    def __init__(self):
        self.n = 0
        self.last = 0

    def iterate(self, items):
        n = self.n                                    # @step iread
        for _ in range(items):
            n += 1
        self.last = n
        self.n = n                                    # @step iwrite

    def update(self):
        if self.last >= 0:                            # @step upd
            self.n += 1


class Lock:
    """Control: a lock release, held = False then node = None, with acquire() between them."""

    def __init__(self):
        self.held = True
        self.node = "a"

    def release(self):
        self.held = False                             # @step rel
        self.node = None                              # @step relnode

    def acquire(self):
        if not self.held:                             # @step acq
            self.node = "b"
            self.held = True


class Mon:
    """A progress bar's _decr_instances: del, then reassign; peek() reads it in between and raises AttributeError."""

    def __init__(self):
        self.monitor = object()

    def stop(self):
        del self.monitor                              # @step kdel
        self.monitor = None                           # @step knone

    def peek(self):
        return self.monitor is None                   # @step mcheck
'''

COUNTER = r'''---- MODULE Counter ----
EXTENDS Naturals
VARIABLES
    \* @code gilnegapp.cases.Counter.n
    n,
    \* @ghost
    local,
    pc
vars == <<n, local, pc>>
Init == n = 0 /\ local = 0 /\ pc = <<"iread", "upd">>
\* @at gilnegapp/cases.py: n = self.n within Counter.iterate
Iread(t) == t = 1 /\ pc[t] = "iread" /\ local' = n /\ pc' = [pc EXCEPT ![t] = "iwrite"] /\ UNCHANGED n
\* @at gilnegapp/cases.py: self.n = n within Counter.iterate
Iwrite(t) == t = 1 /\ pc[t] = "iwrite" /\ n' = local + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED local
\* @at gilnegapp/cases.py: if self.last >= 0: within Counter.update
Upd(t) == t = 2 /\ pc[t] = "upd" /\ n' = n + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED local
Next == \E t \in 1..2 : Iread(t) \/ Iwrite(t) \/ Upd(t)
Spec == Init /\ [][Next]_vars
NoLostIncrement == (\A t \in 1..2 : pc[t] = "done") => n = 2
====
'''

LOCK = r'''---- MODULE {name} ----
EXTENDS Naturals
VARIABLES held, node, pc
vars == <<held, node, pc>>
Init == held = TRUE /\ node = "a" /\ pc = <<"rel", "acq">>
Rel(t) == t = 1 /\ pc[t] = "rel" /\ held' = FALSE /\ pc' = [pc EXCEPT ![t] = "relnode"] /\ UNCHANGED node
Relnode(t) == t = 1 /\ pc[t] = "relnode" /\ node' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED held
Acq(t) == /\ t = 2 /\ pc[t] = "acq" /\ pc' = [pc EXCEPT ![t] = "done"]
          /\ IF ~held THEN held' = TRUE /\ node' = "b" ELSE UNCHANGED <<held, node>>
Next == \E t \in 1..2 : Rel(t) \/ Relnode(t) \/ Acq(t)
Spec == Init /\ [][Next]_vars
NoOrphan == (\A t \in 1..2 : pc[t] = "done") => {body}
====
'''
# the failure needs thread 1 paused between its two stores (held with no node); the loose one is broken by a serial
# order too (node gone at the end, whoever held it), so it does not need that pause
LOCK_TIGHT = LOCK.format(name="Lock", body='~(held /\\ node = "none")')
LOCK_LOOSE = LOCK.format(name="Lock", body='node # "none"')

MON = r'''---- MODULE Mon ----
EXTENDS Naturals
VARIABLES
    \* @code gilnegapp.cases.Mon.monitor
    mon,
    \* @ghost
    err,
    pc
vars == <<mon, err, pc>>
Init == mon = "obj" /\ err = FALSE /\ pc = <<"kdel", "mcheck">>
\* @at gilnegapp/cases.py: del self.monitor within Mon.stop
Kdel(t) == t = 1 /\ pc[t] = "kdel" /\ mon' = "gone" /\ pc' = [pc EXCEPT ![t] = "knone"] /\ UNCHANGED err
\* @at gilnegapp/cases.py: self.monitor = None within Mon.stop
Knone(t) == t = 1 /\ pc[t] = "knone" /\ mon' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED err
\* @at gilnegapp/cases.py: return self.monitor is None within Mon.peek
Mcheck(t) == t = 2 /\ pc[t] = "mcheck" /\ err' = (mon = "gone") /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED mon
Next == \E t \in 1..2 : Kdel(t) \/ Knone(t) \/ Mcheck(t)
Spec == Init /\ [][Next]_vars
NoAttrError == ~err
TypeOK == mon \in {"obj", "gone", "none"} /\ err \in BOOLEAN /\ pc \in [1..2 -> {"kdel", "knone", "mcheck", "done"}]
====
'''

# a check, an add and a clear per stopper: the double count is broken by the second add,
# a step the necessity test's constraint forbids while the first stopper sits at "clear"
STOPS = r'''---- MODULE Stops ----
EXTENDS Naturals
VARIABLES run, started, pc
vars == <<run, started, pc>>
Init == run = 0 /\ started = TRUE /\ pc = <<"check", "check">>
Check(t) == pc[t] = "check" /\ pc' = [pc EXCEPT ![t] = IF started THEN "add" ELSE "done"] /\ UNCHANGED <<run, started>>
Add(t) == /\ pc[t] = "add" /\ UNCHANGED started
          /\ IF started THEN run' = run + 1 /\ pc' = [pc EXCEPT ![t] = "clear"]
                         ELSE run' = run /\ pc' = [pc EXCEPT ![t] = "done"]
Clear(t) == pc[t] = "clear" /\ started' = FALSE /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED run
Next == \E t \in 1..2 : Check(t) \/ Add(t) \/ Clear(t)
Spec == Init /\ [][Next]_vars
RunOnce == run <= 1
====
'''

HARNESS = '''"""Harness for tests/test_neg_b485.py: {doc}"""
import importlib.util
from dxshim.scheduler import locate

_spec = importlib.util.spec_from_file_location("r8cases", {path!r})
cases = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cases)


def setup(copies):
    return {{"obj": cases.{cls}()}}


def workers(ctx, threads):
    o = ctx["obj"]
    return {{"1": {w1}, "2": {w2}}}


def points():
    return {{locate(cases, "# @step " + s): s for s in {steps!r}}}


def check(ctx, results):
    o = ctx["obj"]
    for t, r in results.items():
        if isinstance(r, BaseException):
            return f"thread {{t}} raised {{type(r).__name__}}: {{r}}"
    return {check}
'''

HARNESSES = {
    "counter": dict(doc="Counter", cls="Counter", w1="lambda: o.iterate(1)", w2="o.update",
                    steps=["iread", "iwrite", "upd"], check='None if o.n == 2 else f"n = {o.n}: an increment was lost"'),
    "lock": dict(doc="Lock", cls="Lock", w1="o.release", w2="o.acquire", steps=["rel", "relnode", "acq"],
                 check='"orphan: held with no node" if o.held and o.node is None else None'),
    "mon": dict(doc="Mon", cls="Mon", w1="o.stop", w2="o.peek", steps=["kdel", "knone", "mcheck"], check="None"),
}

SPECS = {
    "Counter": (COUNTER, "SPECIFICATION Spec\nINVARIANT NoLostIncrement\n"),
    "Lock": (LOCK_TIGHT, "SPECIFICATION Spec\nINVARIANT NoOrphan\n"),
    "Mon": (MON, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoAttrError\n"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("round8") / "r8"
    pkg = root / "gilnegapp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, (spec, cfg) in SPECS.items():
        (d / f"{name}.tla").write_text(spec)
        (d / f"{name}.cfg").write_text(cfg)
    for name, h in HARNESSES.items():
        (d / f"harness_{name}.py").write_text(HARNESS.format(path=str(pkg / "cases.py"), **h))
    return root


@pytest.fixture(scope="module")
def shape(app):
    spec = importlib.util.spec_from_file_location("r8shape", app / "gilnegapp" / "cases.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def spec_of(app, name):
    d = app / "gilnegapp" / ".deixon"
    return d / f"{name}.tla", d / f"{name}.cfg"


_RUNS: dict = {}


def tlc(app, name):
    if name not in _RUNS:
        spec, cfg = spec_of(app, name)
        run = run_tlc(spec, cfg, deadlock=False)
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    return _RUNS[name]


def repro(app, name, harness, *, with_spec=True):
    spec, cfg = spec_of(app, name)
    extra = {"spec": spec, "cfg": cfg, "library": []} if with_spec else {}
    rep = reproduce(tlc(app, name), app / "gilnegapp" / ".deixon" / f"harness_{harness}.py", root=app, copies=1,
                    subject=name, runs=3, **extra)
    assert rep.reproduced and rep.kind == "race", (rep.error, rep.label, rep.serial_orders)
    return rep


def pause(gil, thread, step):
    hits = [p for p in gil["pauses"] if p["thread"] == thread and p["step"] == step]
    assert hits, f"no forced pause of {thread} at {step}: {gil['pauses']}"
    return hits[-1]


def replay(workers, schedule):
    s = DeterministicScheduler(workers, record=True, raise_errors=False)
    results = s.run(schedule)
    return G.analyse(s.recorder), results


# ----------------------------------------------------------------------------- the torn-state rule

@needs_gil_cpython
def test_a_torn_state_with_a_back_edge_in_its_window_is_not_free_threaded_only(shape):
    """Thread 2 reads ``last``, which thread 1 stores just before its pause at ``self.n = n``, and no switch point lies
    between the two stores: the old torn rule said "free-threaded only". But the loop's back-edge lies between the
    copy ``n = self.n`` and those stores, in the same model window: an update() there loses the increment too."""
    c = shape.Counter()
    a, _ = replay({"1": lambda: c.iterate(3), "2": c.update}, [("1", "iread"), ("2", "upd"), ("1", "iwrite")])
    assert c.n == 3                                             # the lost update
    p = pause(a, "1", "iwrite")
    assert p["verdict"] == "unreachable", p                     # the trace's line-granular verdict, kept
    assert p["finding"] != "unreachable", p
    assert "switch point" in p["finding_reason"], p           # one in the check-to-use span, named
    assert a["trace_gil_reachable"] is False and a["gil_reachable"] is None


@needs_gil_cpython
def test_reproduce_the_lost_update_is_uncertain_not_free_threaded_only(app):
    rep = repro(app, "Counter", "counter")
    assert rep.gil_trace_reachable is False
    assert rep.gil_reachable is None, rep.gil
    assert "uncertain (GIL)" in rep.gil["note"]


@needs_gil_cpython
def test_control_a_torn_state_the_failure_needs_stays_free_threaded_only(app):
    """A lock orphan: acquire() between ``held = False`` and ``node = None``, a window with no switch point; TLC finds
    no orphan once that pause is ruled out, so the negative stands, and says why."""
    rep = repro(app, "Lock", "lock")
    assert rep.gil_reachable is False, rep.gil
    p = pause(rep.gil, "1", "relnode")
    assert p["finding"] == "unreachable" and p["pause_needed"] is True, p
    assert "the failure needs such a pause" in p["finding_reason"]
    assert rep.gil["pause_needed"]["needed"] is True


@needs_gil_cpython
def test_without_the_spec_the_negative_cannot_be_checked_and_is_uncertain(app):
    rep = repro(app, "Lock", "lock", with_spec=False)
    assert rep.gil_trace_reachable is False
    assert rep.gil_reachable is None, rep.gil
    p = pause(rep.gil, "1", "relnode")
    assert p["finding"] == "uncertain" and p["would_be"] == "unreachable" and p["pause_needed"] is None
    assert NEED_UNCHECKED in rep.gil["note"]


@needs_gil_cpython
def test_a_torn_negative_the_failure_does_not_need_is_uncertain(app, tmp_path):
    """The same replay, re-checked against a model whose orphan a serial order also produces: TLC still finds the
    violation with the pause ruled out, so the negative does not stand."""
    from deixon_engine.repro import _gate_gil_on_need
    from dxshim.scheduler import schedule_from_trace
    rep = repro(app, "Lock", "lock")                  # the analysis, as the tight model's trace replayed it
    gil = {**rep.gil, "pauses": [dict(p, finding_reason=p["finding_reason"].split("; and the failure")[0])
                                 if "finding_reason" in p else dict(p) for p in rep.gil["pauses"]],
           "gil_reachable": False}
    gil.pop("pause_needed")
    spec, cfg = tmp_path / "Lock.tla", tmp_path / "Lock.cfg"
    spec.write_text(LOCK_LOOSE)
    cfg.write_text("SPECIFICATION Spec\nINVARIANT NoOrphan\n")
    run = tlc(app, "Lock")
    full = schedule_from_trace(run.trace)
    h = importlib.util.spec_from_file_location("r8h", app / "gilnegapp" / ".deixon" / "harness_lock.py")
    hm = importlib.util.module_from_spec(h)
    h.loader.exec_module(hm)
    _gate_gil_on_need(gil, run, full, full, hm.points(), pc_var="pc", step_of=None, spec=spec, cfg=cfg,
                      deployment=None, library=[], root=app)
    assert gil["gil_reachable"] is None
    p = pause(gil, "1", "relnode")
    assert p["finding"] == "uncertain" and p["pause_needed"] is False, p
    assert "does not need this pause" in p["finding_reason"]


def test_pause_needed_ignores_a_violation_reached_by_the_forbidden_step(tmp_path):
    """Ruling out a stopper's pause at "clear" leaves no double count, but TLC still reports the state the forbidden
    step reaches: read as "still violated", it made a sound negative uncertain (StopStats_double)."""
    spec, cfg = tmp_path / "Stops.tla", tmp_path / "Stops.cfg"
    spec.write_text(STOPS)
    cfg.write_text("SPECIFICATION Spec\nINVARIANT RunOnce\n")
    run = run_tlc(spec, cfg, deadlock=False)
    assert (run.outcome, run.violated) == ("invariant", "RunOnce")
    res = _pause_needed(spec, cfg, run, load_module(spec), "pc", [("add", "clear")], None, library=[])
    assert res[0] == "needed", res


# ----------------------------------------------------------------------------- a pause after the last scheduled step

@needs_gil_cpython
def test_replay_a_torn_state_after_the_last_step_the_failure_needs_is_free_threaded_only(app):
    """``del self.monitor`` / ``self.monitor = None``, with peek() between: thread 1's pause at its final label is
    after its last scheduled step, which alone decides nothing; TLC shows the failure needs it, and the window holds
    no switch point: free-threaded only."""
    rep = repro(app, "Mon", "mon")
    assert rep.gil_reachable is False, rep.gil
    p = pause(rep.gil, "1", "knone")
    assert p["finding"] == "unreachable" and p["pause_needed"] is True, p
    assert "the failure needs it" in p["finding_reason"]
    assert "note" not in rep.gil


@needs_gil_cpython
def test_replay_without_the_spec_a_torn_state_after_the_last_step_stays_uncertain(app):
    rep = repro(app, "Mon", "mon", with_spec=False)
    assert rep.gil_reachable is None
    assert pause(rep.gil, "1", "knone")["finding"] != "unreachable"


def test_confirm_a_final_label_whose_line_conflicts_is_not_moved_past(app):
    """The final label ``knone`` names a located action the thread has not run; its line writes what peek() reads.
    The pause must end before it: no switch point from the delete to the store, a torn state, and TLC shows the
    failure needs the pause. The tail rule used to move the pause past that line and confirm it."""
    index = build_index(app)
    spec, cfg = spec_of(app, "Mon")
    _, run, _ = check_module_spec(index, ("gilnegapp",), spec, cfg, None, falsify=False)
    assert run.outcome == "invariant"
    c = confirm_counterexample(index, run, spec, cfg, runtime="cpython-gil", facts=concurrency_facts(index))
    sw = [x for p in c.preemptions if p.thread == "1" and p.step == "kdel" for x in p.checks if x.kind == "switch"]
    assert sw and sw[0].status in ("refuted", "depends"), [x.reason for x in sw]
    assert sw[0].detail.get("finding_gil") == "refuted" and sw[0].detail.get("pause_needed") is True, sw[0].reason
    assert "state between its two effects" in sw[0].reason
    free = confirm_counterexample(index, run, spec, cfg, runtime="cpython-free-threaded", facts=concurrency_facts(index))
    assert free.verdict != "refuted"


# ----------------------------------------------------------------------------- the MCP tool passes the spec

@needs_gil_cpython
def test_the_reproduce_tool_passes_the_spec_so_a_needed_negative_stays_free_threaded_only(app, tmp_path):
    """Without the spec, the replay cannot test whether the failure needs its GIL-unreachable pause and every
    negative becomes None; reproduce_counterexample must pass it, so the needed torn state still reads False."""
    from deixon_engine.mcp.server import build_server
    root = tmp_path / "srv"
    shutil.copytree(app, root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "negative tests run outside a run")
    policy = Path(__file__).parent / "fixtures" / "defects_compose" / "counterapp" / ".deixon" / "policy.yaml"
    (root / ".deixon").mkdir(exist_ok=True)
    shutil.copyfile(policy, root / ".deixon" / "policy.yaml")
    d = root / "gilnegapp" / ".deixon"
    tool = build_server(prerequisite_problems=[])._tool_manager._tools["reproduce_counterexample"].fn
    out = tool(root=str(root), bundle="gilnegapp", module=str(d / "Lock.tla"), cfg=str(d / "Lock.cfg"),
               harness=str(d / "harness_lock.py"))
    assert "refused" not in out, out
    rep = out["reproduction"]
    assert rep["gil_reachable"] is False, rep.get("gil")
    assert rep["gil"]["pause_needed"]["needed"] is True

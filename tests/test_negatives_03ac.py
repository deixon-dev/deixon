"""Wrong-direction negatives: a
finding-level negative must hold for every way the failure can occur, not only for the trace TLC printed.

    1.   ``confirm``: "both run only on <context>, a single thread: one thread cannot interrupt itself" refuted
         races between ``WorkerThread`` s, which ``ThreadPool.start()`` starts in a loop. A context is one
         thread only when it is provably started once (or once per object, for the object's own methods)
    2.   ``confirm`` (cpython-gil refuted) and ``reproduce`` (``gil_reachable: false``, "free-threaded only") judged
         the trace's whole-line window; the real failure switches inside a line, after ``time.time()`` returns,
         between a check and a use. The finding is negative only when the paused thread's check-to-use span has
         no switch point at instruction level (or the counterexample's own steps observe a torn state no GIL
         schedule exposes); otherwise uncertain (GIL), with the switch point named and the trace's verdict kept

Static cases run real TLC over a small package written here (never imported: confirm.py reads it with ast and
dis). Replay cases run the deterministic scheduler over a shape module written here, as
tests/test_gil_reachability.py does.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.repro import SHIMS

if str(SHIMS) not in sys.path:
    sys.path.insert(0, str(SHIMS))

from dxshim import gil as G  # noqa: E402
from dxshim.scheduler import DeterministicScheduler  # noqa: E402

GIL_ON = getattr(sys, "_is_gil_enabled", lambda: True)()
OPCODE_EVENTS = sys.implementation.name == "cpython" and (3, 12) <= sys.version_info[:2] <= (3, 14)
needs_gil_cpython = pytest.mark.skipif(not (GIL_ON and OPCODE_EVENTS),
                                       reason="the replay analysis is for GIL CPython 3.12-3.14 (opcode events)")

# ----------------------------------------------------------------------------- the static package

CODE = '''"""Wrong-direction confirmation cases (tests/test_negatives_03ac.py). Never imported or run by the tests."""

import threading
import time


def note(value):
    return value


class Worker(threading.Thread):
    """A Thread subclass the pool constructs and starts inside a loop: one start site, many threads."""

    def __init__(self, pool):
        super().__init__()
        self.pool = pool

    def run(self):
        v = self.pool.count
        note(v)
        self.pool.count = v + 1


class Pool:
    def __init__(self):
        self.count = 0
        self._threads = []

    def start(self, n):
        for _ in range(n):
            w = Worker(self)
            self._threads.append(w)
            w.start()


class Single:
    """Control: one thread per object, started in __init__, working on the object's own state."""

    def __init__(self):
        self.val = 0
        self._worker = threading.Thread(target=self._loop)

    def begin(self):
        self._worker.start()

    def _loop(self):
        self._incr()

    def _incr(self):
        v = self.val
        note(v)
        self.val = v + 1


class Server:
    """A server's stop(): the check, then a C call inside the use's line, then the use."""

    def __init__(self):
        self._start_time = time.time()
        self._run_time = 0
        self.ready = True

    def stop(self):
        if self._start_time is not None:
            self._run_time += time.time() - self._start_time
        self._start_time = None

    def guarded(self):
        if not self.ready:
            return
        self.ready = False
'''

LOST_UPDATE = r'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code {tag}
    val,
    \* @ghost
    tmp,
    \* per-thread program counter
    pc

Threads == {{"a", "b"}}

vars == <<val, tmp, pc>>

Init == /\ val = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> "r"]

\* @at everywayapp/cases.py: {read} within {fn}
R(t) == /\ pc[t] = "r"
        /\ tmp' = [tmp EXCEPT ![t] = val]
        /\ pc' = [pc EXCEPT ![t] = "w"]
        /\ UNCHANGED val

\* @at everywayapp/cases.py: {write} within {fn}
W(t) == /\ pc[t] = "w"
        /\ val' = tmp[t] + 1
        /\ pc' = [pc EXCEPT ![t] = "done"]
        /\ UNCHANGED tmp

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in Threads : R(t) \/ W(t)) \/ Done

Spec == Init /\ [][Next]_vars

NoLostUpdate == (\A t \in Threads : pc[t] = "done") => val = 2
=============================================================================
'''

# Two stop() calls (ServerLifecycle_TwoStopsCrash): b checks only once a has added, so TLC's one
# counterexample pauses a between its add and its clear, a window with no switch point; the real failure switches
# inside b's add line, after time.time() returns
TWO_STOPS = r'''---------------------------- MODULE TwoStops ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code everywayapp.cases.Server._start_time
    start,
    \* @code everywayapp.cases.Server._run_time
    run,
    \* @ghost
    crashed,
    \* per-thread program counter
    pc

Threads == {"a", "b"}

vars == <<start, run, crashed, pc>>

Init == /\ start = 1
        /\ run = 0
        /\ crashed = FALSE
        /\ pc = [t \in Threads |-> "check"]

\* @at everywayapp/cases.py: if self._start_time is not None: within Server.stop
Check(t) == /\ pc[t] = "check"
            /\ t = "b" => pc["a"] \notin {"check", "add"}
            /\ pc' = [pc EXCEPT ![t] = IF start = 1 THEN "add" ELSE "clear"]
            /\ UNCHANGED <<start, run, crashed>>

\* @at everywayapp/cases.py: self._run_time += time.time() - self._start_time within Server.stop
Add(t) == /\ pc[t] = "add"
          /\ IF start = 1
                THEN /\ run' = IF run < 2 THEN run + 1 ELSE 2
                     /\ pc' = [pc EXCEPT ![t] = "clear"]
                     /\ UNCHANGED crashed
                ELSE /\ crashed' = TRUE
                     /\ pc' = [pc EXCEPT ![t] = "done"]
                     /\ UNCHANGED run
          /\ UNCHANGED start

\* @at everywayapp/cases.py: self._start_time = None within Server.stop
Clear(t) == /\ pc[t] = "clear"
            /\ start' = 0
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED <<run, crashed>>

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in Threads : Check(t) \/ Add(t) \/ Clear(t)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ start \in 0..1 /\ run \in 0..2 /\ crashed \in BOOLEAN
          /\ pc \in [Threads -> {"check", "add", "clear", "done"}]

NoStopCrash == ~crashed
=============================================================================
'''

# the positive control: `if not self.ready: return` then `self.ready = False`, a call-free check-to-use span
GUARD = r'''---------------------------- MODULE Guard ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code everywayapp.cases.Server.ready
    ready,
    \* @ghost
    passed,
    \* per-thread program counter
    pc

Threads == {"a", "b"}

vars == <<ready, passed, pc>>

Init == /\ ready = TRUE
        /\ passed = 0
        /\ pc = [t \in Threads |-> "gcheck"]

\* @at everywayapp/cases.py: if not self.ready: within Server.guarded
GCheck(t) == /\ pc[t] = "gcheck"
             /\ pc' = [pc EXCEPT ![t] = IF ready THEN "gset" ELSE "done"]
             /\ UNCHANGED <<ready, passed>>

\* @at everywayapp/cases.py: self.ready = False within Server.guarded
GSet(t) == /\ pc[t] = "gset"
           /\ ready' = FALSE
           /\ passed' = passed + 1
           /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in Threads : GCheck(t) \/ GSet(t)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ ready \in BOOLEAN /\ passed \in 0..2 /\ pc \in [Threads -> {"gcheck", "gset", "done"}]

OnePasses == passed <= 1
=============================================================================
'''

SPECS = {
    "LoopWorkers": (LOST_UPDATE.format(name="LoopWorkers", tag="everywayapp.cases.Pool.count", fn="Worker.run",
                                       read="v = self.pool.count", write="self.pool.count = v + 1"),
                    "SPECIFICATION Spec\nINVARIANT NoLostUpdate\n"),
    "OnePerObject": (LOST_UPDATE.format(name="OnePerObject", tag="everywayapp.cases.Single.val", fn="Single._incr",
                                        read="v = self.val", write="self.val = v + 1"),
                     "SPECIFICATION Spec\nINVARIANT NoLostUpdate\n"),
    "TwoStops": (TWO_STOPS, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoStopCrash\n"),
    "Guard": (GUARD, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT OnePasses\n"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("round6") / "r6"
    pkg = root / "everywayapp"
    (pkg / ".deixon").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, (spec, cfg) in SPECS.items():
        (pkg / ".deixon" / f"{name}.tla").write_text(spec)
        (pkg / ".deixon" / f"{name}.cfg").write_text(cfg)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name, runtime="cpython-gil"):
    d = app / "everywayapp" / ".deixon"
    if name not in _RUNS:
        _, run, _ = check_module_spec(index, ("everywayapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
        assert run.outcome == "invariant", (name, run.outcome)
        _RUNS[name] = run
    return confirm_counterexample(index, _RUNS[name], d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime,
                                  facts=facts)


def checks(conf, kind):
    return [c for p in conf.preemptions for c in p.checks if c.kind == kind]


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Guard")
    assert "everywayapp" not in sys.modules and not any(m.startswith("everywayapp.") for m in sys.modules)


# ----------------------------------------------------------------------------- one context, many threads

def test_a_thread_class_started_in_a_loop_is_many_threads_not_refuted(app, index, facts):
    """Both steps run only on thread:Worker.run, and Pool.start() constructs (starts) its Workers in a loop: one
    start site, many threads, which can interrupt each other (such races used to be refuted here)."""
    for rt in ("cpython-gil", "cpython-free-threaded"):
        c = confirm(app, index, facts, "LoopWorkers", runtime=rt)
        ctx = [x for x in checks(c, "contexts") if "Worker.run" in x.reason]
        assert ctx, [x.reason for x in checks(c, "contexts")]
        assert all(x.status == "uncertain" for x in ctx), [x.reason for x in ctx]
        assert any("inside a loop" in x.reason for x in ctx), [x.reason for x in ctx]
        assert not any("cannot interrupt itself" in r for r in c.reasons), c.reasons
        assert c.verdict != "refuted", c.reasons


def test_control_one_thread_per_object_still_refutes(app, index, facts):
    """Single.__init__ starts one thread for the object's own _loop, not in a loop: two of these threads work on
    two objects, so the counterexample's one object has one thread, which cannot interrupt itself."""
    c = confirm(app, index, facts, "OnePerObject", runtime="cpython-free-threaded")
    ctx = [x for x in checks(c, "contexts") if x.status == "refuted"]
    assert ctx and "one thread per everywayapp.cases.Single object" in ctx[0].reason, \
        [x.reason for x in checks(c, "contexts")]
    assert c.verdict == "refuted"


# ----------------------------------------------------------------------------- switch points inside a line, static

def test_confirm_a_line_granular_gil_window_is_uncertain_not_refuted(app, index, facts):
    """TLC's trace pauses a between `self._run_time += ...` and `self._start_time = None`: no switch point there,
    so THIS interleaving needs free-threading. But b's check of _start_time and its use, after time.time()
    returns inside its add line, hold a switch point: another schedule fails under the GIL."""
    c = confirm(app, index, facts, "TwoStops", runtime="cpython-gil")
    assert c.verdict != "refuted", c.reasons
    sw = [x for x in checks(c, "switch") if x.detail.get("trace_gil") == "unreachable"]
    assert sw, [x.reason for x in checks(c, "switch")]
    assert all(x.status == "uncertain" and x.detail.get("finding_gil") == "uncertain" for x in sw)
    why = sw[0].reason
    assert "uncertain (GIL)" in why
    assert "this counterexample's interleaving needs a thread switch where CPython with the GIL cannot" in why
    assert "time.time" in why and "Server._start_time" in why
    unk = confirm(app, index, facts, "TwoStops", runtime="unknown")
    assert unk.by_runtime.get("cpython-gil") != "refuted", unk.by_runtime


def test_confirm_control_a_call_free_check_to_use_span_still_refutes(app, index, facts):
    """`if not self.ready: return` / `self.ready = False`: the thread's check of ready and its use hold no
    switch point at instruction level, so the double pass is free-threaded only, for the finding too."""
    c = confirm(app, index, facts, "Guard", runtime="cpython-gil")
    assert c.verdict == "refuted", c.reasons
    ref = [x for x in checks(c, "switch") if x.status == "refuted"]
    assert ref and ref[0].detail.get("finding_gil") == "refuted"
    assert "check-to-use span" in ref[0].reason and "Server.ready" in ref[0].reason
    assert "real only on free-threaded Python" in ref[0].reason
    free = confirm(app, index, facts, "Guard", runtime="cpython-free-threaded")
    assert free.verdict != "refuted"


# ----------------------------------------------------------------------------- switch points inside a line, replay

SHAPE = '''import time


class Server:
    def __init__(self):
        self._start_time = 100.0
        self._run_time = 0
        self.ready = True

    def stop(self):
        if self._start_time is not None:                          # @step check
            self._run_time += time.time() - self._start_time      # @step add
        self._start_time = None                                   # @step clear

    def clear_stats(self):
        self._start_time = None                                   # @step clearstart
        self._run_time = 0                                        # @step clearrun

    def guarded(self):
        if not self.ready:                                        # @step gcheck
            return
        self.ready = False                                        # @step gset
        self._run_time += 1


class Lock:
    def __init__(self):
        self.held = True
        self.node = "a"

    def release(self):
        self.held = False                                         # @step rel
        self.node = None                                          # @step relnode

    def acquire(self):
        if not self.held:                                         # @step acq
            self.node = "b"
            self.held = True
'''


@pytest.fixture(scope="module")
def shape(tmp_path_factory):
    path = tmp_path_factory.mktemp("round6shape") / "r6shape.py"
    path.write_text(SHAPE)
    spec = importlib.util.spec_from_file_location("r6shape", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def replay(workers, schedule):
    s = DeterministicScheduler(workers, record=True, raise_errors=False)
    results = s.run(schedule)
    return G.analyse(s.recorder), results


def pause(analysis, thread, step):
    hits = [p for p in analysis["pauses"] if p["thread"] == thread and p["step"] == step]
    assert hits, f"no forced pause of {thread} at {step}: {analysis['pauses']}"
    return hits[-1]


@needs_gil_cpython
def test_replay_a_pause_at_a_line_boundary_is_not_free_threaded_only_for_the_finding(shape):
    """stop() is parked before its add line while clear_stats() runs whole. At that line boundary
    the GIL cannot switch (stop then reads _run_time, which clear_stats wrote): the trace is unreachable. But
    stop's check of _start_time and its use hold a switch point, after time.time() returns: GIL-reachable."""
    srv = shape.Server()
    a, results = replay({"S": srv.stop, "C": srv.clear_stats},
                        [("S", "check"), ("C", "clearstart"), ("C", "clearrun"), ("S", "add")])
    assert isinstance(results["S"], TypeError)                  # the failure: time.time() - None
    p = pause(a, "S", "add")
    assert p["verdict"] == "unreachable", p                    # the trace's verdict, kept
    assert p["finding"] == "reachable", p
    assert "time.time" in p["finding_reason"] and "'_start_time'" in p["finding_reason"]
    assert a["trace_gil_reachable"] is False
    assert a["gil_reachable"] is None                           # uncertain (GIL), not "free-threaded only"
    assert "uncertain (GIL)" in a["note"] and "time.time" in a["note"]


@needs_gil_cpython
def test_replay_a_pause_after_the_last_scheduled_step_proves_nothing(shape):
    """clear_stats() parked after its last scheduled step, between its two stores, while stop() fails: the pause is
    past the counterexample, and clear_stats reads nothing it then uses. Uncertain (GIL),
    naming stop's own check-to-use switch point."""
    srv = shape.Server()
    a, results = replay({"S": srv.stop, "C": srv.clear_stats}, [("S", "check"), ("C", "clearstart"), ("S", "add")])
    assert isinstance(results["S"], TypeError)
    p = pause(a, "C", "clearrun")
    assert p["verdict"] == "unreachable", p
    assert p["finding"] == "uncertain", p
    assert "time.time" in p["finding_reason"]
    assert a["trace_gil_reachable"] is False and a["gil_reachable"] is None


@needs_gil_cpython
def test_replay_control_a_call_free_check_to_use_span_stays_free_threaded_only(shape):
    """Two guarded() calls both pass `if not self.ready` (a race that unforced trials almost never hit).
    The check of ready and its use hold no switch point: free-threaded only, for the finding too."""
    srv = shape.Server()
    a, _ = replay({"A": srv.guarded, "B": srv.guarded}, [("A", "gcheck"), ("B", "gcheck"), ("A", "gset"),
                                                          ("B", "gset")])
    assert srv._run_time == 2                                   # both passed the guard
    p = pause(a, "B", "gset")
    assert p["verdict"] == "unreachable" and p["finding"] == "unreachable", p
    assert "'ready'" in p["finding_reason"] and "no switch point anywhere" in p["finding_reason"]
    assert a["gil_reachable"] is False


@needs_gil_cpython
def test_replay_reproduction_label_keeps_the_trace_verdict_as_information(shape, tmp_path):
    """The reproduction carries both: ``gil_trace_reachable`` False (this interleaving needs free-threading) and
    ``gil_reachable`` None (the finding is uncertain (GIL)), and a finding records the note."""
    from deixon_engine.repro import FindingLog, Reproduction
    srv = shape.Server()
    a, _ = replay({"S": srv.stop, "C": srv.clear_stats},
                  [("S", "check"), ("C", "clearstart"), ("C", "clearrun"), ("S", "add")])
    rep = Reproduction("r6", "Stop", "NoStopCrash", [("S", "check")], 1, 1, ["x"], None, True, gil=a,
                       gil_reachable=a["gil_reachable"], gil_trace_reachable=a["trace_gil_reachable"], kind="race")
    assert rep.gil_reachable is None and rep.gil_trace_reachable is False
    log = FindingLog(tmp_path)
    log.record_reproduction(rep)
    rec = log.report(title="stop raises", status="model-level finding", subject="Stop", property="NoStopCrash",
                     catalogue="atomicity", reproduction_id="r6")
    assert rec["gil_reachable"] is None and "uncertain (GIL)" in rec["gil_note"], rec


@needs_gil_cpython
def test_replay_a_torn_state_inside_the_counterexample_stays_free_threaded_only(shape):
    """A Lock release: ``held = False`` then ``node = None``, and acquire() runs between them (the
    schedule's own steps put it there). It reads what release wrote, and no switch point lies between the two
    stores: no GIL schedule exposes that state, free-threaded only. The same pause after release's last
    scheduled step is past the counterexample: uncertain (GIL)."""
    lock = shape.Lock()
    a, _ = replay({"A": lock.release, "B": lock.acquire}, [("A", "rel"), ("B", "acq"), ("A", "relnode")])
    assert lock.held and lock.node is None                      # the orphan
    p = pause(a, "A", "relnode")
    assert p["verdict"] == "unreachable" and p["finding"] == "unreachable", p
    assert "state between A's two effects" in p["finding_reason"]
    assert a["gil_reachable"] is False
    lock = shape.Lock()
    a, _ = replay({"A": lock.release, "B": lock.acquire}, [("A", "rel"), ("B", "acq")])
    assert lock.held and lock.node is None
    p = pause(a, "A", "relnode")
    assert p["verdict"] == "unreachable" and p["finding"] == "uncertain", p
    assert a["gil_reachable"] is None

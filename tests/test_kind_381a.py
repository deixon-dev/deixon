"""Kind labels: a finding's kind must hold for every way the failure
can occur. Four static confirmations and one replay were labelled ``race`` although they fail in every order.

    static   ``FindingLog.report`` gave every confirmed multi-thread static confirmation the kind ``race``. The kind is
             now decided in the model (``confirm._whole_calls_kind``): TLC re-checks the spec with each thread running
             whole calls (no other thread moves while a thread inside a call can), and then with one thread alone
             Reached single-threaded: ``deterministic``; reached with whole calls but not alone: a
             scheduling ``race``. Clean: a race. Not decidable (no location, TLC error, a label that may or may not
             be a call boundary and decides the answer): ``undetermined``, with the reason, never a guessed race.
             (``ordering`` survives only for tasks of one event loop.)
    replay   a dead writer's ``complete()`` hangs holding Core.lock, and ``remove()`` hangs
             behind it. Two threads were left blocked, so the self-deadlock rule did not apply, no serial order ran,
             and the label said "no serial order of whole calls reproduces it". A thread blocked only behind the
             stuck one, taking no step of the counterexample, now runs after it in the serial orders
             (``repro._self_deadlocked``'s ``behind``).

The static cases run real TLC over small modules written here; one dead-writer and one lost-update case run
``confirm_counterexample`` end to end over a package (never imported by confirm).
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import _pcs, _whole_calls_kind, confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.repro import (FindingLog, FindingRefused, _orders_to_explore, _self_deadlocked,
                                    _stuck_orders)
from deixon_engine.tla.text import load_module

CODE = '''"""Kind shapes (tests/test_kind_381a.py)."""
import threading


class Handler:
    """A logger's dead writer: the writer takes the caller's item and dies; complete() waits for it for ever."""

    def __init__(self):
        self.items = []
        self.taken = None
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.writer, daemon=True)
        self.thread.start()

    def writer(self):
        self.taken = self.items[0]
        raise RuntimeError("sink failed")

    def complete(self, x):
        self.items = self.items + [x]
        self.done.wait()


class Counter:
    """A lost update: read, then write, inside one call."""

    def __init__(self):
        self.n = 0

    def incr(self):
        v = self.n
        self.n = v + 1
'''

DEAD_WRITER = r'''---- MODULE DeadWriter ----
EXTENDS Naturals, Sequences
VARIABLES
    \* @code kindapp.cases.Handler.items
    items,
    \* @code kindapp.cases.Handler.taken
    taken,
    \* @code kindapp.cases.Handler.done
    ev,
    pc
vars == <<items, taken, ev, pc>>
Thr == {"C", "W"}
Init == items = <<>> /\ taken = 0 /\ ev = FALSE /\ pc = [t \in Thr |-> IF t = "C" THEN "cput" ELSE "wtake"]
\* @at kindapp/cases.py: self.items = self.items + [x] within Handler.complete
Cput(t) == t = "C" /\ pc[t] = "cput" /\ items' = Append(items, 1) /\ pc' = [pc EXCEPT ![t] = "cwait"]
           /\ UNCHANGED <<taken, ev>>
\* @at kindapp/cases.py: self.done.wait() within Handler.complete
Cwait(t) == t = "C" /\ pc[t] = "cwait" /\ ev /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<items, taken, ev>>
\* @at kindapp/cases.py: self.taken = self.items[0] within Handler.writer
Wtake(t) == t = "W" /\ pc[t] = "wtake" /\ Len(items) > 0 /\ taken' = Head(items)
            /\ pc' = [pc EXCEPT ![t] = "exited"] /\ UNCHANGED <<items, ev>>
\* @saturation
Done == (\A t \in Thr : pc[t] \in {"done", "exited"}) /\ UNCHANGED vars
Next == (\E t \in Thr : Cput(t) \/ Cwait(t) \/ Wtake(t)) \/ Done
Spec == Init /\ [][Next]_vars
====
'''

LOST_UPDATE = r'''---- MODULE LostUpdate ----
EXTENDS Naturals
VARIABLES
    \* @code kindapp.cases.Counter.n
    n,
    \* @ghost
    local,
    pc
vars == <<n, local, pc>>
Thr == {1, 2}
Init == n = 0 /\ local = [t \in Thr |-> 0] /\ pc = [t \in Thr |-> "read"]
\* @at kindapp/cases.py: v = self.n within Counter.incr
Read(t) == pc[t] = "read" /\ local' = [local EXCEPT ![t] = n] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED n
\* @at kindapp/cases.py: self.n = v + 1 within Counter.incr
Write(t) == pc[t] = "write" /\ n' = local[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED local
\* @saturation
Done == (\A t \in Thr : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Thr : Read(t) \/ Write(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoLostUpdate == (\A t \in Thr : pc[t] = "done") => n = 2
====
'''

# a writer that joins itself: Handler.stop called from inside the writer's call (a sink callback); join never returns
SELF_JOIN = r'''---- MODULE SelfJoin ----
EXTENDS Naturals, Sequences
VARIABLES q, pc
vars == <<q, pc>>
Thr == {"L", "W"}
Init == q = <<>> /\ pc = [t \in Thr |-> IF t = "L" THEN "emit" ELSE "get"]
Emit(t) == t = "L" /\ pc[t] = "emit" /\ q' = Append(q, 1) /\ pc' = [pc EXCEPT ![t] = "done"]
Get(t) == t = "W" /\ pc[t] = "get" /\ Len(q) > 0 /\ q' = Tail(q) /\ pc' = [pc EXCEPT ![t] = "write"]
Write(t) == t = "W" /\ pc[t] = "write" /\ pc' = [pc EXCEPT ![t] = "join"] /\ UNCHANGED q
Join(t) == t = "W" /\ pc[t] = "join" /\ pc["W"] = "done" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED q
\* @saturation
Done == (\A t \in Thr : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Thr : Emit(t) \/ Get(t) \/ Write(t) \/ Join(t)) \/ Done
Spec == Init /\ [][Next]_vars
====
'''

# B alone reads the unset flag: reached single-threaded, although two threads take part (exhibited with one thread, so deterministic, not ordering)
ORDER = r'''---- MODULE Order ----
VARIABLES flag, seen, pc
vars == <<flag, seen, pc>>
Thr == {"A", "B"}
Init == flag = FALSE /\ seen = FALSE /\ pc = [t \in Thr |-> IF t = "A" THEN "aset" ELSE "bcheck"]
Aset(t) == t = "A" /\ pc[t] = "aset" /\ flag' = TRUE /\ pc' = [pc EXCEPT ![t] = "afin"] /\ UNCHANGED seen
Afin(t) == t = "A" /\ pc[t] = "afin" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<flag, seen>>
Bcheck(t) == t = "B" /\ pc[t] = "bcheck" /\ seen' = flag /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED flag
\* @saturation
Done == (\A t \in Thr : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Thr : Aset(t) \/ Afin(t) \/ Bcheck(t)) \/ Done
Spec == Init /\ [][Next]_vars
SeesFlag == pc["B"] = "done" => seen
====
'''

# fails only when B's whole call runs before A's, and neither thread alone fails it (a true
# scheduling race — SeesOrder compares what B saw with whether A had run when the order completed)
ORDER2 = r'''---- MODULE Order2 ----
VARIABLES flag, seen, pc
vars == <<flag, seen, pc>>
Thr == {"A", "B"}
Init == flag = FALSE /\ seen = FALSE /\ pc = [t \in Thr |-> IF t = "A" THEN "aset" ELSE "bcheck"]
Aset(t) == t = "A" /\ pc[t] = "aset" /\ flag' = TRUE /\ pc' = [pc EXCEPT ![t] = "afin"] /\ UNCHANGED seen
Afin(t) == t = "A" /\ pc[t] = "afin" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<flag, seen>>
Bcheck(t) == t = "B" /\ pc[t] = "bcheck" /\ seen' = flag /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED flag
\* @saturation
Done == (\A t \in Thr : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Thr : Aset(t) \/ Afin(t) \/ Bcheck(t)) \/ Done
Spec == Init /\ [][Next]_vars
SeesOrder == pc["B"] = "done" => (seen = (pc["A"] # "aset"))
====
'''

CFGS = {"DeadWriter": "SPECIFICATION Spec\n", "LostUpdate": "SPECIFICATION Spec\nINVARIANT NoLostUpdate\n",
        "SelfJoin": "SPECIFICATION Spec\n", "Order": "SPECIFICATION Spec\nINVARIANT SeesFlag\n",
        "Order2": "SPECIFICATION Spec\nINVARIANT SeesOrder\n"}
SPECS = {"DeadWriter": DEAD_WRITER, "LostUpdate": LOST_UPDATE, "SelfJoin": SELF_JOIN, "Order": ORDER,
         "Order2": ORDER2}


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("kinds") / "kind"
    pkg = root / "kindapp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, text in SPECS.items():
        (d / f"{name}.tla").write_text(text)
        (d / f"{name}.cfg").write_text(CFGS[name])
    return root


_RUNS: dict = {}


def spec_of(app, name):
    d = app / "kindapp" / ".deixon"
    return d / f"{name}.tla", d / f"{name}.cfg"


def tlc(app, name, outcome):
    if name not in _RUNS:
        spec, cfg = spec_of(app, name)
        run = run_tlc(spec, cfg, deadlock=outcome == "deadlock")
        assert run.outcome == outcome, (name, run.outcome, run.message)
        _RUNS[name] = run
    return _RUNS[name]


def related_by(edges):
    """``related`` for ``_whole_calls_kind``: a == b, or a call edge either way."""
    return lambda a, b: a == b or (a, b) in edges or (b, a) in edges


def kind_of(app, name, outcome, fn_of, edges=(), step_actions=()):
    spec, cfg = spec_of(app, name)
    run = tlc(app, name, outcome)
    threads = sorted(_pcs(run.trace[0].values, "pc"))
    return _whole_calls_kind(spec, cfg, run, load_module(spec), "pc", threads, fn_of, related_by(set(edges)), None,
                             library=[], step_actions=step_actions)


# ----------------------------------------------------------------------------- the kind, decided in the model

def test_dead_writer_two_threads_is_deterministic(app):
    """The writer dies without setting the event; complete() waits for ever whatever the order of the calls —
    and one thread alone reaches it (C puts, then waits with the event unset)."""
    k = kind_of(app, "DeadWriter", "deadlock", {"Cput": "m.complete", "Cwait": "m.complete", "Wtake": "m.writer"})
    assert k["kind"] == "deterministic", k
    assert "no thread switch inside a call is needed" in k["reason"] and "shown single-threaded" in k["reason"], k
    assert "only thread C moves in it" in k["reason"], k
    assert k["inside"] == ["cwait"], k


def test_self_join_is_deterministic_even_with_an_ambiguous_label(app):
    """Write (the writer's call) enters ``join``, left by Join in stop(): functions the call graph does not relate (a
    callback), so ``join`` is taken both ways; the self-join fails either way."""
    k = kind_of(app, "SelfJoin", "deadlock", {"Emit": "m.emit", "Get": "m.writer", "Write": "m.writer",
                                               "Join": "m.stop"})
    assert k["kind"] == "deterministic", k
    assert k["ambiguous"] == ["join"], k


def test_a_failure_b_alone_reaches_is_deterministic_despite_two_threads(app):
    """B reads the unset flag with A never running: shown single-threaded."""
    k = kind_of(app, "Order", "invariant", {"Aset": "m.a", "Afin": "m.a", "Bcheck": "m.b"})
    assert k["kind"] == "deterministic", k
    assert "shown single-threaded" in k["reason"] and "only thread B moves in it" in k["reason"], k


def test_a_schedule_dependent_failure_is_a_race_not_an_ordering_defect(app):
    """B before A fails; A before B holds; neither alone fails — two threads in this schedule."""
    k = kind_of(app, "Order2", "invariant", {"Aset": "m.a", "Afin": "m.a", "Bcheck": "m.b"})
    assert k["kind"] == "race", k
    assert k["order"][:1] == ["B"], k
    assert "a race that needs no thread switch inside a call" in k["reason"], k


def test_lost_update_needs_a_switch_inside_the_call_and_is_a_race(app):
    k = kind_of(app, "LostUpdate", "invariant", {"Read": "m.incr", "Write": "m.incr"})
    assert k["kind"] == "race", k
    assert "needs a thread switch inside a call" in k["reason"], k


def test_a_race_that_turns_on_an_ambiguous_label_is_undetermined(app):
    """Read in f(), Write in g(), unrelated in the call graph: two separate calls (then the lost update needs no
    switch inside a call) or one call the facts cannot follow (then it does). Neither is assumed."""
    k = kind_of(app, "LostUpdate", "invariant", {"Read": "m.f", "Write": "m.g"})
    assert k["kind"] == "undetermined", k
    assert "write" in k["reason"] and "call graph does not relate" in k["reason"], k


def test_an_unlocated_action_leaves_the_kind_undetermined_not_race(app):
    """Write unlocated: its label is ambiguous, never inside; the lost update turns on it
    (clean taken inside, violated taken as a boundary), so still undetermined — with the located actions'
    labels and the unlocated action named, instead of the old "has no location" bail."""
    k = kind_of(app, "LostUpdate", "invariant", {"Read": "m.incr"})
    assert k["kind"] == "undetermined", k
    assert k["ambiguous"] == ["write"], k
    assert "taken as inside a call" in k["reason"], k
    assert "Write (labels done, write)" in k["reason"] and "no location in a project function" in k["reason"], k


def test_a_step_of_an_instantiated_module_leaves_the_kind_undetermined(app):
    """A composition's step (C!Read) is not an action whose labels were read: ruling out nothing would read as
    "still violated", so it is undetermined."""
    k = kind_of(app, "LostUpdate", "invariant", {"Read": "m.incr", "Write": "m.incr"}, step_actions={"C!Read"})
    assert k["kind"] == "undetermined" and "C!Read" in k["reason"], k


def test_related_functions_make_one_call(app):
    """f() calls g(): the label between them is inside a call, and the lost update stays a race."""
    k = kind_of(app, "LostUpdate", "invariant", {"Read": "m.f", "Write": "m.g"}, edges={("m.f", "m.g")})
    assert k["kind"] == "race", k


# ----------------------------------------------------------------------------- end to end: confirm, then report

@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


def confirmed(app, index, name, outcome):
    spec, cfg = spec_of(app, name)
    c = confirm_counterexample(index, tlc(app, name, outcome), spec, cfg, runtime="cpython-free-threaded",
                               facts=concurrency_facts(index), library=[])
    assert c.verdict == "confirmed", (c.verdict, c.reasons)
    return c


def test_confirm_records_the_dead_writer_as_deterministic(app, index, tmp_path):
    c = confirmed(app, index, "DeadWriter", "deadlock")
    assert len({t for t, _ in c.schedule}) == 2
    assert c.kind == "deterministic", c.kind_reason
    log = FindingLog(tmp_path)
    log.record_confirmation(c)
    with pytest.raises(FindingRefused, match="needs no interleaving"):
        log.report(title="t", status="bug", subject="DeadWriter", property="deadlock", catalogue="atomicity",
                   confirmation_id=c.id)
    f = log.report(title="t", status="deterministic defect", subject="DeadWriter", property="deadlock",
                   catalogue="atomicity", confirmation_id=c.id)
    assert f["kind"] == "deterministic" and f["gil_reachable"] == "n/a", f
    assert f["kind_reason"] == c.kind_reason


def test_confirm_records_the_lost_update_as_a_race(app, index, tmp_path):
    c = confirmed(app, index, "LostUpdate", "invariant")
    assert c.kind == "race", c.kind_reason
    log = FindingLog(tmp_path)
    log.record_confirmation(c)
    f = log.report(title="t", status="bug", subject="LostUpdate", property="NoLostUpdate", catalogue="atomicity",
                   confirmation_id=c.id)
    assert f["kind"] == "race" and "gil_reachable" not in f, f


# ----------------------------------------------------------------------------- report: no default race

def _record(tmp_path, cid, **extra):
    conf = {"id": cid, "verdict": "confirmed", "schedule": [["1", "a"], ["2", "b"]], "reasons": [],
            "assumptions": [], "not_checked": [], "runtime": "unknown", **extra}
    d = tmp_path / ".deixon"
    d.mkdir(exist_ok=True)
    with (d / "confirmations.jsonl").open("a") as fh:
        fh.write(json.dumps(conf) + "\n")
    return FindingLog(tmp_path)


def test_report_an_undetermined_confirmation_is_undetermined_not_race(tmp_path):
    log = _record(tmp_path, "u1", kind="undetermined", kind_reason="whether ... was not decided: TLC timed out")
    f = log.report(title="t", status="bug", subject="S", property="P", catalogue="atomicity", confirmation_id="u1")
    assert f["kind"] == "undetermined" and "TLC timed out" in f["kind_label"], f


def test_report_a_confirmation_recorded_before_kinds_is_undetermined_not_race(tmp_path):
    log = _record(tmp_path, "old")
    f = log.report(title="t", status="bug", subject="S", property="P", catalogue="atomicity", confirmation_id="old")
    assert f["kind"] == "undetermined" and "recorded before kinds" in f["kind_reason"], f


def test_report_an_ordering_confirmation_has_no_gil_verdict(tmp_path):
    log = _record(tmp_path, "o1", kind="ordering", kind_reason="TLC still reaches ...", kind_order=["2", "1"])
    f = log.report(title="t", status="bug", subject="S", property="P", catalogue="atomicity", confirmation_id="o1")
    assert f["kind"] == "ordering" and f["gil_reachable"] == "n/a" and f["failing_order"] == ["2", "1"], f
    with pytest.raises(FindingRefused, match="its kind is ordering"):
        log.report(title="t", status="deterministic defect", subject="S", property="P", catalogue="atomicity",
                   confirmation_id="o1")


# ----------------------------------------------------------------------------- the replay: blocked behind ---------

def _run(pcs: str):
    return SimpleNamespace(trace=[SimpleNamespace(values={"pc": pcs})])


def test_a_thread_blocked_behind_the_stuck_one_without_a_step_keeps_the_self_deadlock():
    """C hangs in complete() holding Core.lock, R (no step of the counterexample) waits for it."""
    hangs = [{"threads": ["C", "R"], "where": {"C": "wait", "R": None}}] * 3
    full = [("L", "emitlock"), ("C", "completelock"), ("W", "get"), ("C", "wait")]
    run = _run('[C |-> "wait", L |-> "done", R |-> "removelock", W |-> "exited"]')
    stuck, why, behind = _self_deadlocked(hangs, run, full, "pc", full)
    assert (stuck, behind) == ("C", ["R"]), why
    orders = _orders_to_explore(["C", "L", "R", "W"], stuck, True, behind)
    assert ["L", "W", "C", "R"] in orders and all(o[o.index("C") + 1:] in ([], ["R"]) for o in orders), orders
    assert _stuck_orders(["C", "L", "R", "W"], "C", behind)[0] == ["L", "W", "C", "R"]


def test_two_threads_that_each_step_and_block_are_still_not_a_self_deadlock():
    """A Core.lock cycle, a true race: both blocked threads take steps; no serial order decides."""
    hangs = [{"threads": ["c", "w"], "where": {"c": "cput", "w": "wwrite"}}] * 3
    full = [("c", "ccorelock"), ("c", "cput"), ("w", "wget"), ("w", "wwrite")]
    stuck, why, behind = _self_deadlocked(hangs, _run('[c |-> "cput", w |-> "wwrite"]'), full, "pc", full)
    assert stuck is None and "not one thread" in why
    assert _orders_to_explore(["c", "w"], None, True) == []

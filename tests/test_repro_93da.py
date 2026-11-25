"""Reproduction defects:

- TLC prints a ``pc`` over ``1..N`` as a tuple ``<<"a", "b">>``, which the replay could not parse, so a
  deadlock's final label read as None ("the model's deadlock leaves it at None");
- when callers wait on a thread only the counterexample's other thread drives, every serial order hangs,
  each for the full hard timeout; and the race label then rested on the agent's control alone without saying so;
- a relative harness path resolved against the process's working directory;
- a recorded finding could not be withdrawn or superseded.

Every fixture is synthetic: a tiny package under tmp_path, counterexamples built by hand or by TLC from small
specs written here.
"""

import shutil
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState, run_tlc
from deixon_engine.errors import Refusal
from deixon_engine.repro import (RACE_GIVEN_CONTROL, FindingLog, FindingRefused, _blocked_on, _pcs,
                                    _serial_hard_timeout, reproduce, require_thread_steps, resolve_harness)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.scheduler import pc_map, schedule_from_trace  # noqa: E402

needs_tlc = pytest.mark.skipif(shutil.which("java") is None, reason="TLC needs Java")
_N = iter(range(10_000))


def _forget(pkg):
    for m in [m for m in sys.modules if m.split(".")[0] == pkg]:
        del sys.modules[m]


def _project(tmp_path, source: str):
    pkg = f"reproapp{next(_N)}"
    root = tmp_path / "proj"
    (root / "src" / pkg).mkdir(parents=True)
    (root / "src" / pkg / "__init__.py").write_text("")
    (root / "src" / pkg / "mod.py").write_text(source)
    (root / ".deixon").mkdir()
    return root, pkg


HARNESS = '''
import inspect

from {pkg} import mod


def setup(copies):
    return {{"o": mod.{cls}()}}


def workers(ctx, threads):
    o = ctx["o"]
    return {{t: (o.{runner} if t == "{run_thread}" else o.{caller}) for t in threads}}


def points():
    path = inspect.getsourcefile(mod)
    lines = open(path).read().splitlines()
    return {{(path, i): l.split("@step ")[1].strip() for i, l in enumerate(lines, start=1) if "@step" in l}}


def check(ctx, results):
    {check}
'''


def _harness(root: Path, pkg: str, *, cls: str, caller: str, runner: str = "run", run_thread: str = "R",
             check: str = "return None", where: Path | None = None, name: str | None = None) -> Path:
    d = where or root / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    h = d / (name or f"harness_{next(_N)}.py")
    h.write_text(HARNESS.format(pkg=pkg, cls=cls, caller=caller, runner=runner, run_thread=run_thread, check=check))
    return h


def _trace(steps, threads, outcome="invariant", violated="P") -> TLCRun:
    pcs = {t: "start" for t in threads}
    fmt = lambda: "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"   # noqa: E731
    trace = [TraceState(1, "Init", {"pc": fmt()})]
    for i, (t, action) in enumerate(steps, start=2):
        pcs[t] = f"after_{action}"
        trace.append(TraceState(i, action.capitalize(), {"pc": fmt()}, (t,)))
    return TLCRun(outcome, violated if outcome != "deadlock" else None, 12, 5, 5, len(trace) - 1, tuple(trace),
                  None, {}, False, "", None)


# ---------------------------------------------------------------- a pc over 1..N prints as a tuple

def test_pc_map_reads_a_tuple_as_a_function_over_1_to_n_beside_functions_and_records():
    assert pc_map('<<"read", "write">>') == {"1": "read", "2": "write"}
    assert pc_map('<<"done">>') == {"1": "done"}
    assert pc_map("<< >>") == {} and pc_map("") == {}
    assert pc_map('(0 :> "read" @@ 1 :> "write")') == {"0": "read", "1": "write"}
    assert pc_map('[A |-> "read", B |-> "write"]') == {"A": "read", "B": "write"}
    # repro reads the trace through the same parser
    assert _pcs({"pc": '<<"a", "b">>'}, "pc") == {"1": "a", "2": "b"}


LOST_TUPLE = r'''---- MODULE LostTuple ----
EXTENDS Naturals
VARIABLES pc, x, tmp
Threads == 1..2
vars == <<pc, x, tmp>>
Init == /\ pc = [t \in Threads |-> "read"]
        /\ x = 0
        /\ tmp = [t \in Threads |-> 0]
Read(t) == /\ pc[t] = "read"
           /\ tmp' = [tmp EXCEPT ![t] = x]
           /\ pc' = [pc EXCEPT ![t] = "write"]
           /\ UNCHANGED x
Write(t) == /\ pc[t] = "write"
            /\ x' = tmp[t] + 1
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED tmp
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars
Next == \/ \E t \in Threads : Read(t) \/ Write(t)
        \/ Done
Spec == Init /\ [][Next]_vars
NoLostUpdate == (\A t \in Threads : pc[t] = "done") => x = 2
====
'''


@needs_tlc
def test_a_real_tlc_trace_whose_pc_is_a_tuple_becomes_a_schedule(tmp_path):
    (tmp_path / "LostTuple.tla").write_text(LOST_TUPLE)
    (tmp_path / "LostTuple.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoLostUpdate\n")
    run = run_tlc(tmp_path / "LostTuple.tla", tmp_path / "LostTuple.cfg", timeout=120)
    assert (run.outcome, run.violated) == ("invariant", "NoLostUpdate")
    assert run.trace[0].values["pc"].startswith("<<")          # TLC prints a function over 1..N as a tuple
    schedule = schedule_from_trace(run.trace)
    assert sorted(schedule) == [("1", "read"), ("1", "write"), ("2", "read"), ("2", "write")]
    require_thread_steps(run)                                   # every step is a thread of the tuple pc
    assert set(_pcs(run.trace[-1].values, "pc").values()) == {"done"}


SELF_TUPLE = r'''---- MODULE SelfTuple ----
EXTENDS Naturals
VARIABLES pc, holder
Threads == 1..1
vars == <<pc, holder>>
Init == /\ pc = [t \in Threads |-> "dispatch"]
        /\ holder = 0
Dispatch(t) == /\ pc[t] = "dispatch"
               /\ holder = 0
               /\ holder' = t
               /\ pc' = [pc EXCEPT ![t] = "unschedule"]
Unschedule(t) == /\ pc[t] = "unschedule"
                 /\ holder = 0
                 /\ pc' = [pc EXCEPT ![t] = "done"]
                 /\ UNCHANGED holder
Next == \E t \in Threads : Dispatch(t) \/ Unschedule(t)
Spec == Init /\ [][Next]_vars
====
'''

SELF_CODE = '''
import threading


class Observer:
    def __init__(self):
        self.lock = threading.Lock()          # not re-entrant

    def dispatch(self):
        with self.lock:                       # @step dispatch
            self.unschedule()

    def unschedule(self):
        with self.lock:                       # @step unschedule
            pass

    def run(self):
        return None
'''


@needs_tlc
def test_a_self_deadlock_whose_tuple_pc_leaves_the_thread_at_a_label_reproduces(tmp_path):
    """The bug: the final pc label read as None, so the hang 'elsewhere' was refused as no self-deadlock."""
    (tmp_path / "SelfTuple.tla").write_text(SELF_TUPLE)
    (tmp_path / "SelfTuple.cfg").write_text("SPECIFICATION Spec\n")
    run = run_tlc(tmp_path / "SelfTuple.tla", tmp_path / "SelfTuple.cfg", timeout=120)
    assert run.outcome == "deadlock" and run.trace[-1].values["pc"] == '<<"unschedule">>'
    root, pkg = _project(tmp_path, SELF_CODE)
    h = _harness(root, pkg, cls="Observer", caller="dispatch")
    try:
        rep = reproduce(run, h, root=root, copies=1, subject="Observer", runs=2, timeout=0.5)
    finally:
        _forget(pkg)
    assert rep.schedule == [("1", "dispatch")]
    assert rep.deterministic and rep.kind == "deterministic", rep.error
    assert any(n.startswith("one thread blocks: 1 blocks at 'unschedule'") for n in rep.notes)
    assert "leaves it at None" not in (rep.error or "")


# ---------------------------------------------------------------- callers that wait on the run thread

CALLERS = '''
import threading


class Transport:
    def __init__(self):
        self.count = 0
        self.pending = []

    def call(self):
        x = self.count                        # @step read
        self.count = x + 1                    # @step write
        ev = threading.Event()
        self.pending.append(ev)               # @step send
        @WAIT@
        return True

    def run(self):
        for i in range(2):
            self.pending[i].set()             # @step serve
'''
BLOCKING = "ev.wait()                             # @step wait"
# a polling shape: a caller that polls parks at its step on every pass, so a serial run never sees it block
# and only the hard timeout ends it
POLLING = "while not ev.wait(0.01):              # @step wait\n            pass"

CX = [("A", "read"), ("B", "read"), ("A", "write"), ("B", "write"), ("A", "send"), ("B", "send"),
      ("R", "serve"), ("R", "serve"), ("A", "wait"), ("B", "wait")]
GIVEN = [("A", "read"), ("A", "write"), ("A", "send"), ("B", "read"), ("B", "write"), ("B", "send"),
         ("R", "serve"), ("R", "serve"), ("A", "wait"), ("B", "wait")]
CHECK = "return None if ctx['o'].count == 2 else f\"lost update: {ctx['o'].count}\""


@pytest.fixture(params=["blocking", "polling"])
def callers(request, tmp_path):
    root, pkg = _project(tmp_path, CALLERS.replace("@WAIT@", BLOCKING if request.param == "blocking" else POLLING))
    yield root, _harness(root, pkg, cls="Transport", caller="call", check=CHECK), request.param
    _forget(pkg)


def test_a_serial_order_has_its_own_shorter_hard_timeout():
    assert _serial_hard_timeout(5.0, 10) == 15.0          # a few seconds plus the step count
    assert _serial_hard_timeout(5.0, 0) == 7.0            # never below the scheduler's own wait and a margin


def test_serial_orders_that_wait_on_the_run_thread_stop_after_two_and_say_on_whom(callers):
    root, h, shape = callers
    rep = reproduce(_trace(CX, ["A", "B", "R"]), h, root=root, copies=1, subject="Transport", runs=2,
                    timeout=0.5, serial_hard_timeout=3.0)
    assert len(rep.failures) == 2 and all(f.startswith("lost update") for f in rep.failures)
    # the default control (serial, sorted) hangs; the next order tried runs the hung thread last; both hang
    # while R has not run, so no further permutation is tried (there are six)
    assert [(o["order"], o["outcome"]) for o in rep.serial_orders] == [(["A", "B", "R"], "did not complete"),
                                                                       (["B", "R", "A"], "did not complete")]
    assert rep.serial_blocked_on == "R" and not rep.reproduced and rep.kind is None
    assert "serial orders cannot complete: callers wait on R" in rep.control_inconclusive
    assert any(n.startswith("serial orders cannot complete: callers wait on R") for n in rep.notes)
    assert rep.serial_hard_timeout == 3.0 and rep.hard_timeout > 3.0
    if shape == "polling":           # only the serial hard timeout ends it, and the watchdog names the thread
        assert all(o["message"].startswith("hang (timeout 3s)") for o in rep.serial_orders)


def test_a_race_resting_on_the_given_control_alone_says_so(callers):
    root, h, _ = callers
    rep = reproduce(_trace(CX, ["A", "B", "R"]), h, root=root, copies=1, subject="Transport", runs=2,
                    timeout=0.5, serial_hard_timeout=3.0, control=GIVEN)
    assert rep.reproduced and rep.control is None and rep.kind == "race"
    assert rep.label.startswith(RACE_GIVEN_CONTROL + ":") and "callers wait on R" in rep.label
    assert len(rep.serial_orders) == 2 and rep.serial_blocked_on == "R"
    log = FindingLog(root)
    log.record_reproduction(rep)
    f = log.report(title="lost update", status="bug", subject="Transport", property="P",
                   catalogue="data-consistency", reproduction_id=rep.id)
    assert f["kind"] == "race" and f["kind_label"].startswith(RACE_GIVEN_CONTROL)


def test_a_given_control_that_held_beside_a_completing_serial_order_keeps_the_plain_race_label(tmp_path):
    from deixon_engine.repro import RACE_LABEL
    from test_repro_kinds import LOST_UPDATE, MARKED
    root = tmp_path / "proj"
    (root / ".deixon").mkdir(parents=True)
    h = root / ".deixon" / "h.py"
    h.write_text(MARKED)
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2,
                    control=[("a", "read"), ("a", "write"), ("b", "read"), ("b", "write")])
    assert rep.kind == "race" and rep.label == RACE_LABEL and rep.serial_blocked_on is None


def test_blocked_on_needs_two_hung_orders_and_one_thread_not_yet_run_in_both():
    hung = {("A", "B", "R"): "A", ("B", "R", "A"): "B", ("A", "R", "B"): "A"}
    dnc = lambda o: {"order": list(o), "outcome": "did not complete", "message": "hang"}   # noqa: E731
    assert _blocked_on([dnc(("A", "B", "R")), dnc(("B", "R", "A"))], hung)[0] == "R"
    assert _blocked_on([dnc(("A", "B", "R"))], hung) is None                     # one order decides nothing
    assert _blocked_on([dnc(("A", "B", "R")), dnc(("A", "R", "B"))], hung) is None   # B or R: ambiguous
    held = {"order": ["B", "R", "A"], "outcome": "holds", "message": None}
    assert _blocked_on([dnc(("A", "B", "R")), held], hung) is None
    assert _blocked_on([dnc(("A", "B", "R")), dnc(("B", "R", "A"))], {("A", "B", "R"): "A"}) is None


# ---------------------------------------------------------------- a relative harness path

def test_a_relative_harness_resolves_against_the_spec_directory_then_the_root(tmp_path, monkeypatch):
    root, spec_dir = tmp_path / "proj", tmp_path / "proj" / "pkg" / ".deixon"
    spec_dir.mkdir(parents=True)
    (spec_dir / "h.py").write_text("# spec dir\n")
    (root / "h.py").write_text("# root\n")
    (root / "only_root.py").write_text("# root only\n")
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    (elsewhere / "h.py").write_text("# cwd\n")
    monkeypatch.chdir(elsewhere)
    assert resolve_harness("h.py", root, spec_dir) == (spec_dir / "h.py").resolve()   # both: the spec dir wins
    assert resolve_harness("h.py", root) == (root / "h.py").resolve()                 # never the cwd
    assert resolve_harness("only_root.py", root, spec_dir) == (root / "only_root.py").resolve()
    assert resolve_harness("pkg/.deixon/h.py", root, spec_dir) == (spec_dir / "h.py").resolve()
    assert resolve_harness(str(elsewhere / "h.py"), root, spec_dir) == (elsewhere / "h.py").resolve()


def test_a_relative_harness_under_neither_directory_is_refused(tmp_path, monkeypatch):
    (tmp_path / "proj").mkdir()
    monkeypatch.chdir(tmp_path)
    (tmp_path / "h.py").write_text("# only in the cwd\n")
    with pytest.raises(Refusal, match="never the working directory"):
        resolve_harness("h.py", tmp_path / "proj", tmp_path / "proj" / "spec")


def test_reproduce_runs_a_harness_named_relative_to_the_spec_directory(tmp_path, monkeypatch):
    from test_repro_kinds import LOST_UPDATE, MARKED
    root = tmp_path / "proj"
    spec_dir = root / "pkg" / ".deixon"
    spec_dir.mkdir(parents=True)
    (spec_dir / "harness_rel.py").write_text(MARKED)
    monkeypatch.chdir(tmp_path)
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), "harness_rel.py", root=root, copies=1, subject="Counter",
                    runs=2, spec_dir=spec_dir)
    assert rep.reproduced and rep.harness == str((spec_dir / "harness_rel.py").resolve())
    from deixon_engine.repro import failing_test
    assert str((spec_dir / "harness_rel.py").resolve()) in failing_test(rep, "harness_rel.py", root)


# ---------------------------------------------------------------- withdrawing and superseding findings

def _model_level(log, title):
    return log.report(title=title, status="model-level finding", subject="S", property="P",
                      catalogue="data-consistency")


def test_a_finding_is_withdrawn_append_only_and_left_out_by_default(tmp_path):
    log = FindingLog(tmp_path)
    assert _model_level(log, "first")["index"] == 0
    assert _model_level(log, "second")["index"] == 1
    lines_before = (tmp_path / ".deixon" / "findings.jsonl").read_text()
    w = log.withdraw(0, "an abstraction artefact: the spec's bound was too tight")
    assert w["withdraws"] == 0 and w["record"] == "withdrawal"
    # append-only: the earlier lines are untouched
    assert (tmp_path / ".deixon" / "findings.jsonl").read_text().startswith(lines_before)
    assert [(f["index"], f["title"]) for f in log.findings()] == [(1, "second")]
    every = log.findings(include_withdrawn=True)
    assert [f["index"] for f in every] == [0, 1]
    assert every[0]["withdrawn"]["reason"].startswith("an abstraction artefact") and "withdrawn" not in every[1]
    log.withdraw("second", "duplicate")                       # by title
    assert log.findings() == []


def test_a_finding_supersedes_an_earlier_one(tmp_path):
    log = FindingLog(tmp_path)
    _model_level(log, "lost update in reserve")
    new = log.report(title="lost update in reserve (retagged)", status="model-level finding", subject="S",
                     property="P", catalogue="data-consistency", supersedes="lost update in reserve")
    assert new["supersedes"] == 0 and new["index"] == 1
    assert [f["title"] for f in log.findings()] == ["lost update in reserve (retagged)"]
    old = log.findings(include_withdrawn=True)[0]
    assert old["withdrawn"]["superseded_by"] == 1 and "superseded by finding 1" in old["withdrawn"]["reason"]


def test_withdrawing_an_unknown_finding_or_without_a_reason_is_refused(tmp_path):
    log = FindingLog(tmp_path)
    with pytest.raises(FindingRefused, match="no finding 0 is recorded"):
        log.withdraw(0, "why")
    _model_level(log, "a")
    _model_level(log, "dup")
    _model_level(log, "dup")
    for reason in ("", "   ", None):
        with pytest.raises(FindingRefused, match="needs a reason"):
            log.withdraw(0, reason)
    with pytest.raises(FindingRefused, match="no finding 7 is recorded"):
        log.withdraw(7, "why")
    with pytest.raises(FindingRefused, match="no finding in force is titled 'nope'"):
        log.withdraw("nope", "why")
    with pytest.raises(FindingRefused, match="2 findings in force are titled 'dup'"):
        log._resolve("dup")
    log.withdraw(0, "wrong")
    with pytest.raises(FindingRefused, match="already withdrawn: wrong"):
        log.withdraw(0, "again")
    with pytest.raises(FindingRefused, match="with that title are withdrawn"):
        log._resolve("a")
    # nothing was appended by a refusal: one withdrawal, three findings
    assert len(log.findings(include_withdrawn=True)) == 3 and len(log.findings()) == 2


def test_superseding_an_unknown_finding_is_refused_and_records_nothing(tmp_path):
    log = FindingLog(tmp_path)
    with pytest.raises(FindingRefused, match="no finding in force is titled 'ghost'"):
        log.report(title="t", status="model-level finding", subject="S", property="P",
                   catalogue="data-consistency", supersedes="ghost")
    assert log.findings(include_withdrawn=True) == []

"""Reproduction kinds, deadlock replays, catalogue ids and harness markers (src/deixon_engine/repro.py).

Defects fixed here:
- a failure that occurs when whole calls run in one order (no preemption inside a call) was labelled a
  race with ``gil_reachable: true``. A reproduction now has one of three
  kinds: deterministic, ordering, race;
- a single-thread self-deadlock could not reach "reproduced" ("the model has no behaviour that
  completes"), and the control's need for an ``@saturation`` Done was undocumented;
- ``report_finding``'s ``catalogue`` was unchecked free text;
- a harness file's ``# @step`` markers were ignored, and a harness ImportError gave a traceback.

Every fixture is synthetic: a tiny package in a src layout under tmp_path, counterexamples built by hand,
and small TLA+ specs written here.
"""

import shutil
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.errors import Refusal
from deixon_engine.repro import (DETERMINISTIC, NO_SATURATION, RACE_LABEL, CompletingSchedule, FindingLog,
                                    FindingRefused, catalogue_id, complete_schedule, inferred_saturation, reproduce,
                                    scheduling_label)
from deixon_engine.tla.text import read_module
from test_repro_controls import _run, app  # noqa: F401  (the fixture)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.scheduler import DeterministicScheduler, Hang, markers  # noqa: E402

_N = iter(range(10_000))


def _forget(pkg):
    for m in [m for m in sys.modules if m.split(".")[0] == pkg]:
        del sys.modules[m]


def _project(tmp_path, source: str):
    pkg = f"kindapp{next(_N)}"
    root = tmp_path / "proj"
    (root / "src" / pkg).mkdir(parents=True)
    (root / "src" / pkg / "__init__.py").write_text("")
    (root / "src" / pkg / "mod.py").write_text(source)
    (root / ".deixon").mkdir()
    return root, pkg


def _harness(root: Path, text: str) -> Path:
    h = root / ".deixon" / f"harness_{next(_N)}.py"
    h.write_text(text)
    return h


def _trace(steps, threads, outcome="invariant", violated="P", final_pc=None) -> TLCRun:
    pcs = {t: "start" for t in threads}
    fmt = lambda: "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"   # noqa: E731
    trace = [TraceState(1, "Init", {"pc": fmt()})]
    for i, (t, action) in enumerate(steps, start=2):
        pcs[t] = f"after_{action}"
        trace.append(TraceState(i, action.capitalize(), {"pc": fmt()}, (t,)))
    if final_pc:
        pcs.update(final_pc)
        trace[-1] = TraceState(trace[-1].index, trace[-1].action, {"pc": fmt()}, trace[-1].args)
    return TLCRun(outcome, violated if outcome != "deadlock" else None, 12, 5, 5, len(trace) - 1, tuple(trace),
                  None, {}, False, "", None)


# ---------------------------------------------------------------- markers in the harness file; race

MARKED = '''
def setup(copies):
    return {"v": [0]}


def workers(ctx, threads):
    def incr():
        x = ctx["v"][0]                 # @step read
        ctx["v"][0] = x + 1             # @step write
    return {t: incr for t in threads}


def points():
    return {}


def check(ctx, results):
    return None if ctx["v"][0] == 2 else f"lost update: {ctx['v'][0]}"
'''

LOST_UPDATE = [("a", "read"), ("b", "read"), ("a", "write"), ("b", "write")]


def test_markers_lists_a_files_step_markers_as_points(tmp_path):
    f = tmp_path / "m.py"
    f.write_text("x = 1\ny = 2  # @step first\n#   @step   second\nz = 3 # @stepper no\n")
    assert markers(f) == {(str(f.resolve()), 2): "first", (str(f.resolve()), 3): "second"}
    assert markers(tmp_path / "missing.py") == {}


def test_a_harness_files_own_step_markers_are_points_and_an_interleaving_only_failure_is_a_race(tmp_path):
    root = tmp_path / "proj"
    (root / ".deixon").mkdir(parents=True)
    h = _harness(root, MARKED)
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2)
    assert rep.schedule == LOST_UPDATE                       # the markers' steps were not dropped
    assert rep.failures == ["lost update: 1"] * 2
    assert rep.reproduced and not rep.deterministic and rep.kind == "race" and not rep.order_dependent
    # the control held at once, and the other serial order was run too: every serial order holds
    assert [(o["order"], o["outcome"]) for o in rep.serial_orders] == [(["a", "b"], "holds"), (["b", "a"], "holds")]
    assert rep.label == RACE_LABEL and rep.failing_order is None
    assert rep.gil_reachable != "n/a" and rep.gil.get("pauses")          # only a race is GIL-analysed
    log = FindingLog(root)
    log.record_reproduction(rep)
    with pytest.raises(FindingRefused, match="reproduced as a race"):
        log.report(title="t", status="deterministic defect", subject="Counter", property="P",
                   catalogue="data-consistency", reproduction_id=rep.id)
    f = log.report(title="lost update", status="bug", subject="Counter", property="P", catalogue="lost update",
                   reproduction_id=rep.id)
    assert f["kind"] == "race" and "order_dependent" not in f
    assert f["catalogue"] == "data-consistency" and f["catalogue_given"] == "lost update"


# ---------------------------------------------------------------- a scheduling race when the control holds at once

def test_an_order_of_whole_calls_that_fails_is_a_scheduling_race_even_when_the_control_held(app):
    root, _, harness = app
    # sorted names put the network first: the default control (a_net, b_caller) holds at once
    rep = reproduce(_run([("b_caller", "publish"), ("a_net", "connect")], ["a_net", "b_caller"]), harness(),
                    root=root, copies=1, subject="Conn", runs=2)
    assert rep.reproduced and rep.control is None and rep.control_ran.startswith("serial, sorted thread names")
    assert [(o["order"], o["outcome"]) for o in rep.serial_orders] == [(["a_net", "b_caller"], "holds"),
                                                                       (["b_caller", "a_net"], "fails")]
    assert rep.kind == "race" and rep.order_dependent           # the alias
    assert rep.failing_order == ["b_caller", "a_net"] and rep.passing_order == ["a_net", "b_caller"]
    assert rep.label == scheduling_label(["b_caller", "a_net"], ["a_net", "b_caller"], rep.control_ran)
    assert rep.label.startswith("race: whole calls in order b_caller, a_net fail")
    assert rep.gil_reachable is True and rep.gil["pauses"] == []
    log = FindingLog(root)
    log.record_reproduction(rep)
    f = log.report(title="publish before connect", status="bug", subject="Conn", property="ConnectedFirst",
                   catalogue="Ordering_Causality", reproduction_id=rep.id)
    assert (f["kind"], f["gil_reachable"], f["order_dependent"]) == ("race", True, True)
    assert f["failing_order"] == ["b_caller", "a_net"] and f["kind_label"] == rep.label
    assert f["catalogue"] == "ordering-causality"
    # section 1 of the first look keeps the kind's label, and never calls it "GIL reachability uncertain"
    from deixon_engine.survey.report import bug_entry
    assert bug_entry(f)["kind_label"] == rep.label and "label" not in bug_entry(f)


def test_a_deterministic_reproduction_records_its_kind(app):
    root, _, harness = app
    rep = reproduce(_run([("caller", "publish")], ["caller"]), harness(), root=root, copies=1, subject="Conn",
                    runs=2)
    assert rep.deterministic and rep.kind == "deterministic" and rep.label == DETERMINISTIC
    assert rep.gil_reachable == "n/a" and not rep.order_dependent
    log = FindingLog(root)
    log.record_reproduction(rep)
    with pytest.raises(FindingRefused, match="not as a race"):
        log.report(title="t", status="bug", subject="Conn", property="ConnectedFirst", catalogue="ordering-causality",
                   reproduction_id=rep.id)
    f = log.report(title="t", status="deterministic defect", subject="Conn", property="ConnectedFirst",
                   catalogue="ordering-causality", reproduction_id=rep.id)
    assert f["kind"] == "deterministic" and f["gil_reachable"] == "n/a"


def test_older_reproduction_records_without_a_kind_still_get_one(tmp_path):
    log = FindingLog(tmp_path)
    base = dict(subject="S", violated="P", schedule=[], copies=1, runs=1, failures=["x"], control=None, error=None,
                control_inconclusive=None)
    log._append("reproductions.jsonl", {**base, "id": "old-race", "reproduced": True, "gil_reachable": True})
    log._append("reproductions.jsonl", {**base, "id": "old-order", "reproduced": True, "order_dependent": True,
                                        "passing_order": ["b", "a"], "gil_reachable": True,
                                        "serial_orders": [{"order": ["a", "b"], "outcome": "fails"}]})
    common = dict(title="t", status="bug", subject="S", property="P", catalogue="data-consistency")
    assert log.report(reproduction_id="old-race", **common)["kind"] == "race"
    f = log.report(reproduction_id="old-order", **common)
    assert f["kind"] == "ordering" and f["failing_order"] == ["a", "b"] and f["gil_reachable"] == "n/a"
    # a confirmation recorded before kinds were decided in the model is undetermined, never a default race
    log._append("confirmations.jsonl", {"id": "c2", "verdict": "confirmed", "schedule": [["a", "x"], ["b", "y"]]})
    assert log.report(confirmation_id="c2", **common)["kind"] == "undetermined"
    assert log.report(title="t", status="model-level finding", subject="S", property="P",
                      catalogue="data-consistency")["kind"] is None


# ---------------------------------------------------------------- a self-deadlock reproduces without a control

SELF = '''
import threading


class Observer:
    def __init__(self):
        self.lock = threading.Lock()          # not re-entrant
        self.watches = 1

    def dispatch(self):
        with self.lock:                       # @step dispatch
            self.on_event()

    def on_event(self):
        self.unschedule()                     # a handler calling back into the observer

    def unschedule(self):
        with self.lock:                       # @step unschedule
            self.watches -= 1

    def watch_count(self):
        return self.watches                   # @step look


class Result:
    def __init__(self):
        self.cond = threading.Condition()

    def set(self):
        with self.cond:                       # @step set
            self.cond.notify_all()

    def wait(self):
        with self.cond:                       # @step wait
            self.cond.wait()                  # no flag checked: a notify before the wait is lost
'''

SELF_HARNESS = '''
import inspect

from {pkg} import mod


def setup(copies):
    return {{"o": mod.Observer(), "r": mod.Result()}}


def workers(ctx, threads):
    fns = {{"d": ctx["o"].dispatch, "m": ctx["o"].watch_count, "setter": ctx["r"].set, "waiter": ctx["r"].wait}}
    return {{t: fns[t] for t in threads}}


def points():
    path = inspect.getsourcefile(mod)
    lines = open(path).read().splitlines()
    return {{(path, i): l.split("@step ")[1].strip() for i, l in enumerate(lines, start=1) if "@step" in l}}


def check(ctx, results):
    return None
'''


@pytest.fixture
def selfapp(tmp_path):
    root, pkg = _project(tmp_path, SELF)
    yield root, _harness(root, SELF_HARNESS.format(pkg=pkg))
    _forget(pkg)


SELF_STEPS = [("d", "dispatch"), ("d", "unschedule")]


def test_a_one_thread_self_deadlock_is_a_deterministic_reproduction_with_no_control(selfapp):
    root, h = selfapp
    for control in (None, CompletingSchedule(missing="no-saturation", reason=NO_SATURATION)):
        rep = reproduce(_trace(SELF_STEPS, ["d"], outcome="deadlock"), h, root=root, copies=1, subject="Observer",
                        runs=2, timeout=0.5, control=control)
        assert rep.failures == ["hang: d never finished"] * 2
        assert rep.deterministic and not rep.reproduced and rep.kind == "deterministic"
        assert [(o["order"], o["outcome"]) for o in rep.serial_orders] == [(["d"], "fails")]
        assert rep.error.startswith(DETERMINISTIC) and "no control schedule is needed" in rep.error
        assert rep.control_ran.startswith("none: the model has no completing behaviour")
        assert any(n.startswith("one thread blocks: d blocks at 'unschedule'") for n in rep.notes)
        assert rep.gil_reachable == "n/a"
    log = FindingLog(root)
    log.record_reproduction(rep)
    f = log.report(title="handler calls back", status="deterministic defect", subject="Observer",
                   property="deadlock freedom", catalogue="deadlock freedom", reproduction_id=rep.id)
    assert f["evidence"] == "reproduced on the code" and f["kind"] == "deterministic"
    assert f["catalogue"] == "deadlock"


def test_a_self_deadlock_beside_a_thread_that_never_blocks_needs_the_model_to_have_no_completion(selfapp):
    root, h = selfapp
    run = _trace([("m", "look"), ("d", "dispatch"), ("d", "unschedule")], ["d", "m"], outcome="deadlock")
    unreachable = CompletingSchedule(missing="unreachable", reason="the model has no behaviour that completes")
    rep = reproduce(run, h, root=root, copies=1, subject="Observer", runs=2, timeout=0.5, control=unreachable)
    # m first then d: d hangs after m finished (fails); d first: d hangs before m ran (decides nothing)
    assert [(o["order"], o["outcome"]) for o in rep.serial_orders] == [(["m", "d"], "fails"),
                                                                       (["d", "m"], "did not complete")]
    assert rep.deterministic and rep.kind == "deterministic" and "1 of 2 run" in rep.error
    # a model that marks no completion may have one (a lost wake-up's): refused, naming the tag
    with pytest.raises(Refusal, match=r"\\\* @saturation"):
        reproduce(run, h, root=root, copies=1, subject="Observer", runs=2, timeout=0.5,
                  control=CompletingSchedule(missing="no-saturation", reason=NO_SATURATION))
    with pytest.raises(Refusal, match="only a one-thread self-deadlock"):
        reproduce(run, h, root=root, copies=1, subject="Observer", runs=2, timeout=0.5)


def test_a_hang_elsewhere_than_the_model_says_is_not_a_self_deadlock(selfapp):
    root, h = selfapp
    # the model's deadlock leaves d after its dispatch step; the code blocks at unschedule instead
    rep = reproduce(_trace([("d", "dispatch")], ["d"], outcome="deadlock"), h, root=root, copies=1,
                    subject="Observer", runs=2, timeout=0.5)
    assert not rep.reproduced and not rep.deterministic and rep.kind is None
    assert "does not show a self-deadlock" in rep.error and "'unschedule'" in rep.error


def test_a_deadlock_whose_whole_calls_in_one_order_hang_is_a_scheduling_race(selfapp):
    root, h = selfapp
    # lost wake-up: set before wait hangs the waiter; the model's completing schedule (wait, then set) holds
    run = _trace([("setter", "set"), ("waiter", "wait")], ["setter", "waiter"], outcome="deadlock")
    rep = reproduce(run, h, root=root, copies=1, subject="Result", runs=2, timeout=0.5,
                    control=CompletingSchedule([("waiter", "wait"), ("setter", "set")], note="inferred Done"),
                    control_source="the model's completing schedule")
    assert rep.reproduced and rep.control is None and rep.kind == "race"
    assert [(o["order"], o["outcome"]) for o in rep.serial_orders] == [(["setter", "waiter"], "fails")]
    assert rep.failing_order == ["setter", "waiter"] and rep.gil_reachable is True
    assert rep.label == scheduling_label(["setter", "waiter"], None, rep.control_ran)
    assert "inferred Done" in rep.notes


# ---------------------------------------------------------------- saturation, named or inferred

WAIT_SPEC = r'''---- MODULE Two ----
VARIABLES pc
Threads == {"a", "b"}
vars == <<pc>>
Init == pc = [t \in Threads |-> "start"]
Go(t) == /\ pc[t] = "start"
         /\ pc' = [pc EXCEPT ![t] = "done"]
@DONE@
Next == \/ \E t \in Threads : Go(t)
        \/ Done
Spec == Init /\ [][Next]_vars
====
'''
DONE = 'Done == /\\ \\A t \\in Threads : pc[t] = "done"\n        /\\ UNCHANGED vars'

needs_tlc = pytest.mark.skipif(shutil.which("java") is None, reason="TLC needs Java")


def _spec(tmp_path, done: str, name="Two") -> tuple[Path, Path]:
    (tmp_path / f"{name}.tla").write_text(WAIT_SPEC.replace("Two", name).replace("@DONE@", done))
    (tmp_path / f"{name}.cfg").write_text("SPECIFICATION Spec\n")
    return tmp_path / f"{name}.tla", tmp_path / f"{name}.cfg"


def test_an_untagged_done_guarded_on_every_thread_is_inferred_as_saturation():
    m = read_module(WAIT_SPEC.replace("@DONE@", DONE))
    assert inferred_saturation(m) == "Done"
    assert inferred_saturation(read_module(WAIT_SPEC.replace("@DONE@", 'Done == UNCHANGED vars'))) is None
    other = WAIT_SPEC.replace("@DONE@", DONE.replace("Done", "Finish")).replace("\\/ Done", "\\/ Finish")
    assert inferred_saturation(read_module(other)) is None


@needs_tlc
def test_complete_schedule_infers_saturation_and_says_so(tmp_path):
    out = complete_schedule(*_spec(tmp_path, DONE))
    assert out == [("a", "go"), ("b", "go")] and out.missing is None
    assert "Done is guarded on every thread being finished" in out.note and "@saturation" in out.note


@needs_tlc
def test_complete_schedule_names_the_tag_when_nothing_marks_completion(tmp_path):
    out = complete_schedule(*_spec(tmp_path, 'Done == UNCHANGED vars'))
    assert out == [] and out.missing == "no-saturation" and out.reason == NO_SATURATION
    assert "\\* @saturation" in out.reason and "directly above the definition" in out.reason


@needs_tlc
def test_complete_schedule_says_when_completion_is_marked_but_never_reached(tmp_path):
    never = '\\* @saturation\nDone == /\\ \\A t \\in Threads : pc[t] = "never"\n        /\\ UNCHANGED vars'
    out = complete_schedule(*_spec(tmp_path, never))
    assert out == [] and out.missing == "unreachable" and "no behaviour that completes" in out.reason


@needs_tlc
def test_complete_schedule_refuses_a_step_that_names_no_thread(tmp_path):
    spec = WAIT_SPEC.replace("@DONE@", DONE).replace(
        "Next == \\/ \\E t \\in Threads : Go(t)",
        "Tick == /\\ pc = [t \\in Threads |-> \"start\"]\n        /\\ pc' = [t \\in Threads |-> \"done\"]\n"
        "Next == \\/ Tick")
    (tmp_path / "Two.tla").write_text(spec)
    (tmp_path / "Two.cfg").write_text("SPECIFICATION Spec\n")
    with pytest.raises(Refusal, match="does not name exactly one thread"):
        complete_schedule(tmp_path / "Two.tla", tmp_path / "Two.cfg")


# ---------------------------------------------------------------- a harness that cannot be imported

@pytest.mark.parametrize("text, kind", [("import no_such_module_sfe\n", "ModuleNotFoundError"),
                                        ("def setup(:\n", "SyntaxError"),
                                        ("from os import no_such_name_sfe\n", "ImportError")])
def test_a_harness_that_fails_to_import_gives_a_recorded_error(tmp_path, text, kind):
    root = tmp_path / "proj"
    (root / ".deixon").mkdir(parents=True)
    h = _harness(root, text)
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2)
    assert rep.error.startswith(f"harness import failed: {kind}: ") and not rep.reproduced and rep.kind is None
    assert rep.failures == [] and rep.schedule == LOST_UPDATE
    log = FindingLog(root)
    log.record_reproduction(rep)
    assert log.reproduction(rep.id)["error"] == rep.error
    with pytest.raises(FindingRefused, match="did not reproduce"):
        log.report(title="t", status="bug", subject="Counter", property="P", catalogue="data-consistency",
                   reproduction_id=rep.id)


def test_a_harness_whose_points_raise_gives_a_recorded_error(tmp_path):
    root = tmp_path / "proj"
    (root / ".deixon").mkdir(parents=True)
    h = _harness(root, MARKED.replace("def points():\n    return {}", "def points():\n    raise LookupError('gone')"))
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2)
    assert rep.error == "harness points() failed: LookupError: gone" and not rep.reproduced


# ---------------------------------------------------------------- catalogue ids

def test_the_catalogue_must_name_a_meta_pattern_id_or_alias(tmp_path):
    assert catalogue_id("data-consistency") == "data-consistency"
    assert catalogue_id("Lost Update") == "data-consistency"            # an alias, any case
    assert catalogue_id("mutual_exclusion") == "mutual-exclusion"
    with pytest.raises(FindingRefused, match="'lost wake-up' is not a meta-pattern.*data-consistency \\(aliases: "
                                             "lost update, exactly-once\\)"):
        catalogue_id("lost wake-up")
    log = FindingLog(tmp_path)
    with pytest.raises(FindingRefused, match="is not a meta-pattern"):
        log.report(title="t", status="model-level finding", subject="S", property="P", catalogue="c")
    assert log.findings() == []
    rec = log.report(title="t", status="model-level finding", subject="S", property="P", catalogue="deadlock")
    assert rec["catalogue"] == "deadlock" and "catalogue_given" not in rec


# ---------------------------------------------------------------- the scheduler says where a hung thread blocked

def test_a_hang_names_the_step_each_hung_thread_was_last_released_from():
    import threading
    lock = threading.Lock()

    def self_lock():
        with lock:                            # @step outer
            with lock:                        # @step inner
                pass

    with pytest.raises(Hang) as exc:
        DeterministicScheduler({"t": self_lock}, timeout=0.3, grace=0.1).run([("t", "outer")])
    assert exc.value.threads == ["t"] and exc.value.where == {"t": "inner"}
    lock2 = threading.Lock()

    def self_lock2():
        with lock2:                           # @step outer
            with lock2:                       # @step inner
                pass

    with pytest.raises(Hang) as exc:
        DeterministicScheduler({"t": self_lock2}, timeout=0.3).run_serial(["t"])
    assert exc.value.where == {"t": "inner"}

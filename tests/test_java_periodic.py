"""Runs of one periodically scheduled task never overlap. Fixture
``tests/fixtures/java/periodic``: four tasks, scheduled with fixed delay, one-shot in a loop, at fixed rate with its
state also poked from a public method, and with fixed delay on another class's state."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.index.java import JAR
from deixon_engine.queries import JavaQueries

ROOT = Path(__file__).parent / "fixtures" / "java" / "periodic"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, TLC and the Java extractor jar")
FILE = "src/main/java/pt/Sched.java"

SPEC = r"""---- MODULE Runs ----
EXTENDS Integers

VARIABLES
    \* @code {state}
    x,
    \* @ghost
    seen,
    pc

vars == <<x, seen, pc>>

R == {{"r1", "r2"}}

Init == x = 0 /\ seen = [r \in R |-> 0] /\ pc = [r \in R |-> "read"]

\* @code {fa}
\* @at {file}: {read} within {wa}
Read(r) == pc[r] = "read" /\ seen' = [seen EXCEPT ![r] = x] /\ pc' = [pc EXCEPT ![r] = "write"] /\ UNCHANGED x

\* @code {fb}
\* @at {file}: {write} within {wb}
Write(r) == pc[r] = "write" /\ x' = seen[r] + 1 /\ pc' = [pc EXCEPT ![r] = "done"] /\ UNCHANGED seen

Done == (\A r \in R : pc[r] = "done") /\ UNCHANGED vars

Next == (\E r \in R : Read(r) \/ Write(r)) \/ Done

Spec == Init /\ [][Next]_vars

\* Both increments land.
Both == (\A r \in R : pc[r] = "done") => x = 2
====
"""


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _confirm(q, tmp_path, cls: str, state: str, read="long v = last;", write="last = v + 1;"):
    fn = f"pt.Sched.{cls}.run"
    text = SPEC.format(state=state, fa=fn, fb=fn, file=FILE, read=read, write=write, wa=f"{cls}.run",
                       wb=f"{cls}.run")
    spec, cfg = tmp_path / "Runs.tla", tmp_path / "Runs.cfg"
    spec.write_text(text)
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Both\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant"
    return confirm_counterexample(q, run, spec, cfg)


def test_runs_of_one_fixed_delay_task_on_its_own_state_are_refuted(q, tmp_path):
    c = _confirm(q, tmp_path, "Tick", "pt.Sched.Tick.last")
    assert c.verdict == "refuted" and any("runs of one task scheduled with fixed delay or rate" in r for r in c.reasons)


def test_one_shot_tasks_are_not_refuted_by_the_rule(q, tmp_path):
    c = _confirm(q, tmp_path, "Once", "pt.Sched.Once.last")
    assert c.verdict != "refuted" or not any("scheduled with fixed delay or rate" in r for r in c.reasons)
    assert not any("scheduled with fixed delay or rate" in r for r in c.reasons)


def test_a_task_whose_state_is_also_poked_is_not_refuted_through_the_poke(q, tmp_path):
    fn = "pt.Sched.Poked"
    spec_text = SPEC.format(state="pt.Sched.Poked.last", fa=f"{fn}.run", fb=f"{fn}.poke", file=FILE,
                            read="long v = last;", write="last = v + 1;", wa="Poked.run", wb="Poked.poke")
    spec, cfg = tmp_path / "Runs.tla", tmp_path / "Runs.cfg"
    spec.write_text(spec_text)
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Both\n")
    c = confirm_counterexample(q, run_tlc(spec, cfg), spec, cfg)
    assert not any("scheduled with fixed delay or rate" in r for r in c.reasons)


def test_a_periodic_task_on_another_class_s_state_is_not_refuted(q, tmp_path):
    c = _confirm(q, tmp_path, "Counts", "pt.Sched.Owner.count", read="long v = owner.count;",
                 write="owner.count = v + 1;")
    assert not any("scheduled with fixed delay or rate" in r for r in c.reasons)


def test_periodic_task_names_only_fresh_fixed_schedules(q):
    assert q.periodic_task("pool:pt.Sched.Tick.run") == "pt.Sched.Tick"
    assert q.periodic_task("pool:pt.Sched.Poked.run") == "pt.Sched.Poked"
    assert q.periodic_task("pool:pt.Sched.Once.run") is None
    assert q.periodic_task("pool:pt.Sched.Reused.run") is None       # one object scheduled twice can overlap

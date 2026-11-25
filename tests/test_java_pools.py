"""A pool started again from the user's threads runs two of its tasks at once.
Fixture ``tests/fixtures/java/pools``: one counter per case, bumped only by tasks of one pool context. The pools are of
literal size 8, of unknown size (a constructor parameter), the common pool, a periodic schedule, a pool started only
from a constructor that runs once, a one-worker pool, and a size given by an assignment in the constructor."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import _contexts_check, confirm_counterexample
from deixon_engine.index.java import JAR, extract
from deixon_engine.queries import JavaQueries

ROOT = Path(__file__).parent / "fixtures" / "java" / "pools"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, TLC and the Java extractor jar")

SPEC = r"""---- MODULE Bumps ----
EXTENDS Integers

VARIABLES
    \* @code wp.Count{x}.n
    n,
    \* @ghost
    seen,
    pc

vars == <<n, seen, pc>>

T == {{"t1", "t2"}}

Init == n = 0 /\ seen = [t \in T |-> 0] /\ pc = [t \in T |-> "read"]

\* @code wp.Count{x}.bump
\* @at src/main/java/wp/Count{x}.java: long v = n; within Count{x}.bump
Read(t) == pc[t] = "read" /\ seen' = [seen EXCEPT ![t] = n] /\ pc' = [pc EXCEPT ![t] = "write"] /\ UNCHANGED n

\* @code wp.Count{x}.bump
\* @at src/main/java/wp/Count{x}.java: n = v + 1; within Count{x}.bump
Write(t) == pc[t] = "write" /\ n' = seen[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED seen

Done == (\A t \in T : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in T : Read(t) \/ Write(t)) \/ Done

Spec == Init /\ [][Next]_vars

\* Both bumps land.
Both == (\A t \in T : pc[t] = "done") => n = 2
====
"""


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _check(q, x: str):
    f = f"wp.Count{x}.bump"
    return _contexts_check(q, [f], [f], "a", "b", frozenset({f"wp.Count{x}.n"}))


def test_a_pool_of_eight_started_from_a_public_method_confirms_with_its_condition(q, tmp_path):
    spec, cfg = tmp_path / "Bumps.tla", tmp_path / "Bumps.cfg"
    spec.write_text(SPEC.format(x="A"))
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Both\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant"
    c = confirm_counterexample(q, run, spec, cfg)
    assert c.verdict == "confirmed"
    assert any("an executor of 8 workers" in d and "Sized.go is called again" in d and "two of its tasks run at once" in d
               for d in c.depends_on)


def test_an_unknown_size_names_the_size_condition(q):
    ck = _check(q, "B")
    assert ck.status == "depends" and "Unknown.go is called again" in ck.reason
    assert "the executor has more than one worker (its size is not known to the facts)" in ck.reason


def test_the_common_pool_is_many_workers(q):
    ck = _check(q, "C")
    assert ck.status == "depends" and "an executor of many workers" in ck.reason
    assert q.pool_size("pool:wp.Common.go$lambda@9:36") == ["many"]


def test_a_periodic_start_stays_uncertain(q):
    ck = _check(q, "D")
    assert ck.status == "uncertain" and "two of its tasks run at once" not in ck.reason


def test_a_pool_started_only_from_a_constructor_that_runs_once_stays_uncertain(q):
    ck = _check(q, "E")
    assert ck.status == "uncertain" and "two of its tasks run at once" not in ck.reason


def test_a_one_worker_pool_is_still_refuted(q):
    assert _check(q, "F").status == "refuted"


def test_a_size_assigned_in_the_constructor_is_known(q):
    ck = _check(q, "G")
    assert ck.status == "depends" and "an executor of 3 workers" in ck.reason


def test_each_start_row_names_its_executor_field():
    raw = extract(ROOT, JAR)
    by = {s["function"]: s.get("executor") for s in raw["starts"]}
    assert by["wp.Sized.go"] == "wp.Sized.pool"
    assert by["wp.Unknown.go"] == "wp.Unknown.pool"
    assert by["wp.Common.go"] is None                       # CompletableFuture.runAsync: no receiver field
    assert all("executor" in s for s in raw["starts"])
    keys = {k for s in raw["starts"] for k in s}
    assert keys == {"api", "executor", "file", "function", "kind", "line", "targets", "text", "workers"}
    assert json.dumps(raw["starts"], sort_keys=True)        # serialisable, as the raw document must be

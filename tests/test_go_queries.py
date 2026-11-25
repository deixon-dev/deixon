"""GoQueries answers the confirmation questions from Go facts (one test per query)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "go" / "confirm"
PAT = Path(__file__).parent / "fixtures" / "go" / "patterns"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def q():
    from deixon_engine.queries import GoQueries
    return GoQueries(FIX)


@pytest.fixture(scope="module")
def qp():
    from deixon_engine.queries import GoQueries
    return GoQueries(PAT)


def test_language_and_name(q):
    assert q.language == "go" and q.name("Run$func#16:5") == "Run$func@16:5"
    assert q.name("Add#12") == "Add" and q.is_function("Add") and not q.is_function("Nope")


def test_contexts_one_thread_and_entry_locks(q):
    assert q.contexts("Bump") == {"caller"} and q.one_thread("caller") is False
    assert q.one_thread("nope") is None
    assert q.one_thread("thread:Run$func@16:5") is None
    assert "mutex:Counter.mu" in q.entry_locks("Counter.addLocked", "caller")


def test_region_region_locks_and_span(q):
    assert set(q.region("Run")) >= {"Run", "Add"}
    assert set(q.region("Run$func@16:5")) >= {"Run$func@16:5", "Add"}
    assert q.region_locks("TakeAB") == {"mutex:muA", "mutex:muB"}
    assert q.span("Add")[0] < q.span("Add")[1] and q.span("Nope") is None


def test_held_at_before_and_after_the_lock_line(q):
    sure, _ = q.held_at("Counter.Inc", 29)
    assert sure == frozenset({"mutex:Counter.mu"})
    sure, _ = q.held_at("Counter.Inc", 28, before=True)
    assert sure == frozenset()


def test_function_at_prefers_the_enclosing_code(q):
    assert q.function_at("counter.go", 8) == "Add"
    assert q.function_at("counter.go", 16) == "Run"
    assert q.function_at("counter.go", 17) == "Run$func@16:5"
    assert q.function_at("counter.go", 9999) is None


def test_interleaving_is_always_a_point(q):
    from deixon_engine.queries import GMM
    assert q.interleaving_point("Add", "Bump") == (True, GMM)


def test_writes_makes_call_and_unresolved(q):
    assert {(s.function, s.line) for s in q.writes("Run", "Total")} >= {("Add", 8)}
    m = q.makes_call("Run", "Add")
    assert m.made and m.how == "resolved" and m.sites
    assert not q.makes_call("Run", "Nope.Nope").made
    assert q.unresolved_calls("TakeAB") == []
    assert q.unresolved_calls("Run") != []


def test_is_lock_and_window(q):
    assert q.is_lock("mutex:muA") and not q.is_lock("Total")
    w = q.window([("Add", 1, 100)])
    assert "Total" in w["writes"] and w["locks"] == set()


def test_pools_are_empty(q):
    assert q.pool_size("anything") == [] and q.pool_starts("anything") == []


def test_blocking_at_lock_channel_select_and_waitgroup(q, qp):
    b = q.blocking_at("TakeAB", 57)
    assert b["how"] == "lock" and b["lock"] == "mutex:muB" and b["assumption"] is None
    assert q.blocking_at("TakeAB", 5) is None
    r = qp.blocking_at("SelectLoop", 32)
    assert r["how"] == "call" and "channel recv" in r["what"] and r["assumption"]
    s = qp.blocking_at("SelectLoop", 29)
    assert s["how"] == "call" and "no default arm" in s["what"] and s["assumption"]
    assert qp.blocking_at("SelectDefault", 72) is None
    w = q.blocking_at("RunWg", 84)
    assert w["how"] == "call" and "WaitGroup" in w["assumption"]
    v = qp.blocking_at("SendAfterClose", 20)
    assert v is None or v["how"] in ("call", "via")


def test_flows_unknown_and_guards_empty(q):
    from deixon_engine.queries import Site
    assert q.flows(Site("Add", "counter.go", 8), Site("Add", "counter.go", 8)).answer == "unknown"
    assert q.guards("Add", 8) == []

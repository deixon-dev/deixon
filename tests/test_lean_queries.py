"""LeanQueries answers the confirmation questions from Lean facts (one test per query)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"

pytestmark = pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                                reason="needs the Lean toolchain")


@pytest.fixture(scope="module")
def q():
    from deixon_engine.index import lean
    from deixon_engine.queries import LeanQueries
    lean._ensure_build(FIX)      # tests build fixtures knowingly; the product path never builds
    return LeanQueries(FIX)


def test_language_and_name(q):
    assert q.language == "lean" and q.name("Confirm.incr#64") == "Confirm.incr"
    assert q.is_function("Confirm.incr") and not q.is_function("Confirm.Nope")


def test_contexts_and_one_thread(q):
    assert q.contexts("Confirm.incr") >= {"caller", "thread:Confirm.incr"}
    assert q.one_thread("caller") is False
    assert q.one_thread("thread:Confirm.incr") is None
    assert q.one_thread("nope") is None


def test_region_and_span(q):
    assert set(q.region("Confirm.race")) >= {"Confirm.race", "Confirm.incr", "Confirm.readCounter",
                                             "Confirm.mkCounter"}
    s = q.span("Confirm.incr")
    assert s[0] < s[1] and q.span("Confirm.Nope") is None


def test_function_at_prefers_the_innermost_code(q):
    assert q.function_at("Confirm.lean", 11) == "Confirm.sorryNum"
    assert q.function_at("Confirm.lean", 75) == "Confirm.race"
    assert q.function_at("Confirm.lean", 9999) is None


def test_interleaving_is_always_a_point(q):
    from deixon_engine.queries import LMM
    assert q.interleaving_point("Confirm.incr", "Confirm.readCounter") == (True, LMM)


def test_writes_reads_and_makes_call(q):
    assert {(s.function, s.line) for s in q.writes("Confirm.incr", "VAR(r)")} == {("Confirm.incr", 68)}
    assert {(s.function, s.line) for s in q.reads("Confirm.readCounter", "VAR(r)")} == {
        ("Confirm.readCounter", 72)}
    m = q.makes_call("Confirm.race", "Confirm.incr")
    assert m.made and m.how == "resolved" and m.sites
    assert not q.makes_call("Confirm.race", "Confirm.Nope").made
    assert q.unresolved_calls("Confirm.incr") == []


def test_is_lock_and_window(q):
    assert not q.is_lock("VAR(r)")
    w = q.window([("Confirm.incr", 1, 100)])
    assert "VAR(r)" in w["writes"] and w["locks"] == set() and w["unresolved"] == []


def test_blocking_answers_joins_by_function(q):
    b = q.blocking_at("Confirm.awaitTask", 81)
    assert b["how"] == "call" and b["lock"] is None
    assert b["what"] == "Task.get VAR(t) in Confirm.awaitTask"
    assert "not necessarily at line 81" in b["assumption"]
    assert "returns at once on a finished task" in b["assumption"]
    assert q.blocking_at("Confirm.waitTask", 84)["how"] == "call"
    assert q.blocking_at("Confirm.waitAnyTask", 90)["how"] == "call"
    assert q.blocking_at("Confirm.waitRestTask", 92)["how"] == "call"
    v = q.blocking_at("Confirm.runAwait", 94)
    assert v["how"] == "via" and "Confirm.awaitTask" in v["what"] and "Task.get" in v["what"]
    assert q.blocking_at("Confirm.incr", 68) is None
    assert q.blocking_at("Confirm.Nope", 1) is None


def test_guards_and_flows_are_still_v0_unknowns(q):
    from deixon_engine.queries import Site
    assert q.guards("Confirm.incr", 68) == []
    a = Site("Confirm.incr", "Confirm.lean", 68)
    assert q.flows(a, a).answer == "unknown"
    assert q.pool_size("thread:Confirm.incr") == [] and q.pool_starts("thread:Confirm.incr") == []

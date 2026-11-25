"""A race in a project container class also names the container's first callers outside its family
Fixture: ``tests/fixtures/java/container``."""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.survey.slices import propose_slices

ROOT = Path(__file__).parent / "fixtures" / "java" / "container"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
FAMILY = ("ct.Bag.", "ct.Stack.")


def _proposals(inp) -> list[dict]:
    d = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns, census_risk=inp.census_risk,
                       root=ROOT, history_root=None, limit=None).to_dict()
    return d["scored_proposals"] + d["pattern_proposals"]


@pytest.fixture(scope="module")
def inp():
    return java_inputs(ROOT)


@pytest.fixture(scope="module")
def props(inp):
    return {p["state"][0]: p for p in _proposals(inp)}


def test_containers_are_collections_and_their_subclasses(inp):
    assert inp.facts._derived["containers"] == ["ct.Bag", "ct.Stack"]


def test_the_outside_callers_join_the_location(props):
    p = props["ct.Bag.size"]
    assert p["container_callers"] == {"ct.Bag.push": ["ct.Holder.scan", "ct.Holder.stackIt", "ct.Holder.track"],
                                      "ct.Bag.remove": ["ct.Holder.untrack"]}
    assert {"ct.Holder.track", "ct.Holder.untrack", "ct.Holder.scan", "ct.Holder.stackIt"} <= set(p["functions"])


def test_the_family_is_climbed_through_not_reported(props):
    # push is called only by Bag.add, Bag.Cursor.stepIn (a nested class) and, through add, Stack.pushTwice (a
    # subclass): each is climbed through to the first caller outside the family
    callers = {g for v in props["ct.Bag.size"]["container_callers"].values() for g in v}
    assert not any(g.startswith(FAMILY) for g in callers)


def test_a_class_that_is_no_container_keeps_its_location(props):
    p = props["ct.Counter.n"]
    assert p["container_callers"] == {} and p["functions"] == ["ct.Counter.bump"]


def test_no_score_order_or_id_moves(inp):
    off = copy.copy(inp.facts)
    off._derived = dict(inp.facts._derived, containers=[])
    before = _proposals(type(inp)(inp.language, inp.index, off, inp.patterns, inp.census_risk))
    after = _proposals(inp)
    assert [(p["id"], p["rank"], p["score"], p["score_raw"]) for p in before] == \
        [(p["id"], p["rank"], p["score"], p["score_raw"]) for p in after]
    assert all(p["container_callers"] == {} for p in before)


def test_t1_a_java_why_names_the_memory_model_not_the_gil(props):
    # Java has no interpreter lock
    for p in props.values():
        assert "GIL" not in p["why"] and "Java memory model" in p["why"]


def test_o1a_each_container_caller_names_its_holder(props):
    # the receiver each caller reaches the container through
    assert props["ct.Bag.size"]["container_holders"] == {"ct.Holder.scan": ["items"], "ct.Holder.stackIt": ["stack"],
                                                         "ct.Holder.track": ["items"], "ct.Holder.untrack": ["items"]}
    assert props["ct.Counter.n"]["container_holders"] == {}


def test_o1a_call_holder_reads_the_receiver_as_written():
    from deixon_engine.survey.slices import call_holder
    assert call_holder("openStatements.add(statement)") == "openStatements"
    assert call_holder("this.items.cursor().stepIn(s)") == "items"
    assert call_holder("push(t)") is None

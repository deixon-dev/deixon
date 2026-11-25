"""The ``inputs_from_raw`` Node track (contexts flow, pairing stays a safe unknown here)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from deixon_engine.facts.raw import LIMITS, inputs_from_raw, node_census
from deixon_engine.index.node_extract import extract_tree

FIX = Path(__file__).parent / "fixtures" / "node"
AREAS = ["commonjs", "esm", "workers", "async", "cluster", "classes", "package", "access"]


@pytest.fixture(scope="module", params=AREAS)
def inp(request):
    area = request.param
    return area, inputs_from_raw(extract_tree(FIX / area), FIX / area)


def test_facts_flow_on_every_fixture(inp):
    area, ix = inp
    assert ix.language == "node", area
    assert ix.index.symbols, area
    assert ix.facts.contexts, area
    assert ix.patterns == [] and ix.census_risk is not None, area


def test_candidates_flow_where_the_model_admits(inp):
    # heap-aware pairing replaced the earlier suppression pin (no candidates anywhere): the async counter RMW crosses an
    # await and pairs; every other fixture's conflicts lack awaits (loop) or shared keys (heaps).
    area, ix = inp
    if area == "async":
        assert [(c.state, c.kind) for c in ix.facts.candidates] == \
            [("store.pending", "caller-read-then-write")], area
    elif area == "workers":
        assert [(c.state, c.kind) for c in ix.facts.candidates] == \
            [("timers.usage", "caller-read-then-write"),
             ("timers.workers", "caller-read-then-write")], area
    else:
        assert ix.facts.candidates == [], area


def test_node_never_asks_sharing_questions(inp):
    area, ix = inp
    assert ix.facts.questions == [], area
    assert all(c.question == "" and c.depends_on_sharing is False for c in ix.facts.candidates), area


def test_worker_starts_form_thread_contexts():
    ix = inputs_from_raw(extract_tree(FIX / "workers"), FIX / "workers")
    threads = [c for c in ix.facts.contexts if c.kind == "thread"]
    assert [(c.id, c.entries) for c in threads] == [("thread:main.$init", ["main.$init"]),
                                                   ("thread:sab_flow.$init", ["sab_flow.$init"])]


def test_process_starts_form_no_contexts():
    for area in ["cluster", "classes"]:
        ix = inputs_from_raw(extract_tree(FIX / area), FIX / area)
        assert [c.id for c in ix.facts.contexts] == ["caller"], area


def test_listener_named_bases_mint_no_callback_contexts():
    ix = inputs_from_raw(extract_tree(FIX / "classes"), FIX / "classes")
    assert [c for c in ix.facts.contexts if c.kind == "callback"] == []


def test_no_false_thread_safety_intent():
    ix = inputs_from_raw(extract_tree(FIX / "classes"), FIX / "classes")
    assert ix.facts._derived["intent"] == {}


def test_limits_name_the_n1_unknowns():
    assert len(LIMITS["node"]) == 4 and all(l.startswith("v0: ") for l in LIMITS["node"])
    ix = inputs_from_raw(extract_tree(FIX / "access"), FIX / "access")
    assert ix.facts.limits == LIMITS["node"]


def test_census_counts_a_node_tree():
    out = json.loads(node_census(extract_tree(FIX / "workers"), FIX / "workers").to_json())
    assert out["boundary"]["denominator"] == "this tree holds 1 package(s), 6 JS/TS file(s), 1 bundle(s)"
    assert out["boundary"]["switch_note"].startswith("Node: no interpreter lock")
    assert out["concurrency"] == {"candidates": 2, "contexts": 3, "questions": 0, "unresolved_calls": 5}
    # uncalled()'s postMessage + drive()'s param-held emit/far + timers' push/pop on module vars: unknown receivers,
    # counted not rowed (by design; mutator writes still emit)
    assert out["boundary"]["history"] == "none: the Node census reads no history"

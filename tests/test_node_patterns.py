"""Node dispatcher pattern detectors (``facts/node_patterns.py``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.facts.node_patterns import _callee_key, node_patterns
from deixon_engine.index.node_extract import extract_tree

FIX = Path(__file__).parent / "fixtures" / "node" / "patterns"


@pytest.fixture(scope="module")
def raw():
    return extract_tree(FIX)


@pytest.fixture(scope="module")
def patterns(raw):
    return {(p.kind, p.function): p for p in node_patterns(raw)}


def test_uneven_removal_fires_and_balanced_is_quiet(patterns):
    assert ("listener-removed-unevenly", "lane.severLane") in patterns
    p = patterns["listener-removed-unevenly", "lane.severLane"]
    assert p.property == "exactly-once" and "upgradeLane" in p.evidence
    assert ("listener-removed-unevenly", "lane.unlinkDuct") not in patterns
    assert not [k for k, f in patterns if k == "listener-removed-unevenly" and "Pipe" in f]


def test_remove_all_and_unattributed_removals_silence(patterns):
    assert not [k for k, f in patterns if k == "listener-removed-unevenly" and "Flume" in f]
    assert not [k for k, f in patterns if k == "listener-removed-unevenly" and "Chute" in f]


def test_shared_teardown_fires_and_fan_out_is_quiet(patterns):
    assert ("sibling-teardown-sharing", "gate.onOpen") in patterns
    p = patterns["sibling-teardown-sharing", "gate.onOpen"]
    assert p.property == "lost update" and "releaseGate" in p.evidence
    assert "gate.onShut" in p.functions
    assert not [k for k, f in patterns if k == "sibling-teardown-sharing" and "Dock" in f]
    assert not [k for k, f in patterns if k == "sibling-teardown-sharing" and "Solo" in f]


def test_callee_key_prefers_resolved_target():
    assert _callee_key({"targets": ["m.F"], "recv": "x", "method": "close"}) == ("target", "m.F")
    assert _callee_key({"targets": [], "recv": "s1", "method": "close"}) == ("text", "s1", "close")
    assert _callee_key({"targets": [], "recv": "s2", "method": "close"}) == ("text", "s2", "close")
    assert _callee_key({"targets": [], "recv": "?", "method": "<arg:on>"}) is None


def test_destroy_then_redrive_fires_and_guarded_is_quiet(patterns):
    assert ("destroy-then-redrive", "revive.revive") in patterns
    p = patterns["destroy-then-redrive", "revive.revive"]
    assert p.property == "lost update" and "connect" in p.evidence
    assert ("destroy-then-redrive", "revive.reviveClean") not in patterns
    assert ("destroy-then-redrive", "revive.halt") not in patterns


def test_unresolvable_callback_reads_as_absent(patterns):
    assert ("destroy-then-redrive", "revive.quench") in patterns


def test_node_arm_wires_all_three_kinds(raw):
    from deixon_engine.facts.raw import inputs_from_raw
    pats = inputs_from_raw(raw, FIX).patterns
    assert {p.kind for p in pats} == {
        "listener-removed-unevenly", "sibling-teardown-sharing", "destroy-then-redrive"}

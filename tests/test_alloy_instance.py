"""``alloy_check`` returns the counterexample, in lines a person can read. Models: the Java walkthrough's (``tools/dev/walkthrough/specs/``) and two
small ones written here."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.checker.alloy import render_instance
from deixon_engine.mcp.server import build_server

SPECS = Path(__file__).resolve().parents[1] / "tools" / "dev" / "walkthrough" / "specs"
pytestmark = pytest.mark.skipif(shutil.which("java") is None, reason="needs java and Alloy")
PLAIN = """module Plain
sig Node { next: lone Node }
run Some { some Node } for 2
-- No node is its own successor.
assert NoSelf { all n: Node | n.next != n }
check NoSelf for 2
"""


def _check(model: Path) -> dict:
    return build_server(prerequisite_problems=[])._tool_manager._tools["alloy_check"].fn(model=str(model),
                                                                                           mode="deixon")


def test_the_walkthrough_s_counterexample_shows_a_seat_in_two_sections(tmp_path):
    m = tmp_path / "VenueStruct.als"
    shutil.copy(SPECS / "VenueStruct.bug.als", m)
    out = build_server(prerequisite_problems=[])._tool_manager._tools["alloy_check"].fn(model=str(m), mode="code")
    lines = out["counterexample"]["NoDangling"]["lines"]
    assert lines[0].startswith("order: State$0 < State$1")
    assert any("seatsIn = {Section$0->Seat$0, Section$1->Seat$0}" in x for x in lines)
    assert out["counterexample"]["NoDangling"]["instance"]["sigs"]


def test_a_clean_model_has_no_counterexample(tmp_path):
    m = tmp_path / "VenueStruct.als"
    shutil.copy(SPECS / "VenueStruct.fixed.als", m)
    out = build_server(prerequisite_problems=[])._tool_manager._tools["alloy_check"].fn(model=str(m), mode="code")
    assert out["outcome"] == "clean" and "counterexample" not in out


def test_a_model_without_an_ordering_renders_each_atom_and_its_fields(tmp_path):
    m = tmp_path / "Plain.als"
    m.write_text(PLAIN)
    lines = _check(m)["counterexample"]["NoSelf"]["lines"]
    assert not any(x.startswith("order:") for x in lines)
    assert any(x.startswith("Node$") and "next = {Node$" in x for x in lines)


def test_the_ordering_module_s_own_sigs_and_fields_are_left_out():
    inst = {"sigs": {"this/S": [["S$0"], ["S$1"]], "ordering/Ord": [["ordering/Ord$0"]]},
            "fields": {"this/S.x": [["S$1", "S$0"]], "ordering/Ord.First": [["ordering/Ord$0", "S$0"]],
                       "ordering/Ord.Next": [["ordering/Ord$0", "S$0", "S$1"]]}}
    assert render_instance(inst) == ["order: S$0 < S$1", "S$0: x = {}", "S$1: x = {S$0}"]

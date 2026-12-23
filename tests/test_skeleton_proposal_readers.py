"""A linked reader reaches the skeleton: generate_skeleton(slice=...) emits its action.

Fixture: ``tests/fixtures/java/readers`` (the Ledger proposal links ``tally``). The control
strips the reader from the proposal's functions and the action is gone: the reachability
runs through ``functions``, as specified.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.mcp.server import build_server
from deixon_engine.refine.begin import note_stateless
from deixon_engine.survey.slices import propose_slices, slices_dir, write_proposals

ROOT = Path(__file__).parent / "fixtures" / "java" / "readers"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


@pytest.fixture(scope="module")
def work():
    inp = java_inputs(ROOT)
    res = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                         census_risk=inp.census_risk, root=ROOT, history_root=None, limit=None)
    w = Path(tempfile.mkdtemp(prefix="rl7-")) / "readers"
    shutil.copytree(ROOT, w)
    note_stateless(str(w), "reader-linking tests run outside a run")
    write_proposals(w, res)
    by = {p.state[0]: p for p in res}
    return w, by["fx.Ledger.total"]


@pytest.fixture(scope="module")
def tools():
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _actions(text: str) -> list[str]:
    return [m.group(1) for ln in text.splitlines() if (m := re.match(r"(\w+)\(t\) ==", ln))]


def test_item7_the_linked_reader_gets_a_skeleton_action(work, tools):
    w, led = work
    assert "fx.Ledger.tally" in led.functions
    r = tools["generate_skeleton"].fn(root=str(w), bundle="fx", slice=led.id)
    assert "Tally" in _actions(r["text"])


def test_item7_control_without_the_reader_in_functions_there_is_no_action(work, tools):
    w, led = work
    p = slices_dir(w) / "proposals.json"
    saved = p.read_text()
    data = json.loads(saved)
    for x in data["scored_proposals"]:
        if x["id"] == led.id:
            x["functions"] = [f for f in x["functions"] if f != "fx.Ledger.tally"]
    p.write_text(json.dumps(data))
    try:
        r = tools["generate_skeleton"].fn(root=str(w), bundle="fx", slice=led.id)
        assert "Tally" not in _actions(r["text"])
    finally:
        p.write_text(saved)

"""MCP tools route Node trees to Node backends (and Python/Java/Go trees exactly as before)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "access"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "access"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "node dispatch tests run outside a run")
    return str(root)


def test_census_facts_coverage_and_propose_read_node(tree, tools):
    out = tools["census_report"].fn(root=tree)
    assert "JS/TS file(s)" in out["boundary"]["denominator"] and out["not_detected"].startswith("Node: no detector")
    facts = tools["concurrency_facts"].fn(root=tree)
    assert [c["id"] for c in facts["contexts"]] == ["caller"] and facts["candidates"] == []
    cov = tools["coverage"].fn(root=tree)
    assert cov["parse"]["files"] >= 1
    res = tools["propose_slices"].fn(root=tree, limit=5)
    assert res["scored_proposals"] == []  # facts flow, but nothing proposes yet


def test_first_look_runs_on_a_node_tree(tree, tools):
    rep = tools["first_look_report"].fn(root=tree)
    assert rep["service"] == "access" and rep["sections"]
    assert "JS/TS file(s)" in json.dumps(rep)
    assert rep["sections"]["1_bugs"] == [] and rep["sections"]["2_model_level_findings"] == []


def test_tree_inputs_and_stages_dispatch_node(tree):
    from deixon_engine.index.tree import tree_inputs, tree_index
    from deixon_engine.progress import count_files, propose_slices_stages
    assert tree_inputs(tree).language == "node" and tree_index(tree).language == "node"
    assert [n for n, _ in propose_slices_stages(root=tree)][0] == "extract"
    assert count_files(tree) >= 1


def test_non_node_trees_route_as_before(tmp_path, tools):
    from deixon_engine.mcp.server import _inputs_for
    py = tmp_path / "py"
    py.mkdir()
    (py / "a.py").write_text("X = 1\n")
    assert _inputs_for(str(py))[1] == "python"
    assert tree_inputs_none(py)


def tree_inputs_none(py):
    from deixon_engine.index.tree import tree_inputs
    return tree_inputs(py) is None

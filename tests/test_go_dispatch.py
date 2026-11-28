"""MCP tools route Go trees to Go backends (and Python/Java trees exactly as before)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "go" / "locks"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def tree(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "locks"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "go dispatch tests run outside a run")
    return str(root)


def test_census_facts_coverage_and_propose_read_go(tree, tools):
    out = tools["census_report"].fn(root=tree)
    assert "Go file(s)" in out["boundary"]["denominator"] and out["not_detected"].startswith("Go: no detector")
    facts = tools["concurrency_facts"].fn(root=tree)
    assert facts["language"] == "go" if "language" in facts else facts["contexts"]
    cov = tools["coverage"].fn(root=tree)
    assert cov["parse"]["files"] >= 1
    res = tools["propose_slices"].fn(root=tree, limit=5)
    assert res["scored_proposals"] and all("GIL" not in p["why"] for p in res["scored_proposals"])


def test_first_look_runs_on_a_go_tree(tree, tools):
    rep = tools["first_look_report"].fn(root=tree)
    assert rep["service"] == "locks" and rep["sections"]
    assert "Go file(s)" in json.dumps(rep)


def test_generate_skeleton_dispatches_go(tree, tools):
    """generate_skeleton resolves Go bundles and reaches the Go branch (not the Python index)."""
    from deixon_engine.index.go import go_inputs
    bundle = "+".join(go_inputs(tree).index.bundles[0])
    out = tools["generate_skeleton"].fn(root=tree, bundle=bundle,
                                        functions=["UnsafeInc", "Run"], module="LockSlice")
    # the "Go" marker used to come from the package-var degradation
    # note; the var resolves now, so the Go-branch evidence is its @code tag
    # (a Python index of this tree would be empty and declare nothing).
    assert out["module"] == "LockSlice" and "\\* @code bare" in out["text"]
    assert "bare" in out["text"]


def test_tree_inputs_and_stages_dispatch_go(tree):
    from deixon_engine.index.tree import tree_inputs, tree_index
    from deixon_engine.progress import count_files, propose_slices_stages
    assert tree_inputs(tree).language == "go" and tree_index(tree).language == "go"
    assert [n for n, _ in propose_slices_stages(root=tree)][0] == "extract"
    assert count_files(tree) >= 1

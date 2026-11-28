"""The session gate: stateful tools refuse where no run began, unless the root is
bypassed for one-shot use (note_stateless). A bypassed run can never complete."""

import ast
import asyncio
import json
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.refine.begin import RunNotBegun, note_stateless, require_run, run_state, stateless
from deixon_engine.mcp.server import build_server
from deixon_engine.workflow.resolution import workflow_done

SRC = Path(__file__).resolve().parent.parent / "src" / "deixon_engine"


def _call(tool, args, *, elicit=None):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy",
                          elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _person(typed):
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": typed})
    return person


def _fn(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


# ------------------------------------------------------------------ the gate


def test_stateful_tool_refuses_where_no_run_began(tmp_path):
    out = _call("report_finding", {"root": str(tmp_path), "title": "t", "status": "model-level finding",
                                   "subject": "S", "property": "P", "catalogue": "data-consistency"})
    assert out["refused"] == "RunNotBegun"
    assert "begin_run" in out["reason"] and "note_stateless" in out["reason"]


def test_gate_applies_to_direct_calls_too(tmp_path):
    out = _fn("report_finding")(root=str(tmp_path), title="t", status="model-level finding",
                                subject="S", property="P", catalogue="data-consistency")
    assert out["refused"] == "RunNotBegun"


def test_bypass_passes_the_gate(tmp_path):
    note_stateless(str(tmp_path), "one-shot probe in a test")
    out = _call("report_finding", {"root": str(tmp_path), "title": "t", "status": "model-level finding",
                                   "subject": "S", "property": "P", "catalogue": "data-consistency"})
    assert out.get("refused") != "RunNotBegun"
    assert out["status"] == "model-level finding"


def test_bypass_tool_refuses_an_empty_reason(tmp_path):
    out = _call("note_stateless", {"root": str(tmp_path), "reason": "  "})
    assert out["refused"] == "RunNotBegun"


def test_gate_raisers_fail_at_engine_level(tmp_path):
    with pytest.raises(RunNotBegun):
        require_run(str(tmp_path))
    with pytest.raises(RunNotBegun):
        note_stateless(str(tmp_path), "  ")


def test_missing_directory_passes_the_gate_to_the_tools_own_path_error(tmp_path):
    out = _call("mine_history", {"root": str(tmp_path / "missing")})
    assert out["refused"] == "InvalidPath"


def test_begin_run_clears_the_bypass(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    note_stateless(str(tmp_path), "one-shot first")
    assert stateless(str(tmp_path)) is not None
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("4"))
    assert out["status"] == "started", out
    assert stateless(str(tmp_path)) is None


def test_bypassed_run_cannot_complete(tmp_path):
    note_stateless(str(tmp_path), "one-shot use")
    with pytest.raises(Exception, match="can never complete"):
        workflow_done(str(tmp_path))


def test_begin_run_and_skill_tools_need_no_run(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("4"))
    assert out["status"] == "started", out
    listed = _call("read_skill", {})
    assert "start" in [s["name"] for s in listed["skills"]]
    assert _call("prerequisites", {})["ok"] is True


def test_gated_tool_schema_still_lists_its_params():
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return {t.name: t.input_schema for t in (await c.list_tools()).tools}
    schemas = asyncio.run(go())
    assert sorted(schemas["mine_history"]["properties"]) == ["max_commits", "root", "store", "top_idioms"]
    assert "root" in schemas["report_finding"]["properties"]
    assert "base_root" in schemas["review_diff"]["properties"]


def test_every_path_taking_tool_is_gated():
    """Mechanical: every @server.tool with a root-ish parameter carries @_needs_run.
    Exempt: begin_run (creates runs), note_stateless (the bypass), driver_envelope_info
    (its contract is never-refuses: the framework loop reads it pre-run)."""
    tree = ast.parse((SRC / "mcp" / "server.py").read_text())
    ungated = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not any(ast.unparse(d).startswith("server.tool") for d in node.decorator_list):
            continue
        if node.name in ("begin_run", "note_stateless", "driver_envelope_info"):
            continue
        args = [a.arg for a in node.args.args]
        if not any(a in ("root", "base_root", "head_root", "repo") for a in args):
            continue
        if not any(ast.unparse(d).startswith("_needs_run") for d in node.decorator_list):
            ungated.append(node.name)
    assert ungated == []

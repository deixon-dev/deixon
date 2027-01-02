"""Without Java, checking tools are withheld and always-available tools run.

A session with no Java at all can still record a confirmed finding with
``report_finding``: the always-available tools (findings, questions, hunt,
gate, miner) are registered even when the prerequisites fail. Record-only
tools also run headless through a spawned server.
"""

import asyncio

from mcp.client import Client

from deixon_engine.mcp import server as srv
from deixon_engine.mcp.headless import call_tool

NO_JAVA = ["Java 17 or later is required: java is not installed or not on PATH; no verdict is possible"]


def _listed(server):
    async def go():
        async with Client(server, mode="legacy") as c:
            return sorted(t.name for t in (await c.list_tools()).tools)
    return asyncio.run(go())


def test_a_gated_server_lists_the_record_only_tools_but_no_checking_tools():
    names = _listed(srv.build_server(prerequisite_problems=list(NO_JAVA)))
    assert names == ["accept_intent_item", "check_report_draft", "collect_issue_bundle", "driver_envelope_info",
                       "file_issue", "gate_change",
                       "gate_hook", "hunt_symptoms", "mine_history", "note_stateless", "open_questions",
                       "override_block", "override_regen", "prerequisites", "read_skill",
                       "record_disposition", "redact_issue_bundle", "report_finding", "review_issue_bundle",
                       "withdraw_finding"]
    assert "tla_check" not in names and "confirm_counterexample" not in names
    assert "verify_issue_repro" not in names


def test_report_finding_runs_without_java(tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "record-only tools run outside a run in tests")
    fn = srv.build_server(prerequisite_problems=list(NO_JAVA))._tool_manager._tools["report_finding"].fn
    rec = fn(root=str(tmp_path), title="stale entry survives", status="model-level finding",
             subject="Manager._dispatcher", property="NoStaleEntry", catalogue="data-consistency")
    assert rec["status"] == "model-level finding" and (tmp_path / ".deixon" / "findings.jsonl").exists()


def test_withdraw_and_open_questions_run_without_java(tmp_path, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "record-only tools run outside a run in tests")
    tools = srv.build_server(prerequisite_problems=list(NO_JAVA))._tool_manager._tools
    tools["report_finding"].fn(root=str(tmp_path), title="stale entry", status="model-level finding",
                               subject="S", property="P", catalogue="data-consistency")
    assert tools["open_questions"].fn(root=str(tmp_path)) == {"open": [], "next": "none open; re-run refine_done"}
    out = asyncio.run(tools["withdraw_finding"].fn(root=str(tmp_path), finding="stale entry",
                                                   reason="retracted"))          # async: it may ask the person
    assert out["withdrawn"]["record"] == "withdrawal"


def test_record_only_tools_run_headless(tmp_path):
    call_tool("note_stateless", {"root": str(tmp_path), "reason": "headless one-shot"})
    out = call_tool("report_finding",
                    {"root": str(tmp_path), "title": "stale entry", "status": "model-level finding",
                     "subject": "Manager._dispatcher", "property": "NoStaleEntry",
                     "catalogue": "data-consistency"})
    assert out["status"] == "model-level finding"

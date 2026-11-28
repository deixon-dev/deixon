"""``sv --list`` names every tool when Java is missing, and always-available tools run.

A ``--list`` showing only ``prerequisites`` (``ok: false``) gave no hint; a session with no Java at all
could not record a confirmed finding with ``report_finding``. The
always-available tools (findings, questions, hunt, gate, miner) are now registered even when the
prerequisites fail; ``--list`` still names every tool, marking the unavailable ones with the
reason; and calling a checking tool without Java says Java is missing instead of "no tool named".
"""

import asyncio
import json

from mcp.client import Client

from deixon_engine.mcp import cli
from deixon_engine.mcp import server as srv

NO_JAVA = ["Java 17 or later is required: java is not installed or not on PATH; no verdict is possible"]


def _no_java(monkeypatch):
    monkeypatch.setattr(srv, "check_prerequisites", lambda **k: list(NO_JAVA))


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
                       "redact_issue_bundle", "report_finding", "review_issue_bundle", "withdraw_finding"]
    assert "tla_check" not in names and "confirm_counterexample" not in names
    assert "verify_issue_repro" not in names


def test_report_finding_runs_without_java(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "record-only tools run outside a run in tests")
    fn = srv.build_server(prerequisite_problems=list(NO_JAVA))._tool_manager._tools["report_finding"].fn
    rec = fn(root=str(tmp_path), title="stale entry survives", status="model-level finding",
             subject="Manager._dispatcher", property="NoStaleEntry", catalogue="data-consistency")
    assert rec["status"] == "model-level finding" and (tmp_path / ".deixon" / "findings.jsonl").exists()


def test_withdraw_and_open_questions_run_without_java(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "record-only tools run outside a run in tests")
    tools = srv.build_server(prerequisite_problems=list(NO_JAVA))._tool_manager._tools
    tools["report_finding"].fn(root=str(tmp_path), title="stale entry", status="model-level finding",
                               subject="S", property="P", catalogue="data-consistency")
    assert tools["open_questions"].fn(root=str(tmp_path)) == {"open": []}
    out = asyncio.run(tools["withdraw_finding"].fn(root=str(tmp_path), finding="stale entry",
                                                   reason="retracted"))          # async: it may ask the person
    assert out["withdrawn"]["record"] == "withdrawal"


def test_list_without_java_names_every_tool_with_the_reason(monkeypatch):
    _no_java(monkeypatch)
    code, out = cli._call(["--list"])
    assert code == 0
    assert out.splitlines()[0].startswith("checking tools unavailable: Java 17 or later is required: ")
    assert ("always-available tools still run: accept_intent_item, check_report_draft, collect_issue_bundle, "
            "driver_envelope_info, file_issue, "
            "gate_change, gate_hook, hunt_symptoms, mine_history, note_stateless, open_questions, override_block, override_regen, "
            "read_skill, redact_issue_bundle, report_finding, review_issue_bundle, "
            "withdraw_finding") in out.splitlines()[0]
    by_name = {l.split(":")[0]: l for l in out.splitlines()[1:] if not l.startswith(" ")}
    assert by_name["tla_check"].endswith("[unavailable]") and by_name["module_check"].endswith("[unavailable]")
    for name in ("prerequisites", "report_finding", "withdraw_finding", "open_questions"):
        assert not by_name[name].endswith("[unavailable]"), name


def test_calling_a_checking_tool_without_java_names_java(monkeypatch):
    _no_java(monkeypatch)
    code, out = cli._call(["tla_check", json.dumps({"module": "M.tla", "cfg": "M.cfg"})])
    assert code == 2
    assert "tla_check is unavailable: Java 17 or later is required: " in out["error"]
    assert "always-available tools still run" in out["error"]


def test_an_unknown_tool_is_still_unknown_without_java(monkeypatch):
    _no_java(monkeypatch)
    code, out = cli._call(["no_such_tool"])
    assert code == 2 and out == {"error": "no tool named 'no_such_tool'; --list shows them"}


def test_help_for_an_unavailable_tool_still_shows_its_parameters(monkeypatch):
    _no_java(monkeypatch)
    code, out = cli._call(["tla_check", "--help"])
    assert code == 0 and "tla_check(module" in out and "model-check" in out


def test_a_record_only_tool_runs_from_the_shell_without_java(monkeypatch, tmp_path):
    _no_java(monkeypatch)
    code, _ = cli._call(["note_stateless", json.dumps({"root": str(tmp_path), "reason": "shell one-shot"})])
    assert code == 0
    code, out = cli._call(["report_finding", json.dumps(
        {"root": str(tmp_path), "title": "stale entry", "status": "model-level finding",
         "subject": "Manager._dispatcher", "property": "NoStaleEntry", "catalogue": "data-consistency"})])
    assert code == 0 and out["status"] == "model-level finding"

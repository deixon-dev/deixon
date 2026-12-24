"""Fresh readers through the MCP server: the new tools are registered, questions carry their origin, open questions from
different origins about one requirement are listed together, and done_check holds on owed fresh readings."""

from deixon_engine import judge as jd
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.mcp.server import build_server

REQ = "R1. Every expense has one owner.\n"
MODEL = "sig Employee {}\nsig Expense { owner: set Employee }\n-- @req R1\nfact One { all e: Expense | one e.owner }\n" \
        "run {} for 3\n"


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def test_eg1_tools_are_registered():
    tools = set(build_server(prerequisite_problems=[])._tool_manager._tools)
    assert {"reader_brief", "compare_readings", "record_reading", "read_egm_source", "export_for_egm"} <= tools


def test_open_questions_carry_origin_and_group_by_requirement(tmp_path):
    log = QuestionLog(tmp_path)
    log.ask("allowed", "May an expense have no owner?", ["R1"])
    log.ask("reading-differs", "Does 'one owner' mean exactly one?", ["R1"])
    log.ask("unclear", "What is an owner?", ["R2"])
    out = _tool("open_questions")(str(tmp_path))
    origins = {q["kind"]: q["origin"] for q in out["open"] if q.get("tool") == "ask_user"}
    assert origins == {"allowed": "checker", "reading-differs": "fresh reader, judged by Alloy",
                       "unclear": "fresh reader (advisory)"}
    assert list(out["ask_together"]) == ["R1"] and len(out["ask_together"]["R1"]) == 2


def test_set_integration_takes_egm_options_and_refuses_unknown_ones(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "readings tests run outside a run")
    rec = _tool("set_integration")(str(tmp_path), "egm", True, {"upstream": True, "downstream": True})
    assert rec["options"]["egm"] == {"upstream": True, "downstream": True}
    assert "refused" in _tool("set_integration")(str(tmp_path), "egm", True, {"bogus": True})
    assert "refused" in _tool("read_egm_source")(str(tmp_path))          # chosen, but no EGM docs here


def test_done_check_holds_on_owed_fresh_readings_only_when_chosen(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.delenv(jd.READER_ENV, raising=False)
    monkeypatch.delenv(jd.JUDGE_ENV, raising=False)
    monkeypatch.delenv(jd.KEY_ENV, raising=False)
    note_stateless(str(tmp_path), "readings tests run outside a run")
    (tmp_path / "req.md").write_text(REQ)
    (tmp_path / "m.als").write_text(MODEL)
    done = _tool("done_check")
    first = done(str(tmp_path / "m.als"), str(tmp_path / "req.md"), str(tmp_path))
    assert not any("fresh" in r for r in first["reasons"])
    _tool("set_integration")(str(tmp_path), "fresh-readers", True)
    held = done(str(tmp_path / "m.als"), str(tmp_path / "req.md"), str(tmp_path))
    assert not held["done"] and sum("fresh" in r for r in held["reasons"]) == 1
    assert any(r.startswith("readers-unproven:") for r in held["reasons"])

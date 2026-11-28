"""The prose gate (check_report_draft): solver syntax never reaches the person, owed
phrases are present, and quoted findings match the log."""

import json
from pathlib import Path

from deixon_engine.refine.begin import note_stateless
from deixon_engine.mcp.server import build_server
from deixon_engine.repro import FindingLog
from deixon_engine.review.prose import check_draft


def _fn(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _finding(tmp_path: Path) -> dict:
    return FindingLog(tmp_path).report(title="stale entry survives", status="model-level finding",
                                       subject="Manager._dispatcher", property="NoStaleEntry",
                                       catalogue="data-consistency")


def test_clean_draft_passes_and_is_recorded(tmp_path):
    note_stateless(str(tmp_path), "one-shot draft in a test")
    found = _finding(tmp_path)
    out = _fn("check_report_draft")(root=str(tmp_path), kind="finding",
                                    text="A dismissed manager keeps dispatching; the finding stands as recorded.",
                                    must_contain=["keeps dispatching"],
                                    quotes=[{"finding": found["index"], "status": "model-level finding"}])
    assert out == {"pass": True, "reasons": []}
    drafts = (tmp_path / ".deixon" / "drafts.jsonl").read_text()
    assert '"kind": "finding"' in drafts


def test_solver_syntax_fails_the_draft(tmp_path):
    note_stateless(str(tmp_path), "one-shot draft in a test")
    for leak, what in (("Expense$0 dispatches", "Alloy atom"),
                       ('status = [e1 |-> "draft"]', "maplet"),
                       ('Reject("e2","d") shows it', "Reject")):
        out = _fn("check_report_draft")(root=str(tmp_path), kind="finding", text=leak)
        assert out["pass"] is False, leak
        assert any(what in r for r in out["reasons"]), out


def test_missing_phrase_and_misquoted_finding_fail(tmp_path):
    note_stateless(str(tmp_path), "one-shot draft in a test")
    found = _finding(tmp_path)
    out = check_draft(tmp_path, "finding", "A manager keeps dispatching.",
                      must_contain=["branch conditions checked only in part"])
    assert out["pass"] is False
    assert any("in those words" in r for r in out["reasons"])
    out = check_draft(tmp_path, "finding", "A manager keeps dispatching.",
                      quotes=[{"finding": found["index"], "status": "bug"}])
    assert out["pass"] is False
    assert any("misstates" in r and "model-level finding" in r for r in out["reasons"])
    out = check_draft(tmp_path, "finding", "A manager keeps dispatching.",
                      quotes=[{"finding": 99, "status": "bug"}])
    assert any("no finding in force" in r for r in out["reasons"])


def test_draft_tool_needs_a_run_or_bypass(tmp_path):
    out = _fn("check_report_draft")(root=str(tmp_path), kind="finding", text="plain words")
    assert out["refused"] == "RunNotBegun"


def _confirm(tmp_path: Path, cid="c1", verdict="confirmed"):
    p = tmp_path / ".deixon" / "confirmations.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps({"id": cid, "verdict": verdict}) + "\n")


def test_quoted_confirmation_must_resolve_with_matching_verdict(tmp_path):
    note_stateless(str(tmp_path), "one-shot draft in a test")
    found = _finding(tmp_path)
    _confirm(tmp_path)
    out = check_draft(tmp_path, "finding", "Confirmed statically.",
                      quotes=[{"finding": found["index"], "status": "model-level finding",
                               "confirmation": "c1", "verdict": "confirmed"}])
    assert out == {"pass": True, "reasons": []}
    out = check_draft(tmp_path, "finding", "Confirmed statically.",
                      quotes=[{"finding": found["index"], "status": "model-level finding",
                               "confirmation": "c9", "verdict": "confirmed"}])
    assert out["pass"] is False
    assert any("no confirmation" in r for r in out["reasons"])
    out = check_draft(tmp_path, "finding", "Confirmed statically.",
                      quotes=[{"finding": found["index"], "status": "model-level finding",
                               "confirmation": "c1", "verdict": "refuted"}])
    assert out["pass"] is False
    assert any("misstates" in r and "confirmed" in r for r in out["reasons"])
    out = check_draft(tmp_path, "finding", "Confirmed statically.",
                      quotes=[{"finding": found["index"], "status": "model-level finding",
                               "verdict": "confirmed"}])
    assert out["pass"] is False
    assert any("confirmation id" in r for r in out["reasons"])

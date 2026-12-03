"""Review judge contracts: briefs, validation, agreement, hand-back round trips.

Code-side only: these contracts define the calls; no caller is migrated.
Finding triage judges finding records only, never proposal text (that would
collide with the parked screening wiring).
"""

from __future__ import annotations

import json

import pytest

from deixon_engine.judge import (
    JUDGE_ENV,
    KEY_ENV,
    READER_ENV,
    JudgeCall,
    JudgeRefused,
    _calibration_gate,
    _check_schema_shape,
    judge,
)
from deixon_engine.layout import state_path
from deixon_engine.survey.review_contracts import (
    COMPARISON_CONTRACT,
    COMPARISON_SCHEMA,
    TRIAGE_CONTRACT,
    TRIAGE_SCHEMA,
    comparison_agrees,
    comparison_brief,
    comparison_call,
    triage_agrees,
    triage_brief,
    triage_call,
    validate_comparison_output,
    validate_triage_output,
)

REQUIREMENTS = {"R1": "no cart oversells", "R2": "stock never negative"}
READING_A = "-- @reading a1b2c3d4e5f6\nfact NoOversell { all c: Cart | c.items in Stock }"
READING_B = "-- @reading 9f8e7d6c5b4a\nfact NoOversell { all c: Cart | c.items in Stock }\nfact StockFloor { all s: Stock | s.qty >= 0 }"
FINDING = {"index": 3, "title": "lost update on cart", "status": "bug",
           "subject": "shop/cart.py", "property": "NoOversell", "catalogue": "lost-update",
           "reproduction": "rep-9", "confirmation": None, "evidence": "reproduced on the code",
           "kind": "race", "profile": "none"}
EVIDENCE = {"rep-9": "replay: two threads append; cart shows 1 item, stock shows 0"}


def _hermetic_env(monkeypatch):
    monkeypatch.delenv(JUDGE_ENV, raising=False)
    monkeypatch.delenv(KEY_ENV, raising=False)
    monkeypatch.delenv(READER_ENV, raising=False)
    monkeypatch.delenv("DEIXON_JUDGE_FRESH", raising=False)


def test_contracts_are_shaped_and_unknown_to_the_table():
    for schema in (COMPARISON_SCHEMA, TRIAGE_SCHEMA):
        _check_schema_shape(schema)
    assert len({COMPARISON_CONTRACT, TRIAGE_CONTRACT}) == 2
    for version in (COMPARISON_CONTRACT, TRIAGE_CONTRACT):
        skip, flag, _ = _calibration_gate(version, "any-model")
        assert skip is None and flag == "uncalibrated-judgment"


def test_briefs_carry_the_nonce_and_their_inputs():
    b = comparison_brief(REQUIREMENTS, READING_A, READING_B)
    assert b["version"] == COMPARISON_CONTRACT and b["nonce"] in b["brief"]
    assert "R1: no cart oversells" in b["brief"]
    assert "a1b2c3d4e5f6" in b["brief"] and "9f8e7d6c5b4a" in b["brief"]
    t = triage_brief(FINDING, EVIDENCE)
    assert t["version"] == TRIAGE_CONTRACT and t["nonce"] in t["brief"]
    assert "index: 3" in t["brief"] and "reproduction: rep-9" in t["brief"]
    assert "evidence: reproduced on the code" in t["brief"] and "kind: race" in t["brief"]
    assert "two threads append" in t["brief"]


def test_comparison_validation_accepts_consistent_answers():
    out = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": True, "reason": "same NoOversell fact"},
                                             {"id": "R2", "agree": False,
                                              "reason": "B has StockFloor, A omits it (StockFloor)"}],
           "overall": "diverge"}
    got = validate_comparison_output(out, "n", REQUIREMENTS)
    assert got["overall"] == "diverge" and len(got["per_requirement"]) == 2
    out = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": True, "reason": "same fact text"},
                                             {"id": "R2", "agree": True, "reason": "same bound text"}],
           "overall": "agree"}
    assert validate_comparison_output(out, "n", REQUIREMENTS)["overall"] == "agree"
    out = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": False,
                                              "reason": "B has StockFloor, A omits it (StockFloor)"}],
           "overall": "diverge"}
    assert validate_comparison_output(out, "n", REQUIREMENTS)["overall"] == "diverge"


def test_comparison_validation_refuses_bad_answers():
    good = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": True, "reason": "same fact text"}],
            "overall": "agree"}
    with pytest.raises(JudgeRefused, match="must be a mapping"):
        validate_comparison_output("nope", "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="echoes nonce"):
        validate_comparison_output({**good, "nonce": "x"}, "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="must name requirements"):
        validate_comparison_output({**good, "per_requirement": [{"id": "R9", "agree": True,
                                                                 "reason": "r"}]}, "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="needs agree true"):
        validate_comparison_output({**good, "per_requirement": [{"id": "R1", "agree": "yes",
                                                                 "reason": "r"}]}, "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="non-empty text"):
        validate_comparison_output({**good, "per_requirement": [{"id": "R1", "agree": True,
                                                                 "reason": "  "}]}, "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="unchecked assumption"):
        validate_comparison_output({**good, "per_requirement": [{"id": "R1", "agree": True,
                                                                 "reason": "probably identical"}]},
                                   "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="must match its entries"):
        validate_comparison_output({**good, "overall": "diverge"}, "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="agree.*diverge"):
        validate_comparison_output({**good, "overall": "maybe"}, "n", REQUIREMENTS)


def test_comparison_agree_needs_every_requirement_judged():
    partial = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": True, "reason": "same fact text"}],
               "overall": "agree"}
    with pytest.raises(JudgeRefused, match="never judged"):
        validate_comparison_output(partial, "n", REQUIREMENTS)
    with pytest.raises(JudgeRefused, match="never judged"):
        validate_comparison_output({"nonce": "n", "per_requirement": [], "overall": "agree"},
                                   "n", REQUIREMENTS)
    dup = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": True, "reason": "same fact text"},
                                             {"id": "R1", "agree": True, "reason": "same fact text"}],
           "overall": "agree"}
    with pytest.raises(JudgeRefused, match="once"):
        validate_comparison_output(dup, "n", REQUIREMENTS)
    good = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": True, "reason": "same fact text"}],
            "overall": "agree"}
    with pytest.raises(JudgeRefused, match="needs requirement ids"):
        validate_comparison_output(good, "n", None)
    with pytest.raises(JudgeRefused, match="needs requirement ids"):
        validate_comparison_output(good, "n", "R1")


def test_triage_validation_accepts_all_dispositions():
    for disposition in ("bug", "dud", "needs-evidence"):
        out = {"nonce": "n", "disposition": disposition,
               "reason": "replay shows one item for two appends (rep-9)", "evidence_cites": ["rep-9"]}
        got = validate_triage_output(out, "n", EVIDENCE)
        assert got["disposition"] == disposition and got["evidence_cites"] == ["rep-9"]
    out = {"nonce": "n", "disposition": "needs-evidence",
           "reason": "replay log names no stock check", "evidence_cites": []}
    assert validate_triage_output(out, "n", EVIDENCE)["evidence_cites"] == []


def test_triage_validation_refuses_bad_answers():
    good = {"nonce": "n", "disposition": "bug",
            "reason": "replay shows one item for two appends (rep-9)", "evidence_cites": ["rep-9"]}
    with pytest.raises(JudgeRefused, match="must be a mapping"):
        validate_triage_output("nope", "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="echoes nonce"):
        validate_triage_output({**good, "nonce": "x"}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="disposition is"):
        validate_triage_output({**good, "disposition": "maybe"}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="non-empty text"):
        validate_triage_output({**good, "reason": "  "}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="unchecked assumption"):
        validate_triage_output({**good, "reason": "probably a race"}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="not attached"):
        validate_triage_output({**good, "evidence_cites": ["rep-404"]}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="must be a list of evidence refs"):
        validate_triage_output({**good, "evidence_cites": "rep-9"}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="must cite attached evidence"):
        validate_triage_output({**good, "evidence_cites": []}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="must cite attached evidence"):
        validate_triage_output({**good, "disposition": "dud", "evidence_cites": []}, "n", EVIDENCE)
    with pytest.raises(JudgeRefused, match="needs attached evidence refs"):
        validate_triage_output(good, "n", None)
    with pytest.raises(JudgeRefused, match="single threaded.*unchecked assumption"):
        validate_triage_output({**good, "reason": "replay ran single threaded (rep-9)"}, "n", EVIDENCE)


def test_agreement_ignores_prose_compares_judgments():
    a = {"nonce": "n", "per_requirement": [{"id": "R1", "agree": True, "reason": "same text"}],
         "overall": "agree"}
    assert comparison_agrees(a, {**a, "per_requirement": [{"id": "R1", "agree": True,
                                                           "reason": "different words"}]})
    assert not comparison_agrees(a, {**a, "overall": "diverge"})
    assert not comparison_agrees(a, {**a, "per_requirement": [{"id": "R1", "agree": False,
                                                               "reason": "words"}]})
    assert not comparison_agrees(a, {**a, "per_requirement": [{"id": "R1", "agree": True,
                                                               "reason": "  "}]})
    t = {"nonce": "n", "disposition": "bug", "reason": "replay shows it (rep-9)",
         "evidence_cites": ["rep-9"]}
    assert triage_agrees(t, {**t, "reason": "other words"})
    assert triage_agrees(t, {**t, "evidence_cites": ["rep-9", "rep-9"]})
    assert not triage_agrees(t, {**t, "disposition": "dud"})
    assert not triage_agrees(t, {**t, "evidence_cites": []})
    assert not triage_agrees(t, {**t, "reason": "  "})


def test_hand_back_round_trip_records_and_replays(tmp_path, monkeypatch):
    _hermetic_env(monkeypatch)
    call = comparison_call("cc-1", comparison_brief(REQUIREMENTS, READING_A, READING_B),
                           REQUIREMENTS, READING_A, READING_B)
    assert call.prompt_version == COMPARISON_CONTRACT and call.compare is comparison_agrees
    out = judge(tmp_path, call)
    assert out["status"] == "ok" and out["provenance"]["backend"] == "hand-back"
    again = judge(tmp_path, call)
    assert again["output"] == out["output"]
    recs = [json.loads(ln) for ln in state_path(tmp_path, "judge.jsonl").read_text().splitlines()]
    assert recs and all(r["prompt_version"] == COMPARISON_CONTRACT for r in recs)
    tcall = triage_call("tc-1", triage_brief(FINDING, EVIDENCE), FINDING, EVIDENCE)
    assert tcall.prompt_version == TRIAGE_CONTRACT and tcall.compare is triage_agrees
    assert judge(tmp_path, tcall)["status"] == "ok"


def test_call_inputs_carry_findings_not_proposals():
    call = comparison_call("cc-1", comparison_brief(REQUIREMENTS, READING_A, READING_B),
                           REQUIREMENTS, READING_A, READING_B)
    blob = json.dumps(call.input)
    assert "R1" in blob and "a1b2c3d4e5f6" in blob
    assert isinstance(call, JudgeCall) and call.agree == 1 and call.max_runs == 1
    tcall = triage_call("tc-1", triage_brief(FINDING, EVIDENCE), FINDING, EVIDENCE)
    tblob = json.dumps(tcall.input)
    assert '"proposal"' not in tblob and "lost update on cart" in tblob and "rep-9" in tblob

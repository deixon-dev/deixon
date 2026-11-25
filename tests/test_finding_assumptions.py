"""Worst-case library usage stays visible: a finding carries its confirmation's open
questions (``depends_on``) and unanswered assumptions to the report, where a conditional label
names them. Worst-case-by-default ("assumed yes") is only honest when the assumption reaches
the person reading the bug; a conditional bug is still a bug, just a labelled one."""

from __future__ import annotations

from deixon_engine.repro import FindingLog
from deixon_engine.survey.report import bug_entry

ASSUMED_YES = "unanswered sharing question sharing:shop.cart.Cart, assumed yes: Is one `shop.cart.Cart` object used by several threads at once?"


def _confirm(log: FindingLog, cid: str = "c-1", assumptions=(), depends_on=()) -> None:
    log._append("confirmations.jsonl", {
        "id": cid, "subject": "Cart", "violated": "NoOversell", "outcome": "invariant",
        "verdict": "confirmed", "kind": "race", "kind_reason": "two threads",
        "schedule": [["t1", "a"], ["t2", "b"]], "assumptions": list(assumptions),
        "depends_on": list(depends_on)})


def _bug(log: FindingLog, cid: str = "c-1") -> dict:
    return log.report(title="oversell", status="bug", subject="Cart", property="NoOversell",
                      catalogue="data-consistency", confirmation_id=cid)


def test_reported_finding_carries_depends_on(tmp_path):
    log = FindingLog(tmp_path)
    deps = ["library_usage: whether applications call from several threads at once",
            "python_runtime: which Python runs the code (ask_deployment_question)"]
    _confirm(log, depends_on=deps)
    assert _bug(log)["depends_on"] == deps


def test_reported_finding_carries_assumptions(tmp_path):
    log = FindingLog(tmp_path)
    _confirm(log, assumptions=[ASSUMED_YES, "switch points read from cpython-3.12 bytecode"])
    assert _bug(log)["assumptions"] == [ASSUMED_YES, "switch points read from cpython-3.12 bytecode"]


def test_bug_entry_labels_open_depends_on():
    f = {"status": "bug", "title": "t", "depends_on": ["library_usage: whether applications call from several threads"],
         "assumptions": []}
    label = bug_entry(f)["label"]
    assert label.startswith("conditional: ") and "library_usage" in label


def test_bug_entry_labels_unanswered_assumptions():
    f = {"status": "bug", "title": "t", "depends_on": [], "assumptions": [ASSUMED_YES]}
    label = bug_entry(f)["label"]
    assert label.startswith("conditional: ") and "assumed yes" in label


def test_bug_entry_leaves_discharged_findings_plain():
    f = {"status": "bug", "title": "t", "depends_on": [],
         "assumptions": ["the counterexample's threads may use separate objects: the state is shared by every object"]}
    assert "label" not in bug_entry(f)

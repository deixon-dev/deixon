"""Structural defects in the first-look report (section 1, labelled, keyed)."""

import shutil
from pathlib import Path

from deixon_engine.repro import STRUCTURAL_LABEL, FindingLog
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import _explained, bug_entry, first_look

FIX = Path(__file__).resolve().parent / "fixtures"


def test_bug_entry_labels_a_structural_defect():
    f = {"status": "structural defect", "evidence": "statically confirmed"}
    assert bug_entry(f)["label"] == STRUCTURAL_LABEL


def test_explained_keys_a_structural_defect(tmp_path):
    log = FindingLog(tmp_path)
    log._append("confirmations.jsonl", {"id": "s1", "subject": "Bag", "violated": "NMatches",
                                        "verdict": "confirmed", "kind": "structural",
                                        "schedule": []})
    log._append("findings.jsonl", {"title": "t", "status": "structural defect", "subject": "Bag",
                                   "property": "NMatches", "catalogue": "relational-properties",
                                   "confirmation": "s1", "evidence": "statically confirmed"})
    keys, _, _ = _explained(log)
    assert keys[("Bag", "NMatches")] == "structural defect"


def test_section_1_lists_a_filed_structural_defect(tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIX / "shop", root)
    log = FindingLog(root)
    log._append("confirmations.jsonl", {"id": "s9", "subject": "Bag", "violated": "NMatches",
                                        "verdict": "confirmed", "kind": "structural",
                                        "kind_reason": "a field configuration", "schedule": [],
                                        "reasons": [], "effects": [], "not_checked": []})
    log.report(title="count drifts", status="structural defect", subject="Bag",
               property="NMatches", catalogue="relational-properties", confirmation_id="s9")
    out = first_look(root, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    bugs = out["sections"]["1_bugs"]
    mine = [b for b in bugs if b.get("confirmation") == "s9"]
    assert len(mine) == 1 and mine[0]["label"] == STRUCTURAL_LABEL

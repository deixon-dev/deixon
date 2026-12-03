"""Item 5: the review-report gate checks the agent's plain-words sentences.

TLA+ cases use the shop fixture (the lost update in ``InventoryService.reserve``). The gate
re-runs the review from the roots (hermetic: the agent's copy is never trusted) and checks
one sentence per broken or restored property, citing its scenario, quoting its claim.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from deixon_engine.review.diff import review
from deixon_engine.review.report import (check_report, check_review_report, record_pass, record_review,
                                         report_template, review_id, unpassed)

from test_change_review import FIX, IFACE, INV, _edit, _fix_the_lost_update

CLAIM = "Catalogue property (lost update): every unit sold left the stock."


def _trees(tmp_path: Path, *, strip_claim: bool = False) -> tuple[Path, Path]:
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    if strip_claim:
        _edit(base, INV, f"\\* {CLAIM}\n", "")
    from deixon_engine.compose.interfaces import publish_interface
    from deixon_engine.index.python import build_index
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)
    head = tmp_path / "head"
    shutil.copytree(base, head)
    return base, head


def _entry(impl: dict, sentence: str) -> dict:
    return {"spec": impl["spec"], "property": impl["property"], "effect": impl["effect"],
            "sentence": sentence, "scenario": (impl["counterexample"] or {}).get("scenario") or ""}


def _breaks(tmp_path: Path, *, strip_claim: bool = False):
    fixed, buggy = _trees(tmp_path, strip_claim=strip_claim)
    _fix_the_lost_update(fixed)
    return review(fixed, buggy, service="shop", profile="prod")


def test_full_report_passes(tmp_path):
    r = _breaks(tmp_path)
    assert r["breaks"] == ["NoOversell"]
    e = r["implications"][0]
    report = {"entries": [_entry(e, f"Two shoppers oversell the last unit. {CLAIM}")],
              "touched": _touched_list(r)}
    assert check_report(r, report) == {"pass": True, "reasons": []}


def test_missing_extra_and_wrong_scenario(tmp_path):
    r = _breaks(tmp_path)
    e = r["implications"][0]
    good = _entry(e, f"Two shoppers oversell the last unit. {CLAIM}")
    touched = _touched_list(r)
    assert check_report(r, {"entries": [], "touched": touched})["reasons"] == [
        f"('{INV}', 'NoOversell', 'breaks'): broken or restored with no sentence"]
    extra = dict(good, property="NoSuchThing")
    assert any("neither breaks nor restores" in x
               for x in check_report(r, {"entries": [good, extra], "touched": touched})["reasons"])
    wrong = dict(good, scenario="something else entirely")
    assert any("does not quote" in x
               for x in check_report(r, {"entries": [wrong], "touched": touched})["reasons"])


def test_sentence_must_quote_the_claim(tmp_path):
    r = _breaks(tmp_path)
    e = r["implications"][0]
    touched = _touched_list(r)
    assert any("empty sentence" in x
               for x in check_report(r, {"entries": [_entry(e, "  ")], "touched": touched})["reasons"])
    assert any("does not quote the claim" in x
               for x in check_report(r, {"entries": [_entry(e, "Two shoppers oversell.")],
                                          "touched": touched})["reasons"])


def test_missing_claim_must_be_said(tmp_path):
    r = _breaks(tmp_path, strip_claim=True)
    e = r["implications"][0]
    assert e["claim_missing"] is True
    touched = _touched_list(r)
    ok = {"entries": [_entry(e, "Two shoppers oversell; no claim was written above the property.")],
          "touched": touched}
    assert check_report(r, ok)["pass"] is True
    silent = {"entries": [_entry(e, "Two shoppers oversell.")], "touched": touched}
    assert any("no claim was written" in x for x in check_report(r, silent)["reasons"])


def test_restore_direction_covered(tmp_path):
    base, head = _trees(tmp_path)
    _fix_the_lost_update(head)
    r = review(base, head, service="shop", profile="prod")
    assert r["restores"] == ["NoOversell"]
    e = r["implications"][0]
    report = {"entries": [_entry(e, f"The fix stops the oversell. {CLAIM}")],
              "touched": _touched_list(r)}
    assert check_report(r, report)["pass"] is True


def test_gate_reruns_from_roots(tmp_path):
    fixed, buggy = _trees(tmp_path)
    _fix_the_lost_update(fixed)
    r = review(fixed, buggy, service="shop", profile="prod")
    e = r["implications"][0]
    report = {"entries": [_entry(e, f"Two shoppers oversell the last unit. {CLAIM}")],
              "touched": _touched_list(r)}
    assert check_review_report(fixed, buggy, "shop", report, profile="prod")["pass"] is True
    swapped = check_review_report(buggy, fixed, "shop", report, profile="prod")
    assert swapped["pass"] is False  # the same report against the restore review must fail
    assert swapped["reviewed"]["restores"] == ["NoOversell"]


def test_template_lists_every_implication(tmp_path):
    r = _breaks(tmp_path)
    t = report_template(r)
    assert [(e["spec"], e["property"], e["effect"]) for e in t["entries"]] == [(INV, "NoOversell", "breaks")]
    assert t["entries"][0]["sentence"] == ""


def _review_with_client():
    return {"implications": [], "breaks": [], "restores": [],
            "out_of_clone_clients": ["shop.billing (pins NoOversell) is not in this clone and needs re-checking"]}


def _touched_review():
    return {"implications": [], "out_of_clone_clients": [],
            "touched_proposals": {"proposals": [
                {"id": "s1", "origin": "introduced"},
                {"id": "s2", "origin": "touched"},
                {"id": "s3", "origin": "pre-existing"}]}}


def _touched_list(r):
    """A passing touched list for a real review: introduced then touched by id, unknown origins last."""
    props = (r.get("touched_proposals") or {}).get("proposals") or []
    known = sorted([p for p in props if p.get("origin") in ("introduced", "touched")],
                   key=lambda p: (p.get("origin") != "introduced", p["id"]))
    unknown = [p for p in props if p.get("origin") not in ("introduced", "touched", "pre-existing")]
    return [{"id": p["id"]} for p in known + unknown]


def test_touched_list_covers_introduced_and_touched_in_order():
    r = _touched_review()
    good = {"entries": [], "clients": [], "touched": [{"id": "s1"}, {"id": "s2"}]}
    assert check_report(r, good) == {"pass": True, "reasons": []}
    missing = check_report(r, {"entries": [], "clients": [], "touched": [{"id": "s2"}]})
    assert missing["pass"] is False and any("s1" in x for x in missing["reasons"])
    preexisting = check_report(r, {"entries": [], "clients": [],
                                   "touched": [{"id": "s1"}, {"id": "s3"}]})
    assert preexisting["pass"] is False and any("pre-existing" in x for x in preexisting["reasons"])
    swapped = check_report(r, {"entries": [], "clients": [], "touched": [{"id": "s2"}, {"id": "s1"}]})
    assert swapped["pass"] is False and any("introduced" in x and "first" in x
                                            for x in swapped["reasons"])
    absent = check_report(r, {"entries": [], "clients": []})
    assert absent["pass"] is False and any("touched" in x for x in absent["reasons"])


def test_touched_with_unknown_origins_lists_without_order():
    r = {"implications": [], "out_of_clone_clients": [],
         "touched_proposals": {"proposals": [{"id": "s1"}, {"id": "s2"}]}}
    out = check_report(r, {"entries": [], "clients": [], "touched": [{"id": "s2"}, {"id": "s1"}]})
    assert out == {"pass": True, "reasons": []}


def test_every_out_of_clone_client_must_be_named():
    r = _review_with_client()
    assert check_report(r, {"entries": [], "touched": [], "clients": [
        {"client": "shop.billing", "sentence": "Billing re-checks the oversell guard."}]}) == {
            "pass": True, "reasons": []}
    missing = check_report(r, {"entries": [], "touched": []})
    assert missing["pass"] is False
    assert any("shop.billing" in x and "no sentence" in x for x in missing["reasons"])
    empty = check_report(r, {"entries": [], "touched": [],
                             "clients": [{"client": "shop.billing", "sentence": "  "}]})
    assert any("empty sentence" in x for x in empty["reasons"])
    strange = check_report(r, {"entries": [], "touched": [], "clients": [
        {"client": "shop.billing", "sentence": "Billing re-checks the oversell guard."},
        {"client": "shop.unknown", "sentence": "Nobody asked for this."}]})
    assert any("does not list" in x for x in strange["reasons"])


def test_unknown_pin_registry_flag_round_trips_as_its_whole_string():
    flag = "shop.inventory: base pin registry unavailable; out-of-clone clients unknown"
    r = {"implications": [], "out_of_clone_clients": [flag]}
    assert check_report(r, {"entries": [], "touched": [], "clients": [
        {"client": flag, "sentence": "Pins unknown; re-checking undecided."}]}) == {
            "pass": True, "reasons": []}
    missing = check_report(r, {"entries": [], "touched": []})
    assert missing["pass"] is False and any("unknown" in x for x in missing["reasons"])


def test_review_pass_covers_the_review(tmp_path):
    r = _review_with_client()
    rid = review_id(r)
    assert record_review(tmp_path, r) == {"id": rid, "recorded": True}
    assert record_review(tmp_path, r) == {"id": rid, "recorded": False}
    assert [u["id"] for u in unpassed(tmp_path)] == [rid]
    assert record_pass(tmp_path, rid) == {"id": rid, "passed": True}
    assert unpassed(tmp_path) == []


def test_workflow_done_refuses_a_review_without_a_passing_report(tmp_path):
    import pytest

    from deixon_engine.workflow.resolution import WorkflowRefused, workflow_done
    record_review(tmp_path, _review_with_client())
    with pytest.raises(WorkflowRefused, match="no passing report"):
        workflow_done(tmp_path)

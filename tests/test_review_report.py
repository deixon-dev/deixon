"""Item 5: the review-report gate checks the agent's plain-words sentences.

TLA+ cases use the shop fixture (the lost update in ``InventoryService.reserve``). The gate
re-runs the review from the roots (hermetic: the agent's copy is never trusted) and checks
one sentence per broken or restored property, citing its scenario, quoting its claim.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from deixon_engine.review.diff import review
from deixon_engine.review.report import check_report, check_review_report, report_template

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
    report = {"entries": [_entry(e, f"Two shoppers oversell the last unit. {CLAIM}")]}
    assert check_report(r, report) == {"pass": True, "reasons": []}


def test_missing_extra_and_wrong_scenario(tmp_path):
    r = _breaks(tmp_path)
    e = r["implications"][0]
    good = _entry(e, f"Two shoppers oversell the last unit. {CLAIM}")
    assert check_report(r, {"entries": []})["reasons"] == [
        f"('{INV}', 'NoOversell', 'breaks'): broken or restored with no sentence"]
    extra = dict(good, property="NoSuchThing")
    assert any("neither breaks nor restores" in x for x in check_report(r, {"entries": [good, extra]})["reasons"])
    wrong = dict(good, scenario="something else entirely")
    assert any("does not quote" in x for x in check_report(r, {"entries": [wrong]})["reasons"])


def test_sentence_must_quote_the_claim(tmp_path):
    r = _breaks(tmp_path)
    e = r["implications"][0]
    assert any("empty sentence" in x
               for x in check_report(r, {"entries": [_entry(e, "  ")]} )["reasons"])
    assert any("does not quote the claim" in x
               for x in check_report(r, {"entries": [_entry(e, "Two shoppers oversell.")]})["reasons"])


def test_missing_claim_must_be_said(tmp_path):
    r = _breaks(tmp_path, strip_claim=True)
    e = r["implications"][0]
    assert e["claim_missing"] is True
    ok = {"entries": [_entry(e, "Two shoppers oversell; no claim was written above the property.")]}
    assert check_report(r, ok)["pass"] is True
    silent = {"entries": [_entry(e, "Two shoppers oversell.")]}
    assert any("no claim was written" in x for x in check_report(r, silent)["reasons"])


def test_restore_direction_covered(tmp_path):
    base, head = _trees(tmp_path)
    _fix_the_lost_update(head)
    r = review(base, head, service="shop", profile="prod")
    assert r["restores"] == ["NoOversell"]
    e = r["implications"][0]
    report = {"entries": [_entry(e, f"The fix stops the oversell. {CLAIM}")]}
    assert check_report(r, report)["pass"] is True


def test_gate_reruns_from_roots(tmp_path):
    fixed, buggy = _trees(tmp_path)
    _fix_the_lost_update(fixed)
    r = review(fixed, buggy, service="shop", profile="prod")
    e = r["implications"][0]
    report = {"entries": [_entry(e, f"Two shoppers oversell the last unit. {CLAIM}")]}
    assert check_review_report(fixed, buggy, "shop", report, profile="prod")["pass"] is True
    swapped = check_review_report(buggy, fixed, "shop", report, profile="prod")
    assert swapped["pass"] is False  # the same report against the restore review must fail
    assert swapped["reviewed"]["restores"] == ["NoOversell"]


def test_template_lists_every_implication(tmp_path):
    r = _breaks(tmp_path)
    t = report_template(r)
    assert [(e["spec"], e["property"], e["effect"]) for e in t["entries"]] == [(INV, "NoOversell", "breaks")]
    assert t["entries"][0]["sentence"] == ""

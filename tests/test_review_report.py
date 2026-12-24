"""Item 5: the review-report gate checks the agent's plain-words sentences.

TLA+ cases use the shop fixture (the lost update in ``InventoryService.reserve``). The gate
re-runs the review from the roots (hermetic: the agent's copy is never trusted) and checks
one sentence per broken or restored property, citing its scenario, quoting its claim.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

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


# ------------------------------------------------------------------ F2: the E3 report gate


def test_review_result_carries_report_template_and_next(tmp_path):
    r = _breaks(tmp_path)
    assert r["report_template"] == report_template(r)
    assert r["report_template"]["entries"], "the template owes one entry per implication"
    assert "check_review_report" in r["next"]


def test_e3_entry_with_unpassed_review_refuses_naming_the_review(tmp_path):
    import pytest

    from deixon_engine.refine.begin import record_entry
    from deixon_engine.workflow.resolution import WorkflowRefused, workflow_done
    record_entry(tmp_path, "check in a change", "E3", "review-diff")
    rid = record_review(tmp_path, _review_with_client())["id"]
    with pytest.raises(WorkflowRefused, match=rid[:12]):
        workflow_done(tmp_path)


def test_e3_entry_with_nothing_owed_completes(tmp_path):
    from deixon_engine.driver.channels import decision_channels
    from deixon_engine.refine.begin import record_entry
    from deixon_engine.workflow.resolution import workflow_done
    record_entry(tmp_path, "check in a change", "E3", "review-diff")
    assert workflow_done(tmp_path) == {"blocking": [], "uncertain": [], "recorded": [],
                                       "disposed_harmless": [], "unanswered": [], "resolved": [],
                                       "removed": [], "done": True,
                                       "decisions": decision_channels(tmp_path)}
    rid = record_review(tmp_path, _review_with_client())["id"]
    record_pass(tmp_path, rid)
    assert workflow_done(tmp_path)["done"] is True


def test_hook_review_section_embeds_review_id_and_unreported(tmp_path, monkeypatch):
    from deixon_engine.guard import hook
    from deixon_engine.mcp import headless
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    canned = {"implications": [], "breaks": [], "restores": [], "out_of_clone_clients": [],
              "modules": [], "touched_proposals": {"proposals": []}}
    monkeypatch.setattr(headless, "call_tool", lambda *a, **k: dict(canned))
    out = tmp_path / "out"
    out.mkdir()
    hook.review_section(str(repo), "p" * 40, "c" * 40, out)
    saved = out / ("c" * 12 + "-review.json")
    rec = json.loads(saved.read_text())
    assert rec["review_id"] == review_id(canned)
    assert rec["reported"] is False
    assert hook.hook_report_status(saved) == "unreported"


def test_hook_review_json_reads_unreported_without_a_pass(tmp_path):
    from deixon_engine.guard.hook import hook_report_status
    p = tmp_path / ("d" * 12 + "-review.json")
    p.write_text(json.dumps({"review_id": "e" * 64, "reported": False}))
    assert hook_report_status(p) == "unreported"
    p.write_text(json.dumps({"review_id": "e" * 64}))  # written before the gate: no flag
    assert hook_report_status(p) == "unreported"


def test_pass_marks_the_hook_review_reported(tmp_path):
    from deixon_engine.guard.hook import hook_report_status, mark_hook_reported, report_dir
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    guard = report_dir(str(repo))
    guard.mkdir(parents=True)
    rid = review_id(_review_with_client())
    p = guard / ("d" * 12 + "-review.json")
    p.write_text(json.dumps({"review_id": rid, "reported": False}))
    assert record_pass(repo, rid) == {"id": rid, "passed": True}
    assert hook_report_status(p) == "reported"
    assert json.loads(p.read_text())["review_id"] == rid  # the flip keeps the rest
    p.write_text(json.dumps({"review_id": rid, "reported": False}))
    record_pass(repo, "0" * 64)  # a pass for another review leaves it alone
    assert hook_report_status(p) == "unreported"
    assert mark_hook_reported(tmp_path / "no-repo", rid) == 0  # never raises, flips nothing


# ------------------------------------------- F2 stickiness: the E3 branch, replayed as a mutation

F2_MODULE = "deixon_engine.workflow.resolution"

_SERIAL = itertools.count()


@dataclass(frozen=True)
class Mutation:
    """One row: a textual patch over one module, and the probe that must fail under it."""

    name: str
    module: str        # the module under the patch, by dotted path
    old: str
    new: str
    test: str          # the named test the row breaks
    probe: Callable
    expect: tuple[str, ...] = ("AssertionError",)
    note: str = ""


#: The E3 branch: an E3 run with no active specs-R ends here, done, because the unpassed
#: gate above already refused while a review lacked a passing report.
E3_BRANCH = (
    "    active = load_active(root)\n"
    "    if active is None:\n"
    "        if (read_entry(root) or {}).get(\"entry\") == \"E3\":\n"
    "            return {\"blocking\": [], \"uncertain\": [], \"recorded\": [], \"disposed_harmless\": [],\n"
    "                    \"unanswered\": [], \"resolved\": [], \"removed\": [], \"done\": True,\n"
    "                    \"decisions\": decision_channels(root)}\n"
    "        raise WorkflowRefused(\"no active specs-R: hand off (S2) before completing (S4)\")\n"
)

#: Without the branch, E3 ends refusing no-active again: the gate the fix closed is open.
E3_BRANCH_REMOVED = (
    "    active = load_active(root)\n"
    "    if active is None:\n"
    "        raise WorkflowRefused(\"no active specs-R: hand off (S2) before completing (S4)\")"
    "  # mutation: the E3 branch is gone\n"
)


def probe_e3_entry_with_nothing_owed_completes(module, roots) -> None:
    """An E3 run with no active specs-R and no unreported review completes here instead of
    refusing no-active. The named test drives this probe against the live module."""
    try:
        out = module.workflow_done(str(roots["e3"]))
    except Exception as exc:  # noqa: BLE001 - any refusal here is the probe failing
        raise AssertionError(f"E3 with nothing owed refused: {type(exc).__name__}: {exc}")
    assert out["done"] is True, f"E3 with nothing owed is not done: {out}"


MUTATIONS: list[Mutation] = [
    Mutation(
        name="e3-branch-removed",
        module=F2_MODULE,
        old=E3_BRANCH,
        new=E3_BRANCH_REMOVED,
        test="test_e3_entry_with_nothing_owed_completes",
        probe=probe_e3_entry_with_nothing_owed_completes,
        note="the E3 branch is deleted, so E3 ends refusing no-active and the probe's done fails",
    ),
]


def fixtures(tmp_path: Path) -> dict:
    """An E3 run with nothing owed: the entry recorded, no active specs-R, no reviews."""
    from deixon_engine.refine.begin import record_entry
    root = tmp_path / "e3"
    root.mkdir(parents=True, exist_ok=True)
    record_entry(root, "check in a change", "E3", "review-diff")
    return {"e3": root}


def source_of(module: str) -> str:
    """The live source of the module a row patches."""
    return Path(importlib.import_module(module).__file__).read_text(encoding="utf-8")


def load(module: str, source: str, workspace: Path):
    """Import ``source`` as a sibling of ``module`` under a unique name, from a copy in ``workspace``."""
    package = module.rpartition(".")[0]
    unique = f"{package}._mutant_{module.rpartition('.')[2]}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    copy = importlib.util.module_from_spec(spec)
    sys.modules[unique] = copy
    try:
        spec.loader.exec_module(copy)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return copy


def unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


def _raised(probe, module, roots) -> BaseException | None:
    try:
        probe(module, roots)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def measure(row: Mutation, workspace: Path, roots: dict) -> Verdict:
    """One row, both directions: the probe passes on the shipped source and fails on the patched copy."""
    source = source_of(row.module)
    matches = source.count(row.old)
    if matches != 1:
        return Verdict(row, False, f"the patch matches {row.module}'s source {matches} times, not once")
    healthy = importlib.import_module(row.module)
    raised = _raised(row.probe, healthy, roots)
    if raised is not None:
        return Verdict(row, False, f"the probe does not pass on the shipped module: "
                                   f"{type(raised).__name__}: {raised}")
    copy = load(row.module, source.replace(row.old, row.new), workspace)
    try:
        raised = _raised(row.probe, copy, roots)
    finally:
        unload(copy)
    if raised is None:
        return Verdict(row, False, "the probe still passes under the mutation, so the row is not a gate")
    if type(raised).__name__ not in row.expect:
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, which the row does not "
                                   f"claim ({'/'.join(row.expect)}): {raised}")
    return Verdict(row, True, f"{type(raised).__name__}: {raised}")


def measure_all(rows, workspace: Path, roots: dict) -> list[Verdict]:
    workspace.mkdir(parents=True, exist_ok=True)
    return [measure(row, workspace, roots) for row in rows]


def render(verdicts, only_unmeasured: bool = False) -> str:
    """The table, rendered from the rows: the prose and the gate cannot part company."""
    out = []
    for number, verdict in enumerate(verdicts, start=1):
        if only_unmeasured and verdict.bit:
            continue
        row = verdict.row
        out.append(f"{number}. {row.name} -- {'bites' if verdict.bit else 'DOES NOT BITE'}: "
                   f"{verdict.detail or 'no detail'}")
        out.append(f"    {row.module}: {row.old.strip().splitlines()[0]} -> "
                   f"{row.new.strip().splitlines()[0]}")
        out.append(f"    breaks {row.test}")
        if row.note:
            out.append(f"    note: {row.note}")
    return "\n".join(out) or "every row bit"


def test_every_row_names_a_test_this_file_defines():
    """The table and the named tests cannot part company: each row names the test it breaks."""
    missing = sorted({row.test for row in MUTATIONS}
                     - {name for name, obj in globals().items() if callable(obj)})
    assert missing == [], f"a row names a test this file does not define: {missing}"


def test_every_row_bites(tmp_path):
    """Each row deletes the E3 branch and its probe fails; the table above is this test's output."""
    verdicts = measure_all(MUTATIONS, tmp_path / "measure", fixtures(tmp_path))
    assert [verdict.row.name for verdict in verdicts] == ["e3-branch-removed"]
    assert all(verdict.bit for verdict in verdicts), render(verdicts, only_unmeasured=True)

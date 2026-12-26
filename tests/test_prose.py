"""The prose gate (check_report_draft): solver syntax never reaches the person, owed
phrases are present, and quoted findings match the log."""

import importlib
import importlib.util
import itertools
import json
import sys
from pathlib import Path

import pytest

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


def _coded(tmp_path: Path) -> Path:
    """A minimal coded tree the coverage reply can be computed on."""
    pkg = tmp_path / "till"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "drawer.py").write_text('"""A cash drawer."""\n\n\ndef open_drawer():\n    """Roll it open."""\n    return "ajar"\n')
    return tmp_path


def test_coverage_block_is_stable_across_calls(tmp_path):
    from deixon_engine.mcp.server import coverage_report
    from deixon_engine.survey.coverage import COVERAGE_MARKER
    root = _coded(tmp_path)
    first = coverage_report(str(root))["report_block"]
    assert COVERAGE_MARKER in first.splitlines()[0]
    assert coverage_report(str(root))["report_block"] == first     # a faithful paste must byte-match


def test_first_look_draft_with_verbatim_block_passes(tmp_path):
    from deixon_engine.mcp.server import coverage_report
    note_stateless(str(tmp_path), "one-shot draft in a test")
    root = _coded(tmp_path)
    block = coverage_report(str(root))["report_block"]
    out = check_draft(root, "first-look", "Bugs: none found.\n\n" + block)
    assert out == {"pass": True, "reasons": []}
    cov = _fn("coverage")(root=str(root))          # the tool serves the same bytes the gate checks
    assert cov["report_block"] == block


def test_first_look_draft_with_missing_or_edited_block_is_refused(tmp_path):
    from deixon_engine.mcp.server import coverage_report
    from deixon_engine.review.prose import CoverageRefused, require_coverage_block
    root = _coded(tmp_path)
    block = coverage_report(str(root))["report_block"]
    out = check_draft(root, "first-look", "Bugs: none found.")
    assert out["pass"] is False
    assert any("owes the coverage block" in r for r in out["reasons"])
    edited = block[:100] + ("X" if block[100] != "X" else "Y") + block[101:]   # one edited byte
    out = check_draft(root, "first-look", "Bugs: none found.\n\n" + edited)
    assert out["pass"] is False
    assert any("byte-match" in r for r in out["reasons"])
    out = check_draft(root, "first-look", "Bugs: none found.\n\n" + block + "\nExtra words after.")
    assert out["pass"] is False                   # the block is owed last, not anywhere
    with pytest.raises(CoverageRefused, match="owes the coverage block"):
        require_coverage_block(root, "Bugs: none found.")
    with pytest.raises(CoverageRefused, match="byte-match"):
        require_coverage_block(root, "Bugs: none found.\n\n" + edited)
    assert check_draft(root, "finding", "Bugs: none found.")["pass"] is True    # other kinds owe no block


def test_pass_records_cover_the_findings_they_quote(tmp_path):
    note_stateless(str(tmp_path), "one-shot draft in a test")
    first = _finding(tmp_path)
    second = FindingLog(tmp_path).report(title="drawer sticks shut", status="model-level finding",
                                         subject="Till.drawer", property="NoStuckDrawer",
                                         catalogue="data-consistency")
    out = check_draft(tmp_path, "finding", "Two findings stand as recorded.",
                      quotes=[{"finding": first["index"], "status": "model-level finding"},
                              {"finding": "drawer sticks shut", "status": "model-level finding"}])
    assert out == {"pass": True, "reasons": []}
    lines = [json.loads(l) for l in (tmp_path / ".deixon" / "drafts.jsonl").read_text().splitlines()]
    assert lines[-1]["covers"] == sorted([first["index"], second["index"]])
    assert check_draft(tmp_path, "finding", "Plain words.") == {"pass": True, "reasons": []}
    lines = [json.loads(l) for l in (tmp_path / ".deixon" / "drafts.jsonl").read_text().splitlines()]
    assert lines[-1]["covers"] == []                        # a quoteless pass covers nothing
    assert second["index"] == 1


def test_drafts_unsubmitted_refuses_an_unreadable_line(tmp_path):
    from deixon_engine.errors import Refusal
    from deixon_engine.review.prose import drafts_unsubmitted
    p = tmp_path / ".deixon" / "drafts.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{nope\n")
    with pytest.raises(Refusal, match="drafts.jsonl line 1 is not JSON"):
        drafts_unsubmitted(tmp_path)


def test_drafts_unsubmitted_lists_findings_with_no_covering_pass(tmp_path):
    from deixon_engine.review.prose import drafts_unsubmitted
    note_stateless(str(tmp_path), "one-shot draft in a test")
    first = _finding(tmp_path)
    second = FindingLog(tmp_path).report(title="drawer sticks shut", status="model-level finding",
                                         subject="Till.drawer", property="NoStuckDrawer",
                                         catalogue="data-consistency")
    assert [m["index"] for m in drafts_unsubmitted(tmp_path)] == [first["index"], second["index"]]
    out = check_draft(tmp_path, "finding", "One finding stands as recorded.",
                      quotes=[{"finding": first["index"], "status": "model-level finding"}])
    assert out == {"pass": True, "reasons": []}
    (missing,) = drafts_unsubmitted(tmp_path)
    assert (missing["index"], missing["title"]) == (second["index"], "drawer sticks shut")
    with (tmp_path / ".deixon" / "drafts.jsonl").open("a") as f:     # a pre-covers line covers nothing:
        f.write(json.dumps({"record": "pass", "kind": "finding", "phrases": 0,   # appended while the
                            "quotes": 1, "at": 0.0}, sort_keys=True) + "\n")   # second is uncovered
    assert [m["index"] for m in drafts_unsubmitted(tmp_path)] == [second["index"]]
    FindingLog(tmp_path).withdraw(second["index"], "dup of the first")
    assert drafts_unsubmitted(tmp_path) == []               # withdrawn findings are not in force


def test_fresh_readers_off_line_is_pinned_by_must_contain(tmp_path):
    note_stateless(str(tmp_path), "one-shot draft in a test")
    out = check_draft(tmp_path, "finding", "The vault holds its balance; all checks passed.",
                      must_contain=["fresh readers: off"])
    assert out["pass"] is False
    assert any("fresh readers: off" in r and "in those words" in r for r in out["reasons"])
    out = check_draft(tmp_path, "finding", "The vault holds its balance; fresh readers: off.",
                      must_contain=["fresh readers: off"])
    assert out == {"pass": True, "reasons": []}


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

# ---------------------------------------------------------------- the replay row


TUTORIAL_DIRTY = """# Tutorial: reading a verdict

When a model checker reports an atom such as Expense$0, say what a user would see instead.
"""

TUTORIAL_CLEAN = """# Tutorial: reading a verdict

When a model checker reports a failing property, say what a user would see instead.
"""


def _probe_tutorial_doc_is_checked_as_a_draft(prose_module, tmp_path: Path) -> None:
    """A tutorial-shaped markdown draft is still checked: solver syntax in it fails, clean prose passes."""
    root = tmp_path / "prose-tutorial"
    root.mkdir(parents=True, exist_ok=True)
    dirty = prose_module.check_draft(root, "finding", TUTORIAL_DIRTY)
    assert dirty["pass"] is False, f"a tutorial-shaped draft leaked solver syntax unflagged: {dirty}"
    assert any("Alloy atom" in r for r in dirty["reasons"]), dirty
    clean = prose_module.check_draft(root, "finding", TUTORIAL_CLEAN)
    assert clean == {"pass": True, "reasons": []}, clean


def test_a_tutorial_shaped_draft_is_checked_as_a_draft(tmp_path):
    from deixon_engine.review import prose as prose_module
    _probe_tutorial_doc_is_checked_as_a_draft(prose_module, tmp_path)


def _probe_first_look_kind_rule(prose_module, tmp_path: Path) -> None:
    """A ``first-look`` draft without the coverage block fails; other kinds owe no block."""
    root = tmp_path / "kind-rule"
    root.mkdir(parents=True, exist_ok=True)
    _coded(root)
    out = prose_module.check_draft(root, "first-look", "Bugs: none found.")
    assert out["pass"] is False, f"a blockless first-look draft passed: {out}"
    assert any("coverage block" in r for r in out["reasons"]), out
    assert prose_module.check_draft(root, "finding", "Bugs: none found.")["pass"] is True


def test_a_first_look_draft_without_the_block_fails(tmp_path):
    from deixon_engine.review import prose as prose_module
    _probe_first_look_kind_rule(prose_module, tmp_path)


#: Rule 12's replay: the row treats a markdown doc starting with a heading as prose and skips the solver-syntax
#: scan, so a tutorial-shaped draft carrying a leak passes. The anchor occurs exactly once in the shipped module.
MUTATIONS = {
    "egm-doc-read-as-prose": {
        "module": "deixon_engine.review.prose",
        "old": "        if re.search(pattern, text):\n",
        "new": ("        if not text.lstrip().startswith(\"#\") and re.search(pattern, text):   "
                "# mutation: a markdown doc is read as prose, not checked as a draft\n"),
        "test": "test_a_tutorial_shaped_draft_is_checked_as_a_draft",
        "probe": _probe_tutorial_doc_is_checked_as_a_draft,
    },
    "first-look-kind-rule-dropped": {
        "module": "deixon_engine.review.prose",
        "old": "    if kind == FIRST_LOOK_KIND:\n",
        "new": ("    if False:   # mutation: the coverage kind rule never runs, a blockless draft passes\n"),
        "test": "test_a_first_look_draft_without_the_block_fails",
        "probe": _probe_first_look_kind_rule,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    """``qualname``'s module with one textual patch, loaded under a unique in-package name."""
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def test_every_mutation_row_bites(tmp_path):
    """The probe passes on the shipped module and fails with AssertionError on the patched copy."""
    assert set(MUTATIONS) == {"egm-doc-read-as-prose", "first-look-kind-rule-dropped"}
    from deixon_engine.review import prose as shipped
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        row["probe"](shipped, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)

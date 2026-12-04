"""Optional integrations: SDD detection/reading, Petra peer detection, choice record."""

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.integrations.record import detect, load_record, record_path, set_choice
from deixon_engine.integrations.sdd import find_sdd_sources, read_kind, read_sdd_source


def _write(root, rel, text="body"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def test_detect_none_empty(tmp_path):
    assert detect(tmp_path) == {"found": [], "choices": {}, "offers": []}


def test_detect_speckit(tmp_path):
    _write(tmp_path, "specs/001-q/spec.md", "# Queue\n")
    _write(tmp_path, "specs/001-q/notes.txt", "ignored")
    found = detect(tmp_path)["found"]
    assert [f["name"] for f in found] == ["sdd"]
    assert "spec-kit" in found[0]["detail"]


def test_detect_kiro_and_openspec(tmp_path):
    _write(tmp_path, ".kiro/specs/q/requirements.md", "# R\n")
    _write(tmp_path, "openspec/specs/q.md", "# Q\n")
    detail = detect(tmp_path)["found"][0]["detail"]
    assert "kiro" in detail and "openspec" in detail


def test_specs_dir_needs_planning_file(tmp_path):
    _write(tmp_path, "specs/random.md", "# not a spec dir\n")
    assert detect(tmp_path)["found"] == []


def test_read_sdd_source_shapes(tmp_path):
    _write(tmp_path, "openspec/specs/a.md", "AAA")
    _write(tmp_path, "openspec/specs/b.md", "BBB")
    src = read_sdd_source(tmp_path / "openspec", "openspec", tmp_path)
    assert src.kind == "openspec" and src.files == ["specs/a.md", "specs/b.md"]
    assert "# specs/a.md" in src.text and "AAA" in src.text and src.omitted == []


def test_read_missing_refuses(tmp_path):
    with pytest.raises(Refusal):
        read_sdd_source(tmp_path / "openspec", "openspec")


def _openspec_tree(tmp_path):
    _write(tmp_path, "openspec/specs/billing/spec.md", "### Requirement: invoices carry tax")
    _write(tmp_path, "openspec/changes/add-refunds/proposal.md", "### Requirement: refunds allowed")
    _write(tmp_path, "openspec/changes/archive/spec.md", "### Requirement: ancient ledger")


def test_openspec_default_reads_truth_only(tmp_path):
    _openspec_tree(tmp_path)
    src = read_sdd_source(tmp_path / "openspec", "openspec", tmp_path)
    assert src.files == ["specs/billing/spec.md"]
    assert src.proposals == []
    assert "invoices carry tax" in src.text
    assert "refunds allowed" not in src.text
    assert "ancient ledger" not in src.text


def test_openspec_proposals_read_labelled_archive_never(tmp_path):
    _openspec_tree(tmp_path)
    src = read_sdd_source(tmp_path / "openspec", "openspec", tmp_path, proposals=True)
    assert src.files == ["specs/billing/spec.md"]
    assert src.proposals == ["changes/add-refunds/proposal.md"]
    assert "# changes/add-refunds/proposal.md (proposal)" in src.text
    assert "ancient ledger" not in src.text


def test_read_kind_threads_proposals(tmp_path):
    _openspec_tree(tmp_path)
    assert read_kind(tmp_path, "openspec").proposals == []
    assert read_kind(tmp_path, "openspec", proposals=True).proposals == [
        "changes/add-refunds/proposal.md"]


def _speckit_dup_tree(tmp_path):
    _write(tmp_path, "specs/001-cart/spec.md", "FR-001 cart persists.\n")
    _write(tmp_path, "specs/002-checkout/spec.md", "FR-001 checkout charges.\n")


def test_duplicate_fr_ids_renumber_with_source_map(tmp_path):
    _speckit_dup_tree(tmp_path)
    src = read_sdd_source(tmp_path / "specs", "spec-kit", tmp_path)
    assert "FR-001 cart persists." in src.text
    assert "FR-002 checkout charges." in src.text
    assert src.renumbered == {
        "FR-001": {"file": "001-cart/spec.md", "old": "FR-001"},
        "FR-002": {"file": "002-checkout/spec.md", "old": "FR-001"}}


def test_unique_fr_ids_pass_through_untouched(tmp_path):
    _write(tmp_path, "specs/001-cart/spec.md", "FR-001 cart persists.\nFR-002 cart totals.\n")
    src = read_sdd_source(tmp_path / "specs", "spec-kit", tmp_path)
    assert "FR-001 cart persists.\nFR-002 cart totals." in src.text
    assert src.renumbered == {
        "FR-001": {"file": "001-cart/spec.md", "old": "FR-001"},
        "FR-002": {"file": "001-cart/spec.md", "old": "FR-002"}}


def _speckit_what_how_tree(tmp_path):
    _write(tmp_path, "specs/001-cart/spec.md", "FR-001 cart persists.\nFR-002 cart totals.\n")
    _write(tmp_path, "specs/001-cart/plan.md", "Use Postgres.\n")
    _write(tmp_path, "specs/001-cart/tasks.md", "Migrate schema.\n")
    _write(tmp_path, "specs/001-cart/research.md", "Evaluated SQLite.\n")
    _write(tmp_path, "specs/001-cart/contracts/api.md", "POST /cart.\n")
    _write(tmp_path, ".specify/memory/constitution.md", "All data EU-resident.\n")


def test_speckit_sorts_what_how_and_constraints(tmp_path):
    _speckit_what_how_tree(tmp_path)
    src = read_sdd_source(tmp_path / "specs", "spec-kit", tmp_path)
    assert src.roles == {"001-cart/spec.md": "what", "001-cart/plan.md": "how",
                         "001-cart/tasks.md": "how", "001-cart/research.md": "how",
                         "001-cart/contracts/api.md": "how"}
    assert src.constraints == [".specify/memory/constitution.md"]
    assert "EU-resident" in src.text
    assert "# .specify/memory/constitution.md (constraint)" in src.text


def test_kiro_sorts_what_how_and_steering(tmp_path):
    _write(tmp_path, ".kiro/specs/cart/requirements.md", "FR-001 cart persists.\n")
    _write(tmp_path, ".kiro/specs/cart/design.md", "Use Postgres.\n")
    _write(tmp_path, ".kiro/specs/cart/tasks.md", "Migrate schema.\n")
    _write(tmp_path, ".kiro/steering/python.md", "Type hints everywhere.\n")
    src = read_sdd_source(tmp_path / ".kiro/specs", "kiro", tmp_path)
    assert src.roles == {"cart/requirements.md": "what", "cart/design.md": "how",
                         "cart/tasks.md": "how"}
    assert src.constraints == [".kiro/steering/python.md"]
    assert "# .kiro/steering/python.md (constraint)" in src.text


def test_how_files_keep_references_literal(tmp_path):
    _write(tmp_path, "specs/001-cart/spec.md", "FR-001 cart persists.\n")
    _write(tmp_path, "specs/001-cart/plan.md", "Implements the cart.\n- FR-001: covered by the spec.\n")
    src = read_sdd_source(tmp_path / "specs", "spec-kit", tmp_path)
    assert "- FR-001: covered by the spec." in src.text
    assert src.renumbered == {"FR-001": {"file": "001-cart/spec.md", "old": "FR-001"}}


def test_openspec_truth_stays_unroled(tmp_path):
    _openspec_tree(tmp_path)
    src = read_sdd_source(tmp_path / "openspec", "openspec", tmp_path)
    assert src.roles == {}
    assert src.constraints == []


def test_sdd_read_records_drift_and_detect_reports_it(tmp_path):
    from deixon_engine.integrations.record import detect, load_record, sha_text
    _write(tmp_path, "specs/001-cart/spec.md", "FR-001 cart persists.\n")
    assert "sdd_drift" not in detect(tmp_path)
    read_kind(tmp_path, "spec-kit")
    assert load_record(tmp_path)["sdd_sources"] == {
        "specs/001-cart/spec.md": sha_text("FR-001 cart persists.\n")}
    assert detect(tmp_path)["sdd_drift"] == []
    _write(tmp_path, "specs/001-cart/spec.md", "FR-001 cart persists fast.\n")
    assert detect(tmp_path)["sdd_drift"] == [{"file": "specs/001-cart/spec.md",
                                              "change": "changed since it was read"}]


def test_detection_alone_records_no_baseline(tmp_path):
    from deixon_engine.integrations.record import detect, load_record
    _write(tmp_path, "specs/001-cart/spec.md", "FR-001 cart persists.\n")
    detect(tmp_path)
    detect(tmp_path)
    assert load_record(tmp_path)["sdd_sources"] == {}
    assert "sdd_drift" not in detect(tmp_path)


def test_petra_peer_detected(tmp_path):
    d = detect(tmp_path, peer_tools=["mcp__x", "petra_prove", "discuss"])
    assert [f["name"] for f in d["found"]] == ["petra"]
    d2 = detect(tmp_path, peer_tools=["mcp__x", "discuss"])
    assert d2["found"] == []


def test_choice_roundtrip_and_no_reoffer(tmp_path):
    _write(tmp_path, "specs/001-q/tasks.md", "# T\n")
    assert detect(tmp_path)["offers"] == ["sdd"]
    rec = set_choice(tmp_path, "sdd", True)
    assert rec["choices"] == {"sdd": True} and rec["offered"] == ["sdd"]
    d = detect(tmp_path)
    assert d["offers"] == [] and d["choices"] == {"sdd": True}
    assert load_record(tmp_path)["choices"] == {"sdd": True}


def test_unknown_integration_refuses(tmp_path):
    with pytest.raises(Refusal):
        set_choice(tmp_path, "qodo", True)


def test_read_kind_refuses(tmp_path):
    with pytest.raises(Refusal):
        read_kind(tmp_path, "qodo")
    with pytest.raises(Refusal):
        read_kind(tmp_path, "kiro")


def test_read_kind_finds(tmp_path):
    _write(tmp_path, ".kiro/specs/q/requirements.md", "# R\n")
    assert read_kind(tmp_path, "kiro").kind == "kiro"


def test_corrupt_record_refuses(tmp_path):
    p = record_path(tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("choices: [unclosed\n")
    with pytest.raises(Refusal):
        load_record(tmp_path)


# --- the Elephant-Goldfish Model, upstream and downstream ----------------------------------------------------

from deixon_engine.integrations.egm import (EgmRefused, _require, artifact_dir, classify, export_for_egm,
                                               find_egm, read_egm_source)

DESIGN = """# Expense approvals

## Problem
Managers approve expenses by email today.

## Goals
Every expense has one owner. The owner never approves their own expense.

## Target Scope & File Boundary
- src/approvals/service.py

## Alternatives considered
A spreadsheet.

## Rollout notes
Weekly.
"""


def _egm(root):
    _write(root, "docs/designs/concepts_brief.md", "# Concepts\n\n## Goals\nFaster approvals.\n")
    _write(root, "docs/designs/approvals.md", DESIGN)


def test_egm_not_detected_from_a_plain_designs_folder(tmp_path):
    _write(tmp_path, "docs/designs/anything.md", "# A design\n")
    assert detect(tmp_path)["found"] == []


def test_egm_detected_from_its_files_its_skills_or_its_directory_line(tmp_path):
    _egm(tmp_path)
    d = detect(tmp_path)
    assert [f["name"] for f in d["found"]] == ["egm"] and d["offers"] == ["egm"]
    assert "upstream" in d["found"][0]["ask"] and "downstream" in d["found"][0]["ask"]
    other = tmp_path / "other"
    other.mkdir()
    assert [f["name"] for f in detect(other, peer_tools=["egm:egm-review"])["found"]] == ["egm"]
    assert detect(other, peer_tools=["legmore"])["found"] == []
    _write(other, "AGENTS.md", "EGM artifact directory: .dev/docs\n")
    assert artifact_dir(other) == ".dev/docs"
    _write(other, ".dev/docs/feature.md", "# F\n")
    found = find_egm(other)
    assert found.present and found.docs == [".dev/docs/feature.md"]


def test_egm_options_are_recorded_and_unknown_ones_refused(tmp_path):
    rec = set_choice(tmp_path, "egm", True, {"upstream": True})
    assert rec["options"]["egm"] == {"upstream": True, "downstream": False}
    assert set_choice(tmp_path, "egm", False, {"upstream": True})["options"]["egm"] == {"upstream": False,
                                                                                        "downstream": False}
    with pytest.raises(Refusal, match="unknown option"):
        set_choice(tmp_path, "egm", True, {"sideways": True})
    with pytest.raises(Refusal, match="unknown option"):
        set_choice(tmp_path, "sdd", True, {"upstream": True})


def test_egm_steps_refuse_until_the_person_chose_them(tmp_path):
    _egm(tmp_path)
    _write(tmp_path, "req.md", "R1. Every expense has one owner.\n")
    with pytest.raises(EgmRefused, match="not chosen EGM upstream"):
        read_egm_source(tmp_path)
    with pytest.raises(EgmRefused, match="not chosen EGM downstream"):
        export_for_egm(tmp_path, tmp_path / "req.md")
    set_choice(tmp_path, "egm", True, {"upstream": True})
    with pytest.raises(EgmRefused, match="downstream"):
        _require(tmp_path, "downstream")
    _require(tmp_path, "upstream")


def test_upstream_sorts_what_from_how_and_records_drift(tmp_path):
    _egm(tmp_path)
    set_choice(tmp_path, "egm", True, {"upstream": True})
    out = read_egm_source(tmp_path)
    assert out["files"] == ["docs/designs/approvals.md", "docs/designs/concepts_brief.md"]
    cls = {(s["file"], s["heading"]): s["class"] for s in out["sections"]}
    assert cls[("docs/designs/approvals.md", "Goals")] == "what"
    assert cls[("docs/designs/approvals.md", "Problem")] == "what"
    assert cls[("docs/designs/approvals.md", "Target Scope & File Boundary")] == "how"
    assert cls[("docs/designs/approvals.md", "Alternatives considered")] == "how"
    assert cls[("docs/designs/approvals.md", "Rollout notes")] == "how"
    assert "EGM" in out["attribution"]
    assert detect(tmp_path)["egm_drift"] == []
    _write(tmp_path, "docs/designs/approvals.md", DESIGN + "\n## Goals, again\nAlso refunds.\n")
    assert detect(tmp_path)["egm_drift"] == [{"file": "docs/designs/approvals.md",
                                              "change": "changed since it was read"}]


def test_upstream_refusals(tmp_path):
    set_choice(tmp_path, "egm", True, {"upstream": True})
    with pytest.raises(EgmRefused, match="no EGM design docs"):
        read_egm_source(tmp_path)
    with pytest.raises(EgmRefused, match="no EGM doc at"):
        read_egm_source(tmp_path, "../outside.md")


def test_classify_leaves_mixed_and_unknown_headings_to_the_person():
    assert classify("User journeys") == "what"
    assert classify("API and data structures") == "how"
    assert classify("Goals and implementation") == "unsure"
    assert classify("Appendix") == "unsure"


def test_downstream_names_requirements_without_copying_them(tmp_path):
    _write(tmp_path, "req.md", "R1. Every expense has one owner.\nR2. The owner never approves their own expense.\n")
    _write(tmp_path, "m.als", "sig E {}\n-- @req R1\nfact One { some E }\n")
    _write(tmp_path, "scenarios.feature",
           "Feature: x\n  @R1\n  Scenario: S1 Submit (R1)\n  @R1 @R2\n  Scenario: S2 Approve (R1, R2)\n")
    set_choice(tmp_path, "egm", True, {"downstream": True})
    out = export_for_egm(tmp_path, tmp_path / "req.md", tmp_path / "m.als", tmp_path / "scenarios.feature")
    assert out["written"] == "docs/designs/deixon-constraints.md" and out["requirements"] == 2
    text = (tmp_path / out["written"]).read_text()
    assert "| R1 | fact One | 2 |" in text and "| R2 | — | 1 |" in text
    assert "Every expense has one owner" not in text and "never approves" not in text   # one home (Rule 6)
    assert "[req.md](req.md)" in text and "elephant-goldfish-model" in text
    assert "deixon-constraints.md" not in find_egm(tmp_path).docs      # its own export is not an EGM source


def test_downstream_refuses_an_empty_requirements_document(tmp_path):
    _write(tmp_path, "req.md", "nothing numbered\n")
    set_choice(tmp_path, "egm", True, {"downstream": True})
    with pytest.raises(EgmRefused, match="no numbered requirements"):
        export_for_egm(tmp_path, tmp_path / "req.md")


def _sdd_signals_tree(tmp_path):
    _write(tmp_path, "specs/001-loft/spec.md",
           "FR-001 loft shelves crates.\n"
           "[NEEDS CLARIFICATION: oversize crates?]\n"
           "Given a crate on the shelf\n"
           "When the lifter takes it\n"
           "Then the shelf is empty\n"
           "WHEN the alarm trips THEN the shutters close.\n"
           "When stock runs out the clerk reorders.\n"
           "SC-001: p99 intake under 200ms.\n"
           "#### Scenario: night intake\n"
           "A cart arrives after close; the night hatch opens.\n")


def test_sdd_signals_extract_to_questions_scenarios_and_nfr(tmp_path):
    _sdd_signals_tree(tmp_path)
    src = read_sdd_source(tmp_path / "specs", "spec-kit", tmp_path)
    assert src.open_questions == [{"file": "001-loft/spec.md", "text": "oversize crates?"}]
    assert src.scenarios == [
        {"file": "001-loft/spec.md", "form": "given-when-then",
         "text": "Given a crate on the shelf\nWhen the lifter takes it\nThen the shelf is empty"},
        {"file": "001-loft/spec.md", "form": "ears",
         "text": "WHEN the alarm trips THEN the shutters close."},
        {"file": "001-loft/spec.md", "form": "openspec",
         "text": "night intake\nA cart arrives after close; the night hatch opens."}]
    assert src.nfr == [{"file": "001-loft/spec.md", "text": "SC-001: p99 intake under 200ms."}]


def test_signals_ignore_how_files_and_bare_markers_keep_their_line(tmp_path):
    _write(tmp_path, "specs/001-loft/spec.md", "FR-001 loft shelves crates.\n[NEEDS CLARIFICATION]\n")
    _write(tmp_path, "specs/001-loft/plan.md",
           "Given a crate on the shelf\nWhen the lifter takes it\nThen the shelf is empty\n")
    src = read_sdd_source(tmp_path / "specs", "spec-kit", tmp_path)
    assert src.scenarios == []
    assert src.open_questions == [{"file": "001-loft/spec.md", "text": "[NEEDS CLARIFICATION]"}]

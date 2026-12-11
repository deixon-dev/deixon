"""P1 r9 part B, pre-build blockers: the order classification (B1) and the
``@seeded-for`` one-file arrangement (B2)."""

from __future__ import annotations

from deixon_engine.agent.contract_model import (
    assumption_line,
    classify_transform,
    emit_pairing_model,
    order_clause,
)
from deixon_engine.alloy.text import read_model
from deixon_engine.checker.alloy import run_alloy_text
from deixon_engine.lints import alloy as A


def test_order_preserving_forms_are_the_closed_list():
    for op in ("slice", "filter", "delete_index", "delete_predicate", "append"):
        assert classify_transform(op) == "induced", op
        assert order_clause("induced") == "and Induced[h, h2]"


def test_reordering_or_unresolved_transform_is_free():
    for op in ("merge", "sort", "insert_index", "unknown", ""):
        assert classify_transform(op) == "free", op
        assert order_clause("free") == ""


def test_assumption_line_names_transform_form_and_anchor():
    assert assumption_line("trim", "filter", "lessor.go", 42) == (
        "assumes trim keeps message order (classified as filtering in input order, lessor.go:42)")


def test_emitted_model_uses_induced_or_free_and_the_tag():
    induced = emit_pairing_model(form="induced")
    assert "and Induced[h, h2]" in induced and "@seeded-for TrimKeepsWellFormed" in induced
    free = emit_pairing_model(form="free")
    assert "Induced[h, h2]" not in free and "Induced[h1, h2]" not in free
    untagged = emit_pairing_model(seeded_for=None)
    assert "@seeded-for" not in untagged


def _sat(model: str, label: str) -> bool | None:
    run = run_alloy_text(model, timeout=120)
    return next(c.sat for c in run.commands if c.check and c.label == label)


def test_tagged_seeded_check_passes_both_lints_and_has_its_counterexample():
    text = emit_pairing_model()
    m = read_model(text)
    assert A.lint_asserts_can_fail(m, timeout=120) == []
    assert A.lint_seeded_arrangement(m) == []
    assert A.lint_witnesses_satisfiable(m, timeout=120) == []
    # The middle-pair deletion: the seeded check finds a counterexample at 6 Item.
    assert _sat(text, "SeededTrimKeepsWellFormed") is True


def test_the_same_seeded_check_untagged_is_refused_by_the_facts_removed_lint():
    # Below the seeded scope (3 Item cannot hold two pairs) the facts-removed control fires on
    # both the real assert and the seeded check; the tag is what replaces it (B2).
    found = A.lint_asserts_can_fail(read_model(emit_pairing_model(seeded_for=None, scope=(4, 3))),
                                    timeout=120)
    assert {f.code for f in found} == {"ALS-DECLARATIONS-ONLY"}
    assert len(found) == 2


SPLIT_CHECK = """module split
abstract sig A {}
assert SeededReal { all a: A | a = a }
-- @seeded-for Real
check SeededReal for 3
"""


def test_a_tag_naming_an_assert_in_another_file_is_refused_in_one_file_terms():
    # The gate reads one model file: there is no neighbouring-model reading to earn, so the
    # refusal says only what holds -- the assert must be in this file, beside its seed.
    found = A.lint_seeded_arrangement(read_model(SPLIT_CHECK))
    assert {f.code for f in found} == {"ALS-SEEDED-ARRANGEMENT"}
    assert "one model file" in found[0].message
    assert "another model file" not in found[0].message


def test_an_identity_seeded_check_is_refused_as_not_calling_the_transform():
    found = A.lint_seeded_arrangement(read_model(emit_pairing_model(identity_seeded=True)))
    assert {f.code for f in found} == {"ALS-SEEDED-NO-TRANSFORM"}
    assert "trim" in found[0].message


def test_a_reordering_transform_takes_the_free_form_and_still_finds_its_seed():
    assert classify_transform("merge") == "free"
    text = emit_pairing_model(form="free")
    assert "Induced[h, h2]" not in text
    assert _sat(text, "SeededTrimKeepsWellFormed") is True

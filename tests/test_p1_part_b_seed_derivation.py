"""Part B, the derived seed: a tag counts only when its command is the assert's own formula.

A measured seed that is merely *related* to the assert -- it calls a predicate that reaches the
transform -- used to exempt the assert from the facts-removed control, so a counterexample of
some other formula bought a clean verdict for a vacuous assert. The rule that closes it is
mechanical: the seeded assert's body is the assert's body with exactly one change, the transform
call ``T[h, h2]`` renamed to ``Seeded<F>T[h, h2]``; that predicate is
``some h1: History | T[h, h1] and Break<F>[h1, h2]``; and ``Break<F>`` is the engine's own edit
for a family the assert's conclusion uses, from the closed list in ``alloy/seeded.py``. A tag
that fails any of it is not honoured, and the facts-removed control runs.

The four cases the review named are here:

* (a) an unrelated measured seed beside a vacuous assert is refused as declarations-only;
* (b) a derived seed for a vacuous-hypothesis assert has no counterexample, and the assert is
  not shown able to fail;
* (c) a hand-written Break, off the list, is refused;
* (d) with the derivation check deleted, (a) comes back clean -- the check is load-bearing.

The fifth case is the one the part B landing's advisory 2 measured: the derivation reads the
transform's *name*, not its body, so a hand-written no-op transform beside the engine's own Break
is accepted today. That behaviour is **pinned, not approved** -- see the test's docstring.
"""

from __future__ import annotations

import pytest

from deixon_engine.agent.contract_model import REAL_BODY, emit_pairing_model
from deixon_engine.alloy.seeded import (
    BREAK_FORMS,
    EMITTED_BREAK_FORMS,
    SeedReading,
    break_body,
    break_of,
    call_substitution,
    conclusion_families,
    derive_seeded_body,
    seed_reading,
)
from deixon_engine.alloy.text import normalise, read_model
from deixon_engine.errors import LintRejected
from deixon_engine.gates import check_alloy
from deixon_engine.lints import alloy as A

# An unrelated formula, measured by the solver (it has a counterexample at scope 3), tagged as
# the seed of a vacuous assert: the tag is tied to the assert by name and by nothing else.
UNRELATED_SEED = """module escape

abstract sig A {}
pred transform[a: A] { a = a }
pred dummy[a: A] { some b: A | b != a }

assert Real { all a: A | transform[a] }
assert Unrelated { all a: A | transform[a] and not dummy[a] }

run Witness { some A } for 3
check Real for 3
-- @seeded-for Real
check Unrelated for 3
"""

# The engine's Break with a body of our own: the name still says ``drop_call``, the text does not.
HAND_WRITTEN_BREAK = emit_pairing_model(scope=(4, 3)).replace("h2.items = h1.items - c",
                                                              "h2.items = h1.items + c")

# The emitted model with trim's body replaced by a no-op. The assert's text, the seed's shape,
# Break's text and the tag are the engine's own byte for byte; only the transform's body is
# written, and it does nothing. This is the case the part B landing's advisory 2 measured.
NOOP_TRANSFORM = emit_pairing_model().replace("h2.items = h.items - c - (h.items & Reasoning & call.c)",
                                              "h2.items = h.items")


def _write(tmp_path, text, name="model.als"):
    path = tmp_path / name
    path.write_text(text)
    return path


def _codes(findings):
    return {f.code for f in findings}


def _tagged_check(model):
    return next(p for p in model.of("check") if p.tags.seeded_for)


def _reading(model, real="TrimKeepsWellFormed"):
    return seed_reading(model, _tagged_check(model), real)


def _vacuous_hypothesis(text: str) -> str:
    """The emitted model with a transform no history can satisfy: the real assert's hypothesis is
    vacuous, so a seed derived from it has no counterexample to find."""
    head, tail = text.split("pred trim[h, h2: History] {", 1)
    _, rest = tail.split("\n}\n", 1)
    return head + "pred trim[h, h2: History] {\n  no h2.items and some h2.items\n}\n" + rest


# ---- (a) the unrelated measured seed ----------------------------------------------------

def test_a_measured_seed_that_is_not_the_asserts_formula_is_refused_as_declarations_only(tmp_path):
    path = _write(tmp_path, UNRELATED_SEED)
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert _codes(e.value.findings) == {"ALS-DECLARATIONS-ONLY"}
    # the finding carries the reason the tag did not count, so the escape is not silent
    assert "not honoured" in e.value.findings[0].message
    assert "formula" in e.value.findings[0].message


def test_without_the_tag_the_same_model_is_refused_the_same_way(tmp_path):
    # The tag changed nothing: the vacuous assert was always the control's business.
    path = _write(tmp_path, UNRELATED_SEED.replace("-- @seeded-for Real\n", ""), "untagged.als")
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert _codes(e.value.findings) == {"ALS-DECLARATIONS-ONLY"}


def test_a_measured_label_cannot_cover_an_assert_whose_seed_is_not_derived():
    # The control skips a check on two independent grounds: the seed is derived *and* it was
    # measured. Handing the measured label in directly must still cover nothing, so a caller that
    # computes evidence some other way cannot buy the exemption either.
    model = read_model(UNRELATED_SEED)
    checks, asserts = A._seeded_pair(model, evidence={"Unrelated"})
    assert checks == set() and asserts == set()


# ---- (b) a derived seed with no witness ------------------------------------------------

def test_a_derived_seed_for_a_vacuous_hypothesis_escalates_and_never_reads_clean(tmp_path):
    text = _vacuous_hypothesis(emit_pairing_model())
    model = read_model(text)
    # the arrangement is right and the seed is derived: this is not a misarrangement refusal
    assert A.lint_seeded_arrangement(model) == []
    assert A.seed_reasons(model) == {}
    assert _reading(model).honoured
    path = _write(tmp_path, text)
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    codes = _codes(e.value.findings)
    assert "ALS-SEEDED-NO-COUNTEREXAMPLE" in codes     # escalation, never a clean verdict
    message = next(f for f in e.value.findings if f.code == "ALS-SEEDED-NO-COUNTEREXAMPLE").message
    assert "not shown able to fail" in message
    # and behind the refused tag the control still speaks for both checks
    assert _codes(A.lint_asserts_can_fail(model, timeout=120)) == {"ALS-SEEDED-NO-COUNTEREXAMPLE",
                                                                   "ALS-DECLARATIONS-ONLY"}


# ---- (c) a hand-written Break ----------------------------------------------------------

def test_a_hand_written_break_is_not_honoured_and_the_control_speaks(tmp_path):
    model = read_model(HAND_WRITTEN_BREAK)
    # nothing to refuse outright: the name is the engine's, only the edit is somebody's own
    assert A.lint_seeded_arrangement(model) == []
    reasons = A.seed_reasons(model)
    assert "TrimKeepsWellFormed" in reasons
    assert "engine" in reasons["TrimKeepsWellFormed"]
    path = _write(tmp_path, HAND_WRITTEN_BREAK, "hand.als")
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert _codes(e.value.findings) == {"ALS-DECLARATIONS-ONLY"}
    # The engine's own Break at the same scope is a seed that simply has no witness: it escalates
    # with its own finding instead, which is what a tag on the list earns.
    engine = _write(tmp_path, emit_pairing_model(scope=(4, 3)), "engine.als")
    with pytest.raises(LintRejected) as e2:
        check_alloy(engine, profile="none", neighbours={}, falsify=False)
    assert "ALS-SEEDED-NO-COUNTEREXAMPLE" in _codes(e2.value.findings)


# ---- (c2) a hand-written transform: pinned, not approved --------------------------------

def test_a_hand_written_no_op_transform_beside_the_engines_break_is_pinned_accepted(tmp_path):
    """Pinned, not approved: the derivation reads the transform's name, never its body.

    A hand-written no-op transform sits beside the engine's own Break, with the assert's text and
    the seed's shape verbatim. The derivation honours it, because it checks that the transform is
    a predicate, that the seed calls it by name, and that Break is the engine's text -- and never
    reads the transform's body. So the tagged model comes back **clean**, with
    ``SeededTrimKeepsWellFormed`` SAT, while the same text without the tag is refused
    ``ALS-DECLARATIONS-ONLY``: the seed's counterexample is Break's edit, not a counterexample of
    the transform.

    This test **pins** that measured behaviour; it does not approve it. A no-op transform is
    accepted today, and a later decision to refuse it is a design question, not a test change:
    when that decision is taken this test goes red and is changed deliberately, which is exactly
    what pinning it is for.
    """
    model = read_model(NOOP_TRANSFORM)
    # the transform's body is the hand-written no-op, asserted verbatim -- nothing else reads it
    assert normalise(model.named("pred", "trim").body) == normalise(
        "some c: h.items & FunctionCall |\n    h2.items = h.items\n    and Induced[h, h2]")
    # and the rest of the derivation's inputs are the engine's own: the assert's text, the seed's
    # shape and Break's text
    assert model.named("assert", "TrimKeepsWellFormed").body == REAL_BODY
    assert break_of(model, "BreakFunctionCallDropCall") == ("drop_call", "FunctionCall")
    reading = _reading(model)
    assert reading.transform == "trim" and reading.seed == "SeededTrim"
    assert reading.honoured and reading.break_form == "drop_call"
    assert A.seed_reasons(model) == {}

    # the tagged gate: clean, and the seed's counterexample is the one it is measured on
    tagged = _write(tmp_path, NOOP_TRANSFORM, "noop_tagged.als")
    verdict, commands = check_alloy(tagged, profile="none", neighbours={}, falsify=False)
    assert verdict.outcome == "clean"
    assert next(c.sat for c in commands if c.label == "SeededTrimKeepsWellFormed") is True
    # the same text without the tag: the control runs, and the assert is declarations-only
    untagged = _write(tmp_path, NOOP_TRANSFORM.replace("-- @seeded-for TrimKeepsWellFormed\n", ""),
                      "noop_untagged.als")
    with pytest.raises(LintRejected) as e:
        check_alloy(untagged, profile="none", neighbours={}, falsify=False)
    assert _codes(e.value.findings) == {"ALS-DECLARATIONS-ONLY"}


# ---- (d) the check is load-bearing -----------------------------------------------------

def test_deleting_the_derivation_check_brings_the_clean_verdict_back(tmp_path, monkeypatch):
    def every_tag_is_a_seed(model, check):
        return [SeedReading(name, honoured=True, transform="trim", seed="SeededTrim", calls_transform=True)
                for name in check.tags.seeded_for]

    monkeypatch.setattr(A, "_readings", every_tag_is_a_seed)
    path = _write(tmp_path, UNRELATED_SEED)
    verdict, _ = check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert verdict.outcome == "clean"        # the false clean (a) exists to keep out


# ---- the derivation itself -------------------------------------------------------------

def test_the_seeded_body_is_the_assert_body_with_one_renamed_call():
    derived = derive_seeded_body(REAL_BODY, "trim", "SeededTrim")
    assert derived == REAL_BODY.replace("trim[", "SeededTrim[")
    assert call_substitution(REAL_BODY, derived) == ("trim", "SeededTrim", ["h", "h2"])


def test_any_other_difference_is_not_the_one_substitution():
    derived = derive_seeded_body(REAL_BODY, "trim", "SeededTrim")
    for other in (derived.replace("WellFormed[h2]", "WellFormed[h]"),
                  derived + " and 1 = 2",
                  REAL_BODY.replace("WellFormed[h] and ", ""),
                  derived.replace("SeededTrim[h, h2]", "SeededTrim[h2, h]")):
        assert call_substitution(REAL_BODY, other) is None, other


def test_a_derivation_needs_exactly_one_transform_call():
    with pytest.raises(ValueError):
        derive_seeded_body("all h, h2: History | WellFormed[h2]", "trim", "SeededTrim")


def test_the_closed_list_is_closed_and_the_slice_emits_part_of_it():
    assert BREAK_FORMS == ("drop_call", "drop_referenced_call", "swap_neighbours",
                           "duplicate_counted_item", "clear_required_field")
    for form in BREAK_FORMS:
        if form in EMITTED_BREAK_FORMS:
            continue
        with pytest.raises(ValueError):
            break_body(form, "FunctionCall", referrer="Reasoning")


def test_the_engine_break_is_recognised_by_name_and_text():
    model = read_model(emit_pairing_model())
    assert break_of(model, "BreakFunctionCallDropCall") == ("drop_call", "FunctionCall")
    assert break_of(model, "BreakPairing") is None                       # a hand-picked name
    edited = emit_pairing_model().replace("h2.items = h1.items - c", "h2.items = h1.items - c - c")
    assert break_of(read_model(edited), "BreakFunctionCallDropCall") is None   # a hand-picked edit


def test_the_engine_break_is_recognised_with_and_without_the_order_conjunct():
    for form, induced in (("induced", True), ("free", False)):
        model = read_model(emit_pairing_model(form=form))
        assert break_of(model, "BreakFunctionCallDropCall") == ("drop_call", "FunctionCall")
        assert ("Induced[h1, h2]" in model.text) is induced


def test_every_emitted_break_form_is_honoured_and_named():
    for form in EMITTED_BREAK_FORMS:
        reading = _reading(read_model(emit_pairing_model(break_form=form)))
        assert reading.honoured and reading.break_form == form, form
        assert reading.transform == "trim" and reading.seed == "SeededTrim"


def test_a_break_on_a_family_the_conclusion_does_not_use_is_not_a_seed():
    model = read_model(emit_pairing_model(break_family="Text"))
    assert conclusion_families(model, model.named("assert", "TrimKeepsWellFormed")) == {"FunctionCall",
                                                                                       "Reasoning"}
    reading = _reading(model)
    assert not reading.honoured and "Text" in reading.reason


def test_a_seed_that_swaps_the_break_arguments_is_not_the_derived_form():
    text = emit_pairing_model().replace("BreakFunctionCallDropCall[h1, h2]",
                                        "BreakFunctionCallDropCall[h2, h1]")
    reason = A.seed_reasons(read_model(text))["TrimKeepsWellFormed"]
    assert "Break[h1, h2]" in reason

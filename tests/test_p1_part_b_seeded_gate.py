"""Part B, revision: the ``@seeded-for`` arrangement has to hold at the gate, not only in the lint.

Two defects in the pre-build, both reproduced here first:

* the tag exempted a check from the facts-removed control with no gate-time validation, so a
  vacuous self-seeded assert came back **clean** where the check without the tag is refused;
* the emitted part-B model's intended clean arrangement came back **violated**, because the
  seeded check's wanted counterexample was counted as a violation of the model.

A tag is evidence only when it is well-formed (``ALS-SEEDED-ARRANGEMENT`` /
``ALS-SEEDED-NO-TRANSFORM``) *and* its check was measured to find its counterexample
(``ALS-SEEDED-NO-COUNTEREXAMPLE``). Anything less and the facts-removed control still runs.
"""

from __future__ import annotations

import pytest

from deixon_engine.agent.contract_model import emit_pairing_model
from deixon_engine.alloy.text import read_model
from deixon_engine.errors import LintRejected
from deixon_engine.gates import check_alloy
from deixon_engine.lints import alloy as A

# The bypass: an assert that holds by its declarations alone, its own
# check tagged as seeding it. Nothing measures the tag, so the control is skipped for both.
SELF_SEEDED = """module bypass
abstract sig A {}
assert RealVacuous { all a: A | a = a }
run Witness { some A } for 3
-- @seeded-for RealVacuous
check RealVacuous for 3
"""

# A derived seed whose hypothesis the solver cannot satisfy: the tag is the assert's own formula
# (so it is a seed), but it finds no counterexample and is therefore no evidence at all — it must
# not carry the assert's rule-8 exemption. Below the seeded scope (3 Item cannot hold the pair the
# break needs) the derivation holds and the witness does not.
SEEDED_NO_WITNESS = emit_pairing_model(scope=(4, 3))

# The seeded check is well formed, is in the right file and does find its counterexample, but
# the assert it claims to seed calls no predicate: a check on ``some A`` cannot show that
# ``all a: A | a = a`` can fail. The assert is the facts-removed control's own business.
NO_CALL_SEED = """module nocall
abstract sig A {}
assert RealVacuous { all a: A | a = a }
assert Seeded { some A }
run Witness { some A } for 3
check RealVacuous for 3
-- @seeded-for RealVacuous
check Seeded for 3
"""

# An assert that only calls a predicate through a chain is not, by that fact, seeded: the tag has
# to be the assert's own formula. The transform sits three calls deep here and the seed names only
# the outermost one, so the tag is related to the assert by name and by reach -- and by nothing else.
CHAINED_SEED = """module deep
abstract sig A {}
pred transform[a: A] { a = a }
pred mid[a: A] { transform[a] }
pred tie[a: A] { mid[a] }
assert Real { all a: A | transform[a] }
assert Seeded { some a: A | tie[a] }
run Witness { some A } for 3
-- @seeded-for Real
check Seeded for 3
"""

# A check tagged as seeding its own assert measures nothing, whatever predicates it calls.
SELF_SEED_WITH_CALL = """module selfseed
abstract sig A {}
pred P[a: A] { a = a }
assert Real { all a: A | P[a] }
run Witness { some A } for 3
-- @seeded-for Real
check Real for 3
"""

# Two checks of one assert: one command per assert is all the solver's labels can tell apart.
DUP_CHECK = """module dup
abstract sig A {}
pred P[a: A] { a = a }
assert Real { all a: A | P[a] }
assert Seeded { some a: A | P[a] }
run Witness { some A } for 3
check Seeded for 3
-- @seeded-for Real
check Seeded for 3
"""


def _write(tmp_path, text, name="model.als"):
    path = tmp_path / name
    path.write_text(text)
    return path


def _codes(findings):
    return {f.code for f in findings}


# ---- finding 1: the tag must not silence the facts-removed control ---------------------

def test_gate_refuses_a_vacuous_assert_seeded_by_its_own_check(tmp_path):
    path = _write(tmp_path, SELF_SEEDED)
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert "ALS-SEEDED-ARRANGEMENT" in _codes(e.value.findings)


def test_the_facts_removed_control_still_fires_behind_a_tag(tmp_path):
    found = A.lint_asserts_can_fail(read_model(SELF_SEEDED), timeout=120)
    # the tag is no seed (it names its own check's assert), so the control speaks for the assert
    # and the finding says the tag did not count
    assert _codes(found) == {"ALS-DECLARATIONS-ONLY"}
    assert "not honoured" in found[0].message


def test_gate_refuses_a_tagged_check_that_finds_no_counterexample(tmp_path):
    path = _write(tmp_path, SEEDED_NO_WITNESS)
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert "ALS-SEEDED-NO-COUNTEREXAMPLE" in _codes(e.value.findings)


def test_the_control_is_not_skipped_by_a_seeded_check_without_its_counterexample():
    found = A.lint_asserts_can_fail(read_model(SEEDED_NO_WITNESS), timeout=120)
    assert "ALS-DECLARATIONS-ONLY" in _codes(found)
    assert "ALS-SEEDED-NO-COUNTEREXAMPLE" in _codes(found)


def test_the_tag_is_refused_outside_a_check_paragraph():
    text = """module misplaced
abstract sig A {}
-- @seeded-for Real
assert Real { some a: A }
run Witness { some A } for 3
check Real for 3
"""
    assert "ALS-SEEDED-TAG-PLACEMENT" in _codes(A.lint_static(read_model(text)))


def test_gate_refuses_a_seed_whose_assert_calls_no_predicate(tmp_path):
    path = _write(tmp_path, NO_CALL_SEED)
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert "ALS-SEEDED-ARRANGEMENT" in _codes(e.value.findings)


def test_a_self_seeded_check_is_refused_by_the_arrangement_lint():
    assert _codes(A.lint_seeded_arrangement(read_model(SELF_SEED_WITH_CALL))) == {"ALS-SEEDED-ARRANGEMENT"}


def test_a_tag_on_one_of_two_checks_of_the_same_assert_is_refused():
    # The solver labels both commands alike, so the tag cannot name which one is the seed; the
    # gate must not read one of them as evidence and drop the other's counterexample.
    assert _codes(A.lint_seeded_arrangement(read_model(DUP_CHECK))) == {"ALS-SEEDED-ARRANGEMENT"}


def test_an_ambiguous_check_label_is_never_evidence():
    evidence, _ = A.seeded_evidence(read_model(DUP_CHECK), timeout=120)
    assert evidence == set()


def test_a_seed_merely_related_by_a_predicate_chain_is_not_honoured():
    model = read_model(CHAINED_SEED)
    # no misarrangement to refuse outright: the two asserts are in one file and differ
    assert A.lint_seeded_arrangement(model) == []
    # but the tag is not a seed, so nothing covers the assert and the reason is on record
    assert "Real" in A.seed_reasons(model)
    assert "formula" in A.seed_reasons(model)["Real"]


# ---- finding 2: the emitted part-B model must get the verdict it is built for ---------

def test_the_emitted_part_b_model_gets_a_clean_verdict_through_the_gate(tmp_path):
    path = _write(tmp_path, emit_pairing_model())
    verdict, commands = check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert verdict.outcome == "clean", verdict.violated
    assert not verdict.violated
    # and the seeded check really did run: it is evidence, not a silent skip
    seeded = [c for c in commands if c.label == "SeededTrimKeepsWellFormed"]
    assert seeded and seeded[0].sat is True


def test_the_emitted_model_is_refused_untagged_at_the_gate(tmp_path):
    # Below the seeded scope (3 Item cannot hold two pairs) the control fires on both checks:
    # this is the behaviour the tag replaces, still reachable when the tag is removed.
    path = _write(tmp_path, emit_pairing_model(seeded_for=None, scope=(4, 3)))
    with pytest.raises(LintRejected) as e:
        check_alloy(path, profile="none", neighbours={}, falsify=False)
    assert _codes(e.value.findings) == {"ALS-DECLARATIONS-ONLY"}

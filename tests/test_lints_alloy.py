"""Alloy lints reject exemplars and accept the clean control; asserts true
by declarations alone and asserts restating a fact are rejected; an unsatisfiable witness
is reported with its core mapped to sources; a circular promotion is refused."""

import pytest

from deixon_engine.alloy.core import promote_to_fact, unsat_core
from deixon_engine.alloy.text import load_model, read_model
from deixon_engine.errors import PromotionRefused
from deixon_engine.lints import alloy as A

CORPUS_EXEMPLARS = ["ALS-NO-WITNESS", "ALS-INT-RANGE", "ALS-SET-ARITH", "ALS-RESTATES-FACT"]


def codes(findings):
    return {f.code for f in findings}


@pytest.mark.parametrize("code", CORPUS_EXEMPLARS)
def test_corpus_exemplar_is_rejected(fix, code):
    assert code in codes(A.lint_static(load_model(fix / "corpus" / code / "spec.als")))


def test_clean_control_passes_static_and_solver_lints(fix):
    m = load_model(fix / "clean" / "shipping.als")
    assert A.lint_static(m, mode="code", requirement_ids={"R2"}, code_symbols={"ShippingService.create"}) == []
    assert A.lint_asserts_can_fail(m, timeout=120) == []
    assert A.lint_witnesses_satisfiable(m, timeout=120) == []


def test_fact_without_enforcing_source_in_code_mode(fix):
    m = load_model(fix / "corpus" / "ALS-RESTATES-FACT" / "spec.als")
    assert "ALS-FACT-UNSOURCED" in codes(A.lint_static(m, mode="code"))
    assert "ALS-FACT-UNSOURCED" not in codes(A.lint_static(m, mode="deixon"))


TYPING = """module typing
sig Customer {}
sig Order { customer: one Customer }
abstract sig Person {}
sig Manager, Developer, Tester extends Person {}
assert NoDanglingRefs { all o: Order | o.customer in Customer }
assert RolesDisjoint { no Manager & Developer and no Manager & Tester and no Developer & Tester }
run Witness { some Order } for 3
check NoDanglingRefs for 3
check RolesDisjoint for 3
"""


def test_asserts_true_by_declarations_alone_are_rejected():
    found = A.lint_asserts_can_fail(read_model(TYPING), timeout=120)
    assert {f.code for f in found} == {"ALS-DECLARATIONS-ONLY"} and len(found) == 2


CONFLICT = """module conflict
sig Customer {}
sig Order { customer: one Customer }
-- @req R3
fact EveryCustomerOrdered { all c: Customer | some customer.c }
-- @req R7
fact SomeCustomerIdle { some c: Customer | no customer.c }
-- @req R1
fact CustomersExist { some Customer }
fact FewOrders { #Order < 5 }
run Witness {} for 3
"""


def test_unsat_witness_core_names_the_conflicting_requirements():
    m = read_model(CONFLICT)
    assert {f.code for f in A.lint_witnesses_satisfiable(m, timeout=120)} == {"ALS-WITNESS-UNSAT"}
    core = unsat_core(m, "Witness", timeout=120)
    # Minimal: SomeCustomerIdle already implies a customer exists, so CustomersExist (R1)
    # is not needed for the contradiction, and FewOrders is irrelevant to it.
    assert {c.name for c in core} == {"EveryCustomerOrdered", "SomeCustomerIdle"}
    assert {r for c in core for r in c.req} == {"R3", "R7"}


def test_unsat_core_is_empty_for_a_satisfiable_witness(fix):
    assert unsat_core(load_model(fix / "clean" / "shipping.als"), "Witness", timeout=120) == []


ACCOUNT = """module acct
sig Account { balance: one Int }
pred NonNegative { all a: Account | a.balance >= 0 }
assert NoOverdraft { all a: Account | a.balance >= 0 }
run Witness { some Account } for 3 but 5 Int
check NoOverdraft for 3 but 5 Int
"""


def test_promotion_without_source_is_refused():
    with pytest.raises(PromotionRefused, match="enforcing source"):
        promote_to_fact(read_model(ACCOUNT), "NonNegative", source=None)


def test_circular_promotion_is_refused():
    with pytest.raises(PromotionRefused, match="circular"):
        promote_to_fact(read_model(ACCOUNT), "NonNegative", source="db.accounts#chk_balance", timeout=120)


def test_promotion_of_unknown_predicate_is_refused():
    with pytest.raises(PromotionRefused, match="no predicate"):
        promote_to_fact(read_model(ACCOUNT), "Missing", source="x")


def test_sourced_non_circular_promotion_is_allowed():
    text = ACCOUNT.replace("pred NonNegative { all a: Account | a.balance >= 0 }",
                           "pred SomeoneSolvent { some a: Account | a.balance > 0 }")
    out = promote_to_fact(read_model(text), "SomeoneSolvent", source="LedgerService.open", timeout=120)
    assert "fact SomeoneSolvent" in out and "@code LedgerService.open" in out

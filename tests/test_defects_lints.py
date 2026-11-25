"""Engine defects spec authors hit in the lints.

Each test reproduces what an author hit; each fix keeps a positive test showing the lint still
refuses the case it was built for.
"""

import shutil
from pathlib import Path

import pytest

from conftest import write_tla
from deixon_engine.checker.tlc import run_sany, run_tlc
from deixon_engine.errors import LintRejected, SpecError
from deixon_engine.falsify import falsify_tla, tla_mutants
from deixon_engine.gates import check_tla
from deixon_engine.lints import tla as T
from deixon_engine.tla.cfg import load_cfg, read_cfg
from deixon_engine.tla.text import load_module, read_module, top_level_conjuncts


@pytest.fixture
def dfix(fix) -> Path:
    return fix / "defects_lints"


def codes(findings):
    return {f.code for f in findings}


def clean_text(fix):
    return (fix / "clean" / "Reservation.tla").read_text(), (fix / "clean" / "Reservation.cfg").read_text()


SYMBOLS = {"InventoryService.reserve", "InventoryService.close"}


# --- defect 2: @code / @bound read out of comment prose -------------------------------------------

def test_code_tag_stops_at_the_first_token_that_is_not_a_symbol(fix):
    m, _ = clean_text(fix)
    m = m.replace("\\* @code InventoryService.reserve",
                  "\\* @code InventoryService.reserve  (code value 5; the raised-bound probe checks 6)")
    assert read_module(m).definitions["Reserve"].tags.code == ["InventoryService.reserve"]


def test_code_tag_mentioned_in_prose_is_not_a_tag(fix):
    m, c = clean_text(fix)
    m = m.replace("\\* @code InventoryService.reserve",
                  "\\* the old @code tag was removed: it cited a line number\n\\* @code InventoryService.reserve")
    mod = read_module(m)
    assert mod.definitions["Reserve"].tags.code == ["InventoryService.reserve"]
    assert T.lint_tags(mod, read_cfg(c), code_symbols=SYMBOLS) == []


def test_bound_mentioned_in_prose_is_not_a_bound(fix):
    m, c = clean_text(fix)
    m = m.replace("\\* End: every unit", "\\* MaxStock keeps the model finite; the client declares it with @bound.\n"
                                          "\\* End: every unit")
    assert set(T._bound_constants(read_module(m))) == {"MaxStock"}
    assert not {"TLA-BOUND-UNSET", "TLA-BOUND-UNGUARDED"} & codes(T.lint_static(read_module(m), read_cfg(c)))


def test_variable_block_tag_belongs_to_the_variable_not_vars(fix):
    m, c = clean_text(fix)
    m = m.replace("VARIABLES stock, reserved, done",
                  "VARIABLES\n    \\* @origin agent  shelf count  @code Store.stock\n    stock,\n    reserved,\n    done")
    mod = read_module(m)
    assert mod.definitions["vars"].tags.code == []
    assert mod.definitions["vars"].tags.origin is None
    assert mod.declaration_tags["stock"][1].code == ["Store.stock"]
    found = [f for f in T.lint_tags(mod, read_cfg(c), code_symbols=SYMBOLS) if f.code == "TAG-CODE-UNKNOWN"]
    assert len(found) == 1 and found[0].message.startswith("stock cites Store.stock")
    # known symbol: no finding
    assert T.lint_tags(mod, read_cfg(c), code_symbols=SYMBOLS | {"Store.stock"}) == []


def test_unknown_or_line_numbered_code_tag_is_still_refused(fix):
    """Positive: the tag lints still refuse what they were built for."""
    m, c = clean_text(fix)
    bad = m.replace("@code InventoryService.close", "@code InventoryService.gone  (was close)")
    found = T.lint_tags(read_module(bad), read_cfg(c), code_symbols=SYMBOLS)
    assert [f.code for f in found] == ["TAG-CODE-UNKNOWN"] and "InventoryService.gone" in found[0].message
    line = m.replace("@code InventoryService.reserve", "@code zk/client.py:120")
    assert "TAG-CODE-LINE" in codes(T.lint_tags(read_module(line), read_cfg(c), code_symbols=SYMBOLS))
    sql = m.replace("@code InventoryService.reserve", "@code sql:stock.count")
    assert read_module(sql).definitions["Reserve"].tags.code == ["sql:stock.count"]


def test_bound_in_constants_block_reports_its_own_line(dfix):
    """A @bound in the CONSTANTS block is not attributed to the definition that follows it."""
    mod = load_module(dfix / "instance_guard" / "Comp.tla")
    assert mod.definitions["vars"].tags.bound == []
    assert mod.declaration_tags["MaxCompletions"][1].bound == [("MaxCompletions", ["completions"])]


# --- defect 12: a property checked by a sibling cfg is not an orphan ------------------------------

def _orphans(mod, cfg):
    return {f.message.split()[0]: f for f in T.lint_orphan_definitions(mod, cfg)}


def test_property_declared_in_a_sibling_cfg_is_not_an_orphan(dfix):
    d = dfix / "siblings"
    mod = load_module(d / "Counter.tla")
    assert set(_orphans(mod, load_cfg(d / "Counter.cfg"))) == {"Extra"}
    assert set(_orphans(mod, load_cfg(d / "Counter_pos.cfg"))) == {"Extra"}


def test_property_in_no_cfg_of_the_module_is_still_an_orphan(dfix):
    """Positive: Extra is declared only by CounterIface.cfg, another module's cfg."""
    d = dfix / "siblings"
    f = _orphans(load_module(d / "Counter.tla"), load_cfg(d / "Counter.cfg"))["Extra"]
    assert f.code == "TLA-ORPHAN"
    assert "Counter.cfg, Counter_pos.cfg" in f.message and "CounterIface" not in f.message


def test_without_a_module_path_only_the_given_cfg_counts(dfix):
    d = dfix / "siblings"
    mod = read_module((d / "Counter.tla").read_text())
    assert set(_orphans(mod, load_cfg(d / "Counter.cfg"))) == {"Extra", "Positive"}


# --- defect 13: a bound guarded inside an instantiated operator -----------------------------------

def test_bound_guarded_inside_an_instance_operator_is_guarded(dfix):
    d = dfix / "instance_guard"
    found = T.lint_static(load_module(d / "Comp.tla"), load_cfg(d / "Comp.cfg"))
    assert "TLA-BOUND-UNGUARDED" not in codes(found), found


def test_instance_guard_end_to_end(dfix):
    d = dfix / "instance_guard"
    v, run = check_tla(d / "Comp.tla", d / "Comp.cfg", profile="none", neighbours={}, falsify=False, timeout=120)
    assert v.outcome == "clean" and run.distinct_states == 3


def test_bound_not_passed_into_the_instance_is_still_unguarded(dfix, tmp_path):
    """Positive: the instance gets its own MaxCompletions, so the outer one bounds nothing."""
    d = dfix / "instance_guard"
    shutil.copy(d / "Async.tla", tmp_path)
    m = (d / "Comp.tla").read_text().replace("WITH Requests <- Callers", "WITH Requests <- Callers, MaxCompletions <- 5")
    (tmp_path / "Comp.tla").write_text(m)
    assert "TLA-BOUND-UNGUARDED" in codes(T.lint_static(load_module(tmp_path / "Comp.tla"), load_cfg(d / "Comp.cfg")))


def test_instance_operator_without_a_guard_is_still_unguarded(dfix, tmp_path):
    """Positive: the instantiated operator mentions the bound only in an update, not a guard."""
    d = dfix / "instance_guard"
    a = (d / "Async.tla").read_text()
    a = a.replace("CompleteAll(S) == /\\ \\A r \\in S : completions[r] < MaxCompletions\n                  /\\ ready'",
                  "CompleteAll(S) == /\\ ready'")
    a = a.replace("IF r \\in S THEN completions[r] + 1", "IF r \\in S /\\ completions[r] < MaxCompletions THEN completions[r] + 1")
    assert "\\A r \\in S" not in a and "< MaxCompletions THEN" in a
    (tmp_path / "Async.tla").write_text(a)
    shutil.copy(d / "Comp.tla", tmp_path)
    assert "TLA-BOUND-UNGUARDED" in codes(T.lint_static(load_module(tmp_path / "Comp.tla"), load_cfg(d / "Comp.cfg")))


# --- defect 15: a definition used only as a subscript ---------------------------------------------

SUBSCRIPT = """---- MODULE Sub ----
EXTENDS Naturals
VARIABLES x, y
cvars == <<x, y>>
Init == x = 0 /\\ y = 0
Step == /\\ x < 2
        /\\ x' = x + 1
        /\\ y' = y
\\* @saturation
Done == x = 2 /\\ UNCHANGED <<x, y>>
CNext == Step \\/ Done
Spec == Init /\\ [][CNext]_cvars /\\ WF_cvars(Step)
TypeOK == x \\in 0..2 /\\ y \\in 0..0
Junk == x + 1
====
"""


def test_definition_used_only_as_a_subscript_is_not_an_orphan():
    found = _orphans(read_module(SUBSCRIPT), read_cfg("SPECIFICATION Spec\nINVARIANT TypeOK\n"))
    assert "cvars" not in found


def test_unused_definition_is_still_an_orphan():
    """Positive: Junk is used nowhere."""
    found = _orphans(read_module(SUBSCRIPT), read_cfg("SPECIFICATION Spec\nINVARIANT TypeOK\n"))
    assert set(found) == {"Junk"}


# --- defect 16: actions with no prime of their own -------------------------------------------------

def test_action_built_from_interface_operators_gets_mutants(dfix):
    d = dfix / "noprime"
    descs = [m.description for m in tla_mutants(load_module(d / "Once.tla"), load_cfg(d / "Once.cfg"))]
    assert "Fire: drop guard 'runs < 1'" in descs
    assert "Fire: disable the action" in descs
    assert not any("R!Dispatch" in x for x in descs), descs   # the interface write is not a guard


def test_action_built_from_interface_operators_can_be_falsified(dfix):
    d = dfix / "noprime"
    res = {r.obligation: r for r in falsify_tla(load_module(d / "Once.tla"), load_cfg(d / "Once.cfg"), timeout=60)}
    assert res["AtMostOnce"].refuted and res["AtMostOnce"].by == "Fire: drop guard 'runs < 1'"
    assert res["EventuallyRan"].refuted and res["EventuallyRan"].by == "Fire: disable the action"


# --- defect 17: IF/ELSE swallowing the bullets after it --------------------------------------------

IF_BODY = """/\\ IF x = 0 THEN y' = 1 ELSE y' = y
        /\\ x < 2
        /\\ x' = x + 1"""

NESTED_IF = """/\\ x < 2
        /\\ IF x = 0
              THEN /\\ y' = 1
                   /\\ z' = 0
              ELSE /\\ y' = y
                   /\\ z' = z
        /\\ x' = x + 1"""


def test_bullets_after_an_if_are_separate_conjuncts():
    assert top_level_conjuncts(IF_BODY) == ["IF x = 0 THEN y' = 1 ELSE y' = y", "x < 2", "x' = x + 1"]


def test_bullets_inside_an_if_branch_stay_in_the_if():
    parts = top_level_conjuncts(NESTED_IF)
    assert len(parts) == 3 and parts[0] == "x < 2" and parts[2] == "x' = x + 1"
    assert parts[1].startswith("IF x = 0") and parts[1].rstrip().endswith("z' = z")


IFMOD = """---- MODULE IfStep ----
EXTENDS Naturals
VARIABLES x, y
vars == <<x, y>>
Init == x = 0 /\\ y = 0
Step == /\\ IF x = 0 THEN y' = 1 ELSE y' = y
        /\\ x < 2
        /\\ x' = x + 1
\\* @saturation
Done == x = 2 /\\ UNCHANGED vars
Next == Step \\/ Done
Spec == Init /\\ [][Next]_vars
TypeOK == x \\in 0..3 /\\ y \\in 0..1
Small == x <= 2
====
"""


def test_guard_after_an_if_is_mutated_and_refutes(tmp_path):
    m, c = write_tla(tmp_path, "IfStep", IFMOD, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Small\n")
    mod, cfg = load_module(m), load_cfg(c)
    assert "Step: drop guard 'x < 2'" in [x.description for x in tla_mutants(mod, cfg)]
    res = {r.obligation: r for r in falsify_tla(mod, cfg, timeout=60)}
    assert res["Small"].refuted and res["Small"].by == "Step: drop guard 'x < 2'"


# --- defect 18: SANY's errors surface in the refusal -----------------------------------------------

def test_tlc_run_reports_sanys_errors(fix, tmp_path):
    m, c = clean_text(fix)
    m = m.replace("Conserved == stock + reserved = MaxStock", "Conserved == stock + reserved = MaxStock + -0")
    mp, cp = write_tla(tmp_path, "Reservation", m, c)
    run = run_tlc(mp, cp, timeout=120)
    assert run.outcome == "error"
    assert "Reservation line 38, col 44: Could not find declaration or definition of symbol '-.'." in run.message
    assert any("line 38, col 44" in e for e in run_sany(mp).errors)
    with pytest.raises(SpecError, match=r"line 38, col 44: Could not find declaration"):
        check_tla(mp, cp, profile="none", neighbours={}, falsify=False, timeout=120)


def test_parse_error_location_is_reported(tmp_path):
    mp, cp = write_tla(tmp_path, "P", "---- MODULE P ----\nVARIABLE x\nInit == x = 0 /\\\nNext == x' = x\n====\n",
                       "INIT Init\nNEXT Next\n")
    run = run_tlc(mp, cp, timeout=60)
    assert run.outcome == "error" and 'Encountered "Beginning of definition" at line 4, column 1' in run.message

"""A TLC type error surfaces its cause and location, not just the invariant's name.
Runs the real TLC (needs Java)."""

from conftest import write_tla
from deixon_engine.checker import tlc as tlc_mod

# the shape: a TypeOK comparing a string sentinel with sets. TLC cannot compare them; the run is an
# error, and the message used to name only the invariant ("Error: Evaluating invariant TypeOK failed.").
NEXT_STATE = """---- MODULE NextState ----
EXTENDS Naturals
VARIABLES cache
TypeOK == \\/ cache = "none"
          \\/ cache \\in { "a", "b" }
Init == cache = "none"
Next == cache' = { "a" }
Spec == Init /\\ [][Next]_cache
====
"""
CFG = "INIT Init\nNEXT Next\nINVARIANT TypeOK\n"

INIT_STATE = """---- MODULE InitState ----
EXTENDS Naturals
VARIABLES cache
TypeOK == \\/ cache = "none"
          \\/ cache \\in { "a", "b" }
Init == cache = { "a" }
Next == cache' = { "b" }
Spec == Init /\\ [][Next]_cache
====
"""


def test_a_next_state_type_error_says_what_failed_and_where(tmp_path):
    m, c = write_tla(tmp_path, "NextState", NEXT_STATE, CFG)
    run = tlc_mod.run_tlc(m, c, timeout=120)
    assert run.outcome == "error"
    assert "Evaluating invariant TypeOK failed" in run.message
    assert "Attempted to check equality" in run.message, run.message
    assert "failing state: 2" in run.message and "module NextState" in run.message, run.message


def test_an_initial_state_type_error_points_at_the_module(tmp_path):
    m, c = write_tla(tmp_path, "InitState", INIT_STATE, CFG)
    run = tlc_mod.run_tlc(m, c, timeout=120)
    assert run.outcome == "error"
    assert "Attempted to check equality" in run.message, run.message
    assert "While working on the initial state" in run.message, run.message
    assert "Line 4, column 14" in run.message and "in InitState" in run.message, run.message

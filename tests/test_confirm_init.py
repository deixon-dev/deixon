"""Init compared against constructors (empties and fresh locks).

Fixtures: ``tests/fixtures/python/initconfirm/lifecycle/``. Each test runs real TLC and
confirms the counterexample, asserting the verdict and the init reason (the
pattern in ``test_confirm_one_actor.py``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.python import build_index

FIX = Path(__file__).parent / "fixtures" / "python" / "initconfirm" / "lifecycle"

PASS_SPEC = r"""---- MODULE InitPass ----
EXTENDS Integers

VARIABLES
    \* @code lc.box.Box.q
    q,
    \* @code lc.box.Box.seen
    seen,
    \* @code lc.box.Box.mu
    held,
    \* @ghost
    bad,
    \* @ghost
    pc

vars == <<q, seen, held, bad, pc>>

Init == q = <<>> /\ seen = {} /\ held = FALSE /\ bad = FALSE /\ pc = "g0"

\* @code lc.box.Box.get
\* @at lc/box.py: "return self.q[0]" within lc.box.Box.get
Get == pc = "g0" /\ bad' = (bad \/ (q = <<>>)) /\ pc' = "done"
         /\ UNCHANGED <<q, seen, held>>

TypeOK == bad \in BOOLEAN /\ pc \in {"g0", "done"}

Next == Get

Spec == Init /\ [][Next]_vars

NoEmptyGet == pc = "done" => ~bad
====
"""

BAD_SPEC = r"""---- MODULE InitBad ----
EXTENDS Integers

VARIABLES
    \* @code lc.box.Box.q
    q,
    \* @code lc.box.Box.mu
    held,
    \* @ghost
    bad,
    \* @ghost
    pc

vars == <<q, held, bad, pc>>

Init == q = <<1>> /\ held = TRUE /\ bad = FALSE /\ pc = "g0"

\* @code lc.box.Box.get
\* @at lc/box.py: "return self.q[0]" within lc.box.Box.get
Get == pc = "g0" /\ bad' = TRUE /\ pc' = "done" /\ UNCHANGED <<q, held>>

TypeOK == bad \in BOOLEAN /\ pc \in {"g0", "done"}

Next == Get

Spec == Init /\ [][Next]_vars

NoEmptyGet == pc = "done" => ~bad
====
"""

VAGUE_SPEC = r"""---- MODULE InitVague ----
EXTENDS Integers

VARIABLES
    \* @code lc.box.Param.a
    a,
    \* @code lc.box.Two.v
    v,
    \* @code lc.box.Bare.m
    m,
    \* @code lc.box.Cross.c
    c,
    \* @ghost
    bad,
    \* @ghost
    pc

vars == <<a, v, m, c, bad, pc>>

Init == a = 0 /\ v = 0 /\ m = FALSE /\ c = {} /\ bad = FALSE /\ pc = "g0"

\* @code lc.box.Box.get
\* @at lc/box.py: "return self.q[0]" within lc.box.Box.get
Get == pc = "g0" /\ bad' = TRUE /\ pc' = "done" /\ UNCHANGED <<a, v, m, c>>

TypeOK == bad \in BOOLEAN /\ pc \in {"g0", "done"}

Next == Get

Spec == Init /\ [][Next]_vars

NoEmptyGet == pc = "done" => ~bad
====
"""


@pytest.fixture(scope="module")
def specs(tmp_path_factory):
    d = tmp_path_factory.mktemp("initspecs")
    out = {}
    for name, text in (("InitPass", PASS_SPEC), ("InitBad", BAD_SPEC), ("InitVague", VAGUE_SPEC)):
        (d / f"{name}.tla").write_text(text)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoEmptyGet\n")
        out[name] = (d / f"{name}.tla", d / f"{name}.cfg")
    return out


def _confirm(name, specs):
    run = run_tlc(*specs[name])
    assert run.outcome == "invariant", (run.outcome, run.message)
    return confirm_counterexample(build_index(str(FIX)), run, *specs[name])


def test_empty_and_lock_starts_confirm(specs):
    c = _confirm("InitPass", specs)
    assert c.verdict == "confirmed", c.reasons


def test_wrong_starts_are_mismatches_citing_the_store(specs):
    c = _confirm("InitBad", specs)
    assert c.verdict == "mismatch"
    assert any("the spec starts q at <<1>>" in r and "stores an empty container" in r for r in c.reasons)
    assert any("the spec starts held at TRUE" in r and "fresh (unheld) lock" in r for r in c.reasons)


def test_params_double_stores_bare_locks_and_cross_kinds_stay_uncertain(specs):
    c = _confirm("InitVague", specs)
    assert c.verdict == "uncertain"
    assert any("lc.box.Param.__init__ stores a value that is not a literal" in r for r in c.reasons)
    assert any("lc.box.Two.__init__ has 2 store(s)" in r for r in c.reasons)
    assert any("lc.box.Bare.__init__ stores a value that is not a literal" in r for r in c.reasons)
    assert any("a different kind of empty" in r for r in c.reasons)


@pytest.mark.parametrize("tla, kind", [
    ("<<>>", "seq"), ("  <<>>  ", "seq"), ("{}", "set"), ("<<0>>", None), ("0", None),
])
def test_tla_empties(tla, kind):
    from deixon_engine.confirm import _tla_empty
    assert _tla_empty(tla) == kind


@pytest.mark.parametrize("src, kind", [
    ("[]", "seq"), ("()", "seq"), ("list()", "seq"), ("tuple()", "seq"),
    ("{}", "set"), ("dict()", "set"), ("set()", "set"),
    ("[0]", None), ("{}", "set"), ("list([0])", None), ("x", None),
])
def test_py_empties(src, kind):
    import ast
    from deixon_engine.confirm import _py_empty
    assert _py_empty(ast.parse(src, mode="eval").body) == kind


def test_init_text_names_both_sides():
    from deixon_engine.confirm import INIT
    assert "checked only in part" in INIT and "not compared" in INIT
    assert "one-actor" in INIT


@pytest.mark.parametrize("src, fresh", [
    ("threading.Lock()", True), ("threading.RLock()", True), ("Lock()", False),
    ("threading.Lock(1)", False), ("threading.Event()", False), ("x", False),
])
def test_fresh_locks(src, fresh):
    import ast
    from deixon_engine.confirm import _py_fresh_lock
    assert _py_fresh_lock(ast.parse(src, mode="eval").body) is fresh

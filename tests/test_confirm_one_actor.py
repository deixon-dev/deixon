"""Static confirmation of a one-actor counterexample, with the init check. Fixtures: ``tests/fixtures/python/initconfirm/{bug,fix,computed}``."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.python import build_index

FIX = Path(__file__).parent / "fixtures" / "python" / "initconfirm"
SPEC = r"""---- MODULE ClockFreq ----
EXTENDS Integers

VARIABLES
    \* @code lc.clock.Clock.freq
    freq,
    \* @ghost
    divisor,
    \* @ghost
    pc

vars == <<freq, divisor, pc>>

TypeOK == freq \in {0, 1} /\ divisor \in {-1, 0, 1} /\ pc \in {"new", "connected", "done"}

Init == freq = 0 /\ divisor = -1 /\ pc = "new"

\* @code lc.clock.Clock.connect
\* @at lc/clock.py: self.freq = freq
Connect == pc = "new" /\ freq' = 1 /\ pc' = "connected" /\ UNCHANGED divisor

\* @code lc.clock.Clock.to_time
\* @at lc/clock.py: return clock / self.freq
ToTime == pc \in {"new", "connected"} /\ divisor' = freq /\ pc' = "done" /\ UNCHANGED freq

Done == pc = "done" /\ UNCHANGED vars

Next == Connect \/ ToTime \/ Done

Spec == Init /\ [][Next]_vars

\* No conversion divides by zero.
NoZeroDivisor == divisor # 0
====
"""


@pytest.fixture(scope="module")
def spec(tmp_path_factory):
    d = tmp_path_factory.mktemp("spec")
    (d / "ClockFreq.tla").write_text(SPEC)
    (d / "ClockFreq.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoZeroDivisor\n")
    return d / "ClockFreq.tla", d / "ClockFreq.cfg"


def _confirm(tree: str, spec):
    run = run_tlc(*spec)
    assert run.outcome == "invariant"
    return confirm_counterexample(build_index(str(FIX / tree)), run, spec[0], spec[1])


def test_a_one_actor_counterexample_confirms_on_the_bug(spec):
    c = _confirm("bug", spec)
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed"
    assert {t for t, _ in c.schedule} == {"actor"}
    assert any(d.startswith("one actor: the object's users can run its steps in this order (ToTime)")
               for d in c.depends_on)


def test_the_fix_s_default_is_a_mismatch_citing_the_line(spec):
    c = _confirm("fix", spec)
    assert c.verdict == "mismatch"
    assert any("the spec starts freq at 0; lc.clock.Clock.__init__ stores 1.0 at lc/clock.py:6" in r for r in c.reasons)


def test_a_computed_default_leaves_it_uncertain(spec):
    c = _confirm("computed", spec)
    assert c.verdict == "uncertain" and any("not a literal" in r for r in c.reasons)


@pytest.mark.parametrize("tla, py, same", [
    ("0", 0.0, True), ("1", 0.0, False), ('"x"', "x", True), ("TRUE", True, True),
    ("<<0, 0>>", ("all", 0.0), True), ("[i \\in {1, 2} |-> 0]", ("all", 0.0), True), ("<<0, 1>>", None, True),
])
def test_literals_compare_as_values(tla, py, same):
    from deixon_engine.confirm import _tla_literal
    assert (_tla_literal(tla) == py) is same


EST = r"""---- MODULE EstFreq ----
EXTENDS Integers

VARIABLES
    \* @code lc.est.Est.freq
    freq,
    \* @code lc.est.Est.est
    est,
    \* @ghost
    used,
    \* @ghost
    pc

vars == <<freq, est, used, pc>>

Init == freq = 1 /\ est = <<0, 0, 0>> /\ used = -1 /\ pc = "connectfile"

\* @code lc.est.Est.connect_file
\* @at lc/est.py: self.freq = freq within Est.connect_file
ConnectFile == pc = "connectfile" /\ freq' = 2 /\ pc' = "getclock" /\ UNCHANGED <<est, used>>

\* @code lc.est.Est.get_clock
\* @at lc/est.py: a, b, f = self.est
GetClock == pc = "getclock" /\ used' = est[3] /\ pc' = "done" /\ UNCHANGED <<freq, est>>

Done == pc = "done" /\ UNCHANGED vars

Next == ConnectFile \/ GetClock \/ Done

Spec == Init /\ [][Next]_vars

\* get_clock computes with the frequency the object was connected at.
Connected == pc = "done" => used = freq
====
"""


@pytest.fixture(scope="module")
def est_spec(tmp_path_factory):
    d = tmp_path_factory.mktemp("est")
    (d / "EstFreq.tla").write_text(EST)
    (d / "EstFreq.cfg").write_text("SPECIFICATION Spec\nINVARIANT Connected\n")
    return d / "EstFreq.tla", d / "EstFreq.cfg"


def test_i4_a_variant_entry_that_skips_the_field_confirms(est_spec):
    c = _confirm("bug", est_spec)
    assert c.verdict == "confirmed"


def test_i4_the_fix_that_sets_it_is_an_unchanged_write_mismatch(est_spec):
    c = _confirm("fix", est_spec)
    assert c.verdict == "mismatch"
    assert any("step 0 (ConnectFile) leaves est unchanged, but its region" in r and "writes lc.est.Est.est" in r
               for r in c.reasons)


def test_i4_a_tuple_display_of_one_literal():
    import ast
    from deixon_engine.confirm import _py_literal
    assert _py_literal(ast.parse("(0., 0., 0.)", mode="eval").body) == ("all", 0.0)
    assert _py_literal(ast.parse("(0., 1., 0.)", mode="eval").body) is None

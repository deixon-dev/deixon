"""An Alloy command Alloy cannot analyse has no verdict. A model that used a higher-order quantifier in a step
was once called clean by alloy_check."""

from __future__ import annotations

import pytest

from deixon_engine.errors import SpecError
from deixon_engine.refine.analysis import analyse_alloy
from deixon_engine.gates import check_alloy
from deixon_engine.guard.jit import alloy_property_verdict

HEAD = """module {name}
open util/ordering[State]
sig W {{}}
sig State {{ held: set W }}
{grab}
pred idle[s, s2: State] {{ s2.held = s.held }}
-- @code p.C.m
fact Trace {{
  no first.held
  all s: State - last | grab[s, s.next] or idle[s, s.next]
}}
run Witness {{}} for 3
assert NeverHeld {{ no last.held }}
check NeverHeld for 3
"""
# the quantifier over a set sits under a disjunction: Alloy cannot skolemize it and analyses nothing
HIGHER = "pred grab[s, s2: State] { some ws: set W | some ws and s2.held = s.held + ws }"
FIRST = "pred grab[s, s2: State] { some w: W | s2.held = s.held + w }"


def _model(tmp_path, name, grab):
    p = tmp_path / f"{name}.als"
    p.write_text(HEAD.format(name=name, grab=grab))
    return p


def test_a_command_alloy_cannot_analyse_is_an_error_not_clean(tmp_path):
    with pytest.raises(SpecError) as e:
        check_alloy(_model(tmp_path, "Ho", HIGHER), profile="none", neighbours={}, mode="code")
    assert "NeverHeld" in str(e.value) and "no verdict" in str(e.value)
    assert "first-order" in str(e.value)


def test_the_same_model_written_first_order_checks(tmp_path):
    v, _ = check_alloy(_model(tmp_path, "Fo", FIRST), profile="none", neighbours={}, mode="code", falsify=False)
    assert v.outcome == "violated" and v.violated == "NeverHeld"


def test_the_guard_refuses_an_errored_check(tmp_path):
    sd = tmp_path / "pkg" / ".deixon"
    sd.mkdir(parents=True)
    _model(sd, "Ho", HIGHER)
    assert alloy_property_verdict(tmp_path, "pkg", "Ho.als", "NeverHeld").startswith("refused:")


def test_refine_analysis_reports_an_errored_command(tmp_path):
    model = _model(tmp_path, "Ho", HIGHER)
    reqs = tmp_path / "requirements.md"
    reqs.write_text("# R\n\nR1. Every value is positive.\n")
    r = analyse_alloy(model, reqs)
    assert any(f.kind == "lint" and "could not analyse" in f.detail and "NeverHeld" in f.detail
               for f in r.findings), r.findings

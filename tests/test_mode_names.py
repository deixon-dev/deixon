"""Alloy modes: "code" and "requirements" (the old "deixon" still aliases
"requirements"); an unknown mode is refused, and the refusal names only the accepted values."""

import pytest

from deixon_engine.alloy.text import load_model
from deixon_engine.errors import UnknownMode
from deixon_engine.lints import alloy as A
from deixon_engine.mcp.server import build_server

TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools


def codes(findings):
    return {f.code for f in findings}


@pytest.fixture
def unsourced(fix):
    return fix / "corpus" / "ALS-RESTATES-FACT" / "spec.als"


def test_the_new_mode_names_lint_as_the_old_ones(unsourced):
    m = load_model(unsourced)
    assert "ALS-FACT-UNSOURCED" in codes(A.lint_static(m, mode="code"))
    assert "ALS-FACT-UNSOURCED" not in codes(A.lint_static(m, mode="requirements"))
    assert codes(A.lint_static(m, mode="requirements")) == codes(A.lint_static(m, mode="deixon"))


def test_alloy_check_gives_the_same_result_under_either_name(unsourced):
    check = TOOLS["alloy_check"].fn
    a, b = check(model=str(unsourced), mode="requirements"), check(model=str(unsourced), mode="deixon")
    assert a == b


def test_an_unknown_mode_is_refused_and_the_refusal_names_the_values(unsourced):
    with pytest.raises(UnknownMode):
        A.alloy_mode("verify")
    with pytest.raises(UnknownMode):
        A.alloy_mode("legacy")
    with pytest.raises(UnknownMode) as e:
        A.lint_static(load_model(unsourced), mode="verify")
    for name in ("code", "requirements", "deixon"):
        assert f"'{name}'" in str(e.value)
    assert "legacy" not in str(e.value)
    out = TOOLS["alloy_check"].fn(model=str(unsourced), mode="verify")
    assert out.get("refused") and "'code'" in out["reason"]


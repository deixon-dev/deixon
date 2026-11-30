"""Slice scope: clean verdicts over unmodelled writers are refused (model them, or
declare the narrow scope). Violations flow; unsliced specs pass untouched."""

import json
from pathlib import Path

import pytest
import yaml

from deixon_engine.refine.begin import note_stateless
from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tla import ScopeRefused, require_scope_covered, scope_gap
from deixon_engine.verdict import Verdict

SPEC = """---- MODULE S ----
EXTENDS Naturals
\\* slice: sl-test01
VARIABLES
    \\* @code pkg.t.a
    x
Init == x = 0
\\* @code pkg.t.a
Next == x' = x + 1
====
"""

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\n"


def _tree(tmp_path, writers=("pkg.t.a", "pkg.t.b")):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "t.py").write_text("def a():\n    return 1\n\ndef b():\n    return 2\n")
    spec = tmp_path / "S.tla"
    spec.write_text(SPEC)
    (tmp_path / "S.cfg").write_text(CFG)
    sl = tmp_path / ".deixon" / "slices"
    sl.mkdir(parents=True)
    (sl / "sl-test01.yaml").write_text(yaml.safe_dump(
        {"id": "sl-test01", "functions": list(writers), "writers": {"x": list(writers)}}))
    return spec


def _clean():
    return Verdict(tool="tlc", outcome="clean", subject="S", bounds={}, profile="none",
                   neighbours={})


def test_gap_names_unmodelled_writers(tmp_path):
    spec = _tree(tmp_path)
    gap = scope_gap(tmp_path, spec, build_index(tmp_path))
    assert gap["slice"] == "sl-test01"
    assert gap["unmodelled"] == ["pkg.t.b"]
    assert gap["narrow"] is False


def test_clean_refused_narrow_and_violation_flow(tmp_path):
    spec = _tree(tmp_path)
    index = build_index(tmp_path)
    with pytest.raises(ScopeRefused, match="pkg.t.b"):
        require_scope_covered(tmp_path, spec, index, "clean")
    assert require_scope_covered(tmp_path, spec, index, "violated")["unmodelled"] == ["pkg.t.b"]
    spec.write_text(SPEC.replace("VARIABLES", "\\* narrow-scope: b is out of this property\nVARIABLES", 1))
    gap = require_scope_covered(tmp_path, spec, index, "clean")
    assert gap["narrow"] is True and gap["unmodelled"] == ["pkg.t.b"]


def test_unsliced_and_fully_covered_pass(tmp_path):
    spec = _tree(tmp_path)
    index = build_index(tmp_path)
    plain = SPEC.replace("\\* slice: sl-test01\n", "")
    spec.write_text(plain)
    assert scope_gap(tmp_path, spec, index) is None
    assert require_scope_covered(tmp_path, spec, index, "clean") is None
    both = SPEC.replace("\\* @code pkg.t.a", "\\* @code pkg.t.a\n    \\* @code pkg.t.b")
    spec.write_text(both)
    assert scope_gap(tmp_path, spec, index)["unmodelled"] == []


def test_missing_record_fails_closed_unless_narrowed(tmp_path):
    spec = _tree(tmp_path)
    index = build_index(tmp_path)
    (tmp_path / ".deixon" / "slices" / "sl-test01.yaml").unlink()
    with pytest.raises(ScopeRefused, match="no record"):
        require_scope_covered(tmp_path, spec, index, "clean")
    spec.write_text(SPEC.replace("VARIABLES", "\\* narrow-scope: slice re-cut pending\nVARIABLES", 1))
    assert require_scope_covered(tmp_path, spec, index, "clean")["record"] == "missing"


def test_module_check_wires_the_scope_gate(tmp_path, monkeypatch):
    from deixon_engine.mcp import server as srv
    note_stateless(str(tmp_path), "one-shot scope in a test")
    spec = _tree(tmp_path)
    cfg = tmp_path / "S.cfg"
    monkeypatch.setattr(srv, "check_module_spec", lambda *a, **k: (_clean(), None, []))
    fn = srv.build_server(prerequisite_problems=[])._tool_manager._tools["module_check"].fn
    out = fn(root=str(tmp_path), bundle="pkg", module=str(spec), cfg=str(cfg))
    assert out["refused"] == "ScopeRefused" and "pkg.t.b" in out["reason"], out

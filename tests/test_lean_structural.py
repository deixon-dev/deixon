"""lean_structural fires parent-link and invariant-doc on plants and stays silent elsewhere."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"


def _raw(classes):
    return {"dxfacts_raw": 1, "language": "lean", "classes": classes, "functions": []}


def _cls(name, start, fields, kind="struct", file="M.lean"):
    return {"name": name, "file": file, "module": "M", "kind": kind, "start": start, "end": start + 3,
            "public": True, "bases": [], "digest": "d",
            "fields": [{"name": n, "type": t, "line": start + 1} for n, t in fields]}


def test_parent_link_exact_and_option(tmp_path):
    from deixon_engine.index.structure import lean_structural
    (tmp_path / "M.lean").write_text("structure A where\nstructure B where\n")
    raw = _raw([_cls("M.A", 1, [("self", "CONST(M.A)"), ("n", "CONST(Nat)")]),
                _cls("M.B", 2, [("next", "APP(CONST(Option) CONST(M.B))")])])
    got = {c["class"]: c for c in lean_structural(raw, tmp_path)}
    assert got["M.A"]["rules"] == ["parent link"] and got["M.A"]["fields"] == ["self"]
    assert got["M.B"]["rules"] == ["parent link"] and got["M.B"]["fields"] == ["next"]


def test_parent_link_ignores_other_types(tmp_path):
    from deixon_engine.index.structure import lean_structural
    (tmp_path / "M.lean").write_text("structure T where\nstructure D where\n")
    raw = _raw([_cls("M.T", 1, []),
                _cls("M.D", 2, [("root", "CONST(M.T)"), ("kids", "APP(CONST(List) CONST(M.D))")])])
    assert lean_structural(raw, tmp_path) == []


def test_invariant_doc_fires_and_attributes_tightly(tmp_path):
    from deixon_engine.index.structure import lean_structural
    (tmp_path / "M.lean").write_text(
        "/-- Every update keeps the ledger consistent. -/\n"
        "structure Ledger where\n"
        "  total : Nat\n"
        "structure Next where\n"
        "  x : Nat\n")
    raw = _raw([_cls("M.Ledger", 2, [("total", "CONST(Nat)")]),
                _cls("M.Next", 4, [("x", "CONST(Nat)")])])
    got = {c["class"]: c for c in lean_structural(raw, tmp_path)}
    assert got["M.Ledger"]["rules"] == ["invariant doc"]
    assert "M.Next" not in got


def test_plain_struct_and_inductive_stay_silent(tmp_path):
    from deixon_engine.index.structure import lean_structural
    (tmp_path / "M.lean").write_text("structure A where\ninductive T where\n")
    raw = _raw([_cls("M.A", 1, [("owner", "CONST(String)"), ("bal", "CONST(Nat)")]),
                _cls("M.T", 2, [], kind="inductive")])
    assert lean_structural(raw, tmp_path) == []


@pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                    reason="needs the Lean toolchain")
def test_fixture_chain_and_ledger_fire_acct_silent():
    from deixon_engine.index import lean
    from deixon_engine.index.structure import lean_structural
    lean._ensure_build(FIX)      # tests build fixtures knowingly; the product path never builds
    got = {c["class"]: c for c in lean_structural(lean.extract(FIX), FIX)}
    assert got["Confirm.Chain"]["rules"] == ["parent link"]
    assert got["Confirm.Ledger"]["rules"] == ["invariant doc"]
    assert "Confirm.Acct" not in got

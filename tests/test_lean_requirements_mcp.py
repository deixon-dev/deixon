"""Lean as requirements input through the real MCP surface (``build_server``).

Text fixtures need no Lean toolchain; one committed, hash-verified facts file stands in for
a person's ``lean-extract`` export. The done-gate tests replace only the two heavy analyzers,
so the ``lean-anchors`` wire and the reply shape are what is measured.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import types
from pathlib import Path

import pytest
from mcp.client import Client

from deixon_engine.integrations.record import load_record, set_choice
from deixon_engine.mcp.server import build_server
from deixon_engine.refine.begin import note_stateless

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"

CORE = '''/-! # Demo core
Overview of the core operations.
-/
namespace Demo.Core

/-- The total stays nonnegative after every update. -/
theorem total_nonneg (n : Nat) : n + 0 = n := by
  simp

/-- A definition doc. -/
def answer : Nat := 42

/-- A structure used by the requirements. -/
structure Point where
  x : Nat

theorem relies : True := by
  sorry

end Demo.Core
'''


@pytest.fixture(autouse=True)
def _isolated_lean(monkeypatch):
    monkeypatch.setenv("DX_LEAN_CACHE", "0")
    monkeypatch.delenv("DX_LEAN_EXTRACT", raising=False)
    yield
    os.environ.pop("DX_LEAN_EXTRACT", None)


def _call(tool: str, args: dict):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return await c.call_tool(tool, args)
    return asyncio.run(go())


def _json(tool: str, args: dict) -> dict:
    result = _call(tool, args)
    return json.loads(result.content[0].text)


def _pkg(root: Path, *, choose: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "lakefile.lean").write_text("import Lake\n")
    (root / "Core.lean").write_text(CORE)
    if choose:
        set_choice(root, "lean", True)
    note_stateless(str(root), "lean requirements MCP tests run outside a run")
    return root


def _patch_done_analysis(monkeypatch):
    import deixon_engine.mcp.server as srv
    import deixon_engine.refine.behaviour as bh
    import deixon_engine.refine.scenarios as sc
    monkeypatch.setattr(srv, "analyse_alloy", lambda *a, **k: types.SimpleNamespace(
        findings=[], assert_covered=set(), alloy_falsified=set()))
    monkeypatch.setattr(bh, "analyse_tla", lambda *a, **k: types.SimpleNamespace(
        findings=[], falsifiable=set(), skipped=[], inputs={}))
    monkeypatch.setattr(bh, "requirements_done", lambda *a, **k: (True, []))
    monkeypatch.setattr(sc, "export_scenarios", lambda *a, **k: [])


def test_read_lean_source_returns_candidates_context_trust_and_next(tmp_path):
    root = _pkg(tmp_path / "pkg")
    out = _json("read_lean_source", {"root": str(root)})
    assert out["source"]["kind"] == "Lean"
    assert out["grade"] == "weak" and out["facts_reader"] == "lean-text"
    assert [c["name"] for c in out["candidates"]] == ["Demo.Core.total_nonneg", "Demo.Core.relies"]
    first = out["candidates"][0]
    assert first["proof_basis"] == "weak" and first["grounded"] is None
    assert first["doc"] == "The total stays nonnegative after every update."
    assert first["anchor"].startswith("lean:Core.lean:7:Demo.Core.total_nonneg#")
    assert [c["kind"] for c in out["context"]] == ["module_doc", "def", "structure"]
    point = next(c for c in out["context"] if c.get("name") == "Demo.Core.Point")
    assert point["fields"] == [{"name": "x", "type": "Nat"}]
    assert out["trust"]["grade"] == "weak"
    assert out["counts"]["candidates_count"] == 2
    assert "Source: Lean" in out["next"] and "@lean" in out["next"]


def test_read_refuses_before_choice_over_mcp(tmp_path):
    root = _pkg(tmp_path / "pkg", choose=False)
    out = _json("read_lean_source", {"root": str(root)})
    assert out["refused"] == "LeanSourceRefused"
    assert "set_integration(name='lean', enabled=true)" in out["reason"]
    assert load_record(root)["lean_sources"] == {}


def test_set_integration_offers_lean_once_and_status_reports_drift(tmp_path):
    root = tmp_path / "pkg"
    root.mkdir()
    (root / "lakefile.lean").write_text("import Lake\n")
    (root / "Core.lean").write_text(CORE)
    note_stateless(str(root), "lean requirements MCP tests run outside a run")

    before = _json("integration_status", {"root": str(root)})
    lean_found = [f for f in before["found"] if f["name"] == "lean"]
    assert lean_found and lean_found[0]["detail"] == "Lean package: 1 module(s)"
    assert before["offers"].count("lean") == 1

    chosen = _json("set_integration", {"root": str(root), "name": "lean", "enabled": True})
    assert chosen["choices"]["lean"] is True
    after = _json("integration_status", {"root": str(root)})
    assert "lean" not in after["offers"]
    assert after["choices"]["lean"] is True
    assert "lean_drift" not in after

    out = _json("read_lean_source", {"root": str(root)})
    assert out["grade"] == "weak"
    assert load_record(root)["lean_sources"]["Core.lean"]
    assert _json("integration_status", {"root": str(root)})["lean_drift"] == []

    (root / "Core.lean").write_text(CORE + "\n-- edited after the read\n")
    drifted = _json("integration_status", {"root": str(root)})
    assert drifted["lean_drift"] == [{"file": "Core.lean", "change": "changed since it was read"}]


def test_elaborated_export_over_mcp_reports_kernel_and_ungrounded(tmp_path, monkeypatch):
    root = tmp_path / "pkg"
    shutil.copytree(FIX, root, ignore=shutil.ignore_patterns(".lake", ".deixon", "c"))
    export = tmp_path / "facts.json"
    shutil.copy(FIX / "facts.json", export)
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(export))
    set_choice(root, "lean", True)
    note_stateless(str(root), "lean requirements MCP tests run outside a run")

    out = _json("read_lean_source", {"root": str(root)})
    assert out["grade"] == "elaborated" and out["facts_reader"] == "lean-extract"
    assert out["limits"] and "v0:" in out["limits"][0]
    by_name = {c["name"]: c for c in out["candidates"]}
    assert set(by_name) == {"Confirm.usesAx"}
    assert by_name["Confirm.usesAx"]["proof_basis"] == "ungrounded"
    assert by_name["Confirm.usesAx"]["grounded"] is False
    assert "sorry_direct" in out["trust"] and "axioms" in out["trust"]
    context = {c.get("name"): c for c in out["context"] if c.get("name")}
    assert context["Confirm.Ledger"]["doc"].startswith("The ledger total always equals")
    assert {f["name"] for f in context["Confirm.Ledger"]["fields"]} == {"total", "n"}


def test_bad_export_over_mcp_refuses_without_a_candidate_list(tmp_path, monkeypatch):
    root = tmp_path / "pkg"
    shutil.copytree(FIX, root, ignore=shutil.ignore_patterns(".lake", ".deixon", "c"))
    export = tmp_path / "bad.json"
    export.write_text("{not json")
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(export))
    set_choice(root, "lean", True)
    note_stateless(str(root), "lean requirements MCP tests run outside a run")

    out = _json("read_lean_source", {"root": str(root)})
    assert out["refused"] == "LeanSourceRefused"
    assert "JSON" in out["reason"] or "facts" in out["reason"]
    assert "candidates" not in out


def test_stale_anchor_holds_both_done_gates_over_mcp(tmp_path, monkeypatch):
    root = _pkg(tmp_path / "pkg")
    out = _json("read_lean_source", {"root": str(root)})
    anchor = next(c["anchor"] for c in out["candidates"] if c["name"] == "Demo.Core.total_nonneg")
    reqs = root / "requirements.md"
    reqs.write_text(f"R1. The total stays nonnegative after every update. @lean {anchor}\n")
    core = root / "Core.lean"
    core.write_text(core.read_text().replace("The total stays nonnegative", "The total stays positive"))

    (root / "model.als").write_text("module Model {}\n")
    (root / "spec.tla").write_text("---- MODULE Spec ----\n====\n")
    (root / "spec.cfg").write_text("SPECIFICATION Spec\n")
    _patch_done_analysis(monkeypatch)

    done_check = _json("done_check", {"model": str(root / "model.als"), "requirements": str(reqs),
                                      "root": str(root)})
    refine_done = _json("refine_done", {"root": str(root), "module": str(root / "spec.tla"),
                                        "cfg": str(root / "spec.cfg"), "requirements": str(reqs)})
    for gate, reply in (("done_check", done_check), ("refine_done", refine_done)):
        assert reply["done"] is False, (gate, reply)
        assert any(r.startswith("lean-anchors: R1") and "stale" in r for r in reply["reasons"]), (gate, reply)
        assert reply["lean_anchors"]["total"] == 1 and reply["lean_anchors"]["stale"] == 1, (gate, reply)

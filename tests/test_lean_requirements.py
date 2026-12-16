"""Lean packages as requirements input: reader, anchors, done gates, caps and trust.

The unit surface for ``integrations/lean.py``, the ``@lean`` requirement marker and the two
done-gate wires. Every new gate carries a rule-12 mutation row at the bottom of this file:
the row's ``old`` text matches once, a healthy copy passes, and the patched copy fails the
named test.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.integrations import lean as lean_mod
from deixon_engine.integrations.lean import (
    LeanSourceRefused,
    lean_anchor_reasons,
    lean_anchors_summary,
    read_lean_source,
)
from deixon_engine.integrations.record import load_record, record_path, set_choice
from deixon_engine.refine.requirements import read_requirements

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"

CORE = '''/-! # Demo core
Overview of the core operations.
-/
namespace Demo.Core

/-- The total stays nonnegative after every update. -/
theorem total_nonneg (n : Nat) : n + 0 = n := by
  simp

/-- A lemma about one step. -/
lemma step_id (n : Nat) : n = n := by
  rfl

theorem no_doc (n : Nat) : n + 1 = 1 + n := by
  rfl

private theorem hidden : True := by
  trivial

example : 2 + 2 = 4 := by
  native_decide

axiom assumed : False

/-- A definition doc. -/
def answer : Nat := 42

/-- The point structure. -/
structure Point where
  x : Nat
  y : Nat

inductive Colour where
  | red
  | blue

/-- A toolchain assumption. -/
theorem relies : True := by
  sorry

unsafe def unsafeWrite : Nat := 0

partial def loop (n : Nat) : Nat := loop (n + 1)

@[extern "lean_demo_ext"]
def extFn (n : Nat) : Nat := n + 1

end Demo.Core
'''

EXTRA = '''namespace Demo.Extra

/-- Adjacent doc for the first theorem. -/
theorem first : True := by
  trivial

theorem second : True := by
  trivial

end Demo.Extra
'''

DOC_BLEED = '''/-- Doc for the first theorem only. -/
theorem first : True := by
  trivial

theorem second : True := by
  trivial
'''

AXIOM_SRC = '''namespace Pkg

axiom myAx : True

/-- Uses only Lean's standard axioms. -/
theorem standard_only : True := by
  trivial

theorem root_standard : True := by
  trivial

/-- Uses a project axiom. -/
theorem custom_only : True := by
  exact myAx

theorem mixed : True := by
  exact myAx

/-- Uses the native_decide oracle. -/
theorem of_reduce_bool : True := by
  native_decide

/-- Uses the compiler-trust oracle. -/
theorem trust_compiler : True := by
  trivial

theorem plain : True := by
  trivial

theorem absent : True := by
  trivial

theorem sorry_only : True := by
  sorry

end Pkg
'''

TOTAL_CANDIDATES = 6
TOTAL_CONTEXT = 7



@pytest.fixture(autouse=True)
def _isolated_lean(monkeypatch):
    monkeypatch.setenv("DX_LEAN_CACHE", "0")
    monkeypatch.delenv("DX_LEAN_EXTRACT", raising=False)
    yield
    os.environ.pop("DX_LEAN_EXTRACT", None)


def _pkg(root: Path, *, core: str = CORE, extra: str = EXTRA, choose: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "lakefile.lean").write_text("import Lake\n")
    (root / "Demo").mkdir(exist_ok=True)
    (root / "Demo" / "Core.lean").write_text(core)
    if extra is not None:
        (root / "Demo" / "Extra.lean").write_text(extra)
    if choose:
        set_choice(root, "lean", True)
    return root


def _elaborated_axiom_pkg(workspace: Path) -> Path:
    """A small elaborated export whose trust rows mix standard, custom and absent axioms."""
    from deixon_engine.index.lean_hash import source_hash_int
    root = workspace / "pkg"
    root.mkdir(parents=True, exist_ok=True)
    (root / "lakefile.lean").write_text("import Lake\n")
    (root / "Pkg.lean").write_text(AXIOM_SRC)
    set_choice(root, "lean", True)
    names = ["Pkg.standard_only", "Pkg.root_standard", "Pkg.custom_only",
             "Pkg.mixed", "Pkg.of_reduce_bool", "Pkg.trust_compiler",
             "Pkg.plain", "Pkg.sorry_only"]
    doc = {
        "dxfacts_raw": 1, "language": "lean",
        "provenance": {"reader": "lean-extract"},
        "files": [{"path": "Pkg.lean", "package": "", "error": None}],
        "source_hashes": {"Pkg.lean": "%016x" % source_hash_int(AXIOM_SRC.encode())},
        "classes": [], "functions": [{"q": q, "refs": [], "type": ""} for q in names],
        "starts": [], "task_joins": [], "imports": {"Pkg.lean": []},
        "lean_trust": {
            "sorry_direct": ["Pkg.sorry_only"],
            "sorry_trans": ["Pkg.sorry_only"],
            "axioms": [
                {"decl": "Pkg.standard_only",
                 "axioms": ["propext", "Classical.choice", "Quot.sound"]},
                {"decl": "Pkg.root_standard", "axioms": ["_root_.propext"]},
                {"decl": "Pkg.custom_only", "axioms": ["Pkg.myAx"]},
                {"decl": "Pkg.mixed", "axioms": ["propext", "Pkg.myAx"]},
                {"decl": "Pkg.of_reduce_bool",
                 "axioms": ["_root_.Lean.ofReduceBool"]},
                {"decl": "Pkg.trust_compiler",
                 "axioms": ["_root_.Lean.trustCompiler"]},
                {"decl": "Pkg.absent", "axioms": ["_root_.propext"]},
                {"decl": "Pkg.sorry_only", "axioms": ["sorryAx"]},
            ],
            "unsafe": [], "partial": [], "native_decide": [], "native_lines": {},
            "extern": [],
        },
        "stats": {}, "limits": ["v0: test fixture"],
    }
    export = workspace / "facts.json"
    export.write_text(json.dumps(doc))
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    return root


def _anchor_for(root: Path, name: str = "Demo.Core.total_nonneg") -> str:
    out = read_lean_source(root)
    return next(c["anchor"] for c in out["candidates"] if c["name"] == name)


def _write_reqs(root: Path, body: str) -> Path:
    p = root / "requirements.md"
    p.write_text(body)
    return p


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


def _done_outputs(root: Path, reqs_path: Path, monkeypatch) -> dict:
    """Run both done gates against ``root`` with only their heavy analyzers replaced."""
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    (root / "model.als").write_text("module Model {}\n")
    (root / "spec.tla").write_text("---- MODULE Spec ----\n====\n")
    (root / "spec.cfg").write_text("SPECIFICATION Spec\n")
    note_stateless(str(root), "lean requirements tests run outside a run")
    _patch_done_analysis(monkeypatch)
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out_done = tools["done_check"].fn(model=str(root / "model.als"),
                                       requirements=str(reqs_path), root=str(root))
    out_refine = tools["refine_done"].fn(root=str(root), module=str(root / "spec.tla"),
                                         cfg=str(root / "spec.cfg"), requirements=str(reqs_path))
    return {"done_check": out_done, "refine_done": out_refine}


@contextlib.contextmanager
def _block_processes():
    """Empty PATH plus every process-start spelling raising AssertionError."""
    old_path = os.environ.get("PATH")
    names = [("subprocess", "run"), ("subprocess", "Popen"), ("subprocess", "check_output"),
             ("os", "system"), ("os", "posix_spawn"), ("os", "posix_spawnp"), ("os", "spawnv")]
    saved = {}
    def boom(*_a, **_k):
        raise AssertionError("a process start was attempted")
    try:
        os.environ["PATH"] = ""
        for modname, attr in names:
            mod = importlib.import_module(modname)
            if hasattr(mod, attr):
                saved[(mod, attr)] = getattr(mod, attr)
                setattr(mod, attr, boom)
        yield
    finally:
        for (mod, attr), value in saved.items():
            setattr(mod, attr, value)
        if old_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = old_path


def _assert_spawns_nothing(module, tmp_path: Path) -> None:
    root = _pkg(tmp_path / "pkg")
    with _block_processes():
        out = module.read_lean_source(root)
    assert out["grade"] == "weak" and out["candidates"], out


def _assert_bad_export_refuses(module, tmp_path: Path) -> None:
    root = tmp_path / "pkg"
    shutil.copytree(FIX, root, ignore=shutil.ignore_patterns(".lake", ".deixon", "c"))
    set_choice(root, "lean", True)
    export = tmp_path / "bad.json"
    export.write_text("{not json")
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    try:
        try:
            module.read_lean_source(root)
        except module.LeanSourceRefused as exc:
            assert "JSON" in str(exc) or "facts" in str(exc), str(exc)
        except Exception as exc:  # noqa: BLE001 - any other escape is a failure of the gate
            raise AssertionError(f"a bad export did not refuse cleanly: {type(exc).__name__}: {exc}")
        else:
            raise AssertionError("a bad export was read instead of refused")
    finally:
        os.environ.pop("DX_LEAN_EXTRACT", None)


def _assert_weak_grade(module, tmp_path: Path) -> None:
    root = _pkg(tmp_path / "pkg")
    out = module.read_lean_source(root)
    assert out["grade"] == "weak"
    for c in out["candidates"]:
        assert c["proof_basis"] == "weak", c
        assert c["grounded"] is None, c
    assert "lean-kernel-reported" not in json.dumps(out["candidates"])


def _assert_standard_axioms(module, workspace: Path) -> None:
    try:
        root = _elaborated_axiom_pkg(workspace)
        out = module.read_lean_source(root)
    finally:
        os.environ.pop("DX_LEAN_EXTRACT", None)
    assert out["grade"] == "elaborated"
    cands = {c["name"]: c for c in out["candidates"]}
    assert set(cands) == {
        "Pkg.standard_only", "Pkg.root_standard", "Pkg.custom_only", "Pkg.mixed",
        "Pkg.of_reduce_bool", "Pkg.trust_compiler", "Pkg.plain", "Pkg.absent",
        "Pkg.sorry_only"}
    for name in ("Pkg.standard_only", "Pkg.root_standard", "Pkg.plain"):
        c = cands[name]
        assert c["proof_basis"] == "lean-kernel-reported", c
        assert c["grounded"] is True, c
    assert cands["Pkg.standard_only"]["standard_axioms"] == [
        "Classical.choice", "Quot.sound", "propext"]
    assert cands["Pkg.root_standard"]["standard_axioms"] == ["propext"]
    assert cands["Pkg.plain"]["standard_axioms"] == []
    for name in ("Pkg.custom_only", "Pkg.mixed", "Pkg.sorry_only", "Pkg.absent",
                 "Pkg.of_reduce_bool", "Pkg.trust_compiler"):
        c = cands[name]
        assert c["proof_basis"] == "ungrounded", c
        assert c["grounded"] is False, c
        assert c["standard_axioms"] == [], c
    rows = {r["decl"]: r["axioms"] for r in out["trust"]["axioms"]}
    assert rows["Pkg.standard_only"] == ["propext", "Classical.choice", "Quot.sound"]
    assert rows["Pkg.custom_only"] == ["Pkg.myAx"]
    assert rows["Pkg.of_reduce_bool"] == ["_root_.Lean.ofReduceBool"]
    assert rows["Pkg.trust_compiler"] == ["_root_.Lean.trustCompiler"]
    assert rows["Pkg.absent"] == ["_root_.propext"]


def _assert_marker_roundtrip(reqs_module, tmp_path: Path) -> None:
    anchor = "lean:Demo/Core.lean:6:Demo.Core.total_nonneg#0123456789abcdef"
    reqs = reqs_module.read_requirements(
        f"R1. The total stays nonnegative after every update. @lean {anchor}\n\n"
        f"R2. One and two. @lean {anchor} @lean lean:Demo/Extra.lean:4:Demo.Extra.first#fedcba9876543210\n")
    assert reqs.items["R1"].sentence == "The total stays nonnegative after every update."
    assert reqs.items["R1"].lean == (anchor,)
    assert reqs.items["R2"].sentence == "One and two."
    assert reqs.items["R2"].lean == (
        anchor, "lean:Demo/Extra.lean:4:Demo.Extra.first#fedcba9876543210")


def _assert_stale_anchor_holds(module, tmp_path: Path) -> None:
    root = _pkg(tmp_path / "pkg")
    out = module.read_lean_source(root)
    anchor = next(c["anchor"] for c in out["candidates"] if c["name"] == "Demo.Core.total_nonneg")
    reqs_path = _write_reqs(root, f"R1. The total stays nonnegative. @lean {anchor}\n")
    assert module.lean_anchor_reasons(root, reqs_path) == []
    core = (root / "Demo" / "Core.lean")
    # same line count, changed declaration bytes: the digest no longer matches
    core.write_text(core.read_text().replace("The total stays nonnegative", "The total stays positive"))
    reasons = module.lean_anchor_reasons(root, reqs_path)
    assert any("stale" in r for r in reasons), reasons


def _assert_unknown_anchor_fails(module, tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir(parents=True, exist_ok=True)
    set_choice(root, "lean", True)
    reqs_path = _write_reqs(
        root, "R1. Something. @lean lean:Missing.lean:3:Missing.thing#0123456789abcdef\n")
    reasons = module.lean_anchor_reasons(root, reqs_path)
    assert any("unknown" in r and "no Lean modules" in r for r in reasons), reasons
    summary = module.lean_anchors_summary(root, reqs_path)
    assert summary["unknown"] == 1 and summary["resolved"] == 0


def _assert_cap_visible(module, tmp_path: Path) -> None:
    root = _pkg(tmp_path / "pkg")
    saved_cap = module.READ_CAP
    try:
        module.READ_CAP = 1
        out = module.read_lean_source(root)
    finally:
        module.READ_CAP = saved_cap
    assert out["files"] == []
    assert out["omitted"] and any(o["reason"] == "READ_CAP" for o in out["omitted"])
    assert out["counts"]["files_count"] == 2
    assert out["counts"]["candidates_count"] == TOTAL_CANDIDATES
    assert out["counts"]["omitted"] == len(out["omitted"])
    assert "partial" in out["next"]


def _assert_doc_no_bleed(module, tmp_path: Path) -> None:
    root = _pkg(tmp_path / "pkg", core=DOC_BLEED, extra=None)
    out = module.read_lean_source(root)
    docs = {c["name"]: c["doc"] for c in out["candidates"]}
    assert docs["first"] == "Doc for the first theorem only.", docs
    assert docs["second"] == "", docs


def _assert_before_choice(module, tmp_path: Path) -> None:
    root = _pkg(tmp_path / "pkg", choose=False)
    try:
        module.read_lean_source(root)
    except module.LeanSourceRefused as exc:
        assert "set_integration(name='lean', enabled=true)" in str(exc), str(exc)
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"read before choice raised {type(exc).__name__}: {exc}")
    else:
        raise AssertionError("read before choice succeeded")
    assert not record_path(root).exists()
    assert load_record(root)["lean_sources"] == {}


def _assert_path_escape(module, tmp_path: Path) -> None:
    root = _pkg(tmp_path / "pkg")
    outside = tmp_path / "outside.lean"
    outside.write_text("theorem outside : True := by trivial\n")
    try:
        module.read_lean_source(root, "../outside.lean")
    except module.LeanSourceRefused:
        return
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"an escaping path was not refused as LeanSourceRefused: {type(exc).__name__}: {exc}")
    raise AssertionError("an escaping path was read")


# ------------------------------------------------------------------ tests


def test_read_lean_source_spawns_nothing(tmp_path):
    _assert_spawns_nothing(lean_mod, tmp_path)


def test_bad_export_refuses_and_never_reads_text(tmp_path, monkeypatch):
    root = tmp_path / "pkg"
    shutil.copytree(FIX, root, ignore=shutil.ignore_patterns(".lake", ".deixon", "c"))
    set_choice(root, "lean", True)
    doc = json.loads((FIX / "facts.json").read_text())
    original_confirm = (root / "Confirm.lean").read_text()
    export = tmp_path / "export.json"
    seen_text_pass = []
    real_pass = lean_mod._module_pass
    monkeypatch.setattr(lean_mod, "_module_pass", lambda *a, **k: seen_text_pass.append(1) or real_pass(*a, **k))

    def expect(needle, payload=None):
        export.write_text(payload if isinstance(payload, str) else json.dumps(payload))
        os.environ["DX_LEAN_EXTRACT"] = str(export)
        try:
            with pytest.raises(LeanSourceRefused) as exc:
                read_lean_source(root)
            assert needle in str(exc.value), str(exc.value)
        finally:
            os.environ.pop("DX_LEAN_EXTRACT", None)

    expect("JSON", "{not json")
    d = json.loads(json.dumps(doc)); del d["source_hashes"]; expect("source_hashes", d)
    d = json.loads(json.dumps(doc)); d["dxfacts_raw"] = 99; expect("dxfacts_raw", d)
    d = json.loads(json.dumps(doc))
    (root / "Extra.lean").write_text("def extra : Nat := 1\n")
    expect("missing modules", d)
    (root / "Extra.lean").unlink()
    (root / "Confirm.lean").write_text(original_confirm + "-- drift after export\n")
    expect("stale", doc)
    assert seen_text_pass == [], "a bad export fell back to the source pass"


def test_text_read_never_claims_proved(tmp_path):
    _assert_weak_grade(lean_mod, tmp_path)


def test_standard_axioms_stay_grounded(tmp_path):
    _assert_standard_axioms(lean_mod, tmp_path)


def test_reader_shape_order_and_counts(tmp_path):
    root = _pkg(tmp_path / "pkg")
    out = read_lean_source(root)
    for key in ("source", "files", "omitted", "candidates", "context", "counts", "trust", "next"):
        assert key in out, key
    assert out["source"]["kind"] == "Lean"
    assert out["grade"] == "weak" and out["facts_reader"] == "lean-text"
    assert [f["module"] for f in out["files"]] == ["Demo.Core", "Demo.Extra"]
    assert out["counts"] == {
        "files_count": 2, "candidates_count": TOTAL_CANDIDATES, "context_count": TOTAL_CONTEXT,
        "private_skipped": 1, "anonymous_skipped": 1, "orphan_docs": 0, "shadowed_rows": 0,
        "omitted": 0}
    assert [c["name"] for c in out["candidates"]] == [
        "Demo.Core.total_nonneg", "Demo.Core.step_id", "Demo.Core.no_doc", "Demo.Core.relies",
        "Demo.Extra.first", "Demo.Extra.second"]
    assert [c["kind"] for c in out["context"]] == [
        "module_doc", "def", "structure", "inductive", "def", "def", "def"]
    assert out["context"][0]["text"].startswith("# Demo core")
    assert any("derivation" not in c and c.get("kind") == "theorem" for c in out["candidates"])
    assert "next" in out and "Source: Lean" in out["next"]


def test_candidates_are_public_theorems_only(tmp_path):
    root = _pkg(tmp_path / "pkg")
    out = read_lean_source(root)
    names = {c["name"] for c in out["candidates"]}
    for forbidden in ("Demo.Core.hidden", "Demo.Core.assumed", "Demo.Core.answer"):
        assert forbidden not in names
    assert all(c["kind"] == "theorem" for c in out["candidates"])
    context_names = {c.get("name") for c in out["context"]}
    assert "Demo.Core.assumed" not in context_names
    assert "Demo.Core.answer" in context_names
    assert out["counts"]["private_skipped"] == 1
    assert out["counts"]["anonymous_skipped"] == 1
    point = next(c for c in out["context"] if c.get("name") == "Demo.Core.Point")
    assert point["fields"] == [{"name": "x", "type": "Nat"}, {"name": "y", "type": "Nat"}]


def test_trust_markers_are_explicit_rows(tmp_path):
    root = _pkg(tmp_path / "pkg")
    out = read_lean_source(root)
    trust = out["trust"]
    assert trust["grade"] == "weak"
    assert [r["decl"] for r in trust["sorry_spotted"]] == ["Demo.Core.relies"]
    assert [r["decl"] for r in trust["axioms_spotted"]] == ["Demo.Core.assumed"]
    assert "Demo.Core.unsafeWrite" in trust["unsafe_spotted"]
    assert "Demo.Core.loop" in trust["partial_spotted"]
    assert trust["native_spotted"] and trust["native_spotted"][0]["line"] == 21
    assert [r["decl"] for r in trust["extern_spotted"]] == ["Demo.Core.extFn"]


def test_doc_attachment_no_bleed(tmp_path):
    _assert_doc_no_bleed(lean_mod, tmp_path)
    root = _pkg(tmp_path / "rich")
    out = read_lean_source(root)
    cands = {c["name"]: c for c in out["candidates"]}
    assert cands["Demo.Core.total_nonneg"]["doc"] == "The total stays nonnegative after every update."
    assert cands["Demo.Core.no_doc"]["doc"] == ""
    ctx = {c.get("name"): c for c in out["context"] if c.get("name")}
    assert ctx["Demo.Core.Point"]["doc"] == "The point structure."


def test_anchor_stable_and_covers_doc_and_statement(tmp_path):
    root = _pkg(tmp_path / "pkg")
    first = {c["name"]: c["anchor"] for c in read_lean_source(root)["candidates"]}
    again = {c["name"]: c["anchor"] for c in read_lean_source(root)["candidates"]}
    assert first == again
    path = root / "Demo" / "Core.lean"
    path.write_text(path.read_text().replace("The total stays nonnegative", "The total stays positive"))
    changed = {c["name"]: c["anchor"] for c in read_lean_source(root)["candidates"]}
    assert changed["Demo.Core.total_nonneg"] != first["Demo.Core.total_nonneg"]
    assert changed["Demo.Core.step_id"] == first["Demo.Core.step_id"]
    assert first["Demo.Core.total_nonneg"].startswith("lean:Demo/Core.lean:7:Demo.Core.total_nonneg#")


def test_marker_roundtrip_and_unresolved_holds_both_done_gates(tmp_path, monkeypatch):
    _assert_marker_roundtrip(sys.modules["deixon_engine.refine.requirements"], tmp_path)
    root = _pkg(tmp_path / "resolved")
    anchor = _anchor_for(root)
    reqs = _write_reqs(root, f"R1. The total stays nonnegative after every update. @lean {anchor}\n")
    parsed = read_requirements(reqs.read_text())
    assert parsed.items["R1"].sentence == "The total stays nonnegative after every update."
    assert parsed.items["R1"].lean == (anchor,)
    assert lean_anchor_reasons(root, reqs) == []
    summary = lean_anchors_summary(root, reqs)
    assert summary["resolved"] == 1 and summary["total"] == 1

    stale_root = _pkg(tmp_path / "stale")
    stale_anchor = _anchor_for(stale_root)
    stale_reqs = _write_reqs(stale_root, f"R1. The total stays nonnegative. @lean {stale_anchor}\n")
    core = stale_root / "Demo" / "Core.lean"
    core.write_text(core.read_text().replace("The total stays nonnegative", "The total stays positive"))
    outputs = _done_outputs(stale_root, stale_reqs, monkeypatch)
    for gate, out in outputs.items():
        assert out["done"] is False, (gate, out)
        assert any(r.startswith("lean-anchors: R1") and "stale" in r for r in out["reasons"]), (gate, out)
        assert out["lean_anchors"]["total"] == 1 and out["lean_anchors"]["stale"] == 1, (gate, out)


def test_stale_and_unknown_anchors_hold_done(tmp_path):
    _assert_stale_anchor_holds(lean_mod, tmp_path)
    root = _pkg(tmp_path / "unknown")
    anchor = _anchor_for(root)
    reqs_path = _write_reqs(
        root,
        "R1. Something. @lean lean:Demo/Core.lean:6:Demo.Core.missing#0123456789abcdef\n\n"
        f"R2. Malformed. @lean not-an-anchor\n\n"
        f"R3. Moved. @lean {anchor.replace(':7:', ':8:')}\n")
    reasons = lean_anchor_reasons(root, reqs_path)
    assert any("R1" in r and "unknown" in r for r in reasons), reasons
    assert any("R2" in r and "malformed" in r for r in reasons), reasons
    assert any("R3" in r and "stale" in r for r in reasons), reasons
    summary = lean_anchors_summary(root, reqs_path)
    assert summary["total"] == 3 and summary["unknown"] == 1 and summary["malformed"] == 1 \
        and summary["stale"] == 1 and summary["resolved"] == 0


def test_markers_fail_without_lean_modules(tmp_path):
    _assert_unknown_anchor_fails(lean_mod, tmp_path)


def test_markers_without_lean_choice_are_a_reason(tmp_path):
    root = _pkg(tmp_path / "unchosen", choose=False)
    anchor = "lean:Demo/Core.lean:6:Demo.Core.total_nonneg#0123456789abcdef"
    reqs_path = _write_reqs(root, f"R1. Something. @lean {anchor}\n")
    reasons = lean_anchor_reasons(root, reqs_path)
    assert any("lean integration is not chosen" in r for r in reasons), reasons
    summary = lean_anchors_summary(root, reqs_path)
    assert summary["choice"] is False and summary["total"] == 1


def test_no_markers_is_no_lean_work(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    reqs_path = _write_reqs(root, "R1. Plain prose.\n")
    assert lean_anchor_reasons(root, reqs_path) == []
    assert lean_anchors_summary(root, reqs_path) is None


def test_read_refuses_before_choice(tmp_path):
    root = _pkg(tmp_path / "pkg", choose=False)
    with pytest.raises(LeanSourceRefused) as exc:
        read_lean_source(root)
    assert "set_integration(name='lean', enabled=true)" in str(exc.value)
    assert not record_path(root).exists()
    assert load_record(root)["lean_sources"] == {}


def test_path_escape_refuses(tmp_path):
    _assert_path_escape(lean_mod, tmp_path)
    root = _pkg(tmp_path / "pkg")
    (tmp_path / "outside.lean").write_text("theorem outside : True := by trivial\n")
    (root / "notes.txt").write_text("not lean\n")
    (root / "Empty").mkdir()
    for bad in (str(root / "Demo" / "Core.lean"), "../outside.lean", "missing.lean",
                "notes.txt", "Empty"):
        with pytest.raises(LeanSourceRefused):
            read_lean_source(root, bad)
    one = read_lean_source(root, "Demo/Extra.lean")
    assert [f["path"] for f in one["files"]] == ["Demo/Extra.lean"]
    assert [c["name"] for c in one["candidates"]] == ["Demo.Extra.first", "Demo.Extra.second"]
    many = read_lean_source(root, "Demo")
    assert [f["path"] for f in many["files"]] == ["Demo/Core.lean", "Demo/Extra.lean"]


def test_reader_does_not_edit_sources(tmp_path):
    root = _pkg(tmp_path / "pkg")
    before = {p.relative_to(root).as_posix(): p.read_bytes()
              for p in root.rglob("*.lean")}
    read_lean_source(root)
    after = {p.relative_to(root).as_posix(): p.read_bytes()
             for p in root.rglob("*.lean")}
    assert after == before


def test_cap_sets_omitted_and_true_counts(tmp_path):
    _assert_cap_visible(lean_mod, tmp_path)
    root = _pkg(tmp_path / "rows")
    saved_max = lean_mod.ROWS_MAX
    try:
        lean_mod.ROWS_MAX = 1
        out = read_lean_source(root)
    finally:
        lean_mod.ROWS_MAX = saved_max
    assert len(out["candidates"]) == 1
    assert out["counts"]["candidates_count"] == TOTAL_CANDIDATES
    assert out["counts"]["context_count"] == TOTAL_CONTEXT
    assert out["counts"]["omitted"] == len(out["omitted"]) > 0
    assert any(o["kind"] == "candidate" and o["reason"] == "ROWS_MAX" for o in out["omitted"])
    assert "partial" in out["next"]


# ---------------------------------------------------------------- rule 12: mutation rows and replay

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


MUTATIONS = {
    "spawn-on-read": {
        "module": "deixon_engine.integrations.lean",
        "old": ('def _extract_facts(root: Path) -> dict:\n'
                '    """The one call into the existing Lean facts choke (pure reads; no process)."""\n'
                '    return extract(root)\n'),
        "new": ('def _extract_facts(root: Path) -> dict:\n'
                '    """The one call into the existing Lean facts choke (pure reads; no process)."""\n'
                '    import subprocess\n'
                '    subprocess.run(["lean", "--version"], check=False)\n'
                '    return extract(root)\n'),
        "test": "test_read_lean_source_spawns_nothing",
        "probe": _assert_spawns_nothing,
    },
    "bad-export-falls-back-to-text": {
        "module": "deixon_engine.integrations.lean",
        "old": ('    try:\n'
                '        raw = _extract_facts(root)\n'
                '    except LeanError as exc:\n'
                '        raise LeanSourceRefused(f"cannot read Lean facts: {exc}")\n'),
        "new": ('    try:\n'
                '        raw = _extract_facts(root)\n'
                '    except LeanError:\n'
                '        raw = {}\n'),
        "test": "test_bad_export_refuses_and_never_reads_text",
        "probe": _assert_bad_export_refuses,
    },
    "weak-read-claims-kernel-reported": {
        "module": "deixon_engine.integrations.lean",
        "old": '    if grade == "weak":\n        basis, grounded = "weak", None\n',
        "new": '    if grade == "weak":\n        basis, grounded = "lean-kernel-reported", True\n',
        "test": "test_text_read_never_claims_proved",
        "probe": _assert_weak_grade,
    },
    "standard-axioms-marked-ungrounded": {
        "module": "deixon_engine.integrations.lean",
        "old": ('            bad = sorted({_axiom_name(a) for a in names\n'
                '                          if _axiom_name(a) not in _STANDARD_AXIOMS})\n'
                '            good = sorted({_axiom_name(a) for a in names\n'
                '                           if _axiom_name(a) in _STANDARD_AXIOMS})\n'
                '            if bad:\n'
                '                custom_users.add(decl)\n'
                '            elif good:\n'
                '                standard[decl] = sorted(set(standard.get(decl, [])) | set(good))\n'),
        "new": ('            good = sorted({_axiom_name(a) for a in names})\n'
                '            if good:\n'
                '                custom_users.add(decl)\n'),
        "test": "test_standard_axioms_stay_grounded",
        "probe": _assert_standard_axioms,
    },
    "ungrounded-keeps-standard-note": {
        "module": "deixon_engine.integrations.lean",
        "old": '    standard = flags["standard_axioms"].get(q, []) if grounded is True else []\n',
        "new": '    standard = flags["standard_axioms"].get(q, [])\n',
        "test": "test_standard_axioms_stay_grounded",
        "probe": _assert_standard_axioms,
    },
    "marker-not-stripped": {
        "module": "deixon_engine.refine.requirements",
        "old": ('    found = tuple(m.group(1) if m.group(1) is not None else "" for m in _LEAN.finditer(sentence))\n'
                '    return _LEAN.sub("", sentence).strip(), found\n'),
        "new": '    return sentence.strip(), ()\n',
        "test": "test_marker_roundtrip_and_unresolved_holds_both_done_gates",
        "probe": _assert_marker_roundtrip,
    },
    "stale-anchor-digest-skipped": {
        "module": "deixon_engine.integrations.lean",
        "old": '            if any(e["line"] == parsed["line"] and e["sha16"] == parsed["sha16"] for e in matches):\n',
        "new": '            if any(e["line"] == parsed["line"] for e in matches):\n',
        "test": "test_stale_and_unknown_anchors_hold_done",
        "probe": _assert_stale_anchor_holds,
    },
    "unknown-anchor-treated-resolved": {
        "module": "deixon_engine.integrations.lean",
        "old": ('            else:\n'
                '                status = "unknown"\n'
                '                where = "" if has_modules else " (no Lean modules under root)"\n'
                '                reason = f"lean-anchors: {rid} @lean {anchor}: unknown (no such declaration{where})"\n'),
        "new": '            else:\n                status = "resolved"\n                reason = ""\n',
        "test": "test_markers_fail_without_lean_modules",
        "probe": _assert_unknown_anchor_fails,
    },
    "cap-omission-hidden": {
        "module": "deixon_engine.integrations.lean",
        "old": ('        if used_chars + file_excerpt > READ_CAP:\n'
                '            omitted.append({"kind": "file", "path": p["rel"], "module": p["mod"], "reason": "READ_CAP"})\n'
                '            continue\n'),
        "new": ('        if used_chars + file_excerpt > READ_CAP:\n'
                '            continue   # mutation: an over-cap file is silently dropped\n'),
        "test": "test_cap_sets_omitted_and_true_counts",
        "probe": _assert_cap_visible,
    },
    "doc-bleeds-onto-neighbour": {
        "module": "deixon_engine.integrations.lean",
        "old": '        block = blocks.get(d.get("atop", d["start"] - 1))\n',
        "new": '        block = blocks.get(d["start"] - 2)\n',
        "test": "test_doc_attachment_no_bleed",
        "probe": _assert_doc_no_bleed,
    },
    "before-choice-read-allowed": {
        "module": "deixon_engine.integrations.lean",
        "old": '    if not chosen(root, "lean"):\n',
        "new": '    if False and not chosen(root, "lean"):\n',
        "test": "test_read_refuses_before_choice",
        "probe": _assert_before_choice,
    },
    "path-escape-allowed": {
        "module": "deixon_engine.integrations.lean",
        "old": ('        p = Path(path)\n'
                '        if p.is_absolute() or ".." in p.parts:\n'
                '            raise LeanSourceRefused(f"path {path!r} must be relative to {root} with no \'..\'")\n'
                '        target = (root / p).resolve()\n'
                '        if target != root_res and root_res not in target.parents:\n'
                '            raise LeanSourceRefused(f"path {path!r} escapes {root}")\n'),
        "new": '        p = Path(path)\n        target = (root / p).resolve()\n',
        "test": "test_path_escape_refuses",
        "probe": _assert_path_escape,
    },
}


def test_every_mutation_row_bites(tmp_path):
    expected = {
        "spawn-on-read", "bad-export-falls-back-to-text", "weak-read-claims-kernel-reported",
        "standard-axioms-marked-ungrounded", "ungrounded-keeps-standard-note",
        "marker-not-stripped", "stale-anchor-digest-skipped",
        "unknown-anchor-treated-resolved", "cap-omission-hidden", "doc-bleeds-onto-neighbour",
        "before-choice-read-allowed", "path-escape-allowed",
    }
    assert set(MUTATIONS) == expected
    assert len(MUTATIONS) == 12
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        shipped = importlib.import_module(row["module"])
        row["probe"](shipped, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)

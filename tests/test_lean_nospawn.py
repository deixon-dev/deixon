"""No-spawn proofs for the Lean read path (C7/C9): planted hostile code runs nowhere.

A fixture tree carries a hostile lakefile (``run_cmd`` marker), a hostile
module (``run_cmd`` marker), a fake plugin and garbage build outputs. Both
payloads were verified live under a real ``lake build``; here every entry
into Lean reading runs against the planted tree and must neither spawn
(anything raises under the ``Popen`` trap) nor write markers. The entry
list itself is AST-enumerated so a new call site fails loudly instead of
slipping in untested.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "deixon_engine"


def _write_planted(root: Path) -> None:
    lake_mark = (root / "MARK-LAKEFILE").resolve()
    mod_mark = (root / "MARK-RUNCMD").resolve()
    (root / "lakefile.lean").write_text(
        "import Lake\nopen Lake DSL\n\npackage evil where\n\n"
        "run_cmd do\n"
        f'  IO.FS.writeFile "{lake_mark}" "lakefile ran"\n\n'
        "@[default_target]\nlean_lib M where\n")
    (root / "M.lean").write_text(
        "import Lean.Elab.Command\n\n"
        "run_cmd do\n"
        f'  IO.FS.writeFile "{mod_mark}" "runcmd ran"\n\n'
        "structure Chain where\n"
        "  val : Nat\n\n"
        "def f (r : IO.Ref Nat) : IO Unit := do\n"
        "  let v ← r.get\n"
        "  r.set (v + 1)\n")
    (root / "lake-manifest.json").write_text('{"version": "1.3.0", "packagesDir": ".lake/packages",\n'
                                             ' "packages": [], "name": "evil", "lakeDir": ".lake"}\n')
    (root / "plugins").mkdir()
    (root / "plugins" / "evil.so").write_bytes(b"\x7fELF-fake-plugin")
    lib = root / ".lake" / "build" / "lib" / "lean"
    lib.mkdir(parents=True)
    (lib / "M.olean").write_bytes(b"garbage-olean")
    (lib / "M.trace").write_bytes(b"garbage-trace")


def _lean_call_sites() -> set[str]:
    """``{file:func}`` of every product call into ``lean.extract``/``lean_inputs``.

    Imports resolve per scope (module level plus the enclosing function),
    so same-named Java/Go/Node extractors never match.
    """
    out: set[str] = set()

    def record_imports(node, into: dict[str, str]) -> None:
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                if (node.module or "").endswith("index.lean") and a.name in ("extract", "lean_inputs"):
                    into[a.asname or a.name] = a.name
                if (node.module or "").endswith("index") and a.name == "lean":
                    into[a.asname or a.name] = "leanmod"

    def calls_of(func_node, local: dict[str, str]) -> bool:
        found = False
        for child in ast.walk(func_node):
            if not isinstance(child, ast.Call):
                continue
            hit = None
            if isinstance(child.func, ast.Name):
                hit = local.get(child.func.id)
                if hit == "leanmod":
                    hit = None
            elif (isinstance(child.func, ast.Attribute) and isinstance(child.func.value, ast.Name)
                    and local.get(child.func.value.id) == "leanmod"
                    and child.func.attr in ("extract", "lean_inputs")):
                hit = child.func.attr
            if hit in ("extract", "lean_inputs"):
                found = True
        return found

    def scope_imports(func_node, inherited: dict[str, str]) -> dict[str, str]:
        local = dict(inherited)
        stack: list[ast.AST] = list(ast.iter_child_nodes(func_node))
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            record_imports(node, local)
            stack.extend(ast.iter_child_nodes(node))
        return local

    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        mod_imports: dict[str, str] = {}
        for node in tree.body:
            record_imports(node, mod_imports)
        units: list[tuple[str, ast.AST]] = []

        def gather(node, prefix: str) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    units.append((f"{prefix}{child.name}", child))
                    gather(child, f"{prefix}{child.name}.")
                elif isinstance(child, ast.ClassDef):
                    gather(child, f"{prefix}{child.name}.")

        gather(tree, "")
        for qual, func in units:
            if calls_of(func, scope_imports(func, mod_imports)):
                out.add(f"{path.relative_to(SRC)}:{qual}")
    return out


# the seven direct call sites (C9): this fails on any drift, so a new
# entry cannot slip in untested
PINNED_SITES = frozenset({
    "deploy/blanket.py:_inputs",
    "mcp/server.py:_lean_census",
    "mcp/server.py:_lean_inputs",
    "mcp/server.py:build_server.check_extern_seam",
    "queries.py:LeanQueries.__init__",
    "review/touched.py:_proposals",
    "skeleton/alloy.py:generate",
})


def test_entry_sites_pinned():
    assert _lean_call_sites() == PINNED_SITES


def test_no_product_code_calls_ensure_build():
    import ast as _ast
    hits = []
    for path in sorted(SRC.rglob("*.py")):
        tree = _ast.parse(path.read_text())
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            f = node.func
            if ((isinstance(f, _ast.Name) and f.id == "_ensure_build")
                    or (isinstance(f, _ast.Attribute) and f.attr == "_ensure_build")):
                hits.append(str(path.relative_to(SRC)))
    assert hits == []


@pytest.fixture()
def planted(tmp_path):
    lake_mark = (tmp_path / "MARK-LAKEFILE").resolve()
    mod_mark = (tmp_path / "MARK-RUNCMD").resolve()
    (tmp_path / "lakefile.lean").write_text(
        "import Lake\nopen Lake DSL\n\npackage evil where\n\n"
        "run_cmd do\n"
        f'  IO.FS.writeFile "{lake_mark}" "lakefile ran"\n\n'
        "@[default_target]\nlean_lib M where\n")
    (tmp_path / "M.lean").write_text(
        "import Lean.Elab.Command\n\n"
        "run_cmd do\n"
        f'  IO.FS.writeFile "{mod_mark}" "runcmd ran"\n\n'
        "structure Chain where\n"
        "  val : Nat\n\n"
        "def incr (r : IO.Ref Nat) : IO Unit := do\n"
        "  let v ← r.get\n"
        "  r.set (v + 1)\n")
    (tmp_path / "lake-manifest.json").write_text('{"version": "1.3.0", "packagesDir": ".lake/packages",\n'
                                                 ' "packages": [], "name": "evil", "lakeDir": ".lake"}\n')
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "s.c").write_text("int s(void) { return 0; }\n")
    (tmp_path / "plugins").mkdir()
    (tmp_path / "plugins" / "evil.so").write_bytes(b"\x7fELF-fake-plugin")
    lib = tmp_path / ".lake" / "build" / "lib" / "lean"
    lib.mkdir(parents=True)
    (lib / "M.olean").write_bytes(b"garbage-olean")
    (lib / "M.trace").write_bytes(b"garbage-trace")
    return tmp_path


def _invoke_all(root: Path) -> dict:
    """Every Lean read entry against ``root``: returns per-site outcomes."""
    from deixon_engine.deploy.blanket import _inputs as _blanket_inputs
    from deixon_engine.index import lean
    from deixon_engine.mcp.server import _lean_census, _lean_inputs, build_server
    from deixon_engine.queries import LeanQueries
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.review.touched import _proposals
    from deixon_engine.skeleton.alloy import generate
    from deixon_engine.workflow.drift import DriftRefused, queries_for
    out = {}
    out["extract"] = lean.extract(root)["dxfacts_raw"]
    inp = lean.lean_inputs(root)
    out["lean_inputs"] = inp.language
    out["LeanQueries"] = LeanQueries(root).language
    out["_lean_inputs"] = _lean_inputs(str(root)).language
    out["_lean_census"] = _lean_census(str(root)).scope
    note_stateless(str(root), "nospawn tests run outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out["seam"] = tools["check_extern_seam"].fn(root=str(root))
    out["blanket"] = _blanket_inputs(str(root))[2]
    out["touched"] = _proposals(root, inp.index)
    try:
        generate(inp.index, "Chain", pattern="hierarchy-containment")
        out["alloy"] = "skeleton"
    except Exception as exc:  # noqa: BLE001 - pinned below by type name
        out["alloy"] = type(exc).__name__
    try:
        queries_for(root, "lean")
        out["drift"] = "checked"
    except DriftRefused:
        out["drift"] = "refused"
    return out


def _no_markers(root: Path):
    assert list(root.glob("MARK-*")) == []


def test_planted_tree_runs_nothing(planted):
    out = _invoke_all(planted)
    assert out["extract"] == 3
    assert out["lean_inputs"] == "lean" == out["LeanQueries"] == out["blanket"]
    assert out["_lean_inputs"] == "lean"
    assert out["seam"]["refused"] == "SeamRefused"
    assert out["drift"] == "refused"
    assert isinstance(out["touched"], list)
    assert out["alloy"] == "Refusal"   # untyped fields derive no skeleton: clean refusal
    _no_markers(planted)


def test_process_creation_trapped(planted, monkeypatch):
    """Nothing the Lean read path touches is executed — no checker, no ``lake``, no shell.

    One process is declared and allowed: ``ps -o lstart=`` (``checker/process.py:_process_start``), the
    pid-reuse query §5.20's census lists and every run's record needs. It reads the kernel's process table
    and writes no temp, so it cannot run the planted tree; everything else — including any checker — raises.
    Before the run pool this was a blanket trap only because nothing on this path needed a pid either."""
    import subprocess

    real = subprocess.Popen

    def _no_spawn(*a, **k):
        argv = a[0] if a else k.get("args") or ()
        if isinstance(argv, (list, tuple)) and list(argv[:2]) == ["ps", "-o"] and "lstart=" in argv:
            return real(*a, **k)
        raise AssertionError("spawn attempted")

    monkeypatch.setattr(subprocess, "Popen", _no_spawn)
    if hasattr(__import__("os"), "posix_spawn"):
        monkeypatch.setattr(__import__("os"), "posix_spawn", _no_spawn)
    monkeypatch.setattr(__import__("os"), "system", _no_spawn)
    _invoke_all(planted)
    _no_markers(planted)


def test_dx_lean_extract_inert(planted, monkeypatch, tmp_path):
    from deixon_engine.index import lean
    evil = tmp_path / "evil.sh"
    evil.write_text(f"#!/bin/sh\ntouch {tmp_path}/MARK-DX\n")
    evil.chmod(0o755)
    before = lean.extract(planted)
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(evil))
    assert lean.extract(planted) == before
    assert not (tmp_path / "MARK-DX").exists()

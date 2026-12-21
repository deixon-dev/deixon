"""No-spawn proofs for the Lean read path (C7/C9): planted hostile code runs nowhere.

A fixture tree carries a hostile lakefile (``run_cmd`` marker), a hostile
module (``run_cmd`` marker), a fake plugin and garbage build outputs. Both
payloads were verified live under a real ``lake build``; here every entry
into Lean reading runs against the planted tree and must neither spawn
anything nor write markers. The entry list itself is AST-enumerated so a new
call site fails loudly instead of slipping in untested.

The trap is one audit hook over the whole entry sweep, not three
monkeypatches: the static-only audit's G2 (2026-12-06) showed an ``os.spawnv``
passing ``Popen``/``posix_spawn``/``system`` untouched. The hook fails on any
process-start or ``ctypes.dlopen`` event and on any ``open`` under the tree
outside the read set (sources, the four manifest files, ``.deixon/``), and two
tests plant an ``os.spawnv`` and a ``ctypes.CDLL`` themselves so the hook is
shown to catch the mutation rather than assumed to. In CI there is no Lean
toolchain, so "no marker" is vacuous there; the hook is what guards, and it
needs no toolchain.
"""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "deixon_engine"

#: audit events that start a process or load a compiled library
PROCESS_EVENTS = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty",
    "os.posix_spawn", "os.posix_spawnp", "os.spawn", "pty.spawn", "ctypes.dlopen",
})
#: what a Lean read may open inside a tree
READ_SUFFIXES = (".lean", ".c", ".h", ".cpp", ".cc")
READ_NAMES = ("lakefile.lean", "lakefile.toml", "lake-manifest.json", "lean-toolchain")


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


# the eight direct call sites (C9): this fails on any drift, so a new
# entry cannot slip in untested
PINNED_SITES = frozenset({
    "deploy/blanket.py:_inputs",
    "integrations/lean.py:_extract_facts",
    "mcp/server.py:_lean_census",
    "mcp/server.py:_lean_inputs",
    "mcp/server.py:build_server.check_extern_seam",
    "queries.py:LeanQueries.__init__",
    "review/touched.py:_proposals",
    "skeleton/alloy.py:generate",
})


def test_entry_sites_pinned():
    assert _lean_call_sites() == PINNED_SITES


def _ensure_build_hits(root: Path) -> list[str]:
    import ast as _ast
    hits = []
    for path in sorted(root.rglob("*.py")):
        tree = _ast.parse(path.read_text())
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            f = node.func
            if ((isinstance(f, _ast.Name) and f.id == "_ensure_build")
                    or (isinstance(f, _ast.Attribute) and f.attr == "_ensure_build")):
                hits.append(str(path.relative_to(root)))
    return hits


def test_no_product_code_calls_ensure_build():
    assert _ensure_build_hits(SRC) == []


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


def test_planted_tree_runs_nothing(planted, admitting_pool):
    out = _invoke_all(planted)
    assert out["extract"] == 3
    assert out["lean_inputs"] == "lean" == out["LeanQueries"] == out["blanket"]
    assert out["_lean_inputs"] == "lean"
    assert out["seam"]["refused"] == "SeamRefused"
    assert out["drift"] == "refused"
    assert isinstance(out["touched"], list)
    assert out["alloy"] == "Refusal"   # untyped fields derive no skeleton: clean refusal
    _no_markers(planted)


# -- the audit hook (G2): one trap over the whole sweep, not three monkeypatches ---------------

_WATCH: dict = {"on": False, "root": None, "hits": []}


def _pid_query(args: tuple) -> bool:
    """The one process this path declares: ``ps -o lstart=`` (``checker/process.py:_process_start``)."""
    joined = " ".join(str(a) for a in args)
    return "ps" in joined and "-o" in joined and "lstart=" in joined


def _audit(event: str, args: tuple) -> None:
    if not _WATCH["on"]:
        return
    if event in PROCESS_EVENTS:
        if event == "subprocess.Popen" and _pid_query(args):
            return
        _WATCH["hits"].append(f"{event}: {str(args)[:160]}")
        return
    if event != "open":
        return
    target = args[0] if args else None
    try:
        path = Path(os.fspath(target)).resolve()
    except (TypeError, ValueError, OSError):
        return
    root = _WATCH["root"]
    if root is None or (path != root and root not in path.parents):
        return                                  # outside the tree: imports, temp lock files
    rel = path.relative_to(root).as_posix()
    if rel.endswith(READ_SUFFIXES) or rel in READ_NAMES or rel.startswith(".deixon/"):
        return
    export = (os.environ.get("DX_LEAN_EXTRACT") or "").strip()
    if export and path == Path(export).resolve():
        return                                  # the file the person named: the one read the door allows
    _WATCH["hits"].append(f"open {rel}")


sys.addaudithook(_audit)


def _sweep(root: Path, plant: str | None = None) -> list[str]:
    """Run every entry on ``root`` with the hook armed; return what it saw.

    ``plant`` performs the mutation the audit used against the old trap, so the hook is shown
    to catch it rather than assumed to."""
    _WATCH.update(on=True, root=root.resolve(), hits=[])
    try:
        if plant == "spawnv":
            os.spawnv(os.P_WAIT, "/bin/true", ["true"])
        elif plant == "dlopen":
            import ctypes
            try:
                ctypes.CDLL(str(root / "plugins" / "evil.so"))
            except OSError:
                pass                            # the fake plugin does not load; the event fires anyway
        _invoke_all(root)
        return list(_WATCH["hits"])
    finally:
        _WATCH.update(on=False, root=None)


def test_no_process_start_or_compiled_load_in_the_entry_sweep(planted):
    """Every entry, one audit hook: no spawn, exec, fork or dlopen, and no open outside the read set."""
    assert _sweep(planted) == []
    _no_markers(planted)


def test_the_hook_catches_a_spawnv(planted):
    """Mutation (the audit's E6(ii)): ``os.spawnv`` forks and execs without Popen, and is caught.

    The event it surfaces as is the platform's: ``os.spawn``/``os.posix_spawn`` on Linux, ``os.fork``
    on macOS. Either one fails the sweep, which is what the old trap could not do."""
    hits = _sweep(planted, plant="spawnv")
    assert any(h.split(":", 1)[0] in PROCESS_EVENTS for h in hits), hits


def test_the_hook_catches_a_ctypes_load(planted):
    """Mutation: a ``ctypes.CDLL`` of the planted plugin is an event, not a syscall to guess at."""
    hits = _sweep(planted, plant="dlopen")
    assert any(h.startswith("ctypes.dlopen") for h in hits), hits


# -- the variable is a file path, never a command (option D step 2, S2) -----------------------

def test_dx_lean_extract_is_data_never_a_program(planted, monkeypatch, tmp_path):
    """S2: an executable at ``DX_LEAN_EXTRACT`` is read as data (and refused as not JSON), never run."""
    from deixon_engine.index.lean import LeanError, extract
    evil = tmp_path / "evil.sh"
    marker = tmp_path / "MARK-DX"
    evil.write_text(f"#!/bin/sh\ntouch {marker}\n")
    evil.chmod(0o755)
    assert extract(planted)["provenance"] == {"reader": "lean-text"}
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(evil))
    with pytest.raises(LeanError, match="not a JSON"):
        extract(planted)
    assert not marker.exists()
    _no_markers(planted)


def test_an_export_of_another_tree_is_data_too(planted, monkeypatch, tmp_path):
    """A well-formed export of a *different* tree refuses on the mismatch; nothing in it is run."""
    from deixon_engine.index.lean import LeanError, extract
    doc = {"dxfacts_raw": 1, "language": "lean",
           "files": [{"path": "O.lean", "package": "", "error": None}],
           "source_hashes": {"O.lean": "0" * 16}, "classes": [], "functions": [], "starts": [],
           "task_joins": [], "imports": {}, "lean_trust": {"extern": []}, "stats": {}, "limits": [],
           "provenance": {"reader": "lean-extract"}}
    p = tmp_path / "export.json"
    p.write_text(json.dumps(doc))
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(p))
    with pytest.raises(LeanError):
        extract(planted)
    _no_markers(planted)


def test_the_variable_set_to_a_program_still_runs_nothing(planted, monkeypatch, tmp_path):
    """A4 of the step-2 review: the *whole sweep*, not one entry, with ``DX_LEAN_EXTRACT`` set to an
    executable. Every entry refuses on the not-JSON refusal, and the audit hook sees no spawn."""
    from deixon_engine.index.lean import LeanError
    evil = tmp_path / "evil.sh"
    marker = tmp_path / "MARK-DX"
    evil.write_text(f"#!/bin/sh\ntouch {marker}\n")
    evil.chmod(0o755)
    monkeypatch.setenv("DX_LEAN_EXTRACT", str(evil))
    with pytest.raises(LeanError):
        _sweep(planted)
    assert _WATCH["hits"] == []
    assert not marker.exists()
    _no_markers(planted)


# ---------------------------------------------------------------- the planted-spawn mutation row

MUTATIONS = {
    "a-planted-ensure-build-is-seen-by-the-source-sweep": (
        "index/lean.py",
        '    if r.returncode != 0:\n'
        '        raise LeanError(f"`lake build` in {root} failed: {(r.stderr or r.stdout or \'\')[-2000:]}")',
        '    if r.returncode != 0:\n'
        '        raise LeanError(f"`lake build` in {root} failed: {(r.stderr or r.stdout or \'\')[-2000:]}")'
        '\n\n\n_ensure_build(Path("."))  # mutation: planted so the no-spawn source sweep sees a build call',
        "test_no_product_code_calls_ensure_build",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"a-planted-ensure-build-is-seen-by-the-source-sweep"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (SRC / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def test_mutations_replay(tmp_path):
    """The planted build call makes the source-sweep test red; the shipped engine stays clean."""
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (SRC / rel).read_text()
        assert text.count(old) == 1
        dest = tmp_path / name
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / rel).write_text(text.replace(old, new, 1))
        original = globals()["SRC"]
        globals()["SRC"] = dest
        try:
            with pytest.raises(AssertionError):
                globals()[test_name]()
        finally:
            globals()["SRC"] = original
    assert _ensure_build_hits(SRC) == []

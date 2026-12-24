'''A tree with no Go toolchain, and a run with no network, refuse rather than reporting nothing.

Two constrained environments are exercised with constructed fixtures:

* A Go tree (``go.mod`` beside Go sources) on a machine where no ``go`` runs: the tree is still
  recognised as Go, the Go reader refuses with ``GoError`` naming the missing toolchain (never an
  empty facts document), the server keeps every tool (Go is a soft probe, never a global
  prerequisite), and a Python tree in the same environment still reads normally.
* A run whose sockets are blocked: a missing solver jar refuses with ``BackendUnavailable`` at the
  resolver and at the ``tla_check`` tool boundary, no partial download is left in the tools cache,
  and tools that need no network (skills, findings, questions) still answer.

The ``MUTATIONS`` table at the bottom is the break-verification: each row patches one anchor in a
copy of the shipped engine (the anchor is asserted to match the source exactly once) and runs the
one named test in a fresh subprocess, after an unpatched control passes every named test.
'''

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import deixon_engine
from deixon_engine.index.go import GoError, extract, go_inputs, is_go_tree
from deixon_engine.mcp.server import _inputs_for, build_server
from deixon_engine.prereqs import check_prerequisites

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
ENGINE_PARENT = Path(os.path.abspath(deixon_engine.__file__)).parent.parent

GO_SOURCE = '''package main

var count int

func bump() {
\tcount++
}
'''

PY_SOURCE = '''class Counter:
    def __init__(self):
        self.n = 0

    def add(self):
        self.n += 1
'''

LEDGER_TLA = '''---- MODULE Ledger ----
EXTENDS Naturals

\\* @bound Cap sealed
CONSTANT Cap

VARIABLES held, sealed, closed
vars == <<held, sealed, closed>>

Init == held = Cap /\\ sealed = 0 /\\ closed = FALSE

Hold == /\\ sealed < Cap
        /\\ sealed' = sealed + 1
        /\\ held' = held - 1
        /\\ UNCHANGED closed

Stop == /\\ sealed = Cap
        /\\ ~closed
        /\\ closed' = TRUE
        /\\ UNCHANGED <<held, sealed>>

Done == closed /\\ UNCHANGED vars

Next == Hold \\/ Stop \\/ Done

Spec == Init /\\ [][Next]_vars /\\ WF_vars(Hold) /\\ WF_vars(Stop)

TypeOK == /\\ held \\in 0..Cap
          /\\ sealed \\in 0..Cap
          /\\ closed \\in BOOLEAN

\\* @req R1
Balanced == held + sealed = Cap

\\* @req R2
EndsClosed == <>closed
====
'''

LEDGER_CFG = '''SPECIFICATION Spec
CONSTANT Cap = 2
INVARIANT TypeOK
INVARIANT Balanced
PROPERTY EndsClosed
'''


def _go_tree(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "go.mod").write_text("module example.com/parcel\n\ngo 1.22\n")
    (root / "parcel.go").write_text(GO_SOURCE)
    return root


def _python_tree(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "tally.py").write_text(PY_SOURCE)
    return root


def _no_go_environment(monkeypatch, tmp_path: Path) -> Path:
    empty = tmp_path / "no-toolchain-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.delenv("DEIXON_GO", raising=False)
    monkeypatch.delenv("DX_GO_EXTRACT", raising=False)
    monkeypatch.setenv("DX_TOOLS_DIR", str(tmp_path / "empty-tools"))
    monkeypatch.setenv("DX_GO_CACHE", "0")
    return empty


def test_a_go_tree_without_a_toolchain_refuses_instead_of_returning_no_facts(tmp_path, monkeypatch):
    _no_go_environment(monkeypatch, tmp_path)
    root = _go_tree(tmp_path / "go-tree")
    assert is_go_tree(root) is True

    with pytest.raises(GoError) as inputs_error:
        go_inputs(root)
    assert "Go" in str(inputs_error.value) and "no working 'go'" in str(inputs_error.value)

    with pytest.raises(GoError) as extract_error:
        extract(root)
    assert "Go" in str(extract_error.value) and "no working 'go'" in str(extract_error.value)

    python_root = _python_tree(tmp_path / "py-tree")
    inputs, language = _inputs_for(str(python_root))
    assert language == "python"
    assert inputs.language == "python" and inputs.index.modules


def test_the_server_keeps_its_tools_and_prerequisites_do_not_require_go(tmp_path, monkeypatch):
    _no_go_environment(monkeypatch, tmp_path)
    server = build_server(prerequisite_problems=[])
    names = _listed_tools(server)
    for tool in ("propose_slices", "census_report", "first_look_report", "tla_check", "report_finding",
                 "read_skill"):
        assert tool in names
    assert server._tool_manager._tools["prerequisites"].fn() == {"ok": True, "problems": []}
    problems = check_prerequisites(python_version=(3, 12))
    assert not [p for p in problems if "go" in p.lower()], problems
    with pytest.raises(GoError):
        _inputs_for(str(_go_tree(tmp_path / "go-tree")))


def _listed_tools(server):
    from mcp.client import Client

    async def go():
        async with Client(server, mode="legacy") as c:
            return sorted(t.name for t in (await c.list_tools()).tools)

    return asyncio.run(go())


def test_a_socket_blocked_run_refuses_a_missing_solver_jar_and_serves_offline_tools(tmp_path):
    base = tmp_path / "offline"
    base.mkdir()
    spec, cfg = base / "Ledger.tla", base / "Ledger.cfg"
    spec.write_text(LEDGER_TLA)
    cfg.write_text(LEDGER_CFG)
    tree = base / "work"
    tree.mkdir()
    empty_tools = base / "tools-cache"
    script = textwrap.dedent(r'''
        import json, os, sys
        from pathlib import Path

        def _block_socket(event, args):
            if event.startswith("socket.") or event.startswith("urllib."):
                raise OSError(f"network is blocked for this run: {event}")

        sys.addaudithook(_block_socket)
        tools_dir = Path(sys.argv[1])
        spec = Path(sys.argv[2]); cfg = Path(sys.argv[3]); tree = Path(sys.argv[4])
        os.environ["DX_TOOLS_DIR"] = str(tools_dir)
        os.environ.pop("GH_TOKEN", None)
        os.environ.pop("GITHUB_TOKEN", None)

        import socket
        try:
            socket.socket()
        except OSError as exc:
            blocked = type(exc).__name__
        else:
            raise SystemExit("the socket block did not hold")

        from deixon_engine.errors import BackendUnavailable
        from deixon_engine.mcp.server import build_server
        from deixon_engine.refine.begin import note_stateless
        from deixon_engine.tools import fetch

        outcome = {"blocked": blocked}
        try:
            fetch.resolve_jar("tla2tools.jar")
        except BackendUnavailable as exc:
            outcome["resolver"] = type(exc).__name__
            outcome["resolver_reason"] = str(exc)
        else:
            outcome["resolver"] = None

        note_stateless(str(tree), "constrained offline check")
        tools = build_server(prerequisite_problems=[])._tool_manager._tools
        outcome["tools"] = sorted(tools)
        outcome["tla_check"] = tools["tla_check"].fn(module=str(spec), cfg=str(cfg))
        outcome["skills"] = [s["name"] for s in tools["read_skill"].fn()["skills"]]
        rec = tools["report_finding"].fn(root=str(tree), title="queued offline",
                                         status="model-level finding", subject="Ledger.Hold",
                                         property="Balanced", catalogue="data-consistency")
        outcome["recorded"] = rec["status"]
        outcome["open"] = tools["open_questions"].fn(root=str(tree))
        print(json.dumps(outcome))
    ''')
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(ENGINE_PARENT)
    proc = subprocess.run([sys.executable, "-B", "-c", script, str(empty_tools), str(spec), str(cfg),
                           str(tree)], capture_output=True, text=True, env=env, timeout=180)
    assert proc.returncode == 0, (
        f"the socket-blocked child failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout[-2000:]}\n"
        f"STDERR:\n{proc.stderr[-3000:]}")
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["blocked"] == "OSError"
    assert out["resolver"] == "BackendUnavailable"
    assert "tla2tools.jar is missing" in out["resolver_reason"]
    assert "cannot download" in out["resolver_reason"]
    assert out["tla_check"]["refused"] == "BackendUnavailable"
    assert "tla2tools.jar is missing" in out["tla_check"]["reason"]
    assert "cannot download" in out["tla_check"]["reason"]
    for tool in ("tla_check", "report_finding", "open_questions", "read_skill"):
        assert tool in out["tools"]
    assert "start" in out["skills"]
    assert out["recorded"] == "model-level finding"
    assert out["open"] == {"open": [], "next": "none open; re-run refine_done"}
    leftovers = [p for p in empty_tools.rglob("*") if p.is_file()] if empty_tools.exists() else []
    assert leftovers == []


# ------------------------------------------------------------------ break-verification: mutation rows and replay

MUTATIONS = {
    "go-toolchain-absent-treated-as-no-facts": (
        "index/go.py",
        "    tool = helper(helper_bin)\n"
        "    if not tool.exists():\n"
        "        raise GoError(f\"the Go extractor is not built: {tool} is missing\")\n"
        "    binary = _toolchain()\n"
        "    rkey = go_cache.raw_key(root, tool, binary)\n"
        "    return go_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root, tool),\n"
        "                                  build=inputs_from_raw)\n",
        "    try:\n"
        "        tool = helper(helper_bin)\n"
        "        if not tool.exists():\n"
        "            raise GoError(f\"the Go extractor is not built: {tool} is missing\")\n"
        "        binary = _toolchain()\n"
        "    except GoError:\n"
        "        return inputs_from_raw({\"dxfacts_raw\": 2, \"language\": \"go\", \"files\": [], \"classes\": [],\n"
        "                                \"vars\": [], \"contracts\": [], \"functions\": [], \"starts\": [],\n"
        "                                \"typed_args\": [], \"imports\": {},\n"
        "                                \"calls\": {\"resolved\": 0, \"external\": 0, \"unresolved\": 0},\n"
        "                                \"guards\": {}, \"defs\": {}, \"params\": {}, \"args\": {}, \"returns\": {},\n"
        "                                \"channels\": {\"allocs\": [], \"ops\": []}}, root)\n"
        "    rkey = go_cache.raw_key(root, tool, binary)\n"
        "    return go_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root, tool),\n"
        "                                  build=inputs_from_raw)\n",
        "test_a_go_tree_without_a_toolchain_refuses_instead_of_returning_no_facts",
    ),
    "network-absent-treated-as-downloaded": (
        "tools/fetch.py",
        "        raise BackendUnavailable(f\"cannot download {url}: {exc}{hint}\")\n",
        "        return dest\n",
        "test_a_socket_blocked_run_refuses_a_missing_solver_jar_and_serves_offline_tools",
    ),
}


def test_mutations_are_one_row_per_absence_with_unique_anchors():
    assert set(MUTATIONS) == {"go-toolchain-absent-treated-as-no-facts",
                              "network-absent-treated-as-downloaded"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(selection: str, mutant: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not {mutant}"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", selection, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    errors = [ln.strip() for ln in lines
              if ln.startswith("E ") and ("Error" in ln or "assert " in ln or "DID NOT RAISE" in ln)]
    if errors:
        return errors[-1]
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

"""Gaps plan step 0: the MCP server over real stdio (the hop no test covered).

A real SDK client session against ``python -m deixon_engine.mcp``: initialize,
tools/list (a known tool with a usable schema), tools/call on a fast read-only
tool, and a clean error for an unknown tool. Plus the startup gate in-process:
with prerequisite problems the checking tools are withheld and the
always-available ones stay.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
FIX = ROOT / "tests" / "fixtures" / "shop"

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")

#: The hermetic run pool, same numbers as ``tests/test_mcp_tool_contract.py::POOL_ENV`` (see its
#: comment for the why): every server child admits against a fixture-local pool, so a host below
#: the product's 17,860 MiB floor answers ``VolumeTooFull`` here no more than it does there.
POOL_ENV = {
    "DX_POOL_SLOTS": "6",
    "DX_RUN_TMP_MB": "256",
    "DX_RUN_TMP_ENTRIES": "200000",
    "DX_RUN_TMP_TICK": "5",
    "DX_TMP_RATE_MBPS": "8",
    "DX_KEPT_MB": "320",
    "DX_HOST_RESERVE_MB": "1",
    "DX_TMP_POOL_GB": "2",
    "DX_POOL_WAIT": "0",
}


def _pool_env(home: Path) -> dict[str, str]:
    """The hermetic pool rooted at ``home``: its pool, ledger and locks, nothing of the host's."""
    return {"DX_HOME": str(home), "DEIXON_RUN_POOL": str(home / "tmp"), **POOL_ENV}


def _default_src() -> Path:
    """The engine source used unless a caller names another: the replay subprocess sets its mutant here."""
    return Path(os.environ.get("DX_MCP_STDIO_SRC", str(ROOT / "src")))


def _session(src: Path | None = None, *, home: Path):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    src = Path(src) if src is not None else _default_src()
    params = StdioServerParameters(command=sys.executable, args=["-m", "deixon_engine.mcp"],
                                   env={**os.environ, "PYTHONPATH": str(src or ROOT / "src"),
                                        "DX_MEM_LIMIT_MB": "0", **_pool_env(home)},
                                   cwd=str(ROOT))
    return stdio_client(params), ClientSession


def _run(coro):
    return asyncio.run(coro)


async def _list_and_call(root, home: Path):
    make_client, ClientSession = _session(home=home)
    async with make_client as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = await s.list_tools()
            names = {t.name: t for t in tools.tools}
            out = await s.call_tool("clone_boundary_report", {"root": str(root)})
            return names, out


def test_stdio_lists_tools_with_schemas_and_calls_one(tmp_path):
    import shutil

    from deixon_engine.refine.begin import note_stateless
    work = tmp_path / "shop"
    shutil.copytree(FIX, work)
    note_stateless(str(work), "stdio smoke test runs outside a run")
    names, out = _run(_list_and_call(work, tmp_path / "pool-home"))
    assert "clone_boundary_report" in names and "generate_skeleton" in names
    schema = names["clone_boundary_report"].input_schema
    assert "root" in schema.get("properties", {})
    assert not out.is_error
    assert "unparsed_files" in out.content[0].text


async def _unknown_tool(home: Path):
    make_client, ClientSession = _session(home=home)
    async with make_client as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            try:
                out = await s.call_tool("no_such_tool_xyz", {})
            except Exception as exc:  # McpError: clean protocol error, no traceback
                return f"{type(exc).__name__}: {exc}"
            return out


def test_stdio_unknown_tool_is_a_clean_error(tmp_path):
    out = _run(_unknown_tool(tmp_path / "pool-home"))
    text = out if isinstance(out, str) else (out.content[0].text if out.content else "")
    assert "Traceback" not in text
    assert "no_such_tool_xyz" in text or "Unknown tool" in text or "unknown" in text.lower()


def _refusal_tree(path: Path) -> Path:
    """A tree whose configured registry is missing: ``dependants`` refuses it through its floor."""
    from deixon_engine.refine.begin import note_stateless
    root = path / "tree"
    root.mkdir(parents=True)
    (root / "app.py").write_text("def f():\n    return 1\n")
    (root / ".deixon").mkdir()
    (root / ".deixon" / "policy.yaml").write_text("registry: /no/such/registry\n")
    note_stateless(str(root), "stdio refusal test calls one tool outside a run")
    return root


async def _call_once(src: Path, tool: str, arguments: dict, home: Path):
    make_client, ClientSession = _session(src, home=home)
    async with make_client as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            return await s.call_tool(tool, arguments)


def _probe_refusal_is_a_body(src: Path, tmp_path: Path) -> None:
    """The named test's assertion: a refusal is the JSON body the caller branches on, not a transport error."""
    root = _refusal_tree(tmp_path)
    out = _run(_call_once(src, "dependants", {"root": str(root), "provider": "p"},
                           tmp_path / "pool-home"))
    text = "".join(getattr(block, "text", "") for block in (out.content or []))
    assert not out.is_error, f"the refusal reached the caller as a protocol error: {text}"
    assert "Traceback (most recent call last)" not in text, f"a traceback reached the caller: {text}"
    body = json.loads(text)
    assert body.get("refused") == "RegistryFormatRefused", f"the refusal body is not its typed refusal: {body}"
    assert "no registry" in str(body.get("reason", "")), body


def test_a_refusal_reaches_the_caller_as_a_body_over_stdio(tmp_path):
    """One refusal class over a real stdio session: the JSON-RPC result is the refusal body, with no
    transport error and no traceback. Dropping the server's refusal floor turns it into an execution error."""
    _probe_refusal_is_a_body(_default_src(), tmp_path / "healthy")


async def _both_eras(home: Path):
    from mcp.client.session import HANDSHAKE_PROTOCOL_VERSIONS
    make_legacy, ClientSession = _session(home=home)
    async with make_legacy as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            legacy = (s.protocol_version, {t.name for t in (await s.list_tools()).tools})
    make_modern, _ = _session(home=home)
    async with make_modern as (read, write):
        async with ClientSession(read, write) as s:
            disc = await s.discover()
            modern = (s.protocol_version, disc.instructions or "",
                      {t.name for t in (await s.list_tools()).tools})
    return HANDSHAKE_PROTOCOL_VERSIONS, legacy, modern


def test_stdio_speaks_both_protocol_eras(tmp_path):
    handshake, legacy, modern = _run(_both_eras(tmp_path / "pool-home"))
    assert legacy[0] in handshake and legacy[0] != "2026-07-28", legacy[0]
    assert {"clone_boundary_report", "generate_skeleton"} <= legacy[1]
    assert modern[0] == "2026-07-28", modern[0]
    assert modern[1], "server/discover answered without skills instructions"
    assert {"clone_boundary_report", "generate_skeleton"} <= modern[2]


def test_missing_backends_withhold_checking_tools():
    from deixon_engine.mcp.server import ALWAYS_AVAILABLE_TOOLS, build_server
    full = set(build_server(prerequisite_problems=[])._tool_manager._tools)
    gated = set(build_server(prerequisite_problems=["Java 17 or later is required"])._tool_manager._tools)
    assert gated < full and gated <= ALWAYS_AVAILABLE_TOOLS | {"prerequisites"}
    assert "clone_boundary_report" not in gated and "open_questions" in gated


def _probe_refusal_names_its_class(src: Path, tmp_path: Path) -> None:
    """The named test's assertion: refusals over the protocol name their own class, never a traceback."""
    import shutil

    from deixon_engine.refine.begin import note_stateless
    work = tmp_path / "refuse"
    shutil.copytree(FIX, work)
    note_stateless(str(work), "stdio refusal test runs outside a run")
    out = _run(_call_once(src, "read_skill", {"name": "no-such-skill"}, tmp_path / "pool-home"))
    assert not out.is_error
    body = json.loads(out.content[0].text)
    assert body["refused"] == "UnknownSkill" and "no skill named" in body["reason"], body
    state = work / ".deixon" / "stateless.json"
    state.unlink()
    state.symlink_to(work / "no-such-dir" / "target")
    out = _run(_call_once(src, "note_stateless", {"root": str(work), "reason": "refusal probe"},
                           tmp_path / "pool-home"))
    assert not out.is_error
    body = json.loads(out.content[0].text)
    assert body["refused"] == "OperationRefused" and "note_stateless" in body["reason"], body


def test_stdio_refusal_names_the_refusal_class(tmp_path):
    """A refusal through the protocol is the caller's body naming its own class, never a traceback."""
    _probe_refusal_names_its_class(_default_src(), tmp_path / "healthy")


async def _call_many(src: Path, calls: list[tuple[str, dict]], home: Path):
    make_client, ClientSession = _session(src, home=home)
    async with make_client as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            out = []
            for tool, arguments in calls:
                out.append(await s.call_tool(tool, arguments))
            return out


def _probe_schema_type_check_refuses_wrong_types(src: Path, tmp_path: Path) -> None:
    """The named test's assertion: a wrong-typed parameter is refused by the tool's schema over the protocol."""
    root = tmp_path / "tree"
    root.mkdir(parents=True, exist_ok=True)
    cases = (
        ("report_finding", {"root": str(root), "mode": "code", "unit": 1e9, "basis": "read"},
         "unit", "dictionary"),
        ("collect_issue_bundle", {"root": str(root), "tool": "tla_check", "error": "x", "spec_paths": True},
         "spec_paths", "list"),
        ("lazy_check", {"base_root": str(root), "head_root": str(root), "budget": {}}, "budget", "integer"),
    )
    outs = _run(_call_many(src, [(tool, args) for tool, args, _, _ in cases], tmp_path / "pool-home"))
    for (tool, _, field_name, kind), out in zip(cases, outs):
        text = "".join(getattr(block, "text", "") for block in (out.content or []))
        assert out.is_error, f"{tool} accepted a wrong-typed {field_name}: {text}"
        assert "validation error" in text and field_name in text and kind in text, \
            f"{tool}'s wrong-typed {field_name} did not fail the schema check: {text}"


def test_stdio_schema_type_check_refuses_wrong_type_parameters(tmp_path):
    """One call per wrong-type parameter reaches the caller as the schema's protocol error, not a read."""
    _probe_schema_type_check_refuses_wrong_types(_default_src(), tmp_path / "healthy")


# ------------------------------------------------------------------- rule 12: mutation rows and replay

#: name -> (file relative to deixon_engine, old anchor, replacement, named probe test). The first row drops
#: the refusal floor the server installs at its tool registrar, so a refusal leaves as a protocol error;
#: the second replaces the refusal class mapper entry, so every refusal body is named ``Refusal``; the
#: third drops the strict int type from ``lazy_check``'s budget so a wrong-typed value is read.
MUTATIONS = {
    "refusal-not-mapped-to-protocol-error": (
        "mcp/server.py",
        "    server.tool = _refusing_tools(server.tool)\n",
        "    pass   # mutation: the refusal floor is not installed, so a refusal leaves as a protocol error\n",
        "test_a_refusal_reaches_the_caller_as_a_body_over_stdio",
    ),
    "refusal-class-mapper-entry-removed": (
        "mcp/server.py",
        '    out = {"refused": type(exc).__name__, "reason": str(exc)}\n',
        '    out = {"refused": "Refusal", "reason": str(exc)}  # mutation: the refusal class mapper entry is removed\n',
        "test_stdio_refusal_names_the_refusal_class",
    ),
    "schema-type-check-dropped": (
        "mcp/server.py",
        "    def lazy_check(base_root: str, head_root: str, budget: StrictInt = 3, proposal: str | None = None) -> dict:\n",
        "    def lazy_check(base_root: str, head_root: str, budget = 3, proposal: str | None = None) -> dict:  "
        "# mutation: the schema type check is dropped, so a wrong-typed budget is read\n",
        "test_stdio_schema_type_check_refuses_wrong_type_parameters",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {
        "refusal-not-mapped-to-protocol-error",
        "refusal-class-mapper-entry-removed",
        "schema-type-check-dropped",
    }
    assert len(MUTATIONS) == 3
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    env["DX_MCP_STDIO_SRC"] = str(mutant)

    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

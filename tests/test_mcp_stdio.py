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
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "shop"

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")


def _session(src: Path | None = None):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "deixon_engine.mcp"],
                                   env={**os.environ, "PYTHONPATH": str(src or ROOT / "src"),
                                        "DX_MEM_LIMIT_MB": "0"},
                                   cwd=str(ROOT))
    return stdio_client(params), ClientSession


def _run(coro):
    return asyncio.run(coro)


async def _list_and_call(root):
    make_client, ClientSession = _session()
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
    names, out = _run(_list_and_call(work))
    assert "clone_boundary_report" in names and "generate_skeleton" in names
    schema = names["clone_boundary_report"].input_schema
    assert "root" in schema.get("properties", {})
    assert not out.is_error
    assert "unparsed_files" in out.content[0].text


async def _unknown_tool():
    make_client, ClientSession = _session()
    async with make_client as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            try:
                out = await s.call_tool("no_such_tool_xyz", {})
            except Exception as exc:  # McpError: clean protocol error, no traceback
                return f"{type(exc).__name__}: {exc}"
            return out


def test_stdio_unknown_tool_is_a_clean_error():
    out = _run(_unknown_tool())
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


async def _call_once(src: Path, tool: str, arguments: dict):
    make_client, ClientSession = _session(src)
    async with make_client as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            return await s.call_tool(tool, arguments)


def _probe_refusal_is_a_body(src: Path, tmp_path: Path) -> None:
    """The named test's assertion: a refusal is the JSON body the caller branches on, not a transport error."""
    root = _refusal_tree(tmp_path)
    out = _run(_call_once(src, "dependants", {"root": str(root), "provider": "p"}))
    text = "".join(getattr(block, "text", "") for block in (out.content or []))
    assert not out.is_error, f"the refusal reached the caller as a protocol error: {text}"
    assert "Traceback (most recent call last)" not in text, f"a traceback reached the caller: {text}"
    body = json.loads(text)
    assert body.get("refused") == "RegistryFormatRefused", f"the refusal body is not its typed refusal: {body}"
    assert "no registry" in str(body.get("reason", "")), body


def test_a_refusal_reaches_the_caller_as_a_body_over_stdio(tmp_path):
    """One refusal class over a real stdio session: the JSON-RPC result is the refusal body, with no
    transport error and no traceback. Dropping the server's refusal floor turns it into an execution error."""
    _probe_refusal_is_a_body(ROOT / "src", tmp_path / "healthy")


# -- break-verification: each row patches a copy of src and the named test's probe must fail ------------

#: name -> the patch, the file it patches and the test it breaks. The row drops the refusal floor the server
#: installs at its tool registrar; a refusal raised by a handler then leaves as a protocol error instead of
#: the ``{"refused": ...}`` body a caller can branch on.
MUTATIONS = {
    "refusal-not-mapped-to-protocol-error": {
        "file": "deixon_engine/mcp/server.py",
        "old": "    server.tool = _refusing_tools(server.tool)\n",
        "new": "    pass   # mutation: the refusal floor is not installed, so a refusal leaves as a protocol "
               "error\n",
        "test": "test_a_refusal_reaches_the_caller_as_a_body_over_stdio",
    },
}


def _overlay(tmp_path: Path, row: dict) -> Path:
    """A copy of ``src`` of symlinks with the row's file rewritten: the real package, one patched module."""
    source = ROOT / "src"
    dst = tmp_path / "src"
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(path)
    path = dst / row["file"]
    text = (source / row["file"]).read_text(encoding="utf-8")
    assert text.count(row["old"]) == 1, f"{row['test']}: the row patches text that is not there exactly once"
    path.unlink()
    path.write_text(text.replace(row["old"], row["new"]), encoding="utf-8")
    return dst


def test_every_mutation_row_bites(tmp_path):
    """Each row's named probe passes on the shipped src and fails with AssertionError on the patched copy."""
    for name, row in MUTATIONS.items():
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        _probe_refusal_is_a_body(ROOT / "src", tmp_path / name / "healthy")
        overlay = _overlay(tmp_path / name, row)
        with pytest.raises(AssertionError):
            _probe_refusal_is_a_body(overlay, tmp_path / name / "mutant")


async def _both_eras():
    from mcp.client.session import HANDSHAKE_PROTOCOL_VERSIONS
    make_legacy, ClientSession = _session()
    async with make_legacy as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            legacy = (s.protocol_version, {t.name for t in (await s.list_tools()).tools})
    make_modern, _ = _session()
    async with make_modern as (read, write):
        async with ClientSession(read, write) as s:
            disc = await s.discover()
            modern = (s.protocol_version, disc.instructions or "",
                      {t.name for t in (await s.list_tools()).tools})
    return HANDSHAKE_PROTOCOL_VERSIONS, legacy, modern


def test_stdio_speaks_both_protocol_eras():
    handshake, legacy, modern = _run(_both_eras())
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

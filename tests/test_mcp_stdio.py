"""Gaps plan step 0: the MCP server over real stdio (the hop no test covered).

A real SDK client session against ``python -m deixon_engine.mcp``: initialize,
tools/list (a known tool with a usable schema), tools/call on a fast read-only
tool, and a clean error for an unknown tool. Plus the startup gate in-process:
with prerequisite problems the checking tools are withheld and the
always-available ones stay.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "shop"

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")


def _session():
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "deixon_engine.mcp"],
                                   env={**os.environ, "PYTHONPATH": str(ROOT / "src"),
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

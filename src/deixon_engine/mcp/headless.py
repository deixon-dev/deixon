"""Import-only stdio client for headless callers.

The git hook (and later headless CI) reaches engine tools through the protocol: this module
spawns ``python -m deixon_engine.mcp`` and performs one ``tools/call``. It has no command line
of its own — import ``call_tool``. Timeouts kill the server; tools that need the person refuse,
and the refusal is the result (answers never come from here). No memguard of its own: the engine
runs in the server subprocess, which guards itself; this side only ferries bytes.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path


class HeadlessError(Exception):
    """The headless call itself failed (transport, unparsable result, unknown tool)."""


class HeadlessTimeout(HeadlessError):
    """The server did not answer in time (killed)."""


def _params(python: str | None):
    from mcp.client.stdio import StdioServerParameters
    src = Path(__file__).resolve().parents[2]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return StdioServerParameters(command=python or sys.executable,
                                 args=["-m", "deixon_engine.mcp"], env=env)


async def _call(tool: str, args: dict, timeout: float, python: str | None) -> dict:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import stdio_client
    try:
        async with asyncio.timeout(timeout):
            async with stdio_client(_params(python)) as (read, write):
                async with ClientSession(read, write) as s:
                    await s.initialize()
                    out = await s.call_tool(tool, args)
    except TimeoutError as exc:
        raise HeadlessTimeout(f"{tool} did not answer in {timeout:g}s") from exc
    except HeadlessError:
        raise
    except Exception as exc:  # McpError (unknown tool), spawn and transport failures
        raise HeadlessError(f"{tool} failed over stdio: {type(exc).__name__}: {exc}") from exc
    try:
        text = out.content[0].text
    except (AttributeError, IndexError, TypeError) as exc:
        raise HeadlessError(f"{tool} returned no text content") from exc
    try:
        res = json.loads(text)
    except ValueError as exc:
        raise HeadlessError(f"{tool} returned non-JSON: {text[:200]!r}") from exc
    if not isinstance(res, dict):
        raise HeadlessError(f"{tool} returned non-object JSON")
    return res


def call_tool(tool: str, args: dict, timeout: float = 300, python: str | None = None) -> dict:
    """Call one MCP tool on a spawned server; the parsed result dict.

    ``timeout`` covers spawn, initialize, and the call. Transport failures, unknown tools,
    and unparsable results raise :class:`HeadlessError` (timeouts :class:`HeadlessTimeout`);
    a tool's own refusal dict is returned as-is.
    """
    return asyncio.run(_call(tool, args, timeout, python))

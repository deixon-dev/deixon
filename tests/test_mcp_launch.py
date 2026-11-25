"""Gaps plan step 4: first run through the real launcher.

Starts the server via ``tools/deixon-mcp.sh`` (the cross-platform entry
point MCP clients use) and speaks stdio to it: initialize works and the
``prerequisites`` tool reports the machine's Java/Python state. Missing
backends withhold checking tools (covered in-process in test_mcp_stdio:
install locations cannot be hidden portably for a live missing-Java run).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = [
    pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners"),
    pytest.mark.skipif(shutil.which("java") is None or sys.version_info[:2] < (3, 12),
                       reason="needs java and Python 3.12+"),
]


async def _prereqs_through_launcher():
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=str(ROOT / "tools" / "deixon-mcp.sh"), args=[],
                                   env={**os.environ, "DX_MEM_LIMIT_MB": "0"}, cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            return await s.call_tool("prerequisites", {})


def test_launcher_starts_the_server_and_reports_prerequisites():
    out = asyncio.run(_prereqs_through_launcher())
    assert not out.is_error
    body = json.loads(out.content[0].text)
    assert body.get("ok") is True and body.get("problems") == [], body

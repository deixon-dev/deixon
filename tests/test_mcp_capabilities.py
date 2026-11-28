"""One end-to-end proof per MCP capability type, over a real spawned server.

Tools (sync and async), prompts, resources, elicitation, plus a tripwire
asserting the server never emits a sampling request during a representative
session. Small by design: six tests, each one capability.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(os.environ.get("DX_SKIP_STDIO") == "1", reason="opt-out for constrained runners")


def _session(**callbacks):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "deixon_engine.mcp"],
                                   env={**os.environ, "PYTHONPATH": str(ROOT / "src"),
                                        "DX_MEM_LIMIT_MB": "0"},
                                   cwd=str(ROOT))
    return stdio_client(params), ClientSession, callbacks


def _run(coro):
    return asyncio.run(coro)


def test_tools_list_and_call(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "capability tests run outside a run")

    async def go():
        make_client, ClientSession, _ = _session()
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                names = {t.name: t for t in (await s.list_tools()).tools}
                assert "clone_boundary_report" in names and "root" in names[
                    "clone_boundary_report"].input_schema.get("properties", {})
                out = await s.call_tool("open_questions", {"root": str(tmp_path)})
                assert not out.is_error
                return json.loads(out.content[0].text)
    assert _run(go()) == {"open": []}


def test_async_tool_completes(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.repro import FindingLog
    note_stateless(str(tmp_path), "capability tests run outside a run")
    idx = FindingLog(tmp_path).report(title="maybe", status="model-level finding", subject="S",
                                      property="P", catalogue="data-consistency")["index"]

    async def go():
        make_client, ClientSession, _ = _session()
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                out = await s.call_tool("withdraw_finding", {"root": str(tmp_path),
                                                              "finding": str(idx),
                                                              "reason": "retracted"})
                assert not out.is_error
                return json.loads(out.content[0].text)
    assert _run(go())["withdrawn"]["withdraws"] == idx


def test_prompts_list_and_get():
    from test_mcp_skills import SHIPPED
    from deixon_engine.mcp.skills import skill_text

    async def go():
        make_client, ClientSession, _ = _session()
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                names = [p.name for p in (await s.list_prompts()).prompts]
                got = (await s.get_prompt("skill-review-diff", {})).messages[0].content.text
                return names, got
    names, got = _run(go())
    assert sorted(n for n in names if n.startswith("skill-")) == [f"skill-{n}" for n in SHIPPED]
    assert got == skill_text("review-diff")


def test_resources_list_and_read():
    from test_mcp_skills import SHIPPED, SKILLS_DIR

    async def go():
        make_client, ClientSession, _ = _session()
        async with make_client as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                listed = {str(r.uri): r for r in (await s.list_resources()).resources}
                text = (await s.read_resource("skill://deixon/first-look")).contents[0].text
                return listed, text
    listed, text = _run(go())
    assert sorted(u for u in listed if u.startswith("skill://deixon/")) == [
        f"skill://deixon/{n}" for n in SHIPPED]
    assert listed["skill://deixon/first-look"].mime_type == "text/markdown"
    assert text == (SKILLS_DIR / "first-look.md").read_text()


def test_elicitation_round_trip(tmp_path):
    import mcp.types as mt
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.refine.questions import QuestionLog
    note_stateless(str(tmp_path), "capability tests run outside a run")
    seen = []

    async def person(ctx, params):
        seen.append(params.message)
        return mt.ElicitResult(action="accept", content={"answer": "yes, shared"})

    async def go():
        make_client, ClientSession, _ = _session()
        async with make_client as (read, write):
            async with ClientSession(read, write, elicitation_callback=person) as s:
                await s.initialize()
                out = await s.call_tool("ask_user", {"root": str(tmp_path), "kind": "custom",
                                                     "question": "Is the pool shared?",
                                                     "requirement_ids": ["R1"]})
                assert not out.is_error
                return json.loads(out.content[0].text)
    out = _run(go())
    assert out["status"] == "answered" and out["answer"] == "yes, shared", out
    assert seen and "Is the pool shared?" in seen[0]
    assert QuestionLog(tmp_path).questions()[out["id"]].status == "answered"


def test_server_never_requests_sampling(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "capability tests run outside a run")
    sampled = []

    async def tripwire(ctx, params):
        sampled.append(params)
        raise RuntimeError("server requested sampling")

    async def go():
        make_client, ClientSession, _ = _session()
        async with make_client as (read, write):
            async with ClientSession(read, write, sampling_callback=tripwire) as s:
                await s.initialize()
                await s.list_tools()
                await s.call_tool("open_questions", {"root": str(tmp_path)})
                await s.list_prompts()
                await s.list_resources()
    _run(go())
    assert sampled == []

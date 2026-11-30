"""The MCP server serves the agent skills: instructions, a resource and a
prompt per skill, and the read_skill tool, all from the wheel's skills folder."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from mcp.client import Client

from deixon_engine.refine.begin import ROUTES, route_for
from deixon_engine.mcp.server import build_server
from deixon_engine.mcp.skills import INSTRUCTIONS, SKILLS_DIR, UnknownSkill, skill_names, skill_text

SHIPPED = sorted(p.stem for p in (Path(__file__).resolve().parents[1] / "src/deixon_engine/skills").glob("*.md"))


def _with_client(fn):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return await fn(c)
    return asyncio.run(go())


def test_every_shipped_skill_is_served_and_nothing_else():
    assert skill_names() == SHIPPED and len(SHIPPED) >= 9
    assert SKILLS_DIR.name == "skills"


def test_the_server_sends_instructions_naming_the_first_skill_and_the_plain_words_rule():
    instr = _with_client(lambda c: _async(c.instructions))
    assert instr == INSTRUCTIONS
    assert "read_skill" in instr and "'start'" in instr and "never heard of formal specs" in instr
    assert "never from the wheel's folder directly" in instr
    for name in ("first-look", "model-slice", "review-diff", "change-guard", "refine-requirements"):
        assert f"'{name}'" in instr and name in SHIPPED


async def _async(x):
    return x


def test_each_skill_is_a_markdown_resource_with_the_files_text():
    async def go(c):
        listed = {str(r.uri): r for r in (await c.list_resources()).resources}
        texts = {n: (await c.read_resource(f"skill://deixon/{n}")).contents[0] for n in SHIPPED}
        return listed, texts
    listed, texts = _with_client(go)
    assert sorted(u for u in listed if u.startswith("skill://deixon/")) == [f"skill://deixon/{n}" for n in SHIPPED]
    for n in SHIPPED:
        assert listed[f"skill://deixon/{n}"].mime_type == "text/markdown"
        assert texts[n].text == (SKILLS_DIR / f"{n}.md").read_text()


def test_each_skill_is_a_prompt_with_the_files_text():
    async def go(c):
        names = [p.name for p in (await c.list_prompts()).prompts]
        got = (await c.get_prompt("skill-review-diff")).messages[0].content.text
        return names, got
    names, got = _with_client(go)
    assert sorted(n for n in names if n.startswith("skill-")) == [f"skill-{n}" for n in SHIPPED]
    assert got == skill_text("review-diff")


def test_read_skill_lists_then_reads_and_refuses_an_unknown_name():
    async def go(c):
        listed = json.loads((await c.call_tool("read_skill", {})).content[0].text)
        one = json.loads((await c.call_tool("read_skill", {"name": "start"})).content[0].text)
        bad = json.loads((await c.call_tool("read_skill", {"name": "../GOVERNANCE"})).content[0].text)
        return listed, one, bad
    listed, one, bad = _with_client(go)
    assert [s["name"] for s in listed["skills"]] == SHIPPED
    assert next(s for s in listed["skills"] if s["name"] == "start")["title"] == "starting a deixon run"
    assert one["text"] == skill_text("start") and one["uri"] == "skill://deixon/start"
    assert bad["refused"] == "UnknownSkill" and "start" in bad["reason"]


def test_read_skill_reports_a_content_hash_per_skill():
    import hashlib

    async def go(c):
        listed = json.loads((await c.call_tool("read_skill", {})).content[0].text)
        one = json.loads((await c.call_tool("read_skill", {"name": "start"})).content[0].text)
        return listed, one
    listed, one = _with_client(go)
    for s in listed["skills"]:
        assert s["sha256"] == hashlib.sha256(skill_text(s["name"]).encode()).hexdigest()
    assert one["sha256"] == hashlib.sha256(skill_text("start").encode()).hexdigest()


def test_an_unknown_or_path_like_name_is_refused():
    for name in ("nope", "../GOVERNANCE", "../skills/start", "skills/start", "start.md", ""):   # ../skills/start exists
        with pytest.raises(UnknownSkill):
            skill_text(name)


def test_begin_runs_routes_point_at_a_served_skill():
    for goal in ROUTES:
        r = route_for(goal)
        assert r["skill"] in SHIPPED
        assert r["skill_uri"] == f"skill://deixon/{r['skill']}"
        assert r["read_first"] == f'read_skill("{r["skill"]}")'


def test_read_skill_stays_when_checkers_are_missing():
    gated = build_server(prerequisite_problems=["Java 17 or later is required"])._tool_manager._tools
    assert "read_skill" in gated and "clone_boundary_report" not in gated

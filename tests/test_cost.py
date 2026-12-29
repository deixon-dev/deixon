"""Per-run cost reporting: the additive ``cost`` block and the counters behind it.

``wall_seconds`` comes from the tool's own progress tracker (a silent tracker still times);
judge tokens from the judge log; peak RSS and its ceiling from memguard; context bytes from
the skill-serving points. The long tools append the block; no existing field moves.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from deixon_engine import cost, memguard, progress
from deixon_engine.judge import _RECORD_REQUIRED
from deixon_engine.layout import state_path
from deixon_engine.mcp.server import build_server
from deixon_engine.mcp.skills import (
    INSTRUCTIONS,
    note_served,
    reset_served,
    served_bytes,
    skill_list,
    skill_text,
)
from deixon_engine.refine.begin import note_stateless

COST_KEYS = {"wall_seconds", "judge", "peak_rss_mb", "peak_rss_limit_mb", "context_bytes_served"}
JUDGE_KEYS = {"calls", "tokens_in", "tokens_out", "cost_usd"}


def _clock_maker():
    now = [100.0]

    def clock():
        return now[0]

    def advance(seconds):
        now[0] += seconds

    return clock, advance


def test_wall_seconds_is_none_outside_a_tracked_call():
    assert progress.current_tracker.get() is None
    assert cost.wall_seconds() is None


def test_wall_seconds_reads_the_bound_tracker():
    clock, advance = _clock_maker()
    with progress.track("t", [("a", 10.0)], clock=clock):
        advance(3.125)
        assert cost.wall_seconds() == 3.12
    assert cost.wall_seconds() is None


def test_a_silent_tracker_still_times_but_emits_nothing():
    events = []
    clock, advance = _clock_maker()
    with progress.track("t", [("a", 0.5)], clock=clock, sink=events.append):
        advance(0.4)
        assert cost.wall_seconds() == 0.4
    assert events == []


def test_cost_block_golden_shape_without_a_root():
    out = cost.summary()
    assert set(out) == COST_KEYS
    assert out["wall_seconds"] is None
    assert out["judge"] is None
    assert isinstance(out["peak_rss_mb"], float) and out["peak_rss_mb"] > 0
    assert isinstance(out["peak_rss_limit_mb"], int)
    assert isinstance(out["context_bytes_served"], int)


def test_cost_block_with_a_root_carries_the_judge_spend_shape(tmp_path):
    out = cost.summary(tmp_path)
    assert set(out) == COST_KEYS
    assert out["judge"] == {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": None}


def _judge_record(tokens_in, tokens_out):
    rec = {k: "" for k in _RECORD_REQUIRED}
    rec.update({"usage": {"tokens_in": tokens_in, "tokens_out": tokens_out},
                "cost_usd": None, "budget_tokens": 1, "attempts": 1, "skipped": [],
                "duration_s": 0.0, "provenance": {}, "input": {}, "schema": {}, "output": {}})
    return rec


def test_judge_tokens_flow_into_the_summary(tmp_path):
    p = state_path(tmp_path, "judge.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(_judge_record(100, 20)) + "\n" + json.dumps(_judge_record(50, 7)) + "\n")
    assert cost.summary(tmp_path)["judge"] == {"calls": 2, "tokens_in": 150, "tokens_out": 27,
                                              "cost_usd": None}


def test_peak_rss_and_limit_come_from_memguard(monkeypatch):
    monkeypatch.setattr(memguard, "peak_rss_mb", lambda: 512.25)
    monkeypatch.setattr(memguard, "limit_mb", lambda: 1024)
    out = cost.summary()
    assert out["peak_rss_mb"] == 512.2
    assert out["peak_rss_limit_mb"] == 1024


def test_peak_rss_reads_a_positive_number():
    assert memguard.peak_rss_mb() > 0


def test_served_bytes_counter():
    reset_served()
    assert served_bytes() == 0
    assert note_served(5) == 5
    assert note_served(-3) == 5
    assert served_bytes() == 5
    reset_served()


def test_skill_serving_counts_bytes_end_to_end():
    async def go(c):
        resource = (await c.read_resource("skill://deixon/start")).contents[0].text
        prompt = (await c.get_prompt("skill-start")).messages[0].content.text
        return resource, prompt

    reset_served()
    server = build_server(prerequisite_problems=[])
    instructions = len(INSTRUCTIONS.encode("utf-8"))
    assert served_bytes() == instructions
    resource, prompt = asyncio.run(_client_go(server, go))
    assert resource == prompt == skill_text("start")
    text_bytes = len(skill_text("start").encode("utf-8"))
    assert served_bytes() == instructions + 2 * text_bytes

    named = asyncio.run(server.call_tool("read_skill", {"name": "start"}))
    assert not named.is_error
    assert served_bytes() == instructions + 3 * text_bytes

    listed = asyncio.run(server.call_tool("read_skill", {}))
    assert not listed.is_error
    assert "skills" in json.loads(listed.content[0].text)
    list_bytes = len(json.dumps({"skills": skill_list()}).encode("utf-8"))
    assert served_bytes() == instructions + 3 * text_bytes + list_bytes
    reset_served()


async def _client_go(server, fn):
    from mcp.client import Client

    async with Client(server, mode="legacy") as c:
        return await fn(c)


def _tiny_tree(root: Path) -> str:
    (root / "app").mkdir(parents=True, exist_ok=True)
    (root / "app" / "mod.py").write_text("def add(a, b):\n    return a + b\n")
    note_stateless(str(root), "cost tests drive one call per tool")
    return str(root)


def _body(result):
    assert not result.is_error
    return json.loads(result.content[0].text)


def test_judge_status_carries_an_additive_cost_block(tmp_path):
    root = _tiny_tree(tmp_path)
    server = build_server(prerequisite_problems=[])
    out = _body(asyncio.run(server.call_tool("judge_status", {"root": root})))
    for key in ("chosen", "enabled", "backends", "effective_order", "decided_by",
                "available_backends", "backend_status", "spend", "note"):
        assert key in out
    assert set(out["cost"]) == COST_KEYS
    assert set(out["cost"]["judge"]) == JUDGE_KEYS
    assert out["cost"]["judge"] == out["spend"]
    assert out["cost"]["wall_seconds"] is None


def test_propose_slices_carries_an_additive_cost_block(tmp_path):
    root = _tiny_tree(tmp_path)
    server = build_server(prerequisite_problems=[])
    out = _body(asyncio.run(server.call_tool("propose_slices", {"root": root, "limit": 5})))
    assert "scored_proposals" in out and "saved" in out
    assert set(out["cost"]) == COST_KEYS
    assert set(out["cost"]["judge"]) == JUDGE_KEYS
    assert isinstance(out["cost"]["wall_seconds"], float) and out["cost"]["wall_seconds"] >= 0


def test_first_look_report_carries_an_additive_cost_block(tmp_path):
    root = _tiny_tree(tmp_path)
    server = build_server(prerequisite_problems=[])
    out = _body(asyncio.run(server.call_tool("first_look_report", {"root": root})))
    assert "sections" in out and "depth" in out
    assert set(out["cost"]) == COST_KEYS
    assert set(out["cost"]["judge"]) == JUDGE_KEYS
    assert isinstance(out["cost"]["wall_seconds"], float) and out["cost"]["wall_seconds"] >= 0

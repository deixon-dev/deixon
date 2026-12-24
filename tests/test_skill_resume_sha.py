"""Skill-sha resume staleness (dilution F6): the entry record pins the skill's bytes, and the
``begin_run`` returning reply reports the pin beside today's bytes with a re-read ``next`` on
mismatch. A pre-schema record nags exactly once (baselined on sight); a renamed skill reads as
stale, never a refusal."""

import asyncio
import json
import shutil
from pathlib import Path

import mcp.types as mt
from mcp.client import Client

from deixon_engine.mcp import skills as _skills
from deixon_engine.mcp.server import build_server
from deixon_engine.mcp.skills import skill_sha
from deixon_engine.refine.begin import record_entry


def _call(tool, args, *, elicit=None):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy",
                          elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _person(typed):
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": typed})
    return person


def _begin(tmp_path: Path) -> dict:
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("1"))
    assert out["status"] == "started", out
    return out


def _entry(tmp_path: Path) -> dict:
    return json.loads((tmp_path / ".deixon" / "entry.json").read_text())


def _write_entry(tmp_path: Path, rec: dict) -> None:
    (tmp_path / ".deixon" / "entry.json").write_text(json.dumps(rec, sort_keys=True) + "\n")


def test_record_entry_pins_the_skill_sha(tmp_path):
    rec = record_entry(str(tmp_path), "capability", "E2", "workflow")
    assert rec["skill_sha_at_start"] == skill_sha("workflow")
    assert _entry(tmp_path)["skill_sha_at_start"] == skill_sha("workflow")


def test_returning_reports_matching_shas_and_no_next(tmp_path):
    _begin(tmp_path)
    out = _call("begin_run", {"root": str(tmp_path)})
    assert out["status"] == "returning", out
    assert out["skill_sha_at_start"] == out["skill_sha_now"] == skill_sha("workflow")
    assert "next" not in out


def test_changed_skill_bytes_carry_both_shas_and_a_reread_next(tmp_path, monkeypatch):
    before = skill_sha("workflow")
    _begin(tmp_path)
    assert _entry(tmp_path)["skill_sha_at_start"] == before
    upgraded = tmp_path / "skills"
    shutil.copytree(_skills.SKILLS_DIR, upgraded)
    (upgraded / "workflow.md").write_text(
        (upgraded / "workflow.md").read_text() + "\n<!-- an upgrade's new paragraph -->\n")
    monkeypatch.setattr(_skills, "SKILLS_DIR", upgraded)
    out = _call("begin_run", {"root": str(tmp_path)})
    assert out["status"] == "returning", out
    assert out["skill_sha_at_start"] == before
    assert out["skill_sha_now"] == skill_sha("workflow") != before
    assert "re-read" in out["next"] and 'read_skill("workflow")' in out["next"]


def test_preschema_record_gets_one_reread_next(tmp_path):
    _begin(tmp_path)
    rec = _entry(tmp_path)
    del rec["skill_sha_at_start"]
    _write_entry(tmp_path, rec)
    first = _call("begin_run", {"root": str(tmp_path)})
    assert first["status"] == "returning", first
    assert first["skill_sha_at_start"] is None
    assert first["skill_sha_now"] == skill_sha("workflow")
    assert "re-read" in first["next"] and 'read_skill("workflow")' in first["next"]
    assert _entry(tmp_path)["skill_sha_at_start"] == skill_sha("workflow")
    second = _call("begin_run", {"root": str(tmp_path)})
    assert second["status"] == "returning", second
    assert "next" not in second
    assert second["skill_sha_at_start"] == second["skill_sha_now"] == skill_sha("workflow")


def test_renamed_skill_is_stale_never_a_refusal(tmp_path):
    _begin(tmp_path)
    rec = _entry(tmp_path)
    rec["skill"] = "gone-skill"
    _write_entry(tmp_path, rec)
    out = _call("begin_run", {"root": str(tmp_path)})
    assert out["status"] == "returning", out
    assert "refused" not in out and "reason" not in out
    assert out["skill_sha_at_start"] == rec["skill_sha_at_start"]
    assert out["skill_sha_now"] is None
    assert "re-read" in out["next"]


def test_no_entry_record_returns_todays_reply(tmp_path):
    _begin(tmp_path)
    (tmp_path / ".deixon" / "entry.json").unlink()
    out = _call("begin_run", {"root": str(tmp_path)})
    assert out["status"] == "returning", out
    assert "skill_sha_at_start" not in out and "skill_sha_now" not in out
    assert "next" not in out and "fresh=true" in out["hint"]


def test_malformed_entry_does_not_brick_the_returning_reply(tmp_path):
    _begin(tmp_path)
    (tmp_path / ".deixon" / "entry.json").write_text("not json\n")
    out = _call("begin_run", {"root": str(tmp_path)})
    assert out["status"] == "returning", out
    assert "skill_sha_at_start" not in out and "next" not in out

"""The bug-fix gate (fails-before/holds-after).

Fixture: tests/fixtures/workflow_scenarios/bugfix (report + buggy/fixed + golden specs-I).
Runs through the MCP tool (module check + static confirmation composed).
"""

import asyncio
import json
import shutil
from pathlib import Path

from mcp.client import Client

from deixon_engine.mcp.server import build_server

FIX = Path(__file__).parent / "fixtures" / "workflow_scenarios" / "bugfix"


def _call(tool, args):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _stage(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    for f in ("requirements.md", "report.md", "buggy.py", "fixed.py",
              "VaultIBuggy.tla", "VaultIBuggy.cfg",
              "VaultIFixed.tla", "VaultIFixed.cfg"):
        shutil.copy(FIX / f, tmp_path / f)
    note_stateless(str(tmp_path), "bugfix flow tests run outside a run")
    return tmp_path


def test_property_fails_on_golden_and_confirms_before_the_fix(tmp_path):
    run = _stage(tmp_path)
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "buggy",
                 "module": "VaultIBuggy.tla", "cfg": "VaultIBuggy.cfg"})
    assert out["fails"] is True
    assert out["counterexample"]
    assert out["confirmed"] == "confirmed"


def test_property_holds_after_the_fix(tmp_path):
    run = _stage(tmp_path)
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "fixed",
                 "module": "VaultIFixed.tla", "cfg": "VaultIFixed.cfg"})
    assert out["fails"] is False


def test_unconfirmed_counterexample_is_reported_uncertain(tmp_path):
    run = _stage(tmp_path)
    p = run / "VaultIBuggy.tla"
    t = p.read_text()
    assert "\\* @code buggy.Vault.bal" in t
    p.write_text(t.replace("    \\* @code buggy.Vault.bal\n", ""))
    out = _call("property_fails_on_golden",
                {"root": str(run), "bundle": "buggy",
                 "module": "VaultIBuggy.tla", "cfg": "VaultIBuggy.cfg"})
    assert out["fails"] is True
    assert out["confirmed"] == "uncertain"

"""Regen guards: snapshots, unmarked-delta refusal, person waivers."""

import asyncio
import hashlib
import json
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.elicitations import open_questions
from deixon_engine.refine.begin import note_stateless
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.regen import (
    RegenRefused,
    deltas,
    read_snapshot,
    record_waiver,
    require_preserved,
    waived,
    write_snapshot,
)
from deixon_engine.skeleton.tla import unmarked_deltas

GEN = """---- MODULE M ----
EXTENDS Naturals
VARIABLE x
\\* @origin generated
Init == x = 0
\\* @origin generated
Next == x' = x + 1
====
"""


def _call(tool, args, *, elicit=None):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy",
                          elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _yes_no(yes):
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "yes" if yes else "no"})
    return person


# ------------------------------------------------------------------- deltas


def test_in_place_edit_to_a_generated_block_is_a_delta():
    edited = GEN.replace("Next == x' = x + 1", "Next == x' = x + 2")
    assert unmarked_deltas(edited, GEN) == ["definition Next edited"]


def test_marked_added_and_deleted_are_not_deltas():
    marked = GEN.replace("\\* @origin generated\nNext", "\\* @origin agent\nNext")
    assert unmarked_deltas(marked, GEN) == []
    added = GEN.replace("====", "Extra == TRUE\n====\n")
    assert unmarked_deltas(added, GEN) == []
    deleted = GEN.replace("\\* @origin generated\nNext == x' = x + 1\n", "")
    assert unmarked_deltas(deleted, GEN) == []


def test_added_unmarked_declaration_is_a_delta():
    added = GEN.replace("VARIABLE x", "VARIABLE x\nVARIABLE y")
    assert unmarked_deltas(added, GEN) == ["VARIABLE y added"]
    marked = GEN.replace("VARIABLE x", "VARIABLE x\n\\* @origin agent\nVARIABLE y")
    assert unmarked_deltas(marked, GEN) == []


def test_alloy_counts_any_byte_difference(tmp_path):
    spec = tmp_path / "m.als"
    spec.write_text("sig S {}\n")
    write_snapshot(tmp_path, spec, "sig S {}\n")
    assert deltas(tmp_path, spec, "sig S {}\n") == []
    assert deltas(tmp_path, spec, "sig S { f: Int }\n") != []


# ------------------------------------------------------------------ guard


def test_no_snapshot_grandfathers(tmp_path):
    spec = tmp_path / "M.tla"
    spec.write_text(GEN)
    require_preserved(tmp_path, spec)


def test_guard_refuses_and_waiver_spends(tmp_path):
    spec = tmp_path / "M.tla"
    spec.write_text(GEN)
    write_snapshot(tmp_path, spec, GEN)
    edited = GEN.replace("Next == x' = x + 1", "Next == x' = x + 2")
    spec.write_text(edited)
    with pytest.raises(RegenRefused, match="definition Next edited"):
        require_preserved(tmp_path, spec)
    sha = hashlib.sha256(edited.encode()).hexdigest()
    rec = record_waiver(tmp_path, spec, sha, "stale experiment", {"action": "accept"})
    assert waived(tmp_path, spec, sha) is True
    require_preserved(tmp_path, spec)
    assert rec["spec"] in (tmp_path / ".deixon" / "regen-waivers.jsonl").read_text()
    spec.write_text(edited.replace("x + 2", "x + 3"))   # later edits need marking anew
    with pytest.raises(RegenRefused):
        require_preserved(tmp_path, spec)


def test_waiver_needs_the_persons_yes(tmp_path):
    spec = tmp_path / "M.tla"
    spec.write_text(GEN)
    with pytest.raises(RegenRefused, match="person's yes"):
        record_waiver(tmp_path, spec, "s", "fine", {"action": "decline"})
    with pytest.raises(RegenRefused, match="needs a reason"):
        record_waiver(tmp_path, spec, "s", "  ", {"action": "accept"})


def test_snapshot_round_trip(tmp_path):
    spec = tmp_path / "d" / "M.tla"
    assert read_snapshot(tmp_path, spec) is None
    write_snapshot(tmp_path, spec, GEN)
    assert read_snapshot(tmp_path, spec) == GEN


# -------------------------------------------------------------------- tool


def test_regen_tool_writes_twice_clean_and_refuses_unmarked(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from test_mcp_triage import _tools
    finally:
        sys.path.pop(0)
    note_stateless(str(tmp_path), "one-shot regen in a test")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "t.py").write_text("import threading\n\nN = 0\n\ndef bump():\n    global N\n    N += 1\n")
    fn = _tools()["generate_skeleton"].fn
    first = fn(root=str(tmp_path), bundle="pkg", functions=["pkg.t.bump"], module="Bump", write=True)
    path = Path(first["path"])
    assert read_snapshot(tmp_path, path) == path.read_text()
    again = fn(root=str(tmp_path), bundle="pkg", functions=["pkg.t.bump"], module="Bump", write=True)
    assert "refused" not in again, again
    text = path.read_text()
    anchor = next(ln for ln in text.splitlines() if ln and not ln.startswith(("\\*", "----", "===="))
                  and "==" in ln and "MODULE" not in ln)
    path.write_text(text.replace(anchor, anchor + " \\* hand tweak", 1))
    third = fn(root=str(tmp_path), bundle="pkg", functions=["pkg.t.bump"], module="Bump", write=True)
    assert third["refused"] == "RegenRefused", third


def test_override_regen_tool_asks_the_person(tmp_path):
    spec = tmp_path / "M.tla"
    spec.write_text(GEN)
    write_snapshot(tmp_path, spec, GEN)
    spec.write_text(GEN.replace("Next == x' = x + 1", "Next == x' = x + 2"))
    note_stateless(str(tmp_path), "one-shot regen in a test")
    out = _call("override_regen", {"root": str(tmp_path), "path": str(spec), "reason": "stale"},
                elicit=_yes_no(True))
    assert out["status"] == "overridden", out
    assert "override-regen" not in [q["kind"] for q in open_questions(str(tmp_path))]
    require_preserved(tmp_path, spec)


def test_override_regen_without_a_client_stays_open(tmp_path):
    from deixon_engine.mcp.server import build_server as _build
    note_stateless(str(tmp_path), "one-shot regen in a test")
    spec = tmp_path / "M.tla"
    spec.write_text(GEN)
    write_snapshot(tmp_path, spec, GEN)
    spec.write_text(GEN.replace("Next == x' = x + 1", "Next == x' = x + 2"))
    fn = _build(prerequisite_problems=[])._tool_manager._tools["override_regen"].fn
    out = asyncio.run(fn(root=str(tmp_path), path=str(spec), reason="stale"))
    assert out["refused"] == "RegenNeedsThePerson", out
    assert "override-regen" in [q["kind"] for q in open_questions(str(tmp_path))]

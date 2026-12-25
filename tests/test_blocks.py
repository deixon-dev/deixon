"""Standing merge-gate BLOCKs: recorded by gate_change, cleared by a same-diff PASS or
the person's override, and consumed by workflow_done."""

import asyncio
import json
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.elicitations import open_questions
from deixon_engine.refine.begin import note_stateless
from deixon_engine.mcp.server import build_server
from deixon_engine.workflow.blocks import BlockRefused, override, record, standing
from deixon_engine.workflow.resolution import WorkflowRefused, workflow_done
from test_mcp_triage import _gate_files


def _call(tool, args, *, elicit=None):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy",
                          elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _fn(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _person(typed):
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": typed})
    return person


def _yes_no(yes):
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "yes" if yes else "no"})
    return person


def _blocked(tmp_path: Path) -> dict:
    """A root with a standing BLOCK: gate_change over a diff with no intent record."""
    args = _gate_files(tmp_path)   # bypassed inside (triage tools run outside a run)
    out = _fn("gate_change")(**{**args, "intent_path": None})
    assert out["verdict"] == "BLOCK", out
    return args


# ------------------------------------------------------------------- record


def test_block_stands_until_a_same_diff_pass(tmp_path):
    args = _blocked(tmp_path)
    assert len(standing(args["root"])) == 1
    _fn("refine_intent")(root=args["root"], intent_path=args["intent_path"])
    out = _fn("gate_change")(**args)          # the same diff, now with intent: PASS
    assert out["verdict"] == "PASS", out
    assert standing(args["root"]) == []
    assert out["standing_blocks"] == []


def test_a_pass_on_another_diff_leaves_the_block_standing(tmp_path):
    note_stateless(str(tmp_path), "one-shot gate in a test")
    record(str(tmp_path), "a" * 64, "BLOCK", ["no intent record"], "base1")
    record(str(tmp_path), "b" * 64, "PASS", [], "base1")
    held = standing(str(tmp_path))
    assert [h["diff_sha"] for h in held] == ["a" * 64]


def test_workflow_done_refuses_while_a_block_stands(tmp_path):
    args = _gate_files(tmp_path)
    started = _call("begin_run", {"root": args["root"]}, elicit=_person("4"))
    assert started["status"] == "started", started
    out = _fn("gate_change")(**{**args, "intent_path": None})
    assert out["verdict"] == "BLOCK", out
    with pytest.raises(WorkflowRefused, match="BLOCK stands"):
        workflow_done(args["root"])


# ----------------------------------------------------------------- override


def test_override_needs_the_persons_yes(tmp_path):
    # the engine takes an accept record at face value (forged engine records are set aside,
    # as in the hatch tests); the person-only property lives in the tool's elicitation.
    args = _blocked(tmp_path)
    with pytest.raises(BlockRefused, match="person's yes"):
        override(args["root"], "fine", {"action": "decline"})
    with pytest.raises(BlockRefused, match="needs a reason"):
        override(args["root"], "  ", {"action": "accept"})
    assert len(standing(args["root"])) == 1
    rec = override(args["root"], "accepted risk", {"action": "accept", "request_id": "t"})
    assert rec["record"] == "override"
    assert standing(args["root"]) == []


def test_override_with_nothing_standing_is_refused(tmp_path):
    note_stateless(str(tmp_path), "one-shot gate in a test")
    with pytest.raises(BlockRefused, match="nothing to override"):
        override(str(tmp_path), "no-op", {"action": "accept"})


def test_override_tool_asks_the_person(tmp_path):
    args = _blocked(tmp_path)
    out = _call("override_block", {"root": args["root"], "reason": "accepted risk"},
                elicit=_yes_no(True))
    assert out["status"] == "overridden", out
    assert standing(args["root"]) == []


def test_override_tool_person_no_keeps_the_block(tmp_path):
    args = _blocked(tmp_path)
    out = _call("override_block", {"root": args["root"], "reason": "accepted risk"},
                elicit=_yes_no(False))
    assert out["status"] == "not-overridden", out
    assert len(standing(args["root"])) == 1


def test_begin_run_records_the_entry(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("1"))
    assert out["status"] == "started", out
    import json as _json
    entry = _json.loads((tmp_path / ".deixon" / "entry.json").read_text())
    assert (entry["goal"], entry["entry"]) == ("capability", "E2")


def test_e2_completion_needs_a_gate_verdict(tmp_path):
    from deixon_engine.refine.begin import record_entry
    record_entry(str(tmp_path), "capability", "E2", "workflow")
    with pytest.raises(WorkflowRefused, match="never gated"):
        workflow_done(str(tmp_path))
    record(str(tmp_path), "c" * 64, "PASS", [], "base1")
    with pytest.raises(WorkflowRefused, match="no active specs-R"):
        workflow_done(str(tmp_path))


def test_non_e2_runs_need_no_gate_verdict(tmp_path):
    from deixon_engine.refine.begin import record_entry
    record_entry(str(tmp_path), "new-system", "E1", "workflow")
    with pytest.raises(WorkflowRefused, match="no active specs-R"):
        workflow_done(str(tmp_path))


def test_gate_requirement_waived_by_the_person(tmp_path):
    from deixon_engine.refine.begin import record_entry
    from deixon_engine.workflow.blocks import gate_waived
    record_entry(str(tmp_path), "bugfix", "E2", "workflow")
    rec = override(str(tmp_path), "docs-only change", {"action": "accept"})
    assert rec["waived_gate"] is True
    assert gate_waived(str(tmp_path)) is True
    with pytest.raises(WorkflowRefused, match="no active specs-R"):
        workflow_done(str(tmp_path))


def test_waiver_tool_asks_and_closes(tmp_path):
    from deixon_engine.refine.begin import note_stateless, record_entry
    note_stateless(str(tmp_path), "one-shot gate in a test")
    record_entry(str(tmp_path), "feature", "E2", "workflow")
    out = _call("override_block", {"root": str(tmp_path), "reason": "trivial change"},
                elicit=_yes_no(True))
    assert out["status"] == "overridden", out
    assert out["override"]["waived_gate"] is True
    kinds = [q["kind"] for q in open_questions(str(tmp_path))]
    assert "override-block" not in kinds


def test_override_ask_without_a_client_stays_open(tmp_path):
    args = _blocked(tmp_path)
    out = asyncio.run(_fn("override_block")(root=args["root"], reason="accepted risk"))
    assert out["refused"] == "OverrideNeedsThePerson", out
    assert out["recorded_as_open"] is True
    kinds = [q["kind"] for q in open_questions(args["root"])]
    assert "override-block" in kinds
    override(args["root"], "accepted risk", {"action": "accept"})
    kinds = [q["kind"] for q in open_questions(args["root"])]
    assert "override-block" not in kinds

"""Change-intent refinement (piece a) through the MCP tool surface.

The ``refine_intent`` tool classifies a change's intent and reports the stop rule; an unanswered gap
blocks, an unformalizable item blocks until the person accepts it through ``accept_intent_item`` (which
keeps the item labelled ``unformalizable``), and a model without its requirements is refused.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.survey.intent import person_accepted

GAP_MODEL = """module intent_gap

sig Member {}
sig Loan { member: set Member }
sig Overdue in Loan {}

-- @req R1
fact HandleOverflow { all l: Loan | l in Overdue implies some l.member }

run Witness {} for 3
"""
GAP_REQ = "R1. When a loan is overdue, the handler assigns it.\n"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _note(root):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "intent refinement functional tests")


def _ctx(answer="yes", action="accept"):
    async def elicit(text, schema):
        _ctx.shown.append(text)
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))
    _ctx.shown = []
    return SimpleNamespace(
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()), can_send_request=True,
                                client_params=SimpleNamespace(client_info=SimpleNamespace(name="scripted",
                                                                                          version="0"))),
        request_id="scripted-1", elicit=elicit)


def _intent(tmp_path: Path, items: list[dict]) -> Path:
    p = tmp_path / "intent.json"
    p.write_text(json.dumps({"kind": "feature", "prose": "a change", "items": items}))
    return p


def _refine(tools, root, intent, model=None, requirements=None):
    return tools["refine_intent"].fn(root=str(root), intent_path=str(intent),
                                     model=str(model) if model else None,
                                     requirements=str(requirements) if requirements else None)


def test_refine_intent_reports_and_blocks_an_unanswered_gap(tmp_path, tools):
    _note(tmp_path)
    model = tmp_path / "m.als"
    requirements = tmp_path / "req.md"
    model.write_text(GAP_MODEL)
    requirements.write_text(GAP_REQ)
    intent = _intent(tmp_path, [{"id": "i1", "text": "the change", "status": "blocked", "reason": "r"}])
    out = _refine(tools, tmp_path, intent, model, requirements)
    assert any(f["kind"] == "gap" for f in out["findings"]), out
    assert out["done"] is False
    assert any("gap:" in r for r in out["reasons"]), out


def test_refine_intent_blocks_an_unformalizable_item_until_the_person_accepts(tmp_path, tools):
    _note(tmp_path)
    intent = _intent(tmp_path, [{"id": "i1", "text": "the scheduler should be fast",
                                 "status": "unformalizable", "reason": "fast has no bound"}])
    out = _refine(tools, tmp_path, intent)
    assert any(f["kind"] == "unformalizable" for f in out["findings"]), out
    assert out["done"] is False
    assert any("no record of the person's yes" in r for r in out["reasons"]), out

    accepted = asyncio.run(tools["accept_intent_item"].fn(intent_path=str(intent), item="i1",
                                                          root=str(tmp_path), ctx=_ctx("yes")))
    assert accepted["status"] == "accepted"
    item = json.loads(intent.read_text())["items"][0]
    assert item["status"] == "unformalizable" and person_accepted(item)

    out = _refine(tools, tmp_path, intent)
    # the person's yes clears the unformalizable reason, but completion is still not claimed:
    # without a model the checker classifications never ran.
    assert out["done"] is False
    assert all("no record of the person's yes" not in r for r in out["reasons"])
    assert any("checks never ran" in r for r in out["reasons"]), out


def test_refine_intent_without_a_model_never_reads_done(tmp_path, tools):
    _note(tmp_path)
    intent = _intent(tmp_path, [{"id": "i1", "text": "a change", "status": "blocked", "reason": "r"}])
    out = _refine(tools, tmp_path, intent)
    assert out["done"] is False
    assert any("checks never ran" in r for r in out["reasons"]), out


def test_accept_intent_item_keeps_an_unformalizable_item_labelled(tmp_path, tools):
    _note(tmp_path)
    intent = _intent(tmp_path, [{"id": "i1", "text": "fast", "status": "unformalizable",
                                 "reason": "no bound"}])
    accepted = asyncio.run(tools["accept_intent_item"].fn(intent_path=str(intent), item="i1",
                                                          root=str(tmp_path), ctx=_ctx("yes")))
    assert accepted["status"] == "accepted"
    item = json.loads(intent.read_text())["items"][0]
    assert item["status"] == "unformalizable"
    assert person_accepted(item) and "no checker can falsify it" in _ctx.shown[0]


def test_accept_intent_item_a_no_blocks_an_unformalizable_item(tmp_path, tools):
    _note(tmp_path)
    intent = _intent(tmp_path, [{"id": "i1", "text": "fast", "status": "unformalizable",
                                 "reason": "no bound"}])
    out = asyncio.run(tools["accept_intent_item"].fn(intent_path=str(intent), item="i1",
                                                     root=str(tmp_path), ctx=_ctx("no")))
    assert out["status"] == "blocked"
    item = json.loads(intent.read_text())["items"][0]
    assert item["status"] == "blocked" and "acceptance" not in item


def test_refine_intent_refuses_a_model_without_requirements(tmp_path, tools):
    _note(tmp_path)
    model = tmp_path / "m.als"
    model.write_text(GAP_MODEL)
    intent = _intent(tmp_path, [{"id": "i1", "text": "the change", "status": "blocked", "reason": "r"}])
    out = _refine(tools, tmp_path, intent, model=model)
    assert out["refused"] == "IntentRefineRefused" and "go together" in out["reason"]


def test_refine_intent_refuses_a_bad_intent(tmp_path, tools):
    _note(tmp_path)
    p = tmp_path / "intent.json"
    p.write_text("{not json")
    out = tools["refine_intent"].fn(root=str(tmp_path), intent_path=str(p))
    assert out["refused"] == "IntentRefineRefused"

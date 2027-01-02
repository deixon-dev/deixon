"""An intent item accepted without grounding counts only with the person's yes.

Otherwise an intent item the agent marked ``accepted-ungrounded`` (``acceptance.by: agent``) would turn the merge
gate's BLOCK into PASS. Mechanism:
1. the gate BLOCKs an accepted-ungrounded item with no record of the person's yes, naming it;
2. accept_intent_item asks the person, quoting the item: yes writes their record (the gate then PASSes); no marks
   the item blocked; a decline or no client writes nothing and the question stays open;
3. grounded and blocked items are unchanged.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from deixon_engine.survey.intent import person_accepted, status_error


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


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _intent(tmp_path, item: dict):
    p = tmp_path / "intent.json"
    p.write_text(json.dumps({"kind": "feature", "prose": "f returns 2",
                             "items": [{"id": "i1", "text": "f returns 2", **item}]}))
    return p


def _accept(tools, p, ctx):
    return asyncio.run(tools["accept_intent_item"].fn(intent_path=str(p), item="i1", ctx=ctx))


def _item(p):
    return json.loads(p.read_text())["items"][0]


def _open(tools, root):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "intent tests run outside a run")
    return [q for q in tools["open_questions"].fn(str(root))["open"] if q.get("kind") == "intent-accept"]


def test_status_error_needs_the_persons_record():
    bare = {"id": "i1", "status": "accepted-ungrounded", "acceptance": {"by": "agent", "date": "2026-11-15"}}
    assert "no record of the person's yes" in status_error(bare, {"supported": []})
    backed = {**bare, "acceptance": {**bare["acceptance"],
                                     "decided_by": {"action": "accept", "request_id": "r", "client": "c"}}}
    assert status_error(backed, {"supported": []}) is None and person_accepted(backed)
    assert not person_accepted({**bare, "acceptance": {"decided_by": {"action": "decline", "request_id": "r"}}})
    assert status_error({"id": "g", "status": "grounded"}, {"supported": ["x"]}) is None      # unchanged
    assert status_error({"id": "b", "status": "blocked", "reason": "r"}, {}) is None          # unchanged


def test_the_persons_yes_writes_their_record(tmp_path, tools, admitting_pool):
    p = _intent(tmp_path, {"status": "blocked", "reason": "ungrounded"})
    out = _accept(tools, p, _ctx("yes"))
    assert out["status"] == "accepted"
    it = _item(p)
    assert it["status"] == "accepted-ungrounded" and person_accepted(it)
    assert it["acceptance"]["by"] == "scripted" and "f returns 2" in _ctx.shown[0]
    assert status_error(it, {"supported": []}) is None
    assert _open(tools, tmp_path) == []


def test_the_persons_no_blocks_the_item(tmp_path, tools, admitting_pool):
    p = _intent(tmp_path, {"status": "accepted-ungrounded", "acceptance": {"by": "agent", "date": "2026-11-15"}})
    out = _accept(tools, p, _ctx("no"))
    assert out["status"] == "blocked"
    it = _item(p)
    assert it["status"] == "blocked" and "acceptance" not in it and "did not accept" in it["reason"]
    assert _open(tools, tmp_path) == []


def test_a_decline_or_no_client_writes_nothing_and_leaves_it_open(tmp_path, tools, admitting_pool):
    p = _intent(tmp_path, {"status": "accepted-ungrounded", "acceptance": {"by": "agent", "date": "2026-11-15"}})
    before = p.read_text()
    assert _accept(tools, p, _ctx("", "decline"))["status"] == "not accepted"
    out = _accept(tools, p, None)
    assert out["refused"] == "AcceptNeedsThePerson" and out["recorded_as_open"]
    assert p.read_text() == before and len(_open(tools, tmp_path)) == 1


def test_refusals(tmp_path, tools):
    assert _accept(tools, tmp_path / "missing.json", None)["refused"] == "InvalidPath"
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert _accept(tools, bad, None)["refused"] == "InvalidIntent"
    p = _intent(tmp_path, {"status": "blocked", "reason": "r"})
    out = asyncio.run(tools["accept_intent_item"].fn(intent_path=str(p), item="nope", ctx=None))
    assert out["refused"] == "UnknownItem"


def test_the_headless_client_refuses_and_records_the_question(tmp_path):
    from deixon_engine.mcp.headless import call_tool
    p = _intent(tmp_path, {"status": "blocked", "reason": "r"})
    out = call_tool("accept_intent_item", {"intent_path": str(p), "item": "i1"})
    assert out["refused"] == "AcceptNeedsThePerson" and out["recorded_as_open"]

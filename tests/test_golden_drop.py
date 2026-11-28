"""An accepted guard property is dropped only with the person's yes, and every drop is logged.

Otherwise one golden_approve argument could drop a property the person had accepted, with no record in the store.
Mechanism:
1. jit.approve refuses a drop without the person's accepting record;
2. golden_approve asks the person, quoting the claim: yes drops and logs it; no keeps it (recorded); a decline or no
   client writes nothing and the question stays open;
3. golden_review's sheet and the guard run list every dropped property.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from types import SimpleNamespace

import pytest

from deixon_engine.guard import jit

needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="Alloy needs Java")
P2 = ("Pool2.als", "NoBoth")
PERSON = {"action": "accept", "request_id": "test-person", "client": "test"}


def _accepted(tmp_path):
    from test_approve_keeps_properties import _two_accepted
    return _two_accepted(tmp_path)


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


def _drop(tools, repo, store, ctx):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "golden-drop tests run outside a run")
    return asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=str(store),
                                                  drop_alloy_properties=["Pool2.als:NoBoth"], ctx=ctx))


def _open(tools, repo):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "golden-drop tests run outside a run")
    return [q for q in tools["open_questions"].fn(str(repo))["open"] if q.get("kind") == "golden-drop"]


def _specs(store):
    return [p["spec"] for p in json.loads(store.read_text())["properties"]]


@needs_java
def test_approve_refuses_a_drop_without_the_persons_record(tmp_path):
    repo, store = _accepted(tmp_path)
    before = store.read_text()
    with pytest.raises(ValueError, match="without the person's yes"):
        jit.approve(str(repo), "HEAD", "pkg", store, drop_alloy_properties=[P2])
    with pytest.raises(ValueError, match="without the person's yes"):
        jit.approve(str(repo), "HEAD", "pkg", store, drop_alloy_properties=[P2],
                    drop_decided_by={"action": "decline", "request_id": "r"})
    assert store.read_text() == before


@needs_java
def test_the_persons_yes_drops_it_and_logs_who(tmp_path, tools):
    repo, store = _accepted(tmp_path)
    out = _drop(tools, repo, store, _ctx("yes"))
    assert _specs(store) == ["Pool.als"]
    [d] = json.loads(store.read_text())["dropped"]
    assert (d["spec"], d["cfg"], d["decided_by"]["client"]) == ("Pool2.als", "NoBoth", "scripted")
    assert out["dropped"] and "Pool2.als:NoBoth" in _ctx.shown[0]
    assert _open(tools, repo) == []


@needs_java
def test_the_persons_no_keeps_it_and_answers_the_question(tmp_path, tools):
    repo, store = _accepted(tmp_path)
    out = _drop(tools, repo, store, _ctx("no"))
    assert out == {"status": "kept", "reason": "the person said no"}
    assert _specs(store) == ["Pool.als", "Pool2.als"]
    assert json.loads(store.read_text())["kept_by_person"] == ["Pool2.als:NoBoth:alloy"]
    assert _open(tools, repo) == []


@needs_java
def test_a_decline_or_no_client_writes_nothing_and_leaves_it_open(tmp_path, tools):
    repo, store = _accepted(tmp_path)
    before = store.read_text()
    assert _drop(tools, repo, store, _ctx("", "decline"))["status"] == "kept"
    assert _drop(tools, repo, store, None)["refused"] == "DropNeedsThePerson"
    assert store.read_text() == before and len(_open(tools, repo)) == 1


@needs_java
def test_the_review_sheet_and_the_guard_run_list_what_was_dropped(tmp_path):
    repo, store = _accepted(tmp_path)
    jit.approve(str(repo), "HEAD", "pkg", store, drop_alloy_properties=[P2], drop_decided_by=PERSON)
    sheet, _ = jit.review(str(repo), "HEAD", "pkg", store, [], None, [("Pool.als", "NoBoth")])
    assert "DROPPED Pool2.als:NoBoth (alloy)" in sheet and "approved by test" in sheet
    code, report, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
    assert stats["dropped"] == ["Pool2.als:NoBoth"] and "DROPPED Pool2.als:NoBoth" in report


@needs_java
def test_the_drop_log_survives_a_later_approve(tmp_path):
    repo, store = _accepted(tmp_path)
    jit.approve(str(repo), "HEAD", "pkg", store, drop_alloy_properties=[P2], drop_decided_by=PERSON)
    jit.approve(str(repo), "HEAD", "pkg", store)
    assert [d["spec"] for d in json.loads(store.read_text())["dropped"]] == ["Pool2.als"]

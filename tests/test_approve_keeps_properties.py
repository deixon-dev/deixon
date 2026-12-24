"""Approve keeps every accepted property, re-checked at the approved
revision, whether or not it is passed; one leaves the store only when dropped
by name."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.guard import jit
from deixon_engine.mcp.server import build_server
from test_golden_jit import _commit
from test_golden_jit_alloy import ALS_HOLDS, ALS_VIOLATED, _repo

ROOT = Path(__file__).resolve().parent.parent
P1, P2 = ("Pool.als", "NoBoth"), ("Pool2.als", "NoBoth")
#: the person's yes to a drop, as golden_approve's elicitation records it
PERSON = {"action": "accept", "request_id": "test-person", "client": "test"}


def _two_accepted(tmp_path):
    repo = _repo(tmp_path, ALS_HOLDS)
    (repo / "pkg" / ".deixon" / "Pool2.als").write_text(
        textwrap.dedent(ALS_HOLDS).replace("PoolStruct", "PoolStruct2"))
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    _commit(repo, "second model")
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [], "accept", [P1, P2],
             accept_decided_by={"action": "accept", "request_id": "t"})
    return repo, store


def _specs(data):
    return [(p["spec"], p["cfg"]) for p in data["properties"]]


def test_accepted_properties_are_kept_whether_passed_or_not(tmp_path):
    repo, store = _two_accepted(tmp_path)
    assert _specs(jit.approve(str(repo), "HEAD", "pkg", store, [], [P1])) == [P1, P2]
    assert _specs(jit.approve(str(repo), "HEAD", "pkg", store)) == [P1, P2]
    assert _specs(json.loads(store.read_text())) == [P1, P2]


def test_a_kept_property_is_rechecked_at_the_approved_revision(tmp_path):
    repo, store = _two_accepted(tmp_path)
    first = jit.approve(str(repo), "HEAD", "pkg", store)
    assert [p["verdict_at_approve"] for p in first["properties"]] == ["holds", "holds"]
    (repo / "pkg" / ".deixon" / "Pool.als").write_text(textwrap.dedent(ALS_VIOLATED))
    _commit(repo, "structural change")
    with pytest.raises(jit.ClearedItemsRefused) as exc:   # the holds -> confirmed flip needs the person's yes
        jit.approve(str(repo), "HEAD", "pkg", store)
    again = jit.approve(str(repo), "HEAD", "pkg", store,  # Pool not passed: kept and re-checked
                        cleared_decided_by={**PERSON, "cleared_fp": exc.value.fp})
    assert [p["verdict_at_approve"] for p in again["properties"]] == ["confirmed", "holds"]


def test_drop_removes_exactly_the_named_property_until_it_is_reviewed_again(tmp_path):
    repo, store = _two_accepted(tmp_path)
    data = jit.approve(str(repo), "HEAD", "pkg", store, drop_alloy_properties=[P2], drop_decided_by=PERSON)
    assert _specs(data) == [P1]
    with pytest.raises(ValueError, match="not accepted in the store: Pool2.als:NoBoth"):
        jit.approve(str(repo), "HEAD", "pkg", store, [], [P2])
    jit.review(str(repo), "HEAD", "pkg", store, [], "accept", [P2],
             accept_decided_by={"action": "accept", "request_id": "t"})
    assert _specs(jit.approve(str(repo), "HEAD", "pkg", store, [], [P2])) == [P1, P2]


def test_dropping_a_property_the_store_does_not_hold_is_refused(tmp_path):
    repo, store = _two_accepted(tmp_path)
    before = store.read_text()
    with pytest.raises(ValueError, match="does not hold: Pool3.als:NoBoth"):
        jit.approve(str(repo), "HEAD", "pkg", store, drop_alloy_properties=[("Pool3.als", "NoBoth")])
    with pytest.raises(ValueError, match="does not hold: Pool.als:NoBoth"):
        jit.approve(str(repo), "HEAD", "pkg", store, drop_properties=[P1])  # accepted as Alloy, not TLA
    assert store.read_text() == before


def test_passing_and_dropping_the_same_property_is_refused(tmp_path):
    repo, store = _two_accepted(tmp_path)
    before = store.read_text()
    with pytest.raises(ValueError, match="both approve and drop: Pool.als:NoBoth"):
        jit.approve(str(repo), "HEAD", "pkg", store, [], [P1], drop_alloy_properties=[P1])
    assert store.read_text() == before


def test_a_kept_property_whose_file_is_gone_is_refused_until_dropped(tmp_path):
    repo, store = _two_accepted(tmp_path)
    (repo / "pkg" / ".deixon" / "Pool2.als").unlink()
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    _commit(repo, "model removed")
    before = store.read_text()
    with pytest.raises(ValueError, match="missing at HEAD: Pool2.als:NoBoth. Drop them explicitly"):
        jit.approve(str(repo), "HEAD", "pkg", store)
    assert store.read_text() == before
    assert _specs(jit.approve(str(repo), "HEAD", "pkg", store, drop_alloy_properties=[P2],
                              drop_decided_by=PERSON)) == [P1]


def test_mcp_tool_takes_the_drop_arguments_and_refuses_without_the_person(tmp_path):
    import asyncio
    from types import SimpleNamespace

    async def elicit(text, schema):
        return SimpleNamespace(action="accept", data=SimpleNamespace(answer="yes"))
    ctx = SimpleNamespace(session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                                  can_send_request=True,
                                                  client_params=SimpleNamespace(client_info=SimpleNamespace(
                                                      name="scripted", version="0"))),
                          request_id="scripted-1", elicit=elicit)
    repo, store = _two_accepted(tmp_path)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "approve tests run outside a run")
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["golden_approve"].fn
    out = asyncio.run(fn(repo=str(repo), pkg="pkg", store=str(store), drop_alloy_properties=["Pool2.als:NoBoth"],
                         ctx=ctx))                                         # the person said yes
    assert [p["spec"] for p in out["properties"]] == ["Pool.als"]
    before = store.read_text()
    out = asyncio.run(fn(repo=str(repo), pkg="pkg", store=str(store),
                         drop_alloy_properties=["Pool.als:NoBoth"], ctx=None))   # no one to ask
    assert out["refused"] == "DropNeedsThePerson" and out["recorded_as_open"] is True
    assert store.read_text() == before

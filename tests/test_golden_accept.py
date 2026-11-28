"""A golden property is accepted only with the person's yes: golden_review asks them,
quoting each claim, and records on yes. Decline, no, or no client records nothing.

Mechanism:
1. jit.review refuses an accept without the person's accepting record;
2. golden_review asks the person, quoting claims: yes records it; no/decline records
   nothing and the question stays open; no client refuses open, same as drops;
3. a verified driver envelope decides without asking (its signature is the person's word).
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from test_golden_jit_review import _repo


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


def _accept(tools, repo, store, ctx):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "golden-accept tests run outside a run")
    return asyncio.run(tools["golden_review"].fn(repo=str(repo), pkg="pkg", store=str(store),
                                                 properties=["Counter.tla:Counter.cfg"],
                                                 decision="accept", ctx=ctx))


def _open(tools, repo):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "golden-accept tests run outside a run")
    return [q for q in tools["open_questions"].fn(str(repo))["open"] if q.get("kind") == "golden-accept"]


def test_accept_asks_quoting_claims_and_records_on_yes(tmp_path, tools):
    from test_golden_jit import FIXED
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    out = _accept(tools, repo, store, _ctx("yes"))
    assert "ACCEPTED" in out["sheet"]
    assert json.loads(store.read_text())["properties"][0]["spec"] == "Counter.tla"
    assert "No lost update" in _ctx.shown[0]
    assert _open(tools, repo) == []


def test_no_decline_or_no_client_records_nothing(tmp_path, tools):
    from test_golden_jit import FIXED
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    out = _accept(tools, repo, store, _ctx("no"))
    assert out["status"] == "presented" and not store.exists()
    out = _accept(tools, repo, store, _ctx("", "decline"))
    assert out["status"] == "presented" and not store.exists()
    out = asyncio.run(tools["golden_review"].fn(repo=str(repo), pkg="pkg", store=str(store),
                                                         properties=["Counter.tla:Counter.cfg"],
                                                         decision="accept", ctx=None))
    assert out["refused"] == "AcceptNeedsThePerson" and out["recorded_as_open"] is True
    assert not store.exists() and len(_open(tools, repo)) == 1

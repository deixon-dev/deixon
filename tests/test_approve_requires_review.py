"""Approve takes only properties the review step accepted into the store;
an unreviewed property is refused and nothing is written."""

import json

import pytest

from deixon_engine.guard import jit
from deixon_engine.mcp.server import build_server
from test_golden_jit import FIXED
from test_golden_jit_alloy import ALS_HOLDS, _repo as _alloy_repo
from test_golden_jit_review import _repo

TLA = [("Counter.tla", "Counter.cfg")]
ALS = [("Pool.als", "NoBoth")]


def test_unreviewed_tla_property_is_refused_and_nothing_written(tmp_path):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    with pytest.raises(ValueError, match="not accepted in the store: Counter.tla:Counter.cfg"):
        jit.approve(str(repo), "HEAD", "pkg", store, TLA)
    assert not store.exists()


def test_unreviewed_alloy_property_is_refused(tmp_path):
    repo = _alloy_repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    with pytest.raises(ValueError, match="Pool.als:NoBoth"):
        jit.approve(str(repo), "HEAD", "pkg", store, [], ALS)
    assert not store.exists()


def test_acceptance_is_per_language(tmp_path):
    repo = _alloy_repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [], "accept", ALS,
             accept_decided_by={"action": "accept", "request_id": "t"})
    before = store.read_text()
    with pytest.raises(ValueError, match="Pool.als:NoBoth"):
        jit.approve(str(repo), "HEAD", "pkg", store, ALS)  # same pair, as TLA
    assert store.read_text() == before


def test_reviewed_property_approves_with_its_verdict(tmp_path):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, TLA, "accept",
             accept_decided_by={"action": "accept", "request_id": "t"})
    reviewed = json.loads(store.read_text())["properties"][0]["verdict_at_approve"]
    data = jit.approve(str(repo), "HEAD", "pkg", store, TLA)
    assert [p["verdict_at_approve"] for p in data["properties"]] == [reviewed]
    assert reviewed != "confirmed"


def test_slices_only_approve_needs_no_review(tmp_path):
    repo = _repo(tmp_path, FIXED)
    data = jit.approve(str(repo), "HEAD", "pkg", repo / "golden.json")
    assert data["properties"] == [] and (repo / "golden.json").exists()


def test_mcp_tool_returns_approve_refused(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    repo = _repo(tmp_path, FIXED)
    note_stateless(str(repo), "approve tests run outside a run")
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["golden_approve"].fn
    import asyncio
    out = asyncio.run(fn(repo=str(repo), pkg="pkg", store=str(repo / "golden.json"),
                         properties=["Counter.tla:Counter.cfg"]))                # async: it may ask the person
    assert out["refused"] == "ApproveRefused" and "golden_review" in out["reason"]
    assert not (repo / "golden.json").exists()

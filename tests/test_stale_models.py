"""A model the change leaves incomplete. A touched function the
model does not cite, which writes the state the model's cited functions write (outside construction) or calls a
writer of it, is flagged under ``stale_models``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR
from deixon_engine.mcp.server import build_server
from deixon_engine.review.stale import stale_models

FIX = Path(__file__).parent / "fixtures"
TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools
needs_java = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


def fn(*acc, calls=()):
    return {"accesses": [{"state": s, "rw": rw, "via": via} for s, rw, via in acc],
            "calls": [{"targets": list(calls)}]}


FUNCS = {
    "A.__init__": fn(("A.items", "write", "construction"), ("A.n", "write", "construction")),
    "A.add": fn(("A.items", "write", "item")),
    "A.drop": fn(("A.items", "write", "item")),
    "A.count": fn(("A.items", "read", "attribute")),
    "A.size": fn(("A.n", "read", "attribute")),
    "B.load": fn(("A.items", "write", "item")),
    "C.run": fn(calls=["A.drop"]),
}


def test_an_uncited_writer_of_the_model_state_is_flagged():
    out = stale_models({"m.als": {"A.add"}}, FUNCS, ["B.load"])
    assert [(x["function"], x["writes"], x["calls"]) for x in out] == [("B.load", ["A.items"], [])]
    assert out[0]["note"].startswith("m.als is incomplete for this change: B.load writes A.items")


def test_a_caller_of_an_uncited_writer_is_flagged():
    out = stale_models({"m.als": {"A.add"}}, FUNCS, ["C.run"])
    assert [(x["function"], x["writes"], x["calls"]) for x in out] == [("C.run", [], ["A.drop"])]


def test_cited_functions_and_readers_are_not_flagged():
    assert stale_models({"m.als": {"A.add"}}, FUNCS, ["A.add", "A.count"]) == []


def test_a_model_whose_cited_functions_write_only_in_construction_flags_nothing():
    assert stale_models({"m.tla": {"A.__init__", "A.size"}}, FUNCS, ["B.load", "C.run"]) == []


@needs_java
def test_java_a_rename_beside_a_modelled_index_is_flagged(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(FIX / "java" / "stale" / "base", base)
    shutil.copytree(FIX / "java" / "stale" / "head", head)
    from deixon_engine.refine.begin import note_stateless
    for r in (base, head):
        (r / ".deixon").mkdir()
        shutil.copy(FIX / "java" / "stale" / "UsersStruct.als", r / ".deixon")
    note_stateless(str(base), "stale-model tests run outside a run")
    rv = TOOLS["review_diff"].fn(base_root=str(base), head_root=str(head), service="s3", profile="library")
    got = [(x["model"], x["function"], x["writes"]) for x in rv["stale_models"]["models"]]
    assert got == [(".deixon/UsersStruct.als", "s3.Users.rename", ["s3.Users.nameOf"])]


def test_python_a_rename_beside_a_modelled_index_is_flagged(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(FIX / "python" / "stale" / "base", base)
    shutil.copytree(FIX / "python" / "stale" / "head", head)
    from deixon_engine.refine.begin import note_stateless
    for r in (base, head):
        (r / "acct" / ".deixon").mkdir()
        shutil.copy(FIX / "python" / "stale" / "UsersIndex.tla", r / "acct" / ".deixon")
    note_stateless(str(base), "stale-model tests run outside a run")
    rv = TOOLS["review_diff"].fn(base_root=str(base), head_root=str(head), service="acct", profile="library")
    got = [(x["model"], x["function"], x["writes"]) for x in rv["stale_models"]["models"]]
    assert got == [("acct/.deixon/UsersIndex.tla", "acct.users.Users.rename", ["acct.users.Users.by_id"])]

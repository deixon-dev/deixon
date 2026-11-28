"""The lazy check. Fixture ``tests/fixtures/python/lazy``: ``base``
bumps a counter under a lock in the worker and the caller, ``head`` drops the caller's lock; ``spec/CounterLost`` is
a lost-update spec of the two."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.review.diff import touched_symbols
from deixon_engine.review.lazy import classify
from deixon_engine.review.touched import touched_proposals

FIX = Path(__file__).parent / "fixtures" / "python" / "lazy"
SPEC, CFG = "cnt/.deixon/CounterLost.tla", "cnt/.deixon/CounterLost.cfg"


@pytest.fixture(scope="module")
def tools():
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture
def trees(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    for v in ("base", "head"):
        shutil.copytree(FIX / v, tmp_path / v)
        note_stateless(str(tmp_path / v), "lazy tests run outside a run")
    sd = tmp_path / "head" / "cnt" / ".deixon"
    sd.mkdir()
    for f in ("CounterLost.tla", "CounterLost.cfg"):
        shutil.copy(FIX / "spec" / f, sd / f)
    return tmp_path / "base", tmp_path / "head"


def test_lazy_check_writes_the_touched_slice_s_skeleton_and_its_templates(tools, trees):
    base, head = trees
    r = tools["lazy_check"].fn(base_root=str(base), head_root=str(head))
    (s,) = r["slices"]
    assert s["how"] == "writes its state" and s["touched_by"] == ["cnt.counter.Counter.bump"]
    assert Path(s["path"]).read_text() == s["text"] and "@code cnt.counter.Counter.count" in s["text"]
    assert {t["meta_pattern"] for t in s["templates"]} >= {"data-consistency"}
    assert s["module"] == "CounterCount"            # named from the slice's state, not its bundle


def test_confirm_on_both_classes_a_dropped_lock_as_introduced(tools, trees):
    base, head = trees
    r = tools["confirm_on_both"].fn(base_root=str(base), head_root=str(head), bundle="cnt", spec=SPEC, cfg=CFG)
    assert (r["class"], r["head"]["verdict"], r["base"]["verdict"]) == ("introduced", "confirmed", "refuted")


def test_the_same_spec_on_the_trees_swapped_is_fixed(tools, trees):
    base, head = trees
    shutil.copytree(head / "cnt" / ".deixon", base / "cnt" / ".deixon")      # the spec is the new head's
    r = tools["confirm_on_both"].fn(base_root=str(head), head_root=str(base), bundle="cnt", spec=SPEC, cfg=CFG)
    assert r["class"] == "fixed"


def test_a_lazy_record_sets_the_touched_status(tools, trees):
    base, head = trees
    flags = touched_proposals(head, build_index(str(head)), touched_symbols(build_index(str(base)),
                                                                             build_index(str(head))))["proposals"]
    pid = flags[0]["id"]
    tools["confirm_on_both"].fn(base_root=str(base), head_root=str(head), bundle="cnt", spec=SPEC, cfg=CFG,
                                proposal=pid)
    again = touched_proposals(head, build_index(str(head)), flags[0]["touched_by"])["proposals"]
    assert again[0]["status"] == "lazy-checked: introduced"
    assert json.loads((head / ".deixon" / "slices" / "lazy.jsonl").read_text().splitlines()[-1])["id"] == pid


@pytest.mark.parametrize("head, base, cls", [
    ("confirmed", "refuted", "introduced"), ("refuted", "confirmed", "fixed"), ("confirmed", "confirmed", "existing"),
    ("refuted", "refuted", "neither"), ("uncertain", "refuted", "open"), ("confirmed", "mismatch", "open"),
])
def test_classify(head, base, cls):
    assert classify(head, base) == cls


def test_l2b_base_always_gets_head_s_current_spec(tools, trees):
    base, head = trees
    sd = base / "cnt" / ".deixon"
    sd.mkdir()
    (sd / "CounterLost.tla").write_text("---- MODULE CounterLost ----\n====\n")       # a stale copy from an earlier run
    r = tools["confirm_on_both"].fn(base_root=str(base), head_root=str(head), bundle="cnt", spec=SPEC, cfg=CFG)
    assert r["class"] == "introduced" and r["base_copy"][SPEC] == "replaced (base's copy differed)"
    assert (sd / "CounterLost.tla").read_text() == (head / SPEC).read_text()

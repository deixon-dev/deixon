"""The lazy check takes structural proposals: an Alloy skeleton
of the class on each tree, and ``alloy_on_both`` classes the two agent-written models (violated standing for
confirmed), records the class, and labels it model-level."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR
from deixon_engine.mcp.server import build_server

FIX = Path(__file__).parent / "fixtures"
TIERS = FIX / "alloy" / "tiers"
TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools
needs_java = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
IMPORTER = """package st;

public class Importer {
    private final Tiers tiers;

    public Importer(Tiers tiers) {
        this.tiers = tiers;
    }

    public void apply(String tier, String parent) {
        tiers.reparent(tier, parent);
    }
}
"""


@pytest.fixture
def change(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(FIX / "java" / "structural", base)
    shutil.copytree(FIX / "java" / "structural", head)
    (head / "src/main/java/st/Importer.java").write_text(IMPORTER)
    from deixon_engine.refine.begin import note_stateless
    for r in (base, head):
        note_stateless(str(r), "structural tests run outside a run")
    return base, head


def tiers_id(head: Path) -> str:
    d = TOOLS["propose_slices"].fn(root=str(head), limit=None)
    return next(p["id"] for p in d["structural_proposals"] if p["structure"]["class"] == "st.Tiers")


@needs_java
def test_a_structural_proposal_gets_an_alloy_skeleton_on_both_trees(change):
    base, head = change
    pid = tiers_id(head)
    s = TOOLS["lazy_check"].fn(base_root=str(base), head_root=str(head), proposal=pid)["slices"][0]
    assert s["kind"] == "alloy" and s["pattern"] == "hierarchy-containment"
    assert Path(s["head_path"]).is_file() and Path(s["base_path"]).is_file()
    assert s["head_path"].endswith(".als") and "sig State" in s["text"]
    assert not list(Path(s["head_path"]).parent.glob("*.tla"))


def models(base: Path, head: Path, b: str, h: str) -> None:
    shutil.copy(TIERS / b, base / "model.als")
    shutil.copy(TIERS / h, head / "model.als")


def both(base, head, pid=None):
    return TOOLS["alloy_on_both"].fn(base_root=str(base), head_root=str(head), base_model="model.als",
                                     head_model="model.als", proposal=pid)


@needs_java
def test_held_at_base_and_violated_at_head_is_introduced_and_recorded(change):
    base, head = change
    pid = tiers_id(head)
    models(base, head, "base.als", "head.als")
    r = both(base, head, pid)
    assert (r["class"], r["base"]["verdict"], r["head"]["verdict"]) == ("introduced", "holds", "violated")
    assert r["evidence"].startswith("model-level") and r["head"]["counterexample"]
    rv = TOOLS["review_diff"].fn(base_root=str(base), head_root=str(head), service="st", profile="library")
    status = {p["id"]: p["status"] for p in rv["touched_proposals"]["proposals"]}
    assert status[pid] == "lazy-checked: introduced"


def test_both_holding_is_neither_and_a_rejected_model_is_open(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    base, head = tmp_path / "base", tmp_path / "head"
    base.mkdir()
    head.mkdir()
    note_stateless(str(base), "structural tests run outside a run")
    models(base, head, "base.als", "base.als")
    assert both(base, head)["class"] == "neither"
    text = (TIERS / "base.als").read_text()
    (head / "model.als").write_text(text.replace("-- @code", "-- (no source)"))      # code mode refuses it
    r = both(base, head)
    assert (r["class"], r["head"]["verdict"]) == ("open", "open")

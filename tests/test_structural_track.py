"""The structural track: co-write, parent link and invariant doc,
for Java (the extractor's rows) and Python (the AST), returned under ``structural_proposals``, with each writer's
outside callers so the review flags a change that adds one. Fixtures ``tests/fixtures/{java,python}/structural``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract
from deixon_engine.index.structure import java_structural, python_structural
from deixon_engine.index.tree import tree_index
from deixon_engine.mcp.server import build_server
from deixon_engine.survey import slices

FIX = Path(__file__).parent / "fixtures"
JAVA = FIX / "java" / "structural"
PY = FIX / "python" / "structural"
TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools
needs_java = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


@pytest.fixture(scope="module")
def java():
    return {c["class"]: c for c in java_structural(extract(JAVA, JAR), JAVA)}


@pytest.fixture(scope="module")
def python():
    return {c["class"]: c for c in python_structural(tree_index(PY))}


@needs_java
def test_a_tree_shaped_java_class_matches_all_three_rules(java):
    c = java["st.Tiers"]
    assert c["rules"] == ["parent link", "co-write", "invariant doc"]
    assert c["pattern"] == "hierarchy-containment"
    assert c["fields"] == ["parentOf", "tiers"]
    assert c["partial"] == ["st.Tiers.reparent"]


@needs_java
def test_a_map_between_unlinked_strings_is_not_a_parent_link_and_tags_alone_are_nothing(java):
    assert java["st.Layout"]["rules"] == ["co-write"]
    assert java["st.Layout"]["pattern"] == "consistency-coherence"
    assert "st.Tags" not in java


def test_python_co_write_names_the_partial_writer(python):
    c = python["shapes.index.Users"]
    assert c["rules"] == ["co-write"] and c["fields"] == ["by_id", "by_name"]
    assert c["partial"] == ["shapes.index.Users.rename"]
    assert "shapes.index.Cache" not in python          # only __init__ writes both: construction is not a co-write


def test_python_invariant_doc_alone_is_a_candidate_and_a_plain_class_is_not(python):
    c = python["shapes.index.Ledger"]
    assert c["rules"] == ["invariant doc"] and c["fields"] == ["total"]
    assert c["invariant"] == "Every entry is in exactly one account."
    assert "shapes.index.Plain" not in python


def test_python_parent_link_from_an_annotation(python):
    c = python["shapes.index.Node"]
    assert c["rules"] == ["parent link"] and c["pattern"] == "hierarchy-containment"


def _cand(rules=("co-write",), partial=(), functions=("C.m",), **kw):
    d = {"rules": list(rules), "partial": list(partial), "functions": list(functions)}
    d.update(kw)
    return d


def test_evidence_weights_rules_then_partial_writers_reach():
    from deixon_engine.survey.slices import structural_evidence
    assert structural_evidence(_cand(), False) == [2.0]
    assert structural_evidence(_cand(rules=("invariant doc",)), False) == [1.0]
    assert structural_evidence(_cand(rules=("co-write", "invariant doc")), False) == [2.0, 1.0]
    assert structural_evidence(_cand(partial=("C.r",)), False) == [2.0, 0.5]
    assert structural_evidence(_cand(partial=("C.r", "C.s", "C.t")), False) == [2.0, 1.0]
    assert structural_evidence(_cand(functions=("C.a", "C.b", "C.c")), False) == [2.0, 0.5]
    assert structural_evidence(_cand(), True) == [2.0, 0.5]


def test_hints_exclude_invariant_matching_claims():
    from deixon_engine.survey.slices import structural_hints
    inv = {"text": "Every entry is in exactly one account."}
    plain = {"text": "Returns the cached user, if present."}
    assert structural_hints([inv, plain]) == [plain]
    assert structural_hints([inv]) == []


def test_scored_track_orders_by_score_with_fixed_order_ties(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "t"
    shutil.copytree(PY, root)
    note_stateless(str(root), "structural tests run outside a run")
    d = TOOLS["propose_slices"].fn(root=str(root), limit=None)
    st = d["structural_proposals"]
    by_cls = {p["structure"]["class"]: p for p in st}
    assert by_cls["shapes.index.Users"]["score"] > by_cls["shapes.index.Ledger"]["score"]
    assert by_cls["shapes.index.Node"]["score"] > by_cls["shapes.index.Ledger"]["score"]
    assert [p["track_rank"] for p in st] == list(range(1, len(st) + 1))
    assert [p["score"] for p in st] == sorted([p["score"] for p in st], reverse=True)
    assert by_cls["shapes.index.Users"]["eligible"] is True
    assert by_cls["shapes.index.Ledger"]["eligible"] is False
    assert "score=(E+B)*H*P=" in by_cls["shapes.index.Users"]["score_breakdown"]
    assert "E=2.312 (evidence 2.00, 0.50, 0.25)" in by_cls["shapes.index.Users"]["score_breakdown"]


def test_the_track_is_returned_whole_and_reads_nothing_the_others_read(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "t"
    shutil.copytree(PY, root)
    note_stateless(str(root), "structural tests run outside a run")
    d = TOOLS["propose_slices"].fn(root=str(root), limit=None)
    st = d["structural_proposals"]
    assert [p["rank"] for p in st] == list(range(1, len(st) + 1)) and {p["track"] for p in st} == {"structural"}
    assert d["tracks"]["structural"] == {"shown": len(st), "total": len(st)}
    monkeypatch.setattr(slices, "_structural_track", lambda index, facts, **kw: [])
    without = TOOLS["propose_slices"].fn(root=str(root), limit=None)
    key = lambda ps: [(p["id"], p["rank"], p["score"]) for p in ps]                # noqa: E731
    for k in ("scored_proposals", "pattern_proposals", "sequential_proposals"):
        assert key(d[k]) == key(without[k])
    assert without["structural_proposals"] == []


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


@needs_java
def test_a_new_outside_caller_of_a_writer_is_flagged_by_the_review(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(JAVA, base)
    shutil.copytree(JAVA, head)
    (head / "src/main/java/st/Importer.java").write_text(IMPORTER)
    from deixon_engine.refine.begin import note_stateless
    for r in (base, head):
        note_stateless(str(r), "structural tests run outside a run")
    d = TOOLS["propose_slices"].fn(root=str(head), limit=None)
    tiers = next(p for p in d["structural_proposals"] if p["structure"]["class"] == "st.Tiers")
    assert tiers["container_callers"] == {"st.Tiers.reparent": ["st.Importer.apply"]}
    rv = TOOLS["review_diff"].fn(base_root=str(base), head_root=str(head), service="st", profile="library")
    flags = {p["id"]: p for p in rv["touched_proposals"]["proposals"]}
    assert flags[tiers["id"]]["touched_by"] == ["st.Importer.apply"]


def test_same_file_subclass_writer_is_attributed_to_the_base(tmp_path):
    root = tmp_path / "t"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(
        "class Base:\n"
        "    def __init__(self):\n"
        "        self.a = []\n"
        "        self.b = []\n"
        "    def load(self, x):\n"
        "        self.a.append(x)\n"
        "        self.b.append(x)\n"
        "class Sub(Base):\n"
        "    def reset_a(self):\n"
        "        self.a.clear()\n")
    by_cls = {c["class"]: c for c in python_structural(tree_index(root))}
    assert by_cls["pkg.m.Base"]["partial"] == ["pkg.m.Sub.reset_a"]
    assert "pkg.m.Sub.reset_a" in by_cls["pkg.m.Base"]["functions"]


def test_cross_file_subclass_writer_is_out_of_scope(tmp_path):
    root = tmp_path / "t"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(
        "class Base:\n"
        "    def __init__(self):\n"
        "        self.a = []\n"
        "        self.b = []\n"
        "    def load(self, x):\n"
        "        self.a.append(x)\n"
        "        self.b.append(x)\n")
    (root / "pkg" / "n.py").write_text("from pkg.m import Base\n\n\nclass Sub(Base):\n"
                                        "    def reset_a(self):\n        self.a.clear()\n")
    by_cls = {c["class"]: c for c in python_structural(tree_index(root))}
    assert by_cls["pkg.m.Base"]["partial"] == []

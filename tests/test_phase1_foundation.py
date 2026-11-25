"""Phase 1 foundation (survey/store.py, survey/diffmap.py): snapshot round-trip, fingerprint
stability and content-sensitivity, and diff->slice tiers with the index's dotted names."""

from pathlib import Path

from deixon_engine.index.python import build_index
from deixon_engine.survey.diffmap import map_diff_to_slices
from deixon_engine.survey.slices import Proposals, SliceProposal
from deixon_engine.survey.store import SpecStore, tree_fingerprint

A_PY = """CONST = 1

class C:
    def m1(self):
        return 1

    def m2(self):
        return 2

def top():
    return 3
"""


def _tree(root: Path):
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "a.py").write_text(A_PY)
    return build_index(root)


def _proposal(pid: str, functions=(), modules=()) -> SliceProposal:
    return SliceProposal(id=pid, rank=1, score=1.0, why="test", properties=[], state=[],
                         functions=list(functions), writers={}, contexts=[], modules=list(modules),
                         needs_composition=False, sharing_questions=[], gil="unknown", signals=[])


def _dotted(index) -> dict:
    return {s.file: s.name for s in index.symbols.values() if s.kind == "module"}


# ---------------------------------------------------------------- fingerprints


def test_fingerprint_stable_sensitive_and_skips_hidden(tmp_path):
    index = _tree(tmp_path)
    assert tree_fingerprint(tmp_path) == tree_fingerprint(tmp_path)
    other = tree_fingerprint(tmp_path)
    (tmp_path / "pkg" / "a.py").write_text(A_PY.replace("return 1", "return 2"))
    assert tree_fingerprint(tmp_path) != other
    (tmp_path / "pkg" / "a.py").write_text(A_PY)
    assert tree_fingerprint(tmp_path) == other
    hidden = tmp_path / ".deixon"
    hidden.mkdir()
    (hidden / "state.py").write_text("X = 1\n")
    assert tree_fingerprint(tmp_path) == other
    assert index is not None


# ---------------------------------------------------------------- store round-trip


def test_store_round_trip_proposals(tmp_path):
    index = _tree(tmp_path)
    mod = _dotted(index)["pkg/a.py"]
    props = Proposals([_proposal("P1", [f"{mod}.C.m1"], [mod]), _proposal("P2", [], [mod])])
    store = SpecStore(tmp_path / "store")
    record = store.save_snapshot(tmp_path, props, meta={"label": "baseline"})
    assert record["fingerprint"] == tree_fingerprint(tmp_path)
    assert record["format"] == 1 and record["meta"] == {"label": "baseline"}
    assert [p["id"] for p in record["snapshot"]["scored_proposals"]] == ["P1", "P2"]
    assert store.load(record["fingerprint"]) == record
    assert store.has(record["fingerprint"])
    assert not store.has("0" * 64)
    assert store.list_fingerprints() == [record["fingerprint"]]
    assert SpecStore(tmp_path / "missing").list_fingerprints() == []


def test_store_load_missing_raises(tmp_path):
    store = SpecStore(tmp_path / "store")
    try:
        store.load("0" * 64)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("expected FileNotFoundError")


def test_store_accepts_plain_snapshot_dict(tmp_path):
    _tree(tmp_path)
    store = SpecStore(tmp_path / "store")
    record = store.save_snapshot(tmp_path, {"proposals": [{"id": "P1"}], "pattern_proposals": []})
    assert store.load(record["fingerprint"])["snapshot"]["proposals"] == [{"id": "P1"}]


# ---------------------------------------------------------------- diff -> slice map


DIFF = """--- a/pkg/a.py
+++ b/pkg/a.py
@@ -5,0 +5,1 @@
@@ -8,0 +8,1 @@
@@ -1,0 +1,1 @@
--- a/ghost.py
+++ b/ghost.py
@@ -1,0 +1,1 @@
"""


def test_map_diff_tiers_and_unmapped(tmp_path):
    index = _tree(tmp_path)
    mod = _dotted(index)["pkg/a.py"]
    m1, m2 = f"{mod}.C.m1", f"{mod}.C.m2"
    props = [{"id": "P1", "functions": [m1], "modules": [mod]},
             {"id": "P2", "functions": [f"{mod}.elsewhere"], "modules": [mod]},
             {"id": "P3", "functions": ["other.place"], "modules": ["other"]}]
    got = map_diff_to_slices(DIFF, props, index)
    assert [(a["id"], a["tier"]) for a in got["affected"]] == [("P1", "direct"), ("P2", "module")]
    assert got["affected"][0]["functions"] == [m1]
    assert got["affected"][1]["modules"] == [mod]
    assert [(u["function"], u["file"]) for u in got["unmapped_functions"]] == [(m2, "pkg/a.py")]
    assert got["unmapped_files"] == [{"file": "ghost.py", "reason": "no module in index"}]
    assert got["touched_modules"] == [mod]
    assert map_diff_to_slices(DIFF, props, index) == got


def test_map_diff_accepts_snapshot_dict_and_proposals(tmp_path):
    index = _tree(tmp_path)
    mod = _dotted(index)["pkg/a.py"]
    snap = {"proposals": [{"id": "P1", "functions": [f"{mod}.C.m1"], "modules": [mod]}],
            "pattern_proposals": [{"id": "Q1", "functions": [], "modules": ["other"]}]}
    got = map_diff_to_slices(DIFF, snap, index)
    assert [(a["id"], a["tier"]) for a in got["affected"]] == [("P1", "direct")]
    real = Proposals([_proposal("P1", [f"{mod}.C.m1"], [mod])])
    assert map_diff_to_slices(DIFF, real, index)["affected"][0]["id"] == "P1"

"""generate_skeleton warns when the skeleton does not declare the slice's racing state.

A skeleton could miss every one of the slice's state items, while depth spent its slots there anyway. ``slice_coverage`` compares the
slice record's state (plus the writers' items) against the skeleton's declared keys: "covered"
when something is declared, "pruned" when relevance ranked the target out, "disjoint" when it
is nowhere. Warn-only: the tool result carries it, nothing is refused.
"""

from __future__ import annotations

from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tla import generate, slice_coverage


BOX = '''class Box:
    def __init__(self):
        self.items = []

    def put(self, x):
        self.items.append(x)

    def take(self):
        return self.items.pop()
'''

ITEMS = "spkg.box.Box.items"


def _pkg(root: Path) -> None:
    (root / "spkg").mkdir(exist_ok=True)
    (root / "spkg" / "__init__.py").write_text("")
    (root / "spkg" / "box.py").write_text(BOX)


def test_covered_when_all_declared():
    out = slice_coverage([ITEMS], {}, {"declared": {ITEMS: "the slice's state"}})
    assert out["verdict"] == "covered"
    assert out["missing"] == {}


def test_partial_is_covered_with_missing_named():
    out = slice_coverage([ITEMS, "spkg.box.Box.ghost"], {},
                         {"declared": {ITEMS: "x"},
                          "not_declared": {"spkg.box.Box.ghost": ["spkg.box.Box.put"]}})
    assert out["verdict"] == "covered"
    assert out["missing"] == {"spkg.box.Box.ghost": {"where": "not_declared",
                                                     "writers": ["spkg.box.Box.put"]}}
    assert "1 of 2" in out["note"]


def test_pruned_when_relevance_ranked_it_out():
    out = slice_coverage([ITEMS], {}, {"declared": {}, "ranked_out": {ITEMS: "ranked 9 of 8 kept"}})
    assert out["verdict"] == "pruned"
    assert out["missing"][ITEMS]["where"] == "ranked_out"


def test_disjoint_when_absent():
    out = slice_coverage([ITEMS], {}, {"declared": {"spkg.box.Box.other": "x"}})
    assert out["verdict"] == "disjoint"
    assert out["missing"][ITEMS] == {"where": "absent", "reason": "no listed function writes it"}


def test_no_state_is_covered():
    out = slice_coverage([], {}, {"declared": {}})
    assert (out["verdict"], out["missing"]) == ("covered", {})


def test_writers_items_join_the_want_set():
    out = slice_coverage([ITEMS], {"spkg.box.Box.extra": ["spkg.box.Box.put"]},
                         {"declared": {ITEMS: "x"}})
    assert out["verdict"] == "covered"
    assert set(out["slice_state"]) == {ITEMS, "spkg.box.Box.extra"}
    assert out["missing"]["spkg.box.Box.extra"]["where"] == "absent"


def test_canon_and_display_forms_compare_equal():
    info = {"declared": {"pkg.m.f.obj.attr": "x"}}   # display form of the colon key
    out = slice_coverage(["pkg.m.Alias.attr"], {}, info, canon=lambda s: "pkg.m.f:obj.attr")
    assert out["verdict"] == "covered"


def test_generate_integration_covered(tmp_path: Path):
    _pkg(tmp_path)
    index = build_index(tmp_path)
    facts = concurrency_facts(index)
    sk = generate(index, ("spkg",), functions=["spkg.box.Box.put", "spkg.box.Box.take"],
                  module="Sl", state=[ITEMS], facts=facts)
    out = slice_coverage([ITEMS], {}, sk.slice, facts.canonical)
    assert out["verdict"] == "covered"


DFK = '''class DFK:
    def __init__(self):
        self.tasks = {}

    def submit(self, tid):
        rec = {"status": "new"}
        self.tasks[tid] = rec
        self.launch(rec)

    def launch(self, rec):
        if rec["status"] == "new":
            rec["status"] = "run"
'''


def test_generate_integration_elem_state(tmp_path: Path):
    # an elements' state (``DFK.tasks[]``) declares one variable for one element; @code
    # cites the container (the lint's symbol), and the name stays distinct from the container's
    (tmp_path / "spkg").mkdir(exist_ok=True)
    (tmp_path / "spkg" / "__init__.py").write_text("")
    (tmp_path / "spkg" / "dfk.py").write_text(DFK)
    index = build_index(tmp_path)
    facts = concurrency_facts(index)
    assert "spkg.dfk.DFK.tasks[]" in {c.state for c in facts.candidates}
    sk = generate(index, ("spkg",), functions=["spkg.dfk.DFK.launch"],
                  module="Sl", state=["spkg.dfk.DFK.tasks[]"], facts=facts)
    assert "tasks_elem" in sk.text
    assert "@code spkg.dfk.DFK.tasks" in sk.text
    assert "per element of spkg.dfk.DFK.tasks" in sk.text


def test_generate_integration_ghost_is_absent(tmp_path: Path):
    _pkg(tmp_path)
    index = build_index(tmp_path)
    facts = concurrency_facts(index)
    sk = generate(index, ("spkg",), functions=["spkg.box.Box.put", "spkg.box.Box.take"],
                  module="Sl", state=[ITEMS], facts=facts)
    out = slice_coverage([ITEMS], {"spkg.box.Box.ghost": ["spkg.box.Box.put"]}, sk.slice,
                         facts.canonical)
    assert out["verdict"] == "covered"
    assert out["missing"]["spkg.box.Box.ghost"]["where"] == "absent"

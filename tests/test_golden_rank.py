"""Golden ranking tiers and renderer (deixon_engine.guard.rank)."""

import sys
from pathlib import Path


from deixon_engine.guard.rank import rank_items, render  # noqa: E402


def props(state, writers):
    return [{"state": [state], "writers": {state: writers}, "functions": writers}]


def test_property_flip_is_blocking_and_first():
    cd = {"new_keys": [], "changed_keys": [], "vanished_keys": []}
    items = rank_items(cd, [], [], [{"state": "a.B.x", "kind": "gil_unreachable",
                                     "parent": True, "fix": False}])
    assert items[0]["tier"] == "blocking"


def test_property_improvement_is_not_an_item():
    cd = {"new_keys": [], "changed_keys": [], "vanished_keys": []}
    assert rank_items(cd, [], [], [{"state": "a.B.x", "kind": "gil_unreachable",
                                    "parent": False, "fix": True}]) == []


def test_new_slice_and_new_writer_are_warn_drift_is_fyi():
    cd = {"new_keys": [["a.B.new"]], "changed_keys": [["a.B.x"], ["a.B.y"]],
          "vanished_keys": [["a.B.gone"]]}
    before = props("a.B.x", ["f1"]) + props("a.B.y", ["f2"])
    after = props("a.B.x", ["f1", "f3"]) + props("a.B.y", ["f2"])
    items = rank_items(cd, before, after)
    by = {(i["state"][0], i["change"]): i["tier"] for i in items}
    assert by[("a.B.new", "new-slice")] == "warn"
    assert by[("a.B.x", "new-writer")] == "warn"
    assert by[("a.B.y", "drift")] == "fyi"
    assert by[("a.B.gone", "vanished-slice")] == "fyi"


def test_render_is_silent_when_empty_and_collapses_fyi():
    assert "no temporal or structural change" in render("subj", [])
    cd = {"new_keys": [], "changed_keys": [[f"a.B.s{n}"] for n in range(8)],
          "vanished_keys": []}
    props8 = [{"state": [f"a.B.s{n}"], "writers": {}, "functions": []} for n in range(8)]
    out = render("subj", rank_items(cd, props8, props8))
    assert "further drifted slice(s), collapsed" in out
    assert out.count("FYI") == 6  # 5 shown + 1 collapse line

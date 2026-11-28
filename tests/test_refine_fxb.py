"""New-feature grounding additions: prose ``@grounded`` markers, home-local interface
fallback, automatic golden verification, partial disclosure.

The grounding contract (spec tags, published resolution, cfg-listed re-checks,
refusals) is pinned by tests/test_workflow_grounding.py, untouched here. These
tests stage the feat-grounded fixture the same way (plus prose markers) and pin
only the merged additions.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.workflow.grounding import GroundingRefused, check_grounding

FIX = Path(__file__).parent / "fixtures" / "fx" / "feat-grounded"


@pytest.fixture()
def staged(tmp_path):
    home = tmp_path / ".deixon" / "features" / "counter-feat"
    home.mkdir(parents=True)
    for f in ("CounterI.tla", "FeatureCheck.tla", "FeatureCheck.cfg",
              "golden.json", "model.als", "requirements.md"):
        shutil.copy(FIX / f, home / f)
    store = tmp_path / ".deixon" / "interfaces" / "counter"
    store.mkdir(parents=True)
    shutil.copy(FIX / "CounterI.tla", store / "CounterI.tla")
    p = home / "FeatureCheck.tla"
    p.write_text(p.read_text().replace("Rising == [][n' >= n]_n",
                                       "Rising == [][n' >= n]_n\n\nTypesOK == n \\in 0..2"))
    c = home / "FeatureCheck.cfg"
    c.write_text(c.read_text() + "INVARIANT TypesOK\n")
    (home / "requirements.md").write_text(
        "# Counter feature\n\nR1. Pressing Count always raises the total.\n\n"
        "## Context\n\nC1. The counter shows 0 to 2. @grounded CounterI:Inc\n")
    return tmp_path, home


def test_prose_markers_ground_like_spec_tags(staged):
    root, home = staged
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json",
                          requirements=home / "requirements.md")
    assert out["grounded"] == [{"target": "CounterI:Inc", "source": "published"}]
    assert out["grounded_reqs"] == {"C1": "CounterI:Inc"}
    assert out["outcome"] == "violated" and out["violated"] == "Rising"


def test_missing_record_is_disclosed_as_partial(staged):
    root, home = staged
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json",
                          requirements=home / "requirements.md")
    assert "no interface record" in out["partial"]["CounterI:Inc"]


def test_full_record_stays_quiet_partial_one_is_named(staged, tmp_path):
    import json as _json
    root, home = staged
    rec = tmp_path / ".deixon" / "interfaces" / "counter" / "interface.json"
    rec.write_text(_json.dumps({"bundle": "counter", "module": "CounterI", "version": "v",
                                "partial": False, "operations": ["Inc"], "unmodelled": [],
                                "clients": {}, "owner": None}))
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json",
                          requirements=home / "requirements.md")
    assert "partial" not in out
    rec.write_text(_json.dumps({"bundle": "counter", "module": "CounterI", "version": "v",
                                "partial": True, "operations": ["Inc"], "unmodelled": ["Reset"],
                                "clients": {}, "owner": None}))
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json",
                          requirements=home / "requirements.md")
    assert out["partial"]["CounterI:Inc"] == \
        "CounterI is partial: models Inc; unmodelled: Reset"


def test_unlisted_golden_is_flagged_and_verified(staged):
    root, home = staged
    (home / "requirements.md").write_text("R1. X. @grounded golden:Cap\n")
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json",
                          requirements=home / "requirements.md")
    assert out["not_rechecked"] == ["Cap"]
    assert out["golden_auto"] == {"Cap": "holds"}


def test_broken_golden_auto_verdict_is_violated(staged):
    root, home = staged
    (home / "CounterI.tla").write_text(
        (home / "CounterI.tla").read_text().replace("====\n", "\nFloor == n >= 1\n====\n"))
    store = json.loads((home / "golden.json").read_text())
    store["properties"].append({"id": "Floor", "spec": "CounterI.tla", "cfg": "CounterI.cfg",
                                "lang": "tla", "verdict_at_approve": "holds", "inputs": "fixture"})
    (home / "golden.json").write_text(json.dumps(store))
    (home / "requirements.md").write_text("R1. X. @grounded golden:Floor\n")
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json",
                          requirements=home / "requirements.md")
    assert out["golden_auto"] == {"Floor": "violated"}


def test_prose_multiple_markers_refused(staged):
    root, home = staged
    (home / "requirements.md").write_text("R1. X. @grounded A:B @grounded golden:C\n")
    with pytest.raises(GroundingRefused, match="at most one"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json",
                        requirements=home / "requirements.md")


def test_prose_malformed_marker_refused(staged):
    root, home = staged
    (home / "requirements.md").write_text("R1. X. @grounded\n")
    with pytest.raises(GroundingRefused, match="malformed"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json",
                        requirements=home / "requirements.md")


def test_prose_unknown_operation_refused(staged):
    root, home = staged
    (home / "requirements.md").write_text("C1. X. @grounded CounterI:Nope\n")
    with pytest.raises(GroundingRefused, match="no operation"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json",
                        requirements=home / "requirements.md")


def test_prose_unpublished_interface_refused(staged):
    root, home = staged
    (home / "requirements.md").write_text("C1. X. @grounded Elsewhere:Inc\n")
    with pytest.raises(GroundingRefused, match="unpublished"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json",
                        requirements=home / "requirements.md")


def test_prose_unaccepted_golden_refused(staged):
    root, home = staged
    (home / "requirements.md").write_text("C1. X. @grounded golden:Nope\n")
    with pytest.raises(GroundingRefused, match="never accepted"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json",
                        requirements=home / "requirements.md")


def test_markers_parse_and_strip():
    from deixon_engine.refine.requirements import read_requirements
    reqs = read_requirements("R1. X. @grounded CounterI:Inc\n\n## Context\n\nC1. Y.\nC1 tail @grounded golden:Cap\n")
    assert reqs.items["R1"].grounded == ("CounterI:Inc",)
    assert "@grounded" not in reqs.items["R1"].sentence
    assert reqs.items["C1"].grounded == ("golden:Cap",)

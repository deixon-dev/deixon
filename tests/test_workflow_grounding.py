"""E2 grounding.

Fixtures: tests/fixtures/fx/feat-grounded (violation only the code has),
plus staged variants. The tests stage the fixture under
.deixon/features/<name>/ with a published-interfaces store and a golden
store, then tag, check, and refuse.
"""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.lints.tla import lint_grounded_tags
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tla.text import load_module
from deixon_engine.workflow.grounding import GroundingRefused, check_grounding

FIX = Path(__file__).parent / "fixtures" / "fx" / "feat-grounded"


def _stage(tmp_path, name="counter-feat"):
    home = tmp_path / ".deixon" / "features" / name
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
    return tmp_path, home


def _tag(home, text="\\* @grounded CounterI:Inc"):
    p = home / "FeatureCheck.tla"
    t = p.read_text()
    assert "\\* R1, checked against" in t
    p.write_text(t.replace("\\* R1, checked against",
                           f"{text}\n\\* R1, checked against"))


def test_grounded_violation_found_through_the_interface(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home)
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json")
    assert out["grounded"] == [{"target": "CounterI:Inc", "source": "published"}]
    assert out["outcome"] == "violated" and out["violated"] == "Rising"
    assert out["rechecked"] == [] and out["not_rechecked"] == []
    assert "stated context only" in out["alloy"]


def test_golden_named_and_listed_is_rechecked(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home, "\\* @grounded CounterI:Inc\n\\* @grounded golden:Cap")
    p = home / "FeatureCheck.tla"
    t = p.read_text()
    p.write_text(t.replace("Rising == [][n' >= n]_n",
                           "Rising == [][n' >= n]_n\n\n\\* @grounded golden:Cap\nCap == n \\in 0..2"))
    c = home / "FeatureCheck.cfg"
    c.write_text(c.read_text() + "INVARIANT Cap\n")
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json")
    assert out["rechecked"] == ["Cap"] and out["not_rechecked"] == []
    assert out["violated"] == "Rising"


def test_golden_named_but_unlisted_is_flagged(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home, "\\* @grounded CounterI:Inc\n\\* @grounded golden:Cap")
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json")
    assert out["rechecked"] == [] and out["not_rechecked"] == ["Cap"]


def test_clean_feature_grounds_with_no_violation(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home)
    p = home / "FeatureCheck.tla"
    p.write_text(p.read_text().replace("Rising == [][n' >= n]_n",
                                       "Rising == [][n' >= n \\/ n' = 0]_n"))
    out = check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                          home / "FeatureCheck.cfg", store=home / "golden.json")
    assert out["outcome"] != "violated" and out["violated"] is None


def test_unknown_interface_operation_is_refused(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home, "\\* @grounded CounterI:Nope")
    with pytest.raises(GroundingRefused, match="no operation"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json")


def test_unpublished_interface_is_refused(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home, "\\* @grounded Elsewhere:Inc")
    with pytest.raises(GroundingRefused, match="unpublished"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json")


def test_unaccepted_golden_property_is_refused(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home, "\\* @grounded CounterI:Inc\n\\* @grounded golden:Nope")
    with pytest.raises(GroundingRefused, match="never accepted"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json")


def test_restated_interface_is_refused(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home)
    p = home / "FeatureCheck.tla"
    t = p.read_text()
    assert "I == INSTANCE CounterI" in t
    p.write_text(t.replace("I == INSTANCE CounterI\n", "").replace("I!Inc", "n' = n + 1"))
    with pytest.raises(GroundingRefused, match="instead of instancing"):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                        home / "FeatureCheck.cfg", store=home / "golden.json")


def test_files_outside_the_feature_are_refused(tmp_path):
    root, home = _stage(tmp_path)
    outside = tmp_path / "FeatureCheck.tla"
    shutil.copy(home / "FeatureCheck.tla", outside)
    with pytest.raises(Refusal, match="outside"):
        check_grounding(root, "counter-feat", outside, home / "FeatureCheck.cfg",
                        store=home / "golden.json")


def test_accepted_refuses_an_unreadable_store(tmp_path):
    from deixon_engine.workflow.grounding import _accepted
    with pytest.raises(GroundingRefused, match="unreadable"):
        _accepted(tmp_path / "missing.json")


def test_malformed_grounded_tag_is_linted(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home, "\\* @grounded justaword")
    mod = load_module(home / "FeatureCheck.tla")
    cfg = load_cfg(home / "FeatureCheck.cfg")
    codes = [f.code for f in lint_grounded_tags(mod, cfg)]
    assert codes == ["TAG-GROUNDED-FORM"]


def test_two_prose_markers_on_one_requirement_is_refused(tmp_path):
    # Rule 2 cover for _prose_targets: at most one marker each.
    from deixon_engine.workflow.grounding import _prose_targets
    req = tmp_path / "req.md"
    req.write_text("R1. The pool closes cleanly. @grounded Pool:Close @grounded Pool:Stop\n")
    with pytest.raises(GroundingRefused, match="at most one"):
        _prose_targets(req)

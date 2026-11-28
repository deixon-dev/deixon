"""refine/compose.py: merge edited per-feature docs, cross-feature tags, regression pins."""

import shutil

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.refine.compose import check_pins, cross_tags, merge_edited, pin_feature
from deixon_engine.refine.requirements import read_requirements

BASE = "## Feature loans\n\nR1. Members borrow books.\n\n## Feature fines\n\nR2. Fines accrue daily.\n"


def test_merge_edited_rewrites_sentences_under_their_headings():
    out = merge_edited(BASE, {"loans": "R1. Members borrow books for two weeks.\n"})
    assert read_requirements(out).items["R1"].sentence == "Members borrow books for two weeks."
    assert read_requirements(out).items["R2"].sentence == "Fines accrue daily."
    assert read_requirements(out).items["R1"].feature == "loans"


def test_merge_edited_refuses_shared_and_unknown_ids():
    with pytest.raises(Refusal, match="two features"):
        merge_edited(BASE, {"loans": "R1. A.\n", "fines": "R1. B.\n"})
    with pytest.raises(Refusal, match="not in the composed document"):
        merge_edited(BASE, {"loans": "R9. Invented.\n"})


def test_cross_tags_finds_requirements_two_models_carry():
    a = "module a\n-- @req R1\nfact A { some univ }\n-- @req R2\nfact B { some univ }\n"
    b = "module b\n-- @req R2\nfact C { some univ }\n"
    assert cross_tags({"loans": a, "fines": b}) == {"R2": ["fines", "loans"]}
    assert cross_tags({"loans": a}) == {}


def test_cross_tags_refuses_unparseable_model():
    with pytest.raises(Refusal, match="no paragraphs"):
        cross_tags({"bad": "this is not alloy at all {{{{"})


@pytest.fixture
def pair(tmp_path, fix):
    shutil.copy(fix / "refine" / "library.md", tmp_path / "library.md")
    shutil.copy(fix / "refine" / "library.als", tmp_path / "library.als")
    return tmp_path


def test_pin_and_check_round_trip(pair):
    out = pin_feature(pair, "loans", pair / "library.als", pair / "library.md")
    assert out["feature"] == "loans"
    assert check_pins(pair) == {"ok": True, "checked": ["loans"], "broken": [], "moved": []}


def test_pin_refuses_a_pair_that_is_not_done(pair):
    (pair / "library.md").write_text((pair / "library.md").read_text() + "R9. Uncarried rule.\n")
    with pytest.raises(Refusal, match="not done"):
        pin_feature(pair, "loans", pair / "library.als", pair / "library.md")


def test_check_pins_reports_a_later_breakage(pair):
    pin_feature(pair, "loans", pair / "library.als", pair / "library.md")
    (pair / "library.als").write_text((pair / "library.als").read_text() + "fact Broken { no univ }\n")
    res = check_pins(pair)
    assert res["ok"] is False and [b["feature"] for b in res["broken"]] == ["loans"]


def test_check_pins_reports_moved_but_passing_bytes(pair):
    pin_feature(pair, "loans", pair / "library.als", pair / "library.md")
    (pair / "library.als").write_text((pair / "library.als").read_text() + "// a comment\n")
    res = check_pins(pair)
    assert res["ok"] is True and res["moved"] == ["loans"]


def test_pin_tools_round_trip_through_the_server(pair):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    note_stateless(str(pair), "compose tests run outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["pin_feature"].fn(root=str(pair), feature="loans", model=str(pair / "library.als"),
                                  requirements=str(pair / "library.md"))
    assert out["feature"] == "loans"
    assert tools["check_pins"].fn(root=str(pair))["ok"] is True

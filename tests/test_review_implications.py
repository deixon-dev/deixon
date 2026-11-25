"""A review says what each broken or restored property means.

TLA+ cases use the shop fixture (the lost update in ``InventoryService.reserve``); the Alloy case uses the Java
walkthrough ``Venue``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.compose.interfaces import publish_interface
from deixon_engine.deploy.infer import propose
from deixon_engine.index.python import build_index
from deixon_engine.outline import NOT_EXECUTED
from deixon_engine.review.diff import review
from deixon_engine.review.implications import DEADLOCK_CLAIM, IN_WORDS_OWED, tla_entry

from test_change_review import FIX, IFACE, INV, SERVICE, _edit, _fix_the_lost_update

CLAIM = "Catalogue property (lost update): every unit sold left the stock."


def _trees(tmp_path: Path, *, strip_claim: bool = False) -> tuple[Path, Path]:
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    if strip_claim:
        _edit(base, INV, f"\\* {CLAIM}\n", "")
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)
    head = tmp_path / "head"
    shutil.copytree(base, head)
    return base, head


def _only(r: dict) -> dict:
    assert len(r["implications"]) == 1, r["implications"]
    return r["implications"][0]


def test_a_fix_says_what_it_stops_from_the_base_side(tmp_path):
    base, head = _trees(tmp_path)
    _fix_the_lost_update(head)
    e = _only(review(base, head, service="shop", profile="prod"))
    assert (e["property"], e["effect"], e["origin"], e["spec"]) == ("NoOversell", "restores", "resolved", INV)
    assert e["claim"] == CLAIM and e["claim_missing"] is False
    cx = e["counterexample"]
    assert cx["side"] == "base"
    assert any("Read(1) [code: InventoryService.reserve]" in s for s in cx["steps"])       # the base's own actions
    assert "Steps: Read 1, then Read 2, then Write 1, then Write 2" in cx["scenario"]
    assert "Result: NoOversell is broken" in cx["scenario"] and "sold: 2" in cx["scenario"]
    assert e["code"] == [{"symbol": "shop.inventory.service.InventoryService.reserve",
                          "file": SERVICE, "line": 14}]
    assert e["in_words_owed"] == IN_WORDS_OWED


def test_a_break_says_what_it_allows_from_the_head_side(tmp_path):
    fixed, buggy = _trees(tmp_path)
    _fix_the_lost_update(fixed)
    r = review(fixed, buggy, service="shop", profile="prod")       # the change reintroduces the race
    assert r["breaks"] == ["NoOversell"]
    e = _only(r)
    assert (e["effect"], e["origin"]) == ("breaks", "introduced")
    assert e["counterexample"]["side"] == "head"
    assert any("Write(2)" in s for s in e["counterexample"]["steps"])


def test_the_outline_is_in_the_trees_language_and_not_executed(tmp_path):
    base, head = _trees(tmp_path)
    _fix_the_lost_update(head)
    e = _only(review(base, head, service="shop", profile="prod"))
    assert e["test_outline_language"] == "python" and e["test_outline_reason"] is None
    o = e["test_outline"]
    assert NOT_EXECUTED in o and 'pytest.skip("static outline, not executed")' in o
    assert "(review counterexample Inventory-NoOversell)" in o and "static confirmation" not in o
    assert "not confirmed against the code" in o
    assert "('1', 'Read'),  # shop/inventory/service.py:14 (reserve)" in o
    assert "# - pc " not in o                                        # the program counter is not an assertion


def test_a_property_without_a_claim_says_so(tmp_path):
    base, head = _trees(tmp_path, strip_claim=True)
    _fix_the_lost_update(head)
    e = _only(review(base, head, service="shop", profile="prod"))
    assert e["claim"] == "" and e["claim_missing"] is True


def test_an_unchanged_verdict_has_no_implications(tmp_path):
    base, head = _trees(tmp_path)
    _edit(head, SERVICE, "        return 0 if row is None else row[0]", "        return row[0] if row else 0")
    r = review(base, head, service="shop", profile="dev")
    assert r["breaks"] == [] and r["restores"] == [] and r["implications"] == []


def test_a_failure_both_sides_share_has_no_implications(tmp_path):
    """Under prod the race is in base and head alike: pre-existing, so not this change's to explain."""
    base, head = _trees(tmp_path)
    _edit(head, SERVICE, "        return 0 if row is None else row[0]", "        return row[0] if row else 0")
    r = review(base, head, service="shop", profile="prod")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["origins"][INV] == "pre-existing"
    assert r["implications"] == []


def test_without_a_resolved_language_there_is_no_outline_and_a_reason(tmp_path):
    base, _ = _trees(tmp_path)
    index = build_index(base)
    model = propose(base, "shop", index=index)["prod"]             # prod: two copies, so the race is reachable
    _, run, _ = check_module_spec(index, ("shop.inventory",), base / INV, (base / INV).with_suffix(".cfg"), model,
                                  falsify=False)
    assert run.trace
    e = tla_entry("NoOversell", "breaks", INV, "introduced", run, base / INV, None)   # nothing resolves to a file
    assert e["test_outline"] is None and "no outline renderer" in e["test_outline_reason"]
    assert e["code"] and all(c["file"] is None for c in e["code"])
    assert e["counterexample"]["scenario"].startswith("Start: ")


def test_deadlock_freedom_carries_its_fixed_claim(tmp_path):
    base, _ = _trees(tmp_path)
    e = tla_entry("deadlock-freedom", "breaks", INV, "introduced", None, base / INV, None)
    assert e["claim"] == DEADLOCK_CLAIM and e["claim_missing"] is False
    assert e["counterexample"] is None and "no trace" in e["test_outline_reason"]


# -- Alloy (the Java walkthrough; needs Java) ---------------------------------------------------------------------

from test_review_alloy import _tree as _als_tree, pytestmark as _als_mark  # noqa: E402


@_als_mark
def test_an_alloy_break_carries_its_claim_and_instance(tmp_path):
    base = _als_tree(tmp_path / "b", "Venue.v2.java", "VenueStruct.fixed.als")
    head = _als_tree(tmp_path / "h", "Venue.v2.java", "VenueStruct.bug.als")
    r = review(base, head, service="tix")
    e = next(x for x in r["implications"] if x["property"] == "NoDangling")
    assert (e["effect"], e["lang"], e["counterexample"]["side"]) == ("breaks", "alloy", "head")
    assert e["claim"].startswith("Every seat is in exactly one section's seat set")
    assert e["counterexample"]["steps"]                               # the instance, as lines
    assert e["origin"] == "introduced"
    assert [(c["symbol"], c["file"]) for c in e["code"]] == [
        ("com.example.tix.Venue.addSeat", "src/main/java/com/example/tix/Venue.java"),
        ("com.example.tix.Venue.moveSeat", "src/main/java/com/example/tix/Venue.java")]
    assert all(c["line"] for c in e["code"])
    assert e["test_outline"] is None and "snapshot" in e["test_outline_reason"]


@_als_mark
def test_an_alloy_restore_reads_the_base_instance(tmp_path):
    base = _als_tree(tmp_path / "b", "Venue.v1.java", "VenueStruct.bug.als")
    head = _als_tree(tmp_path / "h", "Venue.v2.java", "VenueStruct.fixed.als")
    e = next(x for x in review(base, head, service="tix")["implications"] if x["property"] == "NoDangling")
    assert (e["effect"], e["counterexample"]["side"]) == ("restores", "base") and e["counterexample"]["steps"]
    assert e["origin"] == "resolved"


# -- item 6 holes ----------------------------------------------------------------------------------


@_als_mark
def test_an_alloy_break_carries_a_plain_words_scenario(tmp_path):
    base = _als_tree(tmp_path / "b", "Venue.v2.java", "VenueStruct.fixed.als")
    head = _als_tree(tmp_path / "h", "Venue.v2.java", "VenueStruct.bug.als")
    e = next(x for x in review(base, head, service="tix")["implications"] if x["property"] == "NoDangling")
    sc = e["counterexample"]["scenario"]
    assert sc.startswith("State: ") and "Result: NoDangling is broken" in sc
    assert e["counterexample"]["steps"] and e["counterexample"]["steps"][0] in sc


def test_node_outline_renders_javascript_without_running():
    from deixon_engine.outline import outline_test
    from deixon_engine.review.implications import _language
    assert _language([{"file": "a/b.js"}], None) == "node"
    assert _language([{"file": "a/b.ts"}], None) == "node"
    assert _language([{"file": "a/b.mjs"}], None) == "node"
    assert _language([{"file": "a/b.py"}], None) == "python"
    assert _language([], None) is None
    conf = {"id": "k", "subject": "Counter", "violated": "NoLostUpdate", "source": "review counterexample",
            "scope": "s", "schedule": [["1", "Read"]], "locations": {},
            "variables": [{"name": "x", "kind": "state", "tags": []}]}
    o = outline_test(conf, "node")
    assert "node:test" in o and "const SCHEDULE" in o and NOT_EXECUTED in o
    assert "['1', 'Read']" in o and "// - x (state: untagged)" in o
    thin = outline_test({}, "node")
    assert "TODO(schedule)" in thin and "TODO(assert)" in thin


def test_outline_asserts_declared_state_only(tmp_path):
    base, head = _trees(tmp_path)
    _fix_the_lost_update(head)
    e = _only(review(base, head, service="shop", profile="prod"))
    o = e["test_outline"]
    assert "# - tmp " not in o and "# - sold " in o


def test_var_kind_marks_pc_ghost_undeclared_and_state():
    from deixon_engine.review.implications import _var_kind
    ghosts, declared = {"tmp"}, {"x", "tmp", "pc"}
    assert _var_kind("pc", ghosts, declared) == "program-counter"
    assert _var_kind("tmp", ghosts, declared) == "ghost"
    assert _var_kind("zzz", ghosts, declared) == "model-only"
    assert _var_kind("x", ghosts, declared) == "state"


def test_model_only_variables_are_not_asserted():
    from deixon_engine.outline import _sections
    conf = {"id": "k", "subject": "s", "violated": "P", "schedule": [],
            "variables": [{"name": "zzz", "kind": "model-only", "tags": []},
                          {"name": "x", "kind": "state", "tags": []}]}
    asserts = _sections(conf)["asserts"]
    assert len(asserts) == 1 and asserts[0].startswith("x ")


def test_ghost_tagged_variables_are_not_assertions(tmp_path):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.index.python import build_index
    from deixon_engine.review.implications import tla_entry
    from test_node_kinds import TWO
    spec = tmp_path / "G.tla"
    spec.write_text(TWO.format(name="G", atag="\\* env", btag="\\* env"))
    cfg = tmp_path / "G.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    (tmp_path / "x.py").write_text("x = 1\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    e = tla_entry("NoLostUpdate", "breaks", "G.tla", "introduced", run, spec, build_index(tmp_path))
    o = e["test_outline"]
    assert "# - tmp " not in o and "# - x " in o

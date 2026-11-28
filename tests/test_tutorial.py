"""Tutorial mode (tutorial.py + the tutorial_spec tool): why the slice, the goal in claim
words, a tour of the blocks, the code map, and side-by-side excerpts on request."""

import json

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tutorial import locate_code, tutorial_alloy, tutorial_tla

CART_PY = '''class Cart:
    def __init__(self):
        self.items = []

    def add(self, item):
        self.items.append(item)
'''

POOL_JAVA = '''package shop;
public class Pool {
    private int count;
    public Connection acquire() {
        count = count - 1;
        return null;
    }
}
'''

CART_TLA = '''---- MODULE Cart ----
EXTENDS Naturals
VARIABLES
    \\* @code shop.cart.Cart.items
    items
Init == items = {}
\\* @at shop/cart.py: self.items.append(item) within Cart.add
Add == items' = items
\\* No item is ever lost.
\\* @req R1
NoLoss == TRUE
====
'''

CART_CFG = "INIT Init\nNEXT Add\nINVARIANT NoLoss\n"

CART_ALS = '''-- @code shop.cart.Cart.items
-- items mirror the cart's list
sig Cart {
  items: set Item
}
sig Item {}
-- @req R1
pred Add[c, c2: Cart, i: Item] {
  c2.items = c.items + i
}
-- No item is ever lost.
assert NoLoss {
  all c: Cart | some c.items
}
check NoLoss for 3
'''

BRIEF = '''id: sl-test0001
rank: 2
track: scored
score: 9.1
why: '`Cart.items` is written under two locks with no lock in common.'
properties:
- lost update
state:
- shop.cart.Cart.items
functions:
- shop.cart.Cart.add
'''

REQS = "# Cart\n\nR1. The cart holds every added item.\nR2. Checkout empties the cart.\n"


@pytest.fixture
def app(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "tutorial tests run outside a run")
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop/cart.py").write_text(CART_PY)
    (tmp_path / "shop/Pool.java").write_text(POOL_JAVA)
    (tmp_path / "Cart.tla").write_text(CART_TLA)
    (tmp_path / "Cart.cfg").write_text(CART_CFG)
    (tmp_path / "cart.als").write_text(CART_ALS)
    (tmp_path / "requirements.md").write_text(REQS)
    sl = tmp_path / ".deixon" / "slices"
    sl.mkdir(parents=True)
    (sl / "sl-test0001.yaml").write_text(BRIEF)
    return tmp_path


# ---------------------------------------------------------------- TLA+


def test_tla_walkthrough_names_why_goal_tour_and_map(app):
    out = tutorial_tla(app, "Cart.tla", load_cfg(app / "Cart.cfg"))
    assert out["kind"] == "tla" and out["spec"] == "Cart.tla"
    assert out["why"]["slice"] == "sl-test0001" and out["why"]["rank"] == 2
    assert "no lock in common" in out["why"]["why"]
    [goal] = out["goal"]
    assert (goal["name"], goal["kind"]) == ("NoLoss", "invariant")
    assert goal["claim"] == "No item is ever lost." and goal["req"] == ["R1"]
    [var] = out["variables"]
    assert var["name"] == "items" and var["kinds"] == ["python-state"]
    assert var["code"][0]["ref"] == "shop.cart.Cart.items"
    assert (var["code"][0]["file"], var["code"][0]["line"]) == ("shop/cart.py", 3)
    by_name = {d["name"]: d for d in out["definitions"]}
    assert by_name["Init"]["kind"] == "setup" and by_name["Add"]["kind"] == "action"
    assert by_name["NoLoss"]["kind"] == "property"
    assert by_name["Add"]["at"] == {"file": "shop/cart.py", "line": 6}
    assert out["requirements"]["quotes"] == [{"id": "R1", "text": "The cart holds every added item."}]
    assert "pairs" not in out and "side_by_side=true" in out["offer"]


def test_tla_side_by_side_pairs_step_and_code(app):
    out = tutorial_tla(app, "Cart.tla", load_cfg(app / "Cart.cfg"), side_by_side=True)
    [pair] = out["pairs"]
    assert pair["step"] == "Add" and "Add ==" in pair["spec"]
    assert pair["code"]["file"] == "shop/cart.py" and pair["code"]["line"] == 6
    assert "self.items.append(item)" in pair["code"]["excerpt"]
    assert "offer" not in out


def test_no_matching_brief_means_no_why(app):
    (app / ".deixon" / "slices" / "sl-test0001.yaml").unlink()
    out = tutorial_tla(app, "Cart.tla", load_cfg(app / "Cart.cfg"))
    assert out["why"] is None and out["goal"][0]["name"] == "NoLoss"


def test_naming_a_missing_brief_refuses(app):
    with pytest.raises(Refusal, match="no slice brief"):
        tutorial_tla(app, "Cart.tla", load_cfg(app / "Cart.cfg"), slice="sl-nope")


# ---------------------------------------------------------------- Alloy


def test_alloy_walkthrough_names_goal_paragraphs_and_map(app):
    out = tutorial_alloy(app, "cart.als")
    assert out["kind"] == "alloy"
    [goal] = out["goal"]
    assert goal["name"] == "NoLoss" and goal["claim"] == "No item is ever lost."
    kinds = [(p["kind"], p["name"]) for p in out["paragraphs"]]
    assert ("sig", "Cart") in kinds and ("check", "NoLoss") in kinds and ("pred", "Add") in kinds
    sig = next(p for p in out["paragraphs"] if p["name"] == "Cart")
    assert sig["code"][0]["ref"] == "shop.cart.Cart.items"
    assert (sig["code"][0]["file"], sig["code"][0]["line"]) == ("shop/cart.py", 3)
    assert out["why"]["slice"] == "sl-test0001"
    assert out["requirements"]["quotes"][0]["id"] == "R1"


def test_alloy_side_by_side_pairs_coded_paragraphs(app):
    out = tutorial_alloy(app, "cart.als", side_by_side=True)
    assert [p["step"] for p in out["pairs"]] == ["Cart"]
    assert "sig Cart" in out["pairs"][0]["spec"]


# ---------------------------------------------------------------- code location


def test_locate_code_finds_python_and_java(app):
    assert locate_code(app, "shop.cart.Cart.items").line == 3
    assert locate_code(app, "shop.cart.Cart.items").file == "shop/cart.py"
    assert locate_code(app, "shop.Pool.acquire").file == "shop/Pool.java"
    assert locate_code(app, "shop.Pool.acquire").line == 4


def test_locate_code_is_honest_when_nothing_matches(app):
    assert locate_code(app, "nope.missing.thing") is None
    assert locate_code(app, "x") is None
    site = locate_code(app, "shop.cart.Cart.nope")
    assert (site.file, site.line) == ("shop/cart.py", None)


# ---------------------------------------------------------------- the tool


def _tool(name):
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def test_tool_refuses_neither_both_and_missing(app):
    assert _tool("tutorial_spec")(root=str(app))["refused"]
    assert _tool("tutorial_spec")(root=str(app), module="Cart.tla", model="cart.als")["refused"]
    assert _tool("tutorial_spec")(root=str(app), module="Nope.tla")["refused"]


def test_tutorial_helpers_refuse_loudly(app):
    from deixon_engine.tutorial import _requirements, _why, tutorial_alloy
    with pytest.raises(Refusal, match="no slice brief"):
        _why(app, [], "sl-nope")
    with pytest.raises(Refusal, match="outside the root"):
        _requirements(app, app / "cart.als", ["R1"], "/etc/hosts")
    with pytest.raises(Refusal, match="no slice brief"):
        tutorial_alloy(app, "cart.als", slice="sl-nope")


def test_tool_walks_both_kinds(app):
    tla = _tool("tutorial_spec")(root=str(app), module="Cart.tla", cfg="Cart.cfg")
    assert tla["why"]["slice"] == "sl-test0001" and tla["goal"][0]["claim"]
    als = _tool("tutorial_spec")(root=str(app), model="cart.als")
    assert als["why"]["slice"] == "sl-test0001" and als["goal"][0]["claim"]


def test_tutorial_offer_is_pinned_in_the_flow_skills():
    from pathlib import Path
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    for name in ("model-slice.md", "refine-requirements.md"):
        assert "tutorial_spec" in (skills / name).read_text(), name

"""F1's diet: the model-slice split serves one language card per run, and the tools name it.

The skills-policy rollout items 5-6 each carry a bench ("must measure"): the loaded-lines
budget below is item 5's. Before the split a run loaded the whole 833-line skill; after, the
router plus its language's card. No outcome study exists (the policy says so); this measures
served lines, the diet itself.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "src" / "deixon_engine" / "skills"
ROUTER = SKILLS / "model-slice.md"

#: The pre-split load: one run read the whole skill. Every served set below stays under it.
PRE_SPLIT_LINES = 833
#: The measured post-split router: a never-grows ratchet, not the 500-line ceiling — the
#: split as specified leaves the router past it (547), reported, not hidden. G1-1 adds the
#: cfg-forms aid block to section 1 and the section 4 C2 pointer (twenty lines), G1-3 adds
#: the check-cadence rule to section 1 (six lines), R-04 adds two lines the ratchet never
#: tracked (landed at 575 against a 573 ratchet), and S5 adds the Java-only refusal pointer
#: to the admission block (four lines), so the ratchet tracks the settled text.
#: FM S5-ratchet ruling 2026-12-29, filing in flight.
ROUTER_LINES = 579
#: Per-card never-grows ratchets, all inside the 250-line judgement bound the policy's
#: per-kind lengths mirror. G1-1 adds the identical cfg-forms aid block to each card
#: (eighteen lines each), so the ratchets track the settled text.
CARD_LINES = {
    "model-slice-python": 184,
    "model-slice-java": 62,
    "model-slice-go": 73,
    "model-slice-node": 79,
}
#: The bench: a canned one-Node-slice run serves the router plus the Node card.
LOADED_BUDGET = ROUTER_LINES + CARD_LINES["model-slice-node"]


def _lines(name: str) -> int:
    return len((SKILLS / f"{name}.md").read_text(encoding="utf-8").splitlines())


def test_model_slice_router_fits_below_its_pre_split_length():
    got = _lines("model-slice")
    assert got <= ROUTER_LINES, f"router grew to {got} lines"
    assert got < PRE_SPLIT_LINES, "the split loaded nothing off the router"


def test_model_slice_language_cards_fit_the_reference_bound():
    for name, allowed in sorted(CARD_LINES.items()):
        got = _lines(name)
        assert got <= 250, f"{name}: {got} lines exceeds the 250-line bound"
        assert got <= allowed, f"{name}: grew to {got} lines"


def test_the_router_points_at_all_four_cards_and_holds_no_language_section():
    text = ROUTER.read_text(encoding="utf-8")
    for name in CARD_LINES:
        assert f"`{name}`" in text, name
    for section in ("## One event loop", "## The Java memory model", "## The Go memory model",
                    "## The Node.js memory model"):
        assert section not in text, section


def test_each_card_holds_its_own_section_and_the_standard_header():
    sections = {"model-slice-python": "## One event loop",
                "model-slice-java": "## The Java memory model",
                "model-slice-go": "## The Go memory model",
                "model-slice-node": "## The Node.js memory model"}
    for name, section in sorted(sections.items()):
        text = (SKILLS / f"{name}.md").read_text(encoding="utf-8")
        assert section in text, (name, section)
        for field in ("**Use when:**", "**Freedom:**", "**Load:**", "**Tools:**", "**Checked by:**"):
            assert field in text, (name, field)


def test_a_canned_one_node_slice_run_loads_router_plus_card_within_budget():
    from deixon_engine.mcp.skills import skill_text
    from deixon_engine.mcp.server import _model_slice_card
    card = _model_slice_card("node")
    assert card == "model-slice-node"
    served = len(skill_text("model-slice").splitlines()) + len(skill_text(card).splitlines())
    assert served <= LOADED_BUDGET, f"canned run serves {served} lines, past budget {LOADED_BUDGET}"
    assert served < PRE_SPLIT_LINES, "the canned run loads no less than before the split"


def test_every_language_serves_less_than_the_pre_split_skill():
    from deixon_engine.mcp.server import _model_slice_card
    router = _lines("model-slice")
    for lang in ("python", "java", "go", "node"):
        served = router + _lines(_model_slice_card(lang))
        assert served < PRE_SPLIT_LINES, (lang, served)


def test_the_language_picker_reads_the_existing_detection():
    from deixon_engine.mcp.server import _model_slice_card
    assert _model_slice_card("python") == "model-slice-python"
    assert _model_slice_card("java") == "model-slice-java"
    assert _model_slice_card("go") == "model-slice-go"
    assert _model_slice_card("node") == "model-slice-node"
    assert _model_slice_card(None) == "model-slice-python"   # the legacy direct pipeline is Python
    assert _model_slice_card("lean") == "model-slice"        # no Lean card: the router


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture()
def node_tree(tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "access"
    shutil.copytree(Path(__file__).parent / "fixtures" / "node" / "access", root)
    note_stateless(str(root), "skill diet tests run outside a run")
    return str(root)


@pytest.fixture()
def python_tree(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "single"
    shutil.copytree(Path(__file__).parent / "fixtures" / "slices" / "single", root)
    note_stateless(str(root), "skill diet tests run outside a run")
    return str(root)


def test_propose_slices_names_the_run_card(node_tree, python_tree, tools, admitting_pool):
    out = tools["propose_slices"].fn(root=node_tree, limit=5)
    assert out["next"] == ('read the run\'s modelling card before refining slices: '
                            'read_skill("model-slice-node"); then screen and record the choice '
                            "with choose_slices (step 3)")
    out = tools["propose_slices"].fn(root=python_tree, limit=2)
    assert out["next"] == ('read the run\'s modelling card before refining slices: '
                            'read_skill("model-slice-python"); then screen and record the choice '
                            "with choose_slices (step 3)")


def test_generate_skeleton_names_the_run_card(node_tree, tools, admitting_pool):
    from deixon_engine.index.node import node_inputs
    from deixon_engine.mcp.server import SKELETON_NEXT_CFG_FORMS, _CADENCE_NEXT
    bundle = "+".join(node_inputs(node_tree).index.bundles[0])
    out = tools["generate_skeleton"].fn(root=node_tree, bundle=bundle,
                                        functions=["loads.Slots.put", "loads.Slots.get"],
                                        module="SlotsSlice")
    assert out["next"] == ('read the run\'s modelling card before refining the skeleton: '
                            'read_skill("model-slice-node")  ') + SKELETON_NEXT_CFG_FORMS + " " + _CADENCE_NEXT

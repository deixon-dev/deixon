"""F1c: refine-requirements is a router plus per-step cards served via `next`.

The split's bench: a run serves the router plus the cards its owed steps name — the router
plus the largest card stays under the 250-line pre-split load.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "src" / "deixon_engine" / "skills"
ROUTER = SKILLS / "refine-requirements.md"

PRE_SPLIT_LINES = 250
ROUTER_LINES = 91
CARD_LINES = {
    "refine-step-0": 18,
    "refine-step-1": 29,
    "refine-step-1b": 19,
    "refine-step-2": 12,
    "refine-step-3": 10,
    "refine-step-3b": 15,
    "refine-step-4": 17,
    "refine-step-5": 16,
    "refine-step-5b": 14,
    "refine-step-6": 10,
    "refine-step-6b": 27,
    "refine-step-7": 18,
    "refine-step-7b": 34,
    "refine-step-8": 21,
    "refine-step-8b": 13,
    "refine-step-9": 14,
    "refine-step-10": 12,
    "refine-step-11": 12,
}
STEP_MARKERS = {
    "refine-step-0": "0. **Slice into features",
    "refine-step-1": "1. **Number the requirements",
    "refine-step-1b": "1b. **Collect the spec-shaping assumptions",
    "refine-step-2": "2. **Model them faithfully",
    "refine-step-3": "3. **Add",
    "refine-step-3b": "3b. **Ask about your own modelling choices",
    "refine-step-4": "4. **Run `analyse_requirements`",
    "refine-step-5": "5. **Ask the person",
    "refine-step-5b": "5b. **An answer that does not pick exactly one reading",
    "refine-step-6": "6. **Edit the requirement",
    "refine-step-6b": "6b. **Fresh readers",
    "refine-step-7": "7. **Behaviour (TLA+)",
    "refine-step-7b": "**Outside inputs",
    "refine-step-8": "8. **Done",
    "refine-step-8b": "8b. **To EGM",
    "refine-step-9": "9. **Compose across features",
    "refine-step-10": "10. **Regression",
    "refine-step-11": "11. **Implement against the scenarios",
}


def _lines(name: str) -> int:
    return len((SKILLS / f"{name}.md").read_text(encoding="utf-8").splitlines())


def test_the_router_fits_the_router_bound():
    got = _lines("refine-requirements")
    assert got <= 100, f"router grew to {got} lines"
    assert got <= ROUTER_LINES, f"router grew to {got} lines"
    assert got < PRE_SPLIT_LINES


def test_each_step_card_fits_the_card_bound():
    assert set(CARD_LINES) == set(STEP_MARKERS)
    for name, allowed in sorted(CARD_LINES.items()):
        got = _lines(name)
        assert got <= 40, f"{name}: {got} lines exceeds the 40-line card bound"
        assert got <= allowed, f"{name}: grew to {got} lines"


def test_the_router_indexes_every_card_and_holds_no_step_body():
    text = ROUTER.read_text(encoding="utf-8")
    for name in CARD_LINES:
        assert f"`{name}`" in text, name
    for name, marker in STEP_MARKERS.items():
        assert marker not in text, (name, marker)


def test_each_card_holds_its_step_and_the_standard_header():
    for name, marker in sorted(STEP_MARKERS.items()):
        text = (SKILLS / f"{name}.md").read_text(encoding="utf-8")
        assert marker in text, (name, marker)
        for field in ("**Use when:**", "**Freedom:**", "**Load:**", "**Tools:**", "**Checked by:**"):
            assert field in text, (name, field)


def test_router_plus_largest_card_loads_less_than_the_pre_split_skill():
    served = _lines("refine-requirements") + max(_lines(n) for n in CARD_LINES)
    assert served < PRE_SPLIT_LINES, served


def test_reasons_map_to_their_step_cards():
    from deixon_engine.mcp.server import _refine_cards_for_reasons as cards
    assert cards(["inputs-undeclared: Next lacks one"]) == ["refine-step-7b"]
    assert cards(["2 question(s) still open"]) == ["refine-step-5"]
    assert cards(["1 scenario(s) not yet accepted by a person"]) == ["refine-step-8"]
    assert cards(["R3: in no feature slice"]) == ["refine-step-0"]
    assert cards(["R1: no @req tag on a property shown able to fail"]) == ["refine-step-2"]
    assert cards(["NFR assumption owed: step_bounds (answer it, or defer with a reason)"]) == ["refine-step-1b"]
    assert cards(["fresh reading owed: run_fresh_readers on the current requirements document"]) == ["refine-step-6b"]
    assert cards(["requirement-removed: R2 was seen and is gone; ask the person"]) == ["refine-step-8"]
    assert cards(["unstated-guard: Close: the spec forbids it"]) == ["refine-step-7"]
    assert cards(["lint: Init: a modelling error"]) == ["refine-step-4"]


def test_reason_cards_cap_at_three_and_fall_back_to_the_router():
    from deixon_engine.mcp.server import _refine_cards_for_reasons as cards
    many = ["2 question(s) still open", "R1: no @req tag on a property shown able to fail",
            "NFR assumption owed: x", "fresh reading owed: y", "lint: z"]
    assert cards(many) == ["refine-step-5", "refine-step-2", "refine-step-1b"]
    assert cards(["something unmapped"]) == ["refine-requirements"]
    assert cards(["2 question(s) still open", "1 question(s) still open"]) == ["refine-step-5"]


def test_kinds_map_to_their_step_cards():
    from deixon_engine.mcp.server import _refine_cards_for_kinds as cards
    assert cards(["gap"]) == ["refine-step-5"]
    assert cards(["uncovered"]) == ["refine-step-4"]
    assert cards(["unstated-guard"]) == ["refine-step-7"]
    assert cards(["inputs-confirm"]) == ["refine-step-7b"]
    assert cards(["reading-differs"]) == ["refine-step-6b"]
    assert cards(["requirement-removed"]) == ["refine-step-8"]
    assert cards(["custom"]) == ["refine-requirements"]
    assert cards(["gap", "uncovered", "unstated-guard", "inputs-confirm"]) == [
        "refine-step-5", "refine-step-4", "refine-step-7"]


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def test_open_questions_names_the_open_kinds_cards(tmp_path, tools, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.refine.questions import QuestionLog
    note_stateless(str(tmp_path), "refine card tests run outside a run")
    QuestionLog(tmp_path).ask("gap", "When does a loan become overdue?", ["R1"])
    out = tools["open_questions"].fn(root=str(tmp_path))
    assert out["next"] == ('ask each through ask_user, then re-run refine_done '
                            '(cards: read_skill("refine-step-5"))')


def test_open_questions_with_nothing_open_says_so(tmp_path, tools, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "refine card tests run outside a run")
    out = tools["open_questions"].fn(root=str(tmp_path))
    assert out["open"] == [] and out["next"] == "none open; re-run refine_done"


def test_refine_done_names_the_reasons_cards(tmp_path, tools, admitting_pool):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.refine.questions import QuestionLog
    (tmp_path / "Store.tla").write_text(
        '---- MODULE Store ----\nVARIABLES phase\n\nInit == phase = "idle"\n\n'
        '\\* @req R1\nLoad == /\\ phase = "idle"\n        /\\ phase\' = "done"\n'
        '\\* @saturation\nDone == /\\ phase \\in {"done", "failed"}\n        /\\ UNCHANGED phase\n\n'
        'Next == Load \\/ Done\nSpec == Init /\\ [][Next]_phase\n\n'
        '\\* @req R1\nTypeOK == phase \\in {"idle", "done", "failed"}\n====\n')
    (tmp_path / "Store.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (tmp_path / "requirements.md").write_text("R1. The store loads the shelf.\n")
    note_stateless(str(tmp_path), "refine card tests run outside a run")
    QuestionLog(tmp_path).ask("gap", "When does it stop?", ["R1"])
    out = tools["refine_done"].fn(root=str(tmp_path), module=str(tmp_path / "Store.tla"),
                                  cfg=str(tmp_path / "Store.cfg"),
                                  requirements=str(tmp_path / "requirements.md"))
    assert not out["done"] and "1 question(s) still open" in out["reasons"]
    assert out["next"] == ('settle each reason, then re-run refine_done (cards: '
                            'read_skill("refine-step-7b"), read_skill("refine-step-2"), '
                            'read_skill("refine-step-5"))')

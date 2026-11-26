"""The workflow skill is served, names every entry and stage, and every
must-do sentence in it is marked checked or no-check (the skill lint).

A must-do with no enforcing refusal must say so honestly; claiming a check
that does not fail is an overclaim (see the MUST registry in test_rules.py),
so this test forbids unmarked must-dos but allows no-check admissions."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "dev"))

import skill_lint as L

SKILL = (Path(__file__).resolve().parent.parent / "src" / "deixon_engine"
         / "skills" / "workflow.md")


def test_workflow_skill_is_served():
    from deixon_engine.mcp.skills import skill_list, skill_text
    assert "workflow" in [s["name"] for s in skill_list()]
    assert "deixon workflow" in skill_text("workflow").lower()


def test_every_must_do_sentence_is_marked():
    hits = L.lint_text(SKILL.read_text(), str(SKILL))
    bad = [(h.category, h.text) for h in hits if h.category in L.UNMARKED]
    assert not bad, bad
    assert hits, "the skill should state at least one must-do"


def test_skill_names_every_entry_stage_and_stage_skill():
    text = SKILL.read_text()
    for token in ("E0", "E1", "E2", "E3", "S1", "S2", "S3", "S4", "S5",
                  "refine-requirements", "first-look", "model-slice",
                  "review-diff", "change-guard", "begin_run"):
        assert token in text, token

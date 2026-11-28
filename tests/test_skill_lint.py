"""The skill lint sorts every must-do sentence by what checks it.

The lint is a development tool over deixon's own
skills; it never runs on a target project.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "dev"))

import skill_lint as L  # noqa: E402

TOOLS = frozenset({"refine_done", "ask_user", "analyse_behaviour", "choose_slices"})
KINDS = frozenset({"unknown-input", "unstated-guard", "allowed"})


def cats(text):
    return [(h.category, h.text) for h in L.lint_text(text, tools=TOOLS, kinds=KINDS)]


def one(text):
    got = cats(text)
    assert len(got) == 1, got
    return got[0][0]


def test_a_marker_counts_only_for_its_own_sentence():
    text = ("7. **Outside inputs.** While you write the spec, tag every step that depends on an outside outcome. "
            "One input carries the same name on each step (**checked**: the lint).\n")
    assert cats(text) == [("unmarked-unprompted",
                           "While you write the spec, tag every step that depends on an outside outcome.")]


def test_each_category():
    assert one("- Ask it through `ask_user` unchanged (**checked**).\n") == "checked"
    assert one("- You MUST keep the canary to yourself (**no check**).\n") == "no-check"
    assert one("- You MUST tag an input; until then `refine_done` refuses with `inputs-undeclared`.\n") == "refusal"
    assert one("- Ask each finding through `ask_user`.\n") == "unmarked-prompted"
    assert one("- Never record an acceptance the person did not give.\n") == "unmarked-unprompted"


def test_a_finding_kind_or_the_steps_lead_in_is_a_prompt():
    assert one("- For `unstated-guard`, you MUST ask the person.\n") == "unmarked-prompted"
    assert one("- **When `analyse_behaviour` reports a guard:** you MUST ask the person.\n") == "unmarked-prompted"


def test_a_refusal_needs_a_tool_or_a_reason_named():
    assert one("- You MUST tag it, or the tool refuses.\n") == "unmarked-unprompted"
    assert one("- You MUST tag it, or `choose_slices` refuses.\n") == "refusal"


def test_descriptions_and_fenced_blocks_are_not_obligations():
    assert cats("The pool holds connections. It opens them on demand.\n") == []
    assert cats("```\nYou MUST NOT see this.\n```\n") == []
    assert cats("| You MUST | not a sentence |\n") == []


def test_obligation_words_inside_code_spans_do_not_count():
    assert cats("- The tag is `never-applies` here.\n") == []


def test_listed_verbs_after_a_bold_lead_in_and_after_a_leading_clause():
    assert one("1. **Number them.** Record each one in the document.\n") == "unmarked-unprompted"
    assert one("- When in doubt, tag: one question too many beats a missed one.\n") == "unmarked-unprompted"
    assert cats("- When in doubt, the tool decides.\n") == []


def test_line_numbers_point_at_the_sentence():
    text = "# Title\n\n1. **Step.** The tools do this.\n   Then, you MUST ask.\n"
    (hit,) = L.lint_text(text, tools=TOOLS, kinds=KINDS)
    assert hit.line == 4


def test_the_inputs_v1_sentence_is_reported_unmarked_and_unprompted():
    # The smoke case: the shape of a paragraph agents read and skipped.
    text = ("   **Outside inputs.** While you write the TLA+ spec, tag every step that depends on an\n"
            "   outcome from outside the system: `\\* @input <name>: <what>`. That means a database.\n"
            "   When in doubt, tag: one question too many beats a missed one. One input that\n"
            "   guards several steps carries the same name and words on each (**checked**: the lint).\n")
    got = cats(text)
    assert got[0][0] == "unmarked-unprompted" and got[0][1].startswith("While you write the TLA+ spec, tag")


def test_main_refuses_without_a_path(capsys):
    assert L.main([]) == 2
    assert "Usage" in capsys.readouterr().out


def test_main_is_advisory_and_prints_counts(tmp_path, capsys):
    f = tmp_path / "s.md"
    f.write_text("- Never do this.\n")
    assert L.main([str(f)]) == 0
    out = capsys.readouterr().out
    assert "unmarked-unprompted" in out and "counts:" in out

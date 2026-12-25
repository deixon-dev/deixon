"""Alloy requirements-mode follow-ups: a trigger that can never happen is reported in asserts and in each formula of a fact, at
the model's own scope; done_check sees the lint alloy_check refuses; ask_user's form puts the question first and can
offer choices, and an answer outside them asks for a follow-up."""

import asyncio
import json
from pathlib import Path

import mcp.types as mt
from mcp.client import Client

from deixon_engine.refine.analysis import analyse_alloy, done
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.mcp.server import CHOICES_HINT, build_server

FIX = Path(__file__).resolve().parent / "fixtures" / "refine_invoicing"


def _write(tmp_path, model, reqs="# R\n\nR1. Every value is positive.\n"):
    (tmp_path / "model.als").write_text(model)
    (tmp_path / "requirements.md").write_text(reqs)
    return analyse_alloy(tmp_path / "model.als", tmp_path / "requirements.md")


def _never(report):
    return [f for f in report.findings if f.kind == "never-applies"]


def test_impossible_over_budget_is_reported_on_its_assert():
    r = analyse_alloy(FIX / "first_pass" / "model.als", FIX / "first_pass" / "requirements.md")
    # F2: both triggers die on R4's facts, so both reclassify as contradictions naming the core
    by = {f.element: f for f in r.findings if f.kind == "contradiction"}
    assert set(by) == {"assert OverBudgetErrors", "fact Totals (formula 2)"}
    assert by["assert OverBudgetErrors"].requirement_ids == ["R4", "R9"]
    assert "cannot both hold whenever" in by["assert OverBudgetErrors"].detail
    # and its twin: the Totals fact pins the same rule, implicating R4 as well
    assert by["fact Totals (formula 2)"].requirement_ids == ["R4", "R6", "R9"]
    assert not _never(r)


def test_once_multi_line_invoices_are_allowed_r9_is_not_reported_and_done_check_sees_the_lint():
    r = analyse_alloy(FIX / "corrected" / "model.als", FIX / "corrected" / "requirements.md")
    assert not _never(r)
    lints = [f.detail for f in r.findings if f.kind == "lint"]
    assert len([x for x in lints if "ALS-DECLARATIONS-ONLY" in x]) == 2          # the two R12 example checks
    ok, reasons = done(r, 0)
    assert not ok and any("ALS-DECLARATIONS-ONLY" in x for x in reasons)


FACT = """
sig A {{ v: Int }} {{ v > 0 }}

-- @req R1
fact Two {{
  all a: A | a.v > 0
  all a: A | {trigger} => a.v > 0
}}

-- @req R1
run Witness {{ some A }} for 3
"""


def test_a_rule_in_a_facts_second_formula_with_an_impossible_trigger_is_reported(tmp_path):
    [f] = _never(_write(tmp_path, FACT.format(trigger="a.v < 0")))
    assert f.element == "fact Two (formula 2)" and f.requirement_ids == ["R1"]


def test_a_possible_trigger_is_not_reported(tmp_path):
    assert not _never(_write(tmp_path, FACT.format(trigger="a.v > 1")))


SCOPED = """
sig A { v: Int } { v > 0 }

-- @req R1
fact Big {
  all a: A | #A > 3 => a.v > 0
}

-- @req R1
run Witness { some A } for 5
"""


def test_the_probe_uses_the_models_own_scope(tmp_path):
    # four atoms of A exist only above scope 3: probed at the model's "for 5", the trigger can happen
    assert not _never(_write(tmp_path, SCOPED))


VACSCOPED = """
sig A {}

-- @req R1
fact Cap3 { #A <= 3 }

-- @req R1
run Witness { some A } for 5
"""


def test_vacuity_uses_the_models_own_scope(tmp_path):
    # four atoms violate Cap3, but only above scope 3; probed at "for 5" it is not vacuous
    r = _write(tmp_path, VACSCOPED)
    assert not [f for f in r.findings if f.kind == "vacuous"]


def _ask(root, args, answer):
    from pathlib import Path as _P

    from deixon_engine.refine.begin import note_stateless
    if _P(root).is_dir():
        note_stateless(str(root), "followup tests run outside a run")
    seen = {}

    async def person(ctx, params):
        seen["message"], seen["schema"] = params.message, params.requested_schema
        return mt.ElicitResult(action="accept", content=answer)

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool("ask_user", {"root": str(root), **args})
    out = json.loads(asyncio.run(go()).content[0].text)
    return out, seen


CHOICES = ["Allow multi-line invoices", "Allow amounts over 20", "Drop R9"]


def test_the_form_leads_with_the_question_and_offers_exactly_the_choices(tmp_path):
    out, seen = _ask(tmp_path, {"kind": "never-applies", "question": "How should R9 become reachable?",
                                "requirement_ids": ["R9"], "details": "Amounts are capped; one line each.",
                                "choices": CHOICES}, {"answer": "allow multi-line invoices"})
    # compact, one line per part (a 9-line form lost its Accept line in claude-code 2.1.220)
    assert seen["message"] == ("How should R9 become reachable?\nAmounts are capped; one line each.\n"
                               "Possible answers: 1) Allow multi-line invoices; 2) Allow amounts over 20; 3) Drop R9 \u2014 "
                               + CHOICES_HINT)
    # a plain text field (claude-code 2.1.220 stalled on a pick-one field); the typed choice is matched
    assert set(seen["schema"]["properties"]) == {"answer"}
    assert out == {"id": out["id"], "status": "answered", "answer": "Allow multi-line invoices"}
    [q] = QuestionLog(tmp_path).questions().values()
    assert q.choices == CHOICES and q.details.startswith("Amounts are capped")


def test_an_answer_outside_the_choices_asks_for_a_follow_up(tmp_path):
    out, _ = _ask(tmp_path, {"kind": "allowed", "question": "Is 120 cents 1 dollar or 2?",
                             "requirement_ids": ["R12"], "choices": ["1", "2"]}, {"answer": "round half up"})
    assert out["answer"] == "round half up" and "needs_follow_up" in out


def test_without_choices_the_form_is_free_text(tmp_path):
    out, seen = _ask(tmp_path, {"kind": "allowed", "question": "Two loans?", "requirement_ids": ["R3"]},
                     {"answer": "Yes, two at most."})
    assert set(seen["schema"]["properties"]) == {"answer"} and seen["message"] == "Two loans?"
    assert out["answer"] == "Yes, two at most." and "needs_follow_up" not in out


def test_a_question_log_written_before_r173_still_loads(tmp_path):
    log = tmp_path / ".deixon" / "questions.jsonl"
    log.parent.mkdir()
    log.write_text(json.dumps({"at": 1.0, "event": "asked", "question": {
        "id": "Q-old", "kind": "custom", "text": "Old?", "requirement_ids": [], "scenario": [], "status": "open",
        "answer": None, "answered_via": None, "answered_at": None, "elicitation": None}}) + "\n")
    [q] = QuestionLog(tmp_path).questions().values()
    assert q.id == "Q-old" and q.details == "" and q.choices == []


def test_the_skill_asks_about_modelling_choices_confirms_ambiguous_answers_and_leads_with_the_question():
    import inspect
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    step_3b = " ".join((skills / "refine-step-3b.md").read_text().split())
    step_5b = " ".join((skills / "refine-step-5b.md").read_text().split())
    router = " ".join((skills / "refine-requirements.md").read_text().split())
    assert "Ask about your own modelling choices" in step_3b and "You MUST ask the person about each one" in step_3b
    assert "you MUST ask a confirming follow-up through `ask_user` that shows the exact edit" in step_5b
    assert "`needs_follow_up` (**checked**)" in step_5b and "The question comes first, alone." in router
    tool = build_server(prerequisite_problems=[])._tool_manager._tools["ask_user"].fn
    assert {"details", "choices"} <= set(inspect.signature(tool).parameters)       # the skill names real arguments

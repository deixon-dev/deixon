"""ask_user's choices are numbered, copyable lines in the form's text, answered in a plain text field. A typed
choice (or its number) is recorded as that choice; anything else is recorded as typed and asks for a follow-up."""

import asyncio
import json

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.refine.questions import QuestionLog
from deixon_engine.mcp.server import CHOICES_HINT, build_server, match_choice

CHOICES = ["Allow parentheses for grouping", "Allow 0 as an operand", "Drop R9"]


@pytest.mark.parametrize("typed", ["Allow parentheses for grouping", "  allow PARENTHESES for grouping.  ",
                                   '"Allow parentheses for grouping"', "1", "1.", "#1", "(1)"])
def test_a_typed_choice_or_its_number_names_that_choice(typed):
    assert match_choice(typed, CHOICES) == "Allow parentheses for grouping"


@pytest.mark.parametrize("typed", ["Allow parentheses", "Allow parentheses for grouping, but one level only",
                                   "4", "0", "1 and 2", "1, 2", "yes", ""])
def test_anything_else_names_no_choice(typed):
    assert match_choice(typed, CHOICES) is None


def _ask(root, typed, choices=CHOICES):
    from pathlib import Path as _P

    from deixon_engine.refine.begin import note_stateless
    if _P(root).is_dir():
        note_stateless(str(root), "typed-choice tests run outside a run")
    seen = {}

    async def person(ctx, params):
        seen["message"], seen["schema"] = params.message, params.requested_schema
        return mt.ElicitResult(action="accept", content={"answer": typed})

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool("ask_user", {"root": str(root), "kind": "never-applies",
                                                  "question": "How should R9 become reachable?",
                                                  "requirement_ids": ["R9"], "choices": choices})
    return json.loads(asyncio.run(go()).content[0].text), seen


def test_the_form_is_a_text_field_with_the_choices_numbered_in_its_text(tmp_path):
    out, seen = _ask(tmp_path, "2")
    assert set(seen["schema"]["properties"]) == {"answer"}
    assert ("Possible answers: 1) Allow parentheses for grouping; 2) Allow 0 as an operand; 3) Drop R9 \u2014 "
            + CHOICES_HINT) in seen["message"]                                       # one line
    assert out["answer"] == "Allow 0 as an operand" and "needs_follow_up" not in out
    [q] = QuestionLog(tmp_path).questions().values()
    assert q.answer == "Allow 0 as an operand" and q.elicitation["typed"] == "2"      # what was typed is kept


def test_a_qualified_choice_is_recorded_as_typed_and_asks_for_a_follow_up(tmp_path):
    out, _ = _ask(tmp_path, "Allow parentheses for grouping, but one level only")
    assert out["answer"] == "Allow parentheses for grouping, but one level only" and "needs_follow_up" in out

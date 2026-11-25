"""Every elicitation form is answered in a plain text field. A schema's choices, numbers and texts are asked
as compact text forms with numbered choices; a choice (or its number), optionally followed by a comment, fills the
original schema; an answer naming no choice is "unclear" and records nothing."""

import asyncio
import json
import types

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.mcp.server import (Confirm, EvidenceChoice, ProgressAnswer, SharingAnswer, StartMethodAnswer,
                                         build_server)
from deixon_engine.mcp.text_forms import TextAnswer, elicit_text, parse_choice
from deixon_engine.sharing import SharingAnswers


class _Ctx:
    """A context whose person types the given answers, one per form; records each form."""

    def __init__(self, *typed, action="accept"):
        self.typed, self.action, self.forms = list(typed), action, []

    async def elicit(self, message, schema):
        self.forms.append((message, schema))
        if self.action != "accept":
            return types.SimpleNamespace(action=self.action, data=None)
        return types.SimpleNamespace(action="accept", data=schema(answer=self.typed.pop(0)))


def _run(ctx, message, schema):
    return asyncio.run(elicit_text(ctx, message, schema))


@pytest.mark.parametrize("typed,value,comment", [
    ("yes", True, ""), ("No", False, ""), ("1", True, ""), ("2.", False, ""),
    ("yes, only in tests", True, "only in tests"), ("no; threads: 8", False, "threads: 8"),
    ("2 - not on Fridays", False, "not on Fridays")])
def test_a_choice_or_its_number_with_an_optional_comment(typed, value, comment):
    assert parse_choice(typed, [("Yes", True), ("No", False)]) == (value, comment)


@pytest.mark.parametrize("typed", ["maybe", "yes and no", "3", "", "yesterday"])
def test_anything_else_names_no_choice(typed):
    assert parse_choice(typed, [("Yes", True), ("No", False)]) is None


def test_every_form_is_text_and_a_choice_and_comment_share_one_form():
    ctx = _Ctx("yes, only in tests")
    r = _run(ctx, "Is one Pool used by several threads?", SharingAnswer)
    assert r.action == "accept" and r.data == SharingAnswer(shared="yes", comment="only in tests")
    [(message, schema)] = ctx.forms
    assert schema is TextAnswer and message.splitlines()[0] == "Is one Pool used by several threads?"
    assert ("Possible answers: 1) yes; 2) no; 3) unknown — type one, or its number; add anything after a comma."
            in message)


def test_a_literal_becomes_numbered_choices():
    ctx = _Ctx("2")
    assert _run(ctx, "Which start method?", StartMethodAnswer).data.method == "spawn"
    assert "1) fork; 2) spawn; 3) forkserver" in ctx.forms[0][0]


def test_a_number_field_is_its_own_form_and_its_comment_goes_with_the_choice():
    ctx = _Ctx("yes, unless the queue is empty", "5 seconds")
    d = _run(ctx, "Must close() return?", ProgressAnswer).data
    assert (d.expects_return, d.within_s, d.comment) == ("yes", 5.0, "unless the queue is empty")
    assert len(ctx.forms) == 2 and ctx.forms[1][0].startswith("(2 of 2) ")
    assert _run(_Ctx("no", ""), "Must close() return?", ProgressAnswer).data.within_s == 0


def test_the_evidence_policy_is_five_short_forms_and_the_message_keeps_its_lines():
    ctx = _Ctx("no", "yes", "staging", "none", "none")
    d = _run(ctx, "How may deixon gather evidence?\n\nReading code is always allowed.", EvidenceChoice).data
    assert (d.run_local, d.run_test_env, d.test_environment, d.observations) == (False, True, "staging", "")
    assert len(ctx.forms) == 5 and ctx.forms[0][0].splitlines()[:2] == [
        "How may deixon gather evidence?", "Reading code is always allowed."]       # no blank line


def test_an_unclear_or_declined_answer_fills_nothing():
    r = _run(_Ctx("maybe", "maybe", "maybe"), "Is it right?", Confirm)                 # asked three times
    assert r.action == "unclear" and r.data is None and "names none of: Yes, No" in r.reason
    r = _run(_Ctx(action="decline"), "Is it right?", Confirm)
    assert r.action == "decline" and r.data is None and r.reason == "the person chose to decline"


# ---------------------------------------------------------------- through the MCP tools

def _call(root, tool, args, *typed):
    queue, seen = list(typed), []

    async def person(ctx, params):
        seen.append(params)
        return mt.ElicitResult(action="accept", content={"answer": queue.pop(0)})

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool(tool, {"root": str(root), **args})
    return json.loads(asyncio.run(go()).content[0].text), seen


@pytest.fixture
def sharing_root(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "__init__.py").write_text("")
    (tmp_path / "app" / "c.py").write_text("import threading\n\n\nclass Counter:\n    def __init__(self):\n"
                                           "        self.n = 0\n\n    def incr(self):\n        self.n += 1\n")
    return tmp_path


def test_the_sharing_tool_records_a_typed_yes_with_its_comment_and_leaves_an_unclear_answer_open(sharing_root):
    out, seen = _call(sharing_root, "answer_sharing_question", {"question_id": "sharing:app.c.Counter"},
                      "yes, only in tests")
    assert out["status"] == "answered" and out["shared"] is True, out
    assert set(seen[0].requested_schema["properties"]) == {"answer"}
    rec = SharingAnswers(sharing_root).get("app.c.Counter")
    assert rec["comment"] == "only in tests" and rec["elicitation"]["typed"] == {"shared": "yes, only in tests"}
    out, _ = _call(sharing_root, "answer_sharing_question", {"question_id": "sharing:app.c.Counter"},
                    "perhaps", "perhaps", "perhaps")                                  # asked three times
    assert out["status"] == "open" and "names none of" in out["reason"]
    assert SharingAnswers(sharing_root).get("app.c.Counter")["shared"] is True          # the earlier answer stands

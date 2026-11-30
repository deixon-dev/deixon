"""The elicitation loop headless (scripted person).

Tools take ``ctx`` with a session; a stub session answering scripted forms
drives the full loop — render, parse, record, re-read — that every live run
takes and no automated run did. Accept records and closes the question;
decline leaves it open; a non-choice answer needs follow-up.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest


def _ctx(answer="2", action="accept"):
    async def elicit(text, schema):
        _ctx.shown.append(text)
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))
    _ctx.shown = []
    return SimpleNamespace(
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                can_send_request=True,
                                client_params=SimpleNamespace(
                                    client_info=SimpleNamespace(name="scripted", version="0"))),
        request_id="scripted-1", elicit=elicit)


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def test_ask_user_records_a_choice_and_closes_the_question(tmp_path, tools):
    root = str(tmp_path / "r")
    out = asyncio.run(tools["ask_user"].fn(root, "custom", "How many workers?", ["R1"],
                                           choices=["one fish", "two fish"], ctx=_ctx("2")))
    assert out["status"] == "answered" and out["answer"] == "two fish"
    again = asyncio.run(tools["ask_user"].fn(root, "custom", "How many workers?", ["R1"],
                                             choices=["one fish", "two fish"], ctx=_ctx("1")))
    assert again["status"] == "answered" and again["answer"] == "two fish"   # recorded, not re-asked
    opened = tools["open_questions"].fn(root)
    assert out["id"] not in json.dumps(opened)


def test_ask_user_decline_leaves_the_question_open(tmp_path, tools):
    root = str(tmp_path / "r")
    out = asyncio.run(tools["ask_user"].fn(root, "custom", "How many workers?", ["R1"], ctx=_ctx("", "decline")))
    assert out["status"] == "open" and "decline" in out["reason"]
    opened = tools["open_questions"].fn(root)
    assert out["id"] in json.dumps(opened)


def test_ask_user_question_shaped_answer_pauses_instead_of_recording(tmp_path, tools):
    root = str(tmp_path / 'r')
    out = asyncio.run(tools['ask_user'].fn(root, 'custom', 'How many workers?', ['R1'], ctx=_ctx('what?')))
    assert out['status'] == 'open' and out['paused_for_discussion'] is True
    assert out['their_question'] == {'answer': 'what?'} and 'ask_user' in out['next']
    opened = tools['open_questions'].fn(root)
    assert out['id'] in json.dumps(opened)
    again = asyncio.run(tools['ask_user'].fn(root, 'custom', 'How many workers?', ['R1'], ctx=_ctx('two')))
    assert again['status'] == 'answered' and again['answer'] == 'two'


def test_ask_user_question_shaped_answer_pauses_with_choices_too(tmp_path, tools):
    root = str(tmp_path / 'r')
    out = asyncio.run(tools['ask_user'].fn(root, 'custom', 'Pick one', ['R1'],
                                           choices=['aaa', 'bbb'], ctx=_ctx('what?')))
    assert out['status'] == 'open' and out['paused_for_discussion'] is True


def test_ask_user_non_choice_answer_needs_follow_up(tmp_path, tools):
    root = str(tmp_path / "r")
    out = asyncio.run(tools["ask_user"].fn(root, "custom", "Pick one", ["R1"],
                                           choices=["aaa", "bbb"], ctx=_ctx("something else")))
    assert out["status"] == "answered" and "needs_follow_up" in out


def test_deployment_question_records_through_the_loop(tmp_path, tools):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "svc"
    root.mkdir()
    note_stateless(str(root), "elicitation tests run outside a run")
    out = asyncio.run(tools["ask_deployment_question"].fn(str(root), "svc", "library", "python_runtime",
                                                          ctx=_ctx("cpython-gil")))
    assert out["status"] == "answered" and "cpython-gil" in out["label"], out
    assert out["still_unknown"] == ["gil_specialisation", "library_usage"]
    again = tools["open_questions"].fn(str(root))
    assert "python_runtime" not in json.dumps(again)


def test_deployment_non_choice_stays_open_after_retries(tmp_path, tools):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "svc"
    root.mkdir()
    note_stateless(str(root), "elicitation tests run outside a run")
    out = asyncio.run(tools["ask_deployment_question"].fn(str(root), "svc", "library", "python_runtime",
                                                          ctx=_ctx("3.12")))
    assert out["status"] == "open" and "names none of" in out["reason"], out

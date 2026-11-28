"""accept_scenarios shows each scenario as plain Given/When/Then, derived from the same states with no spec
notation, checks it like ask_user's text, and takes the answer in a text field: "yes" accepts, anything else
rejects with that comment."""

import asyncio
import json
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.refine.questions import FORM_LIMIT, QuestionRefused, spec_syntax
from deixon_engine.refine.scenarios import (Scenario, ScenarioLog, check_scenario_text,
                                              export_scenarios, plain_step, plain_value)
from deixon_engine.mcp.server import build_server

EXP = Path(__file__).resolve().parent / "fixtures" / "loans"


@pytest.fixture(scope="module")
def m5():
    return export_scenarios(EXP / "Loans.tla", EXP / "Loans.cfg")


def test_m5s_scenarios_read_as_plain_four_line_forms_within_the_limit(m5):
    assert len(m5) == 5
    for s in m5:
        text = s.plain()
        assert len(text.splitlines()) == 4 and len(text) <= FORM_LIMIT
        assert all(spec_syntax(line) is None for line in text.splitlines())
        check_scenario_text(text)
    s3 = next(s for s in m5 if s.action == "Reject")
    assert s3.plain().splitlines()[2:] == ["Steps: Submit t2, then Reject t2 by h",
                                           "Result: status: t1 draft, t2 rejected"]


def test_values_and_steps_render_in_plain_words():
    assert plain_value(frozenset()) == "none" and plain_value(frozenset({"m2", "m1"})) == "m1 and m2"
    assert plain_value(True) == "yes" and plain_value(False) == "no" and plain_value(("a", 1)) == "a, 1"
    assert plain_value({"t1": "draft", "t2": frozenset({"h"})}) == "t1 draft, t2 h"
    assert plain_step('Reject("t2","h")') == "Reject t2 by h" and plain_step("Tick") == "Tick"


def test_the_digest_is_still_over_the_tla_text(m5):
    s = m5[0]
    assert s.digest() == Scenario(s.id, s.action, s.requirement_ids, s.given, s.when, s.then).digest()
    assert "|->" in s.text() and "|->" not in s.plain()


def test_a_scenario_with_spec_syntax_or_too_long_is_refused():
    with pytest.raises(QuestionRefused, match="would show spec syntax"):
        check_scenario_text("S1 X (R1)\nStart: a: b |-> c\nSteps: X\nResult: none")
    check_scenario_text("x" * FORM_LIMIT)                               # the one limit
    with pytest.raises(QuestionRefused, match="characters; a form shows at most 280"):
        check_scenario_text("x" * (FORM_LIMIT + 1))


def _accept(tmp_path, answers, monkeypatch=None, scenarios=None):
    import shutil

    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "scenario tests run outside a run")
    for f in ("Loans.tla", "Loans.cfg"):
        shutil.copy(EXP / f, tmp_path)
    seen = []

    async def person(ctx, params):
        seen.append(params)
        return mt.ElicitResult(action="accept", content={"answer": answers[len(seen) - 1]})

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool("accept_scenarios", {"root": str(tmp_path), "module": "Loans.tla",
                                                          "cfg": "Loans.cfg"})
    return json.loads(asyncio.run(go()).content[0].text), seen


def test_the_form_is_plain_text_and_yes_accepts_while_other_text_rejects(tmp_path):
    out, seen = _accept(tmp_path, ["yes", "Yes.", "OK", "accept", "No - the head should not approve cheap ones"])
    assert len(seen) == 5
    for p in seen:
        assert set(p.requested_schema["properties"]) == {"answer"} and "|->" not in p.message
        assert p.message.splitlines()[1].startswith("Start: ")
    assert out["rejected"] == [{"id": "S5", "comment": "No - the head should not approve cheap ones"}]
    assert out["unaccepted"] == ["S5"]
    recs = [json.loads(l) for l in (tmp_path / ".deixon" / "scenarios.jsonl").read_text().splitlines()]
    assert [r["id"] for r in recs] == ["S1", "S2", "S3", "S4"]
    assert all(r["shown"].startswith(r["id"] + " ") and "typed" in r for r in recs)
    assert len(ScenarioLog(tmp_path).unaccepted(export_scenarios(tmp_path / "Loans.tla",
                                                                 tmp_path / "Loans.cfg"))) == 1


def test_a_scenario_over_the_limit_is_not_sent(tmp_path, monkeypatch):
    import deixon_engine.refine.questions as Q
    monkeypatch.setattr(Q, "FORM_LIMIT", 170)                      # S5 (160 chars) fits; the rest do not
    out, seen = _accept(tmp_path, ["yes"])
    assert len(seen) == 1 and {n["id"] for n in out["not_shown"]} == {"S1", "S2", "S3", "S4"}
    assert set(out["unaccepted"]) == {"S1", "S2", "S3", "S4"}


# -- answers-file acceptance (for sessions without MCP elicitation) --


def _accept_no_elicit(tmp_path):
    import shutil
    for f in ("Loans.tla", "Loans.cfg"):
        shutil.copy(EXP / f, tmp_path)

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy") as c:
            return await c.call_tool("accept_scenarios", {"root": str(tmp_path), "module": "Loans.tla",
                                                          "cfg": "Loans.cfg"})
    return json.loads(asyncio.run(go()).content[0].text)


def _digests(*actions):
    by_action = {s.action: s.digest() for s in export_scenarios(EXP / "Loans.tla", EXP / "Loans.cfg")}
    return [by_action[a] for a in actions]


def _answers(tmp_path, body):
    d = tmp_path / ".deixon"
    d.mkdir(exist_ok=True)
    (d / "answers.yaml").write_text("decided_by:\n  client: owner\n" + body)


def test_answers_file_acceptances_close_their_scenarios_without_elicitation(tmp_path):
    digests = _digests("Approve", "Issue")
    _answers(tmp_path, "scenarios:\n  accepted:\n" + "".join(f"    - {d}\n" for d in digests))
    out = _accept_no_elicit(tmp_path)
    assert out["accepted_via_file"] == ["S1", "S2"] and set(out["unaccepted"]) == {"S3", "S4", "S5"}
    recs = [json.loads(l) for l in (tmp_path / ".deixon" / "scenarios.jsonl").read_text().splitlines()]
    assert [(r["id"], r["via"], r["client"]) for r in recs] == [("S1", "answers-file", "owner"),
                                                               ("S2", "answers-file", "owner")]
    assert all(r["file"].endswith("answers.yaml") and r["digest"] in digests for r in recs)


def test_answers_file_digests_that_match_nothing_accept_nothing(tmp_path):
    _answers(tmp_path, "scenarios:\n  accepted:\n    - deadbeefcafe\n")
    out = _accept_no_elicit(tmp_path)
    assert out["accepted_via_file"] == [] and set(out["unaccepted"]) == {"S1", "S2", "S3", "S4", "S5"}
    assert not (tmp_path / ".deixon" / "scenarios.jsonl").exists()


def test_a_malformed_scenarios_section_refuses(tmp_path):
    _answers(tmp_path, "scenarios:\n  accepted: yes\n")
    out = _accept_no_elicit(tmp_path)
    assert out["refused"] == "AnswersFileError" and "scenarios.accepted" in out["reason"]


def test_file_and_elicitation_acceptances_mix(tmp_path):
    import shutil
    for f in ("Loans.tla", "Loans.cfg"):
        shutil.copy(EXP / f, tmp_path)
    _answers(tmp_path, "scenarios:\n  accepted:\n    - %s\n" % _digests("Approve")[0])
    seen = []

    async def person(ctx, params):
        seen.append(params)
        return mt.ElicitResult(action="accept", content={"answer": "yes"})

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy",
                          elicitation_callback=person) as c:
            return await c.call_tool("accept_scenarios", {"root": str(tmp_path), "module": "Loans.tla",
                                                          "cfg": "Loans.cfg"})
    out = json.loads(asyncio.run(go()).content[0].text)
    assert out["accepted_via_file"] == ["S1"] and out["unaccepted"] == [] and len(seen) == 4


def test_acceptance_still_refuses_any_other_channel():
    from deixon_engine.errors import Refusal
    s = export_scenarios(EXP / "Loans.tla", EXP / "Loans.cfg")[0]
    import tempfile
    log = ScenarioLog(tempfile.mkdtemp())
    with pytest.raises(Refusal, match="only by the person"):
        log.accept(s, via="agent-relayed", elicitation={"action": "accept"})
    with pytest.raises(Refusal, match="names the file"):
        log.accept(s, via="answers-file", elicitation={"action": "accept"})

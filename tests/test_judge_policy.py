"""The judge choice: whether direct-model backends may answer, chosen by a person."""
import pytest
import yaml

from deixon_engine.survey.policy import Judge, PolicyError, load_policy

DECIDED = {"action": "accept", "request_id": "7", "client": "test", "at": 0}


def _write(root, judge):
    (root / ".deixon").mkdir(exist_ok=True)
    (root / ".deixon" / "policy.yaml").write_text(yaml.safe_dump({"judge": judge}))
    return load_policy(root)


def test_without_a_choice_the_judge_is_hand_back_only(tmp_path):
    j = load_policy(tmp_path).judge
    assert j == Judge() and not j.chosen and not j.enabled and j.backends == ("hand-back",)


def test_a_section_nobody_chose_counts_for_nothing(tmp_path):
    # e.g. written by an agent: no elicitation record, so direct calls stay off
    j = _write(tmp_path, {"enabled": True, "backends": ["hand-back"]}).judge
    assert not j.chosen and not j.enabled


def test_a_persons_yes_is_read(tmp_path):
    j = _write(tmp_path, {"enabled": True, "backends": ["hand-back"], "decided_by": DECIDED}).judge
    assert j.chosen and j.enabled and j.backends == ("hand-back",)


def test_a_persons_no_is_read_and_never_asked_again(tmp_path):
    j = _write(tmp_path, {"enabled": False, "decided_by": DECIDED}).judge
    assert j.chosen and not j.enabled
    declined = _write(tmp_path, {"enabled": False,
                                 "decided_by": {**DECIDED, "action": "declined"}}).judge
    assert declined.chosen and not declined.enabled   # a decline is a recorded answer too


@pytest.mark.parametrize("section, message", [
    ({"enabled": "yes"}, "must be true or false"),
    ({"enabled": True, "allow_uncalibrated": "yes"}, "must be true or false"),
    ({"enabled": True, "uncalibrated_requires_consensus": "yes"}, "must be true or false"),
    ({"enabled": True, "backends": []}, "non-empty list"),
    ({"enabled": True, "backends": "hand-back"}, "non-empty list"),
    ({"enabled": True, "backends": ["nope"]}, "unknown backend"),
    ({"enabled": True, "backends": ["hand-back"], "key_file": "x"}, "unknown key"),
    ({"enabled": True, "backends": ["hand-back"], "decided_by": {"client": "x"}}, "elicitation record"),
])
def test_refusals(tmp_path, section, message):
    with pytest.raises(PolicyError, match=message):
        _write(tmp_path, section)


def test_parse_judge_refuses_directly():
    from deixon_engine.survey.policy import parse_judge
    with pytest.raises(PolicyError, match="expected a mapping"):
        parse_judge(["hand-back"])


def test_a_choice_is_stored_only_with_its_elicitation_record(tmp_path):
    from deixon_engine.survey.policy import write_judge
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text("first_look:\n  depth_slices: 5\n")
    with pytest.raises(PolicyError, match="elicitation record"):
        write_judge(tmp_path, {"enabled": True})
    write_judge(tmp_path, {"enabled": True, "backends": ["hand-back"], "decided_by": DECIDED})
    pol = load_policy(tmp_path)
    assert pol.depth_slices == 5 and pol.judge.chosen and pol.judge.enabled


def test_judge_calls_answer_hand_back_whatever_the_choice(tmp_path):
    # stage 1: hand-back is the only backend, so the choice changes the record, never the answer
    from deixon_engine.judge import JudgeCall, judge
    call = JudgeCall(call_id="c1", prompt_version="v1", prompt="p", schema={}, input={})
    assert judge(tmp_path, call)["provenance"]["backend"] == "hand-back"
    _write(tmp_path, {"enabled": True, "backends": ["hand-back"], "decided_by": DECIDED})
    assert judge(tmp_path, call)["provenance"]["backend"] == "hand-back"


# ---------------------------------------------------------------- stage 2: api settings

def test_provider_model_and_budget_are_read(tmp_path):
    j = _write(tmp_path, {"enabled": True, "backends": ["api", "hand-back"], "provider": "anthropic",
                          "model": "claude-x", "budget_tokens": 7000, "decided_by": DECIDED}).judge
    assert (j.provider, j.model, j.budget_tokens) == ("anthropic", "claude-x", 7000)
    assert _write(tmp_path, {"enabled": False, "decided_by": DECIDED}).judge.budget_tokens is None


def test_provider_and_model_come_as_a_pair_or_not_at_all(tmp_path):
    with pytest.raises(PolicyError, match="provider without a model"):
        _write(tmp_path, {"enabled": True, "provider": "anthropic", "decided_by": DECIDED})
    with pytest.raises(PolicyError, match="model without a provider"):
        _write(tmp_path, {"enabled": True, "model": "claude-x", "decided_by": DECIDED})
    j = _write(tmp_path, {"enabled": True, "provider": "bedrock", "model": "q",
                          "decided_by": DECIDED}).judge
    assert (j.provider, j.model) == ("bedrock", "q")   # any litellm prefix: checked at call time


@pytest.mark.parametrize("budget, message", [
    (-1, "non-negative integer"), ("50", "non-negative integer"), (True, "non-negative integer"),
])
def test_budget_must_be_a_non_negative_integer(tmp_path, budget, message):
    with pytest.raises(PolicyError, match=message):
        _write(tmp_path, {"enabled": True, "budget_tokens": budget, "decided_by": DECIDED})


def test_a_full_choice_round_trips(tmp_path):
    from deixon_engine.survey.policy import write_judge
    (tmp_path / ".deixon").mkdir()
    write_judge(tmp_path, {"enabled": True, "backends": ["api"], "provider": "openai", "model": "g",
                           "budget_tokens": 100, "decided_by": DECIDED})
    j = load_policy(tmp_path).judge
    assert j.chosen and j.backends == ("api",) and j.budget_tokens == 100


# ------------------------------------------------------- stage 3a: the override

def test_allow_uncalibrated_defaults_off_and_is_read(tmp_path):
    assert _write(tmp_path, {"enabled": True, "decided_by": DECIDED}).judge.allow_uncalibrated is False
    j = _write(tmp_path, {"enabled": True, "allow_uncalibrated": True,
                          "decided_by": DECIDED}).judge
    assert j.allow_uncalibrated is True


def test_requires_consensus_defaults_on_and_is_read(tmp_path):
    assert _write(tmp_path, {"enabled": True, "decided_by": DECIDED}
                  ).judge.uncalibrated_requires_consensus is True
    j = _write(tmp_path, {"enabled": True, "uncalibrated_requires_consensus": False,
                          "decided_by": DECIDED}).judge
    assert j.uncalibrated_requires_consensus is False


# ---------------------------------------------------------------- through the server

import asyncio
import json
from pathlib import Path

import mcp.types as mt
from mcp.client import Client

from deixon_engine.mcp.server import build_server

FIX = Path(__file__).resolve().parent / "fixtures"


def _call(server, tool, args, *, elicit=None):
    from pathlib import Path as _P

    from deixon_engine.refine.begin import note_stateless
    if isinstance(args.get("root"), str) and _P(args["root"]).is_dir():
        note_stateless(args["root"], "judge tests run outside a run")

    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _answer(content, action="accept"):
    async def elicit(ctx, params):
        return mt.ElicitResult(action=action, content=content)
    return elicit


def _typed(*answers):
    """Each text form answered in turn (the judge question is one Yes/No form)."""
    queue = list(answers)

    async def elicit(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": queue.pop(0)})
    return elicit


def test_the_person_chooses_by_elicitation(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    no_client = _call(server, "choose_judge", {"root": str(tmp_path)})
    assert no_client["status"] == "unchosen" and "elicitation" in no_client["reason"]
    assert no_client["recorded_as_open"] is True
    out = _call(server, "choose_judge", {"root": str(tmp_path)}, elicit=_typed("yes"))
    assert out["status"] == "chosen"
    j = load_policy(tmp_path).judge
    assert j.chosen and j.enabled and j.backends == ("hand-back",)
    assert j.decided_by["action"] == "accept" and j.decided_by["request_id"]


def test_a_no_is_recorded_and_never_asked_again(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "choose_judge", {"root": str(tmp_path)}, elicit=_typed("no"))
    assert out["status"] == "chosen"
    j = load_policy(tmp_path).judge
    assert j.chosen and not j.enabled
    again = _call(server, "choose_judge", {"root": str(tmp_path)})
    assert again["status"] == "chosen" and again["already_chosen"] is True


def test_a_decline_records_hand_back_and_never_asks_again(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    out = _call(server, "choose_judge", {"root": str(tmp_path)}, elicit=_answer(None, "decline"))
    assert out["status"] == "chosen"
    j = load_policy(tmp_path).judge
    assert j.chosen and not j.enabled and j.decided_by["action"] == "decline"


def test_an_unanswered_judge_question_lists_as_open_until_answered(tmp_path, admitting_pool):
    server = build_server(prerequisite_problems=[])
    _call(server, "choose_judge", {"root": str(tmp_path)})   # no client: refused, recorded
    open_q = _call(server, "open_questions", {"root": str(tmp_path)})
    jq = [q for q in open_q["open"] if q["kind"] == "judge-mode"]
    assert len(jq) == 1 and jq[0]["tool"] == "choose_judge"
    _call(server, "choose_judge", {"root": str(tmp_path)}, elicit=_typed("yes"))
    open_q = _call(server, "open_questions", {"root": str(tmp_path)})
    assert all(q["kind"] != "judge-mode" for q in open_q["open"])


def test_the_answers_file_can_choose_for_a_headless_client(tmp_path, admitting_pool):
    from answers_helper import person_froze  # the person's file, frozen when placed
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "answers.yaml").write_text(
        "decided_by: {client: file-client}\njudge: {enabled: yes}\n")
    person_froze(tmp_path)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "choose_judge", {"root": str(tmp_path)})
    assert out["status"] == "chosen" and out["answered_by"] == "file-client"
    j = load_policy(tmp_path).judge
    assert j.chosen and j.enabled and j.decided_by["via"] == "answers-file"


def test_a_malformed_judge_section_is_refused_not_ignored(tmp_path, admitting_pool):
    from answers_helper import person_froze
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "answers.yaml").write_text(
        "decided_by: {client: file-client}\njudge: {enabled: maybe}\n")
    person_froze(tmp_path)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "choose_judge", {"root": str(tmp_path)})
    assert out["refused"] == "PolicyError" and "true or false" in out["reason"]
    assert not load_policy(tmp_path).judge.chosen


def test_the_answers_file_defaults_backends_to_everything(tmp_path, admitting_pool):
    from answers_helper import person_froze
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "answers.yaml").write_text(
        "decided_by: {client: file-client}\njudge: {enabled: yes, provider: openai, model: g}\n")
    person_froze(tmp_path)
    server = build_server(prerequisite_problems=[])
    out = _call(server, "choose_judge", {"root": str(tmp_path)})
    assert out["status"] == "chosen"
    assert load_policy(tmp_path).judge.backends == ("api", "command", "hand-back")


def test_the_headless_client_cannot_choose_for_the_person(tmp_path):
    from deixon_engine.mcp.headless import call_tool
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "judge tests run outside a run")
    out = call_tool("choose_judge", {"root": str(tmp_path)})
    assert out["status"] == "unchosen" and out["recorded_as_open"] is True, out
    from deixon_engine.elicitations import open_questions
    assert [q["kind"] for q in open_questions(tmp_path)] == ["judge-mode"]


def test_judge_status_reports_choice_and_spend(tmp_path, admitting_pool):
    from deixon_engine.judge import JudgeCall, judge
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_status", {"root": str(tmp_path)})
    assert out["chosen"] is False and out["backends"] == ["hand-back"]
    assert out["allow_uncalibrated"] is False
    assert out["uncalibrated_requires_consensus"] is True
    assert out["spend"] == {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": None}
    assert "choose_judge" in out["note"]
    _call(server, "choose_judge", {"root": str(tmp_path)}, elicit=_typed("yes"))
    judge(tmp_path, JudgeCall(call_id="c1", prompt_version="v1", prompt="p", schema={}, input={}))
    out = _call(server, "judge_status", {"root": str(tmp_path)})
    assert out["chosen"] is True and out["enabled"] is True and out["spend"]["calls"] == 1


def test_judge_status_reports_a_malformed_policy(tmp_path, admitting_pool):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text("judge: [1, 2]\n")
    server = build_server(prerequisite_problems=[])
    out = _call(server, "judge_status", {"root": str(tmp_path)})
    assert out["refused"] == "PolicyError" and "expected a mapping" in out["reason"]

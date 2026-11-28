"""The entry prompt (refine/begin.py + the begin_run tool): asked once per project, the new-system
goal only when the folder holds no code, and every answer routed to its skill and flow."""

import asyncio
import json
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.refine.begin import CHOICES_CODE, entry_prompt, has_code, route_for, run_state
from deixon_engine.refine.questions import QuestionLog, check_question_text
from deixon_engine.mcp.server import build_server


def _call(tool, args, *, elicit=None):
    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy",
                          elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _person(typed, seen=None):
    async def person(ctx, params):
        if seen is not None:
            seen["message"] = params.message
        return mt.ElicitResult(action="accept", content={"answer": typed})
    return person


# ---------------------------------------------------------------- detection


def test_empty_folder_holds_no_code(tmp_path):
    assert not has_code(tmp_path)


@pytest.mark.parametrize("name", ["service.py", "Pool.java", "a/b/c.java"])
def test_sources_count_as_code(tmp_path, name):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x = 1\n")
    assert has_code(tmp_path)


@pytest.mark.parametrize("name", ["pyproject.toml", "pom.xml", "package.json", "Makefile"])
def test_project_markers_count_as_code(tmp_path, name):
    (tmp_path / name).write_text("x\n")
    assert has_code(tmp_path)


def test_code_under_skipped_dirs_does_not_count(tmp_path):
    (tmp_path / ".venv/lib/a.py").parent.mkdir(parents=True)
    (tmp_path / ".venv/lib/a.py").write_text("x\n")
    (tmp_path / ".hidden/b.py").parent.mkdir(parents=True)
    (tmp_path / ".hidden/b.py").write_text("x\n")
    (tmp_path / ".deixon/answers.yaml").parent.mkdir(parents=True)
    (tmp_path / ".deixon/answers.yaml").write_text("usage: {}\n")
    assert not has_code(tmp_path)


def test_fresh_folder_has_no_run_state(tmp_path):
    assert run_state(tmp_path) is None


def test_asked_questions_are_run_state(tmp_path):
    QuestionLog(tmp_path).ask("begin", "What are we doing?", [], None, "", ["a"])
    state = run_state(tmp_path)
    assert state and state["questions_asked"] == 1 and state["questions_answered"] == 0


def test_an_answers_file_is_run_state(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon/answers.yaml").write_text("usage: {}\n")
    assert run_state(tmp_path) is not None


# ---------------------------------------------------------------- forms and routes


def test_both_entry_forms_fit_the_persons_limit():
    for code in (False, True):
        question, details, choices, goals = entry_prompt(code)
        check_question_text(question, details, None, list(choices))     # raises past 280 chars
        assert len(goals) == len(choices)


def test_new_system_is_offered_only_without_code():
    assert entry_prompt(False)[2] == ("Yes, start",)
    assert entry_prompt(False)[3] == ("new-system",)
    assert entry_prompt(True)[2] == CHOICES_CODE
    assert entry_prompt(True)[3] == ("capability", "bugfix", "feature", "adoption", "review")
    assert "First use on existing code" in CHOICES_CODE
    assert "Review a change" in CHOICES_CODE


def test_routes_name_a_skill_a_flow_and_the_framing():
    for goal in ("new-system", "capability", "bugfix", "feature", "adoption", "review"):
        route = route_for(goal)
        assert route["skill"] and route["flow"] and route["first"]
        assert "Alloy" in route["framing"] and "TLA+" in route["framing"]
        assert ".deixon/" in route["framing"]
    # every goal routes into the workflow at its entry.
    assert route_for("new-system")["skill"] == "workflow"
    assert route_for("capability")["skill"] == "workflow"
    assert route_for("bugfix")["skill"] == "workflow"
    assert route_for("feature")["skill"] == "workflow"
    assert route_for("adoption")["skill"] == "workflow"
    assert route_for("review")["skill"] == "workflow"


def test_routes_name_their_workflow_entry():
    assert route_for("new-system")["entry"] == "E1"
    assert route_for("capability")["entry"] == "E2"
    assert route_for("bugfix")["entry"] == "E2"
    assert route_for("feature")["entry"] == "E2"
    assert route_for("adoption")["entry"] == "E0"
    assert route_for("review")["entry"] == "E3"


# ---------------------------------------------------------------- the tool


def test_code_project_offers_five_goals_and_routes_capability(tmp_path):
    (tmp_path / "svc.py").write_text("x = 1\n")
    seen = {}
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("1", seen))
    assert out["status"] == "started" and out["goal"] == "capability"
    assert out["skill"] == "workflow" and out["entry"] == "E2" and "framing" in out
    assert ("1) New capability; 2) Bug fix for a failure; 3) New feature; "
            "4) First use on existing code; 5) Review a change") in seen["message"]
    assert "guardrails" in seen["message"]


def test_code_project_routes_adoption_on_four(tmp_path):
    (tmp_path / "svc.py").write_text("x = 1\n")
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("4"))
    assert out["status"] == "started" and out["goal"] == "adoption"
    assert out["skill"] == "workflow" and out["entry"] == "E0"


def test_code_project_routes_review_on_five(tmp_path):
    (tmp_path / "svc.py").write_text("x = 1\n")
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("5"))
    assert out["status"] == "started" and out["goal"] == "review"
    assert out["skill"] == "workflow" and out["entry"] == "E3"


def test_code_project_routes_bugfix_on_two(tmp_path):
    (tmp_path / "pom.xml").write_text("<p/>\n")
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("2"))
    assert out["status"] == "started" and out["goal"] == "bugfix" and out["skill"] == "workflow"


def test_empty_folder_confirms_a_new_system(tmp_path):
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("Yes, start"))
    assert out["status"] == "started" and out["goal"] == "new-system"
    assert out["skill"] == "workflow" and out["entry"] == "E1"


def test_second_call_reports_state_instead_of_prompting(tmp_path):
    _call("begin_run", {"root": str(tmp_path)}, elicit=_person("1"))
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("1"))
    assert out["status"] == "returning" and out["questions_asked"] == 1
    assert "fresh=true" in out["hint"]


def test_fresh_starts_over(tmp_path):
    _call("begin_run", {"root": str(tmp_path)}, elicit=_person("1"))
    out = _call("begin_run", {"root": str(tmp_path), "fresh": True}, elicit=_person("1"))
    assert out["status"] == "started"


def test_client_without_elicitation_gets_the_words_to_ask(tmp_path):
    out = _call("begin_run", {"root": str(tmp_path)})
    assert out["status"] == "open" and out["choices"] and out["question"]
    assert "guardrails" in out["details"]


def test_a_free_answer_asks_for_a_follow_up(tmp_path):
    out = _call("begin_run", {"root": str(tmp_path)}, elicit=_person("something else entirely"))
    assert out["status"] == "answered" and "needs_follow_up" in out and "goal" not in out


def test_the_start_skill_routes_first_and_reports_outcomes():
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    text = (skills / "start.md").read_text()
    assert "begin_run" in text and "fresh" in text
    assert "Report outcomes, not artifacts" in text
    assert "scenarios.feature" in text and "Never ask the person to read TLA+" in text


def test_every_flow_skill_reports_outcomes_and_offers_a_way_out_of_forms():
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    for name in ("refine-requirements.md", "change-guard.md", "model-slice.md"):
        text = (skills / name).read_text()
        assert "Report outcomes, not artifacts" in text, name
    refine = (skills / "refine-requirements.md").read_text()
    assert "None — I need to discuss" in refine
    assert "nothing is recorded yet" in refine
    assert "scenarios.feature" in refine


def test_thin_input_is_drafted_not_demanded():
    root = Path(__file__).resolve().parent.parent
    skills = root / "src" / "deixon_engine" / "skills"
    refine = (skills / "refine-requirements.md").read_text()
    assert "do NOT ask\n   for more prose" in refine
    assert "blank-page demand" in refine and "at most three questions per round" in refine
    assert "one-line goal is a fine start" in (skills / "start.md").read_text()
    guide = (root / "docs/user-manual/greenfield-run.md").read_text()
    assert "never demand the document first" in guide
    from deixon_engine.refine.begin import route_for
    assert "one line is fine" in route_for("new-system")["first"]
    assert "one-liner" in route_for("capability")["first"]
    assert "first-look triage" in route_for("bugfix")["first"]
    assert "which change to review" in route_for("review")["first"]


def test_greenfield_ends_in_implementation_conformance_not_specs():
    root = Path(__file__).resolve().parent.parent
    guide = (root / "docs/user-manual/greenfield-run.md").read_text()
    assert "## 5. Implement against the scenarios" in guide
    assert "model_derived_tests" in guide and "never quietly edit a scenario" in guide.lower()
    skill = (root / "src/deixon_engine/skills/refine-requirements.md").read_text()
    assert "11. **Implement against the scenarios" in skill


def test_getting_started_promises_the_entry_question_not_a_skill_choice():
    text = (Path(__file__).resolve().parent.parent / "docs/user-manual/getting-started.md").read_text()
    assert "what are we\ndoing" in text and "deixon install" not in text
    assert "pip install deixon-engine" in text and "pip install /path/to/deixon" in text
    assert "not on PyPI yet" not in text

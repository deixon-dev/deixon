"""One size limit on every elicitation form. ``check_form`` refuses a text over ``FORM_LIMIT`` (280) characters,
``send_form`` is the one place a form is sent, and the long forms -- the deployment confirmation, the evidence policy,
two deployment questions -- are laid out as short ones."""

import asyncio
import json
import re
import types
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.deploy.model import DIMENSIONS, QUESTIONS, DeploymentModel, Value
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.refine.begin import note_stateless
from deixon_engine.refine.questions import FORM_LIMIT, QuestionRefused, check_form, check_question_text
from deixon_engine.mcp.server import (EVIDENCE_QUESTION, Confirm, EvidenceChoice, build_server,
                                         confirmation_pages)
from deixon_engine.mcp.text_forms import _form, _plan, elicit_text, send_form

SRC = Path(__file__).resolve().parent.parent / "src"


def test_the_limit_passes_280_characters_and_refuses_281():
    assert FORM_LIMIT == 280
    check_form("x" * 280)
    with pytest.raises(QuestionRefused, match="the form is 281 characters; a form shows at most 280"):
        check_form("x" * 281)


class _Ctx:
    def __init__(self, typed="yes"):
        self.typed, self.forms = typed, []

    async def elicit(self, message, schema):
        self.forms.append(message)
        return types.SimpleNamespace(action="accept", data=schema(answer=self.typed))


def test_send_form_never_sends_an_overlong_text():
    ctx = _Ctx()
    with pytest.raises(QuestionRefused):
        asyncio.run(send_form(ctx, "x" * 281, Confirm))
    assert ctx.forms == []
    r = asyncio.run(elicit_text(ctx, "Is it right? " + "x" * 300, Confirm))
    assert r.action == "too_long" and r.data is None and "nothing was asked" in r.reason and ctx.forms == []


def test_every_form_in_src_goes_through_send_form():
    calls = {str(p.relative_to(SRC)): len(re.findall(r"ctx\.elicit\(", p.read_text()))
             for p in SRC.rglob("*.py")}
    assert {k: v for k, v in calls.items() if v} == {"deixon_engine/mcp/text_forms.py": 1}


def test_a_question_is_limited_as_a_whole_form():
    check_question_text("Allowed?", "d" * 200)
    with pytest.raises(QuestionRefused, match="a form shows at most 280. Shorten the details"):
        check_question_text("Allowed?", "d" * 200, choices=["Yes, it is allowed", "No, never", "Only on Fridays"])


def _call(root, tool, args, *typed):
    if Path(root).is_dir():
        note_stateless(str(root), "elicitation-form tests run outside a run")
    queue, seen = list(typed), []

    async def person(ctx, params):
        seen.append(params.message)
        return mt.ElicitResult(action="accept", content={"answer": queue.pop(0) if len(queue) > 1 else queue[0]})

    async def go():
        async with Client(build_server(prerequisite_problems=[]), mode="legacy", elicitation_callback=person) as c:
            return await c.call_tool(tool, {"root": str(root), **args})
    return json.loads(asyncio.run(go()).content[0].text), seen


def test_ask_user_refuses_an_overlong_form_and_asks_nothing(tmp_path):
    out, seen = _call(tmp_path, "ask_user", {"kind": "custom", "question": "May a manager reject it? " + "q" * 270,
                                             "requirement_ids": ["R1"]}, "yes")
    assert out["refused"] == "QuestionRefused" and "a form shows at most 280" in out["reason"] and seen == []


# ---------------------------------------------------------------- the deployment confirmation, in pages

def _model(root):
    m = DeploymentModel("shop", "prod")
    long_src = "deploy/prod/shop.yaml#spec.template.spec.containers.0.env.0.value"
    for d in DIMENSIONS:
        m.values[d] = (Value("at-least-once", "answered by a person (elicitation 2)", "answered") if d == "messaging"
                       else Value("", "no shared cache in configuration; in-process caches are in the census",
                                  "not-applicable") if d == "cache"
                       else Value("2" if d in ("instances", "processes", "threads") else "x", long_src, "inferred"))
    DeploymentStore(root).save_proposal(m)
    return DeploymentStore(root).load("shop", "prod")


def test_the_confirmation_is_laid_out_in_pages_within_the_limit_with_every_dimension_once(tmp_path):
    m = _model(tmp_path)
    pages = confirmation_pages(m)
    assert len(pages) >= 2 and len(m.text_for_confirmation()) > FORM_LIMIT
    forms = [_form(p, _plan(Confirm)[0], True, 1, 1) for p in pages]
    assert all(len(f) <= FORM_LIMIT for f in forms), [len(f) for f in forms]
    assert pages[0].startswith(f"shop (prod), part 1 of {len(pages)}:")
    named = [d for p in pages for line in p.splitlines()[1:] for d in re.findall(r"(?:^|[:;] )(\w+)(?= =|;|$)", line)]
    assert sorted(named) == sorted(m.dimensions()), named
    assert any("read from deploy/prod/shop.yaml: instances = 2" in p for p in pages)       # the file, not the anchor
    assert any("not applicable: cache" in p for p in pages) and any("answered: messaging = at-least-once" in p
                                                                    for p in pages)


def test_yes_on_every_page_confirms_and_a_no_with_a_fix_on_any_page_records_it(tmp_path):
    m = _model(tmp_path)
    n = len(confirmation_pages(m))
    out, seen = _call(tmp_path, "confirm_deployment_model", {"service": "shop", "profile": "prod"}, "yes")
    assert out["status"] == "confirmed" and len(seen) == n, out
    conf = DeploymentStore(tmp_path).load("shop", "prod").confirmation
    assert conf["shown"] == m.text_for_confirmation() and len(conf["pages"]) == n and len(conf["typed"]) == n

    root = tmp_path / "b"
    _model(root)
    out, seen = _call(root, "confirm_deployment_model", {"service": "shop", "profile": "prod"},
                      "yes", "No, threads: 8", *["yes"] * n)
    assert out["status"] == "unconfirmed" and out["corrections_applied"] == {"threads": "8"} and len(seen) == n, out
    assert not DeploymentStore(root).load("shop", "prod").confirmed


def test_an_unclear_page_stops_the_confirmation(tmp_path):
    _model(tmp_path)
    out, seen = _call(tmp_path, "confirm_deployment_model", {"service": "shop", "profile": "prod"}, "perhaps")
    assert out["status"] == "unconfirmed" and "names none of" in out["reason"] and len(seen) == 3   # three tries


# ---------------------------------------------------------------- the evidence policy and deployment questions

def test_every_evidence_form_and_every_deployment_question_fits():
    plan = _plan(EvidenceChoice)
    sizes = [len(_form(EVIDENCE_QUESTION, f, n == 1, n, len(plan))) for n, f in enumerate(plan, 1)]
    assert len(sizes) == 5 and max(sizes) <= FORM_LIMIT, sizes
    for d, q in QUESTIONS.items():
        check_form(f"payments-service (production): {q}", d)
    assert "'warmed'" in QUESTIONS["gil_specialisation"] and "'cpython-free-threaded'" in QUESTIONS["python_runtime"]


@pytest.mark.parametrize("typed,level", [
    (("no", "no", "none", "1"), "statically confirmed"),            # 1) default: static only
    (("yes", "no", "none", "3"), "reproduced on the code"),
    (("yes", "no", "none", "none"), "reproduced on the code"),      # 'none': the default for run_local
    (("no", "no", "none", "statically confirmed"), "statically confirmed")])
def test_the_bug_level_is_a_numbered_choice_answered_by_number_name_or_none(tmp_path, typed, level):
    # a manual check: the fifth form listed the levels in quotes, and "1" was refused
    out, seen = _call(tmp_path, "choose_evidence_policy", {}, *typed)
    assert out["status"] == "chosen" and out["evidence"]["bug_requires"] == level, out
    assert "1) default; 2) statically confirmed; 3) reproduced on the code" in seen[3] and len(seen[3]) <= FORM_LIMIT


def test_an_unclear_bug_level_records_no_policy(tmp_path):
    out, seen = _call(tmp_path, "choose_evidence_policy", {}, "no", "no", "none", "perhaps")
    assert out["status"] == "unchosen" and "names none of" in out["reason"] and len(seen) == 6


def test_the_test_environment_is_asked_only_after_a_yes(tmp_path):
    # a manual check: after No to a test environment, the next form still asked for one, and the
    # answer typed there made the policy unusable ("test_environment is set but run_test_env is not among the modes")
    out, seen = _call(tmp_path, "choose_evidence_policy", {}, "no", "no", "none", "1")
    assert out["status"] == "chosen" and out["evidence"]["test_environment"] is None and len(seen) == 4, out
    assert not any("Which test environment" in m for m in seen)
    assert [m.splitlines()[-2][:8] if i else "" for i, m in enumerate(seen)][1:] == ["(2 of 5)", "(3 of 4)", "(4 of 4)"]
    root = tmp_path / "b"
    out, seen = _call(root, "choose_evidence_policy", {}, "no", "yes", "staging", "none", "1")
    assert out["status"] == "chosen" and out["evidence"]["test_environment"] == "staging" and len(seen) == 5, out
    assert seen[2].startswith("(3 of 5) Which test environment should it use?")


def test_an_unclear_answer_is_asked_again_in_the_same_call_with_a_note(tmp_path):
    # a manual check: "4" to the first evidence form ended the call with "names none of: Yes, No"
    out, seen = _call(tmp_path, "choose_evidence_policy", {}, "4", "2", "no", "none", "1")
    assert out["status"] == "chosen" and out["evidence"]["modes"] == ["static"] and len(seen) == 5, out
    again = seen[1]
    assert again.startswith("Try 2 of 3: '4' is not one of the answers.\n(1 of 5) May it replay") and \
        len(again) <= FORM_LIMIT                       # the 276-character first form, without its opening message
    assert out["evidence"]["decided_by"]["typed"]["run_local"] == "2"
    assert out["evidence"]["decided_by"]["typed"]["run_local:earlier"] == ["4"]
    # a short form keeps its message under the note
    ctx = types.SimpleNamespace(forms=[], answers=["yes please", "1"])

    async def elicit(message, schema):
        ctx.forms.append(message)
        return types.SimpleNamespace(action="accept", data=schema(answer=ctx.answers.pop(0)))
    ctx.elicit = elicit
    r = asyncio.run(elicit_text(ctx, "Is it right?", Confirm))
    assert r.action == "accept" and r.data.confirmed is True
    assert ctx.forms[1] == "Try 2 of 3: 'yes please' is not one of the answers.\n" + ctx.forms[0]


def test_a_bare_number_for_a_name_or_path_is_asked_again(tmp_path):
    # a manual check: "2" and "1" typed for the test environment and the observations were stored
    # as an environment named "2" and a log path "1"
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "app.jsonl").write_text("")
    out, seen = _call(tmp_path, "choose_evidence_policy", {},
                      "no", "yes", "2", "staging", "1", "logs/app.jsonl", "1")
    assert out["status"] == "chosen" and len(seen) == 7, out
    ev = out["evidence"]
    assert ev["test_environment"] == "staging" and ev["observations"] == ["logs/app.jsonl"], ev
    assert seen[3].startswith("Try 2 of 3: '2' is a number; this one takes your own words.\n")
    assert ev["decided_by"]["typed"]["observations:earlier"] == ["1"]
    out, _ = _call(tmp_path / "b", "choose_evidence_policy", {}, "no", "yes", "2", "2", "2")
    assert out["status"] == "unchosen" and "takes your own words, after 3 tries" in out["reason"], out


def test_a_number_stays_a_fine_answer_where_a_value_is_asked_for():
    from deixon_engine.mcp.server import OptionAnswer
    r = asyncio.run(elicit_text(_Ctx("8"), "Which value do you set for workers?", OptionAnswer))
    assert r.action == "accept" and r.data.value == "8"


def test_an_observation_path_must_exist_under_the_root_and_is_asked_again_when_not(tmp_path):
    # a manual check: "answer" was taken as a log path
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "app.jsonl").write_text("")
    (tmp_path / "traces").mkdir()
    out, seen = _call(tmp_path, "choose_evidence_policy", {}, "no", "no", "answer", "logs/app.jsonl, traces", "1")
    assert out["status"] == "chosen" and out["evidence"]["observations"] == ["logs/app.jsonl", "traces"], out
    assert seen[3].startswith("Try 2 of 3: 'answer' is no file or folder under the project.\n(3 of 4) Logs")
    assert out["evidence"]["decided_by"]["typed"]["observations:earlier"] == ["answer"]
    # one missing path among several; a path outside the root; then three misses record no policy
    root = tmp_path / "b"
    (root / "logs").mkdir(parents=True)
    (root / "logs" / "app.jsonl").write_text("")
    outside = tmp_path / "elsewhere.log"                          # exists, but not under root
    outside.write_text("")
    out, seen = _call(root, "choose_evidence_policy", {}, "no", "no", "logs/app.jsonl, logs/gone.jsonl",
                      str(outside), "../elsewhere.log")
    assert out["status"] == "unchosen" and "after 3 tries" in out["reason"] and len(seen) == 5, out
    assert "'logs/gone.jsonl' is no file" in seen[3] and "elsewhere.log' is no file" in seen[4]


def test_no_observations_need_no_path(tmp_path):
    out, _ = _call(tmp_path, "choose_evidence_policy", {}, "no", "no", "none", "1")
    assert out["status"] == "chosen" and out["evidence"]["observations"] == [] and \
        "observations" not in out["evidence"]["modes"], out


def test_every_retry_says_which_try_it_is_even_when_the_form_is_long():
    # a manual check: the 231-character loop form came back unchanged, with no sign of a retry
    from deixon_engine.mcp.server import YesNoAnswer
    q = ("Are `Hub`'s callbacks and `Hub.add` / `Hub.add_reader` / `Hub.call_soon` called only from the loop's thread? "
         "No if some other thread calls them.")
    ctx = types.SimpleNamespace(forms=[], answers=["maybe", "perhaps", "no"])

    async def elicit(message, schema):
        ctx.forms.append(message)
        return types.SimpleNamespace(action="accept", data=schema(answer=ctx.answers.pop(0)))
    ctx.elicit = elicit
    r = asyncio.run(elicit_text(ctx, q, YesNoAnswer))
    assert r.action == "accept" and r.data.yes is False and r.typed["yes:earlier"] == ["maybe", "perhaps"]
    assert ctx.forms[1].startswith("Try 2 of 3: 'maybe' is not one of the answers.\n")
    assert ctx.forms[2].startswith("Try 3 of 3: 'perhaps' is not one of the answers.\n")
    assert all(len(f) <= FORM_LIMIT for f in ctx.forms)
    # a message too long to keep beside the note is shortened, never the note dropped
    ctx.forms, ctx.answers = [], ["maybe", "yes"]
    r = asyncio.run(elicit_text(ctx, q + " " + "x" * 30, YesNoAnswer))
    assert ctx.forms[1].startswith("Try 2 of 3: ") and "…\nPossible answers: 1) Yes; 2) No" in ctx.forms[1]
    assert len(ctx.forms[1]) <= FORM_LIMIT and r.data.yes is True


def _deploy(root, dimension, *typed):
    return _call(root, "ask_deployment_question", {"service": "mylib", "profile": "library", "dimension": dimension},
                 *typed)


def test_the_python_runtime_and_gil_questions_are_numbered_choices_asked_again_when_unclear(tmp_path):
    # a manual check: "why do you care?" was stored as the Python runtime, and the dimension counted
    # as answered though the engine read it as unknown. (A question-shaped answer now pauses for
    # discussion instead of retrying; "maybe" keeps the retry path exercised.)
    out, seen = _deploy(tmp_path, "python_runtime", "maybe", "1")
    assert out["status"] == "answered" and "python_runtime" not in out["still_unknown"], out
    assert "1) cpython-gil; 2) cpython-free-threaded; 3) pypy; 4) cpython2-gil; 5) unknown" in seen[0]
    assert seen[1].startswith("Try 2 of 3: 'maybe' is not one of the answers.")
    m = DeploymentStore(tmp_path).load("mylib", "library")
    assert m.get("python_runtime") == "cpython-gil"
    assert m.values["python_runtime"].status == "answered"
    out, seen = _deploy(tmp_path, "gil_specialisation", "2")
    assert out["status"] == "answered" and DeploymentStore(tmp_path).load("mylib", "library").get(
        "gil_specialisation") == "unwarmed" and "1) warmed; 2) unwarmed; 3) unknown" in seen[0]
    assert all(len(f) <= FORM_LIMIT for f in seen)


def test_three_unclear_runtime_answers_record_nothing(tmp_path):
    out, seen = _deploy(tmp_path, "python_runtime", "maybe")
    assert out["status"] == "open" and "after 3 tries" in out["reason"] and len(seen) == 3, out
    _, again = _deploy(tmp_path, "python_runtime", "2")              # still asked: nothing was recorded
    assert len(again) == 1


def test_a_deployment_answer_keeps_its_elicitation_evidence(tmp_path):
    # a manual check: the store kept only "answered by a person (elicitation 5)"
    _deploy(tmp_path, "python_runtime", "maybe", "2")
    _deploy(tmp_path, "library_usage", "from several threads at once")
    m = DeploymentStore(tmp_path).load("mylib", "library")
    ev = m.values["python_runtime"].elicitation
    assert ev["action"] == "accept" and ev["client"] and "client_version" in ev and ev["request_id"]
    assert ev["typed"] == {"runtime": "2", "runtime:earlier": ["maybe"]}
    assert m.values["library_usage"].elicitation["typed"] == "from several threads at once"
    raw = json.loads(DeploymentStore(tmp_path).path("mylib", "library").read_text())["values"]
    assert raw["python_runtime"]["elicitation"]["typed"]["runtime"] == "2"
    assert "elicitation" not in raw["gil_specialisation"]                 # unanswered: stored as before


def test_inferred_values_and_older_files_are_unchanged(tmp_path):
    m = _model(tmp_path)
    assert all(v.elicitation is None for v in m.values.values())
    raw = json.loads(DeploymentStore(tmp_path).path("shop", "prod").read_text())["values"]
    assert not any("elicitation" in v for v in raw.values())              # no new key on an inferred value
    old = {"value": "2", "source": "deploy/x.yaml", "status": "inferred"}
    assert Value(**old) == Value("2", "deploy/x.yaml", "inferred", elicitation={"client": "c"})   # never compared


def test_a_correction_at_confirmation_keeps_the_typed_page(tmp_path):
    _model(tmp_path)
    n = len(confirmation_pages(DeploymentStore(tmp_path).load("shop", "prod")))
    _call(tmp_path, "confirm_deployment_model", {"service": "shop", "profile": "prod"},
          "No, threads: 8", *["yes"] * n)
    ev = DeploymentStore(tmp_path).load("shop", "prod").values["threads"].elicitation
    assert ev["typed"][0] == {"confirmed": "No, threads: 8"} and ev["client"]

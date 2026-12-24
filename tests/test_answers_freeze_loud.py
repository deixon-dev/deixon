"""Loud answers freeze (F10): a present but non-counting file is never silent.

(a) ``begin_run`` replies and the first-look report's ``answers_file`` block surface ``why_not``
with the recovery action whenever a present file does not count; (b) every reply that already
carries answers-file provenance carries ``freeze_changed: true`` when the bytes are no longer the
frozen file's; (c) ``fresh=true`` re-freezes only with the person's elicited yes.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
import yaml

from answers_helper import person_froze
from deixon_engine.elicitations import KINDS, TOOL, is_answered, open_questions
from deixon_engine.errors import Refusal
from deixon_engine.mcp.server import headless_answer
from deixon_engine.refine import frozen as F
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import _approvals_open, answers_file_summary

CLIENT = {"decided_by": {"client": "file-client", "by": "person", "at": "2026-11-15"}}


def _write(root, body: dict) -> None:
    p = root / ".deixon" / "answers.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump({**CLIENT, **body}))


class _NoElicit:
    """A client with no elicitation channel (headless)."""

    class session:
        client_capabilities = None
        can_send_request = False


def _person(answer="yes", action="accept"):
    """A client the person answers through (the golden-drop fake)."""

    async def elicit(text, schema):
        _person.shown.append(text)
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))

    _person.shown = []
    return SimpleNamespace(
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()),
                                can_send_request=True,
                                client_params=SimpleNamespace(client_info=SimpleNamespace(name="scripted",
                                                                                          version="0"))),
        request_id="scripted-1", elicit=elicit)


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _begin(tools, root, fresh=False, ctx=None):
    return asyncio.run(tools["begin_run"].fn(str(root), fresh=fresh, ctx=ctx))


# --- (a) begin_run and the report name why_not with the recovery action ------------------------------


def test_begin_run_names_why_not_and_recovery_for_a_changed_file(tmp_path, tools):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    first = _begin(tools, tmp_path, ctx=_NoElicit())
    assert first.get("answers_file") is True              # run_state's bool: the file counts, quiet
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, ctx=_NoElicit())
    assert out["answers_file"]["why_not"].startswith("changed since the run began")
    assert "begin_run fresh=true asks them to re-freeze it" in out["answers_file"]["recover"]


def test_begin_run_is_quiet_when_the_file_counts_or_is_absent(tmp_path, tools):
    assert "answers_file" not in _begin(tools, tmp_path, ctx=_NoElicit())
    counted = tmp_path / "counted"
    counted.mkdir()
    _write(counted, {"usage": {"shop.inventory.Inventory": "threads"}})
    assert _begin(tools, counted, ctx=_NoElicit()).get("answers_file") is True
    assert _begin(tools, counted, ctx=_NoElicit()).get("answers_file") is True


def test_report_block_and_approvals_carry_the_recovery_action(tmp_path):
    F.freeze(tmp_path)                                    # the run begins with no file
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    assert answers_file_summary(tmp_path) == {
        "present": True, "read": False, "why_not": "written after the run began with no answers file",
        "recover": "ask the person to confirm the file as it is now: begin_run fresh=true asks them to "
                   "re-freeze it"}
    assert any(a.startswith("answers file not read: written after the run began with no answers file; "
                             "recover: ask the person to confirm the file as it is now")
               for a in _approvals_open(tmp_path, [], Policy()))


def test_malformed_file_block_names_fixing_it(tmp_path):
    _write(tmp_path, {"no_such_section": {"x": 1}})
    F.freeze(tmp_path)                                    # frozen bytes that do not validate
    out = answers_file_summary(tmp_path)
    assert out["read"] is False and out["why_not"].startswith("malformed")
    assert out["recover"].startswith("fix the file so it parses and validates")


# --- (b) answers-file provenance carries freeze_changed -------------------------------------------------


@pytest.mark.parametrize("tool", ["choose_evidence_policy", "choose_judge"])
def test_a_recorded_choice_flags_when_the_file_changed(tmp_path, tool):
    section = {"evidence": {"modes": ["static"]}} if tool == "choose_evidence_policy" else {
        "judge": {"enabled": "yes"}}
    _write(tmp_path, section)
    person_froze(tmp_path)
    fresh = headless_answer(tool, {"root": str(tmp_path)}, elicitable=False)
    assert fresh["status"] == "chosen" and "freeze_changed" not in fresh
    again = headless_answer(tool, {"root": str(tmp_path)}, elicitable=False)
    assert again["already_chosen"] is True and "freeze_changed" not in again
    _write(tmp_path, {**section, "usage": {"shop.inventory.Inventory": "threads"}})
    late = headless_answer(tool, {"root": str(tmp_path)}, elicitable=False)
    assert late["already_chosen"] is True and late["freeze_changed"] is True


def test_fresh_answers_carry_no_flag(tmp_path):
    from deixon_engine.refine.questions import QuestionLog
    q = QuestionLog(tmp_path).ask("begin", "What is the goal here?", [], None, "details " * 20, ["a", "b"])
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "mod.py").write_text("class C:\n    pass\n")
    _write(tmp_path, {"questions": {q.id: "a"},
                      "sharing": {"pkg.mod.C": "yes"},
                      "usage": {"pkg.Pool": "threads"},
                      "deployment": {"profile": "library", "confirm": True, "dimensions": {
                          "python_runtime": "cpython-gil", "gil_specialisation": "warmed",
                          "library_usage": "threads"}}})
    person_froze(tmp_path)
    kinds = {
        "ask_user": {"root": str(tmp_path), "kind": "begin", "question": "What is the goal here?",
                     "requirement_ids": [], "scenario": None, "details": "details " * 20,
                     "choices": ["a", "b"]},
        "answer_sharing_question": {"root": str(tmp_path), "question_id": "sharing:pkg.mod.C"},
        "answer_question": {"root": str(tmp_path), "question_id": "usage:pkg.Pool"},
        "ask_deployment_question": {"root": str(tmp_path), "service": "svc", "profile": "library",
                                    "dimension": "library_usage"},
        "confirm_deployment_model": {"root": str(tmp_path), "service": "svc", "profile": "library"},
    }
    for tool, args in kinds.items():
        out = headless_answer(tool, args, elicitable=False)
        assert out["status"] in ("answered", "confirmed"), (tool, out)
        assert "freeze_changed" not in out, tool


def test_answers_from_before_a_re_freeze_flag_as_late(tmp_path):
    _write(tmp_path, {"evidence": {"modes": ["static"]}})
    person_froze(tmp_path)
    headless_answer("choose_evidence_policy", {"root": str(tmp_path)}, elicitable=False)
    _write(tmp_path, {"evidence": {"modes": ["static"]}, "usage": {"shop.inventory.Inventory": "threads"}})
    F.refreeze(tmp_path, evidence={"action": "accept", "request_id": "r", "client": "person"})
    out = headless_answer("choose_evidence_policy", {"root": str(tmp_path)}, elicitable=False)
    assert out["already_chosen"] is True and out["freeze_changed"] is True


def test_driver_answers_never_flag(tmp_path):
    from deixon_engine.mcp.server import _freeze_flag
    assert _freeze_flag(tmp_path, {"via": "driver-envelope", "sha256": "other"}) == {}
    assert _freeze_flag(tmp_path, {"via": "answers-file"}) == {}          # no hash: nothing to compare
    assert _freeze_flag(tmp_path, None) == {}


# --- (c) fresh=true re-freezes only with the person's yes ------------------------------------------------


def test_fresh_without_a_client_declines_loudly_and_keeps_the_freeze(tmp_path, tools):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    before = F.record(tmp_path)
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, fresh=True, ctx=None)
    assert "refused" not in out                                     # headless: loud, never bricked
    assert out["answers_file"]["why_not"].startswith("changed since the run began")
    assert out["refreeze"]["status"] == "declined" and "cannot be asked" in out["refreeze"]["reason"]
    assert F.record(tmp_path) == before and not F.file_counts(tmp_path)
    assert any(q["kind"] == "refreeze" for q in open_questions(tmp_path))


def test_fresh_with_the_persons_yes_re_freezes(tmp_path, tools):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    old = F.record(tmp_path)["sha256"]
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, fresh=True, ctx=_person("yes"))
    assert "Re-freeze the answers file as it is now?" in _person.shown[0]
    rec = F.record(tmp_path)
    assert rec["source"] == "person" and rec["sha256"] == F.file_sha(tmp_path)
    assert rec["previous_sha256"] == old and rec["evidence"]["client"] == "scripted"
    assert F.file_counts(tmp_path) and "answers_file" not in out      # the file counts now: quiet
    assert out["refreeze"]["status"] == "re-frozen" and out["refreeze"]["previous_sha256"] == old


@pytest.mark.parametrize("answer,action", [("no", "accept"), ("", "decline")])
def test_fresh_with_no_or_decline_is_refused(tmp_path, tools, answer, action):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    before = F.record(tmp_path)
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, fresh=True, ctx=_person(answer, action))
    assert out["refused"] == "RefreezeNeedsThePerson"
    assert "the freeze is unchanged and the file still does not count" in out["reason"]
    assert F.record(tmp_path) == before and not F.file_counts(tmp_path)


def test_fresh_with_discuss_pauses_and_keeps_the_freeze(tmp_path, tools):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    before = F.record(tmp_path)
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, fresh=True, ctx=_person("", "discuss"))
    assert out["paused_for_discussion"] is True
    assert F.record(tmp_path) == before and not F.file_counts(tmp_path)


def test_refreeze_needs_the_persons_record_and_freeze_never_replaces(tmp_path):
    from deixon_engine.refine.frozen import refreeze
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    first = F.freeze(tmp_path)
    with pytest.raises(Refusal):
        refreeze(tmp_path, evidence=None)
    with pytest.raises(Refusal):
        refreeze(tmp_path, evidence={})
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    assert F.freeze(tmp_path) == first and F.record(tmp_path) == first   # no other caller replaces
    rec = refreeze(tmp_path, evidence={"action": "accept", "request_id": "r", "client": "c"})
    assert rec["source"] == "person" and rec["sha256"] == F.file_sha(tmp_path)


def test_fresh_re_freezes_a_file_read_before_any_freeze(tmp_path, tools):
    from deixon_engine.deploy.answers import load_answers_file
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    assert load_answers_file(tmp_path) is None                # read before any freeze
    assert F.record(tmp_path)["source"] == F.FIRST_READ
    out = _begin(tools, tmp_path, fresh=True, ctx=_person("yes"))
    assert out["refreeze"]["status"] == "re-frozen"
    assert F.record(tmp_path)["source"] == "person" and F.file_counts(tmp_path)


def test_recovery_names_each_case(tmp_path):
    assert F.recovery(tmp_path) is None                                     # no file: quiet
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    assert F.recovery(tmp_path) == \
        "call begin_run before any other tool: it freezes the answers file as it is now"
    person_froze(tmp_path)
    assert F.recovery(tmp_path) is None                                     # the file counts: quiet
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    assert "begin_run fresh=true asks them to re-freeze it" in F.recovery(tmp_path)


def test_recovery_names_first_read_and_written_after(tmp_path):
    from deixon_engine.deploy.answers import load_answers_file
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    assert load_answers_file(tmp_path) is None
    assert "begin_run fresh=true asks them to re-freeze it" in F.recovery(tmp_path)
    later = tmp_path / "later"
    later.mkdir()
    F.freeze(later)                                                         # the run begins with no file
    _write(later, {"usage": {"shop.inventory.Inventory": "threads"}})
    assert "begin_run fresh=true asks them to re-freeze it" in F.recovery(later)


def test_refreeze_is_a_registered_question_answered_when_the_file_counts(tmp_path):
    assert "refreeze" in KINDS and TOOL["refreeze"] == "begin_run"
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    person_froze(tmp_path)
    assert is_answered(tmp_path, "refreeze", {}) is True
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    assert is_answered(tmp_path, "refreeze", {}) is False

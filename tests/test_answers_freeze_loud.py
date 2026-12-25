"""Loud answers freeze (F10): a present but non-counting file is never silent.

(a) ``begin_run`` replies and the first-look report's ``answers_file`` block surface ``why_not``
with the recovery action whenever a present file does not count; (b) every reply that already
carries answers-file provenance carries ``freeze_changed: true`` when the bytes are no longer the
frozen file's; (c) ``fresh=true`` re-freezes only with the person's elicited yes.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import itertools
import sys
from pathlib import Path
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
    F.refreeze(tmp_path, evidence={"action": "accept", "request_id": "r", "client": "person"},
               asked_sha=F.file_sha(tmp_path))
    out = headless_answer("choose_evidence_policy", {"root": str(tmp_path)}, elicitable=False)
    assert out["already_chosen"] is True and out["freeze_changed"] is True


def test_driver_answers_never_flag(tmp_path):
    from deixon_engine.mcp.server import _freeze_flag
    assert _freeze_flag(tmp_path, {"via": "driver-envelope", "sha256": "other"}) == {}
    assert _freeze_flag(tmp_path, {"via": "answers-file"}) == {}          # no hash: nothing to compare
    assert _freeze_flag(tmp_path, None) == {}


# --- (c) fresh=true re-freezes only with the person's yes ------------------------------------------------


def test_fresh_without_a_client_refuses_loudly_and_keeps_the_freeze(tmp_path, tools):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    before = F.record(tmp_path)
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, fresh=True, ctx=None)
    assert "refused" not in out                                     # headless: loud, never bricked
    assert out["answers_file"]["why_not"].startswith("changed since the run began")
    assert out["refreeze"]["status"] == "refused" and "cannot be asked" in out["refreeze"]["reason"]
    assert F.record(tmp_path) == before and not F.file_counts(tmp_path)
    assert any(q["kind"] == "refreeze" for q in open_questions(tmp_path))


def test_fresh_with_the_persons_yes_re_freezes(tmp_path, tools):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    old = F.record(tmp_path)["sha256"]
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, fresh=True, ctx=_person("yes"))
    assert f"Re-freeze answers file {F.file_sha(tmp_path)[:12]} (frozen {old[:12]})?" \
        in _person.shown[0] and "Yes binds these bytes." in _person.shown[0]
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
    assert f"restore the bytes frozen when the run began (sha256 {before['sha256'][:12]})" in out["reason"]
    assert "remove the file" in out["reason"]                       # the way out, not the same question again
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
        refreeze(tmp_path, evidence=None, asked_sha=F.file_sha(tmp_path))
    with pytest.raises(Refusal):
        refreeze(tmp_path, evidence={}, asked_sha=F.file_sha(tmp_path))
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    assert F.freeze(tmp_path) == first and F.record(tmp_path) == first   # no other caller replaces
    rec = refreeze(tmp_path, evidence={"action": "accept", "request_id": "r", "client": "c"},
                   asked_sha=F.file_sha(tmp_path))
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


# --- the yes is bound to the bytes the question showed (review B1) ---------------------------------------


def _person_rewriting(root, body):
    """The person says yes; while the question is open, the file is rewritten (a concurrent writer)."""
    ctx = _person("yes")
    inner = ctx.elicit

    async def elicit(text, schema):
        _write(root, body)
        return await inner(text, schema)

    ctx.elicit = elicit
    return ctx


def test_a_yes_does_not_bless_bytes_written_during_the_question(tmp_path, tools):
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    before = F.record(tmp_path)
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    asked = F.file_sha(tmp_path)
    out = _begin(tools, tmp_path, fresh=True,
                 ctx=_person_rewriting(tmp_path, {"usage": {"shop.inventory.Inventory": "agent-wrote"}}))
    assert asked[:12] in _person.shown[0]                             # the question named B
    assert out["refused"] == "RefreezeBytesMoved" and "changed while the person was asked" in out["reason"]
    assert F.record(tmp_path) == before and not F.file_counts(tmp_path)  # C is not frozen
    assert any(q["kind"] == "refreeze" for q in open_questions(tmp_path))
    now = F.file_sha(tmp_path)                                         # asked again, about C this time
    again = _begin(tools, tmp_path, fresh=True, ctx=_person("yes"))
    assert now[:12] in _person.shown[0] and again["refreeze"]["status"] == "re-frozen"
    assert F.record(tmp_path)["sha256"] == now and F.file_counts(tmp_path)


def test_refreeze_refuses_bytes_other_than_those_asked_about(tmp_path):
    ev = {"action": "accept", "request_id": "r", "client": "c"}
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    first = F.freeze(tmp_path)
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    asked = F.file_sha(tmp_path)
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "agent-wrote"}})
    with pytest.raises(F.RefreezeBytesMoved):
        F.refreeze(tmp_path, evidence=ev, asked_sha=asked)
    with pytest.raises(F.RefreezeBytesMoved):
        F.refreeze(tmp_path, evidence=ev, asked_sha=None)
    assert F.record(tmp_path) == first
    rec = F.refreeze(tmp_path, evidence=ev, asked_sha=F.file_sha(tmp_path))      # the bytes asked about
    assert rec["sha256"] == F.file_sha(tmp_path) and F.file_counts(tmp_path)


def test_no_after_a_first_read_names_removing_the_file(tmp_path, tools):
    from deixon_engine.deploy.answers import load_answers_file
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    assert load_answers_file(tmp_path) is None
    out = _begin(tools, tmp_path, fresh=True, ctx=_person("no"))
    assert out["refused"] == "RefreezeNeedsThePerson"
    assert "remove the file to stop the warning" in out["reason"] and "restore" not in out["reason"]
    assert "(frozen " in _person.shown[0] and F.record(tmp_path)["source"] == F.FIRST_READ


# --- the flag: late() alone, already-answered replies, a deleted file (review A2, A3) ------------------------


def _late_only(root):
    """Froze A, answered from A, re-froze to B, file restored to A: only late() can flag."""
    _write(root, {"evidence": {"modes": ["static"]}})
    person_froze(root)
    headless_answer("choose_evidence_policy", {"root": str(root)}, elicitable=False)
    a = (root / ".deixon" / "answers.yaml").read_bytes()
    _write(root, {"evidence": {"modes": ["static"]}, "usage": {"shop.inventory.Inventory": "threads"}})
    F.refreeze(root, evidence={"action": "accept", "client": "p", "request_id": "r"}, asked_sha=F.file_sha(root))
    (root / ".deixon" / "answers.yaml").write_bytes(a)
    return a


def test_an_answer_from_before_a_re_freeze_flags_even_when_the_file_is_restored(tmp_path):
    from deixon_engine.mcp.server import _freeze_flag
    _late_only(tmp_path)
    from deixon_engine.survey.policy import load_policy
    by = load_policy(tmp_path).evidence.decided_by
    assert by["sha256"] == F.file_sha(tmp_path)                       # the changed-since term is quiet
    assert F.late(tmp_path, by) is True
    assert _freeze_flag(tmp_path, by) == {"freeze_changed": True}
    out = headless_answer("choose_evidence_policy", {"root": str(tmp_path)}, elicitable=False)
    assert out["already_chosen"] is True and out["freeze_changed"] is True


def test_a_deleted_file_flags_its_answers(tmp_path):
    _write(tmp_path, {"evidence": {"modes": ["static"]}})
    person_froze(tmp_path)
    headless_answer("choose_evidence_policy", {"root": str(tmp_path)}, elicitable=False)
    (tmp_path / ".deixon" / "answers.yaml").unlink()
    out = headless_answer("choose_evidence_policy", {"root": str(tmp_path)}, elicitable=False)
    assert out["freeze_changed"] is True


_ALREADY = {
    "answer_sharing_question": lambda r: {"root": str(r), "question_id": "sharing:pkg.mod.C"},
    "answer_question": lambda r: {"root": str(r), "question_id": "usage:pkg.Pool"},
    "ask_deployment_question": lambda r: {"root": str(r), "service": "svc", "profile": "library",
                                          "dimension": "library_usage"},
}


def _answered_then(root, change: bool):
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "mod.py").write_text("class C:\n    pass\n")
    body = {"sharing": {"pkg.mod.C": "yes"}, "usage": {"pkg.Pool": "threads"},
            "deployment": {"profile": "library", "confirm": True, "dimensions": {
                "python_runtime": "cpython-gil", "gil_specialisation": "warmed", "library_usage": "threads"}}}
    _write(root, body)
    person_froze(root)
    for tool, args in _ALREADY.items():
        assert headless_answer(tool, args(root), elicitable=False)["status"] == "answered", tool
    if change:
        _write(root, {**body, "usage": {"pkg.Pool": "loop"}, "sharing": {"pkg.mod.C": "no"}})


@pytest.mark.parametrize("tool", sorted(_ALREADY))
@pytest.mark.parametrize("change", [False, True])
def test_an_already_answered_reply_flags_when_the_file_changed(tmp_path, tool, change):
    _answered_then(tmp_path, change)
    out = headless_answer(tool, _ALREADY[tool](tmp_path), elicitable=False)
    if change:
        assert out["already_answered"] is True and out["freeze_changed"] is True, out
    else:
        assert "freeze_changed" not in out, out


# --- pinned driver mode stays silent (review M7) ----------------------------------------------------------


def test_pinned_driver_mode_neither_warns_nor_asks(tmp_path, tools, monkeypatch):
    import deixon_engine.driver.backing as backing
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    before = F.record(tmp_path)
    assert _begin(tools, tmp_path, ctx=_NoElicit())["answers_file"]["why_not"]     # unpinned: loud
    monkeypatch.setattr(backing, "pinned", lambda: ("kid", "00"))
    from deixon_engine.mcp.server import _answers_file_warn, _refreeze_note
    assert _answers_file_warn(str(tmp_path)) == {}
    assert asyncio.run(_refreeze_note(str(tmp_path), _person("yes"))) == (None, {})
    assert _person.shown == [] and F.record(tmp_path) == before


# --- every gate above bites: one textual mutation per row, replayed here ------------------------------------


def _probe_bound(mod, root):
    root.mkdir(parents=True)
    _write(root, {"usage": {"shop.inventory.Inventory": "threads"}})
    F.freeze(root)
    _write(root, {"usage": {"shop.inventory.Inventory": "loop"}})
    asked = F.file_sha(root)
    _write(root, {"usage": {"shop.inventory.Inventory": "agent-wrote"}})
    try:
        mod.refreeze(root, evidence={"action": "accept", "request_id": "r", "client": "c"}, asked_sha=asked)
    except Refusal:
        return
    raise AssertionError("a yes for other bytes was recorded")


def _probe_server_binds(mod, root):
    root.mkdir(parents=True)
    _write(root, {"usage": {"shop.inventory.Inventory": "threads"}})
    before = F.freeze(root)
    _write(root, {"usage": {"shop.inventory.Inventory": "loop"}})
    out, _ = asyncio.run(mod._refreeze_note(str(root), _person_rewriting(root, {"usage": {"x.Y": "agent"}})))
    assert out is not None and out.get("refused") == "RefreezeBytesMoved"
    assert F.record(root) == before


def _probe_late_alone(mod, root):
    root.mkdir(parents=True)
    _late_only(root)
    from deixon_engine.survey.policy import load_policy
    assert mod._freeze_flag(str(root), load_policy(root).evidence.decided_by) == {"freeze_changed": True}


def _probe_pinned(mod, root):
    import deixon_engine.driver.backing as backing
    root.mkdir(parents=True)
    _write(root, {"usage": {"shop.inventory.Inventory": "threads"}})
    F.freeze(root)
    _write(root, {"usage": {"shop.inventory.Inventory": "loop"}})
    real = backing.pinned
    backing.pinned = lambda: ("kid", "00")
    try:
        assert mod._answers_file_warn(str(root)) == {}
    finally:
        backing.pinned = real


def _probe_typed_already(mod, root):
    root.mkdir(parents=True)
    _answered_then(root, True)
    out = mod.headless_answer("answer_question", _ALREADY["answer_question"](root), elicitable=False)
    assert out.get("freeze_changed") is True


def _probe_no_way_out(mod, root):
    root.mkdir(parents=True)
    _write(root, {"usage": {"shop.inventory.Inventory": "threads"}})
    F.freeze(root)
    _write(root, {"usage": {"shop.inventory.Inventory": "loop"}})
    out, _ = asyncio.run(mod._refreeze_note(str(root), _person("no")))
    assert "remove the file" in out["reason"]


def _probe_headless_word(mod, root):
    root.mkdir(parents=True)
    _write(root, {"usage": {"shop.inventory.Inventory": "threads"}})
    F.freeze(root)
    _write(root, {"usage": {"shop.inventory.Inventory": "loop"}})
    _, note = asyncio.run(mod._refreeze_note(str(root), None))
    assert note["refreeze"]["status"] == "refused"


MUTATIONS = {
    "frozen-yes-unbound": {
        "module": "deixon_engine.refine.frozen",
        "old": "    if asked_sha is None or now != asked_sha:\n",
        "new": "    if False:   # mutation: the yes is not bound to the bytes asked about\n",
        "test": "test_refreeze_refuses_bytes_other_than_those_asked_about",
        "probe": _probe_bound,
    },
    "server-binds-file-at-write": {
        "module": "deixon_engine.mcp.server",
        "old": "refreeze(root, evidence=ev, asked_sha=now)",
        "new": "refreeze(root, evidence=ev, asked_sha=file_sha(root))",
        "test": "test_a_yes_does_not_bless_bytes_written_during_the_question",
        "probe": _probe_server_binds,
    },
    "flag-drops-late": {
        "module": "deixon_engine.mcp.server",
        "old": "(late(root, prov) is True or sha != now)",
        "new": "(sha != now)",
        "test": "test_an_answer_from_before_a_re_freeze_flags_even_when_the_file_is_restored",
        "probe": _probe_late_alone,
    },
    "pinned-warns": {
        "module": "deixon_engine.mcp.server",
        "old": "    if pinned() is not None:\n        return {}\n    from ..refine.frozen import recovery, why_not\n",
        "new": "    from ..refine.frozen import recovery, why_not\n",
        "test": "test_pinned_driver_mode_neither_warns_nor_asks",
        "probe": _probe_pinned,
    },
    "typed-already-unflagged": {
        "module": "deixon_engine.mcp.server",
        "old": '"by": answered_by(stored), **_freeze_flag(root, stored.get("elicitation"))}',
        "new": '"by": answered_by(stored)}',
        "test": "test_an_already_answered_reply_flags_when_the_file_changed",
        "probe": _probe_typed_already,
    },
    "no-names-no-way-out": {
        "module": "deixon_engine.mcp.server",
        "old": '"reason": "the person said no: the freeze is unchanged and the file still does not count; "\n'
               '                           f"{no_way_out(root)}"}',
        "new": '"reason": "the person said no: the freeze is unchanged and the file still does not count"}',
        "test": "test_fresh_with_no_or_decline_is_refused",
        "probe": _probe_no_way_out,
    },
    "headless-says-declined": {
        "module": "deixon_engine.mcp.server",
        "old": '"status": "refused",\n            "reason": f"the person cannot be asked',
        "new": '"status": "declined",\n            "reason": f"the person cannot be asked',
        "test": "test_fresh_without_a_client_refuses_loudly_and_keeps_the_freeze",
        "probe": _probe_headless_word,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    """``qualname``'s module with one textual patch, loaded under a unique in-package name."""
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def test_every_mutation_row_bites(tmp_path):
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        shipped = importlib.import_module(row["module"])
        row["probe"](shipped, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)


# --- removing the file closes the re-freeze question (review C1) ----------------------------------------------


@pytest.mark.parametrize("began_with_a_file", [True, False])
def test_removing_the_file_after_a_no_closes_the_re_freeze_question(tmp_path, tools, began_with_a_file):
    if began_with_a_file:
        _write(tmp_path, {"usage": {"shop.inventory.Inventory": "threads"}})
    _begin(tools, tmp_path, ctx=_NoElicit())
    _write(tmp_path, {"usage": {"shop.inventory.Inventory": "loop"}})
    out = _begin(tools, tmp_path, fresh=True, ctx=_person("no"))
    assert out["refused"] == "RefreezeNeedsThePerson" and "remove the file" in out["reason"]
    assert any(q["kind"] == "refreeze" for q in open_questions(tmp_path))       # still open while the file stands
    (tmp_path / ".deixon" / "answers.yaml").unlink()                            # the way out the reply named
    assert F.why_not(tmp_path) is None and is_answered(tmp_path, "refreeze", {}) is True
    assert not any(q["kind"] == "refreeze" for q in open_questions(tmp_path))
    assert not any("refreeze" in a for a in _approvals_open(tmp_path, [], Policy()))


# --- begin_run's started and halt replies carry answers_file (review C2) ---------------------------------------


def _changed_after_the_freeze(root):
    _write(root, {"usage": {"shop.inventory.Inventory": "threads"}})
    F.freeze(root)
    _write(root, {"usage": {"shop.inventory.Inventory": "loop"}})


def _first_choice(root):
    from deixon_engine.refine.begin import entry_prompt, has_code
    question, details, choices, _ = entry_prompt(has_code(root))
    return question, details, list(choices)


def test_a_started_reply_from_a_recorded_answer_names_the_file(tmp_path, tools):
    from deixon_engine.refine.questions import QuestionLog
    _changed_after_the_freeze(tmp_path)
    question, details, choices = _first_choice(tmp_path)
    log = QuestionLog(tmp_path)
    q = log.ask("begin", question, [], None, details, choices)
    log.record_answer(q.id, choices[0], via="elicitation",
                      elicitation={"action": "accept", "request_id": "r", "typed": choices[0], "client": "c",
                                   "client_version": "0", "at": 0.0})
    out = _begin(tools, tmp_path, fresh=True, ctx=_NoElicit())
    assert out["status"] == "started"
    assert out["answers_file"]["why_not"].startswith("changed since the run began")


def test_an_elicited_started_reply_names_the_file(tmp_path, tools, monkeypatch):
    import deixon_engine.mcp.server as server

    async def no_refreeze(root, ctx):                  # isolate the reply: the re-freeze question is pinned above
        return None, {}

    monkeypatch.setattr(server, "_refreeze_note", no_refreeze)
    _changed_after_the_freeze(tmp_path)
    _, _, choices = _first_choice(tmp_path)
    out = _begin(tools, tmp_path, fresh=True, ctx=_person(choices[0]))
    assert out["status"] == "started" and len(_person.shown) == 1
    assert out["answers_file"]["why_not"].startswith("changed since the run began")


def test_a_halted_fresh_run_names_the_file(tmp_path, tools):
    _changed_after_the_freeze(tmp_path)
    out = _begin(tools, tmp_path, fresh=True, ctx=_person("no"))
    assert out["refused"] == "RefreezeNeedsThePerson"
    assert out["answers_file"]["why_not"].startswith("changed since the run began")
    assert "begin_run fresh=true" in out["answers_file"]["recover"]

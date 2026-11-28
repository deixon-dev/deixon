"""A bug, a deterministic defect or a statically confirmed finding leaves the report only with
the person's yes, and every withdrawal is listed.

Any non-empty reason, or a model-level finding that supersedes it, used to take a confirmed bug out of section 1,
and the report never said so. Now:
1. withdrawing a protected finding asks the person; until they say yes it stays, marked ``withdrawal_proposed``;
2. their yes withdraws it, recorded with their elicitation; their no keeps it and answers the question;
3. superseding a protected finding with weaker evidence or a lower status is refused; with evidence as strong, it works;
4. an unprotected (model-level) finding is withdrawn as before;
5. the report lists every withdrawn or superseded finding, and who withdrew it.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from deixon_engine.repro import PERSON_KEPT, FindingLog, FindingRefused, protected


def _ctx(answer="yes", action="accept"):
    async def elicit(text, schema):
        _ctx.shown.append(text)
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))
    _ctx.shown = []
    return SimpleNamespace(
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()), can_send_request=True,
                                client_params=SimpleNamespace(client_info=SimpleNamespace(name="scripted",
                                                                                          version="0"))),
        request_id="scripted-1", elicit=elicit)


class NoForms:                                              # a client with no elicitation channel
    class session:
        client_capabilities = None
        can_send_request = False


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _bug(root, title="oversell") -> int:
    """A statically confirmed race, as confirm_counterexample and report_finding record it."""
    log = FindingLog(root)
    cid = f"c-{title}"
    log._append("confirmations.jsonl", {"id": cid, "subject": "Inventory", "violated": "NoOversell",
                                         "outcome": "violated", "verdict": "confirmed", "kind": "race",
                                         "kind_reason": "two threads", "schedule": [["t1", "a"], ["t2", "b"]]})
    return log.report(title=title, status="bug", subject="Inventory", property="NoOversell",
                      catalogue="data-consistency", confirmation_id=cid)["index"]


def _model_level(root, title="maybe") -> int:
    return FindingLog(root).report(title=title, status="model-level finding", subject="S", property="P",
                                   catalogue="data-consistency")["index"]


def _withdraw(tools, root, i, reason, ctx):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "withdrawal tests run outside a run")
    return asyncio.run(tools["withdraw_finding"].fn(str(root), str(i), reason, ctx=ctx))


def _open(tools, root):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "withdrawal tests run outside a run")
    return [q for q in tools["open_questions"].fn(str(root))["open"] if q.get("kind") == "withdraw-finding"]


def test_what_is_protected(tmp_path):
    i = _bug(tmp_path)
    j = _model_level(tmp_path)
    log = FindingLog(tmp_path)
    every = {f["index"]: f for f in log.findings()}
    assert protected(every[i]) and not protected(every[j])
    assert protected({"status": "model-level finding", "evidence": "statically confirmed"})
    assert protected({"status": "deterministic defect", "evidence": "model-level"})


def test_without_forms_a_bug_stays_marked_and_the_question_stays_open(tmp_path, tools):
    i = _bug(tmp_path)
    out = _withdraw(tools, tmp_path, i, "on reading, the lock covers it", NoForms())
    assert out["status"] == "kept" and out["recorded_as_open"]
    assert [f["index"] for f in FindingLog(tmp_path).findings()] == [i]
    [q] = _open(tools, tmp_path)
    assert q["tool"] == "withdraw_finding" and "on reading, the lock covers it" in q["question"]
    from deixon_engine.survey.report import _proposed
    entry = _proposed({"index": i, "title": "oversell"}, FindingLog(tmp_path).proposals())
    assert entry["withdrawal_proposed"]["reason"] == "on reading, the lock covers it"


def test_the_persons_yes_withdraws_it_and_is_recorded(tmp_path, tools):
    i = _bug(tmp_path)
    out = _withdraw(tools, tmp_path, i, "the lock covers it", _ctx("yes"))
    assert out["withdrawn"]["decided_by"]["client"] == "scripted"
    assert "the lock covers it" in _ctx.shown[0] and "oversell" in _ctx.shown[0]
    assert FindingLog(tmp_path).findings() == [] and _open(tools, tmp_path) == []
    from deixon_engine.survey.report import withdrawn_findings
    [w] = withdrawn_findings(FindingLog(tmp_path))
    assert w["withdrawn_by"] == "the person" and w["reason"] == "the lock covers it"


def test_the_persons_no_keeps_it_and_answers_the_question(tmp_path, tools):
    i = _bug(tmp_path)
    out = _withdraw(tools, tmp_path, i, "the lock covers it", _ctx("no"))
    assert out["status"] == "kept" and out["withdrawal_proposed"]["outcome"] == PERSON_KEPT
    assert [f["index"] for f in FindingLog(tmp_path).findings()] == [i]
    assert _open(tools, tmp_path) == []                                     # answered: keep it


def test_a_decline_keeps_it_and_leaves_the_question_open(tmp_path, tools):
    i = _bug(tmp_path)
    out = _withdraw(tools, tmp_path, i, "the lock covers it", _ctx("", "decline"))
    assert out["status"] == "kept" and out["withdrawal_proposed"]["outcome"] == "declined"
    assert len(_open(tools, tmp_path)) == 1


def test_the_log_refuses_a_protected_withdrawal_without_the_persons_accept(tmp_path):
    i = _bug(tmp_path)
    log = FindingLog(tmp_path)
    with pytest.raises(FindingRefused, match="needs the person's yes"):
        log.withdraw(i, "the lock covers it")
    with pytest.raises(FindingRefused, match="needs the person's yes"):
        log.withdraw(i, "the lock covers it", decided_by={"action": "decline", "client": "x"})
    assert [f["index"] for f in log.findings()] == [i]


def test_superseding_a_bug_with_weaker_evidence_is_refused(tmp_path):
    i = _bug(tmp_path)
    log = FindingLog(tmp_path)
    with pytest.raises(FindingRefused, match="weakens it, which needs the person's yes"):
        log.report(title="oversell (retold)", status="model-level finding", subject="Inventory",
                   property="NoOversell", catalogue="data-consistency", supersedes=i)
    assert [f["title"] for f in log.findings()] == ["oversell"]


def test_superseding_a_bug_with_one_as_strong_works_and_is_listed(tmp_path):
    i = _bug(tmp_path)
    j = _bug(tmp_path, "oversell, corrected")
    log = FindingLog(tmp_path)
    log._append("confirmations.jsonl", {"id": "c-3", "subject": "Inventory", "violated": "NoOversell",
                                         "outcome": "violated", "verdict": "confirmed", "kind": "race",
                                         "kind_reason": "two threads", "schedule": [["t1", "a"], ["t2", "b"]]})
    new = log.report(title="oversell, retitled", status="bug", subject="Inventory", property="NoOversell",
                     catalogue="data-consistency", confirmation_id="c-3", supersedes=i)
    assert new["supersedes"] == i
    from deixon_engine.survey.report import withdrawn_findings
    [w] = withdrawn_findings(log)
    assert w["index"] == i and w["superseded_by"] == new["index"] and w["withdrawn_by"] == "the agent"
    assert j in [f["index"] for f in log.findings()]


def test_a_model_level_finding_is_withdrawn_as_before_and_listed(tmp_path, tools):
    j = _model_level(tmp_path)
    out = _withdraw(tools, tmp_path, j, "an abstraction artefact", NoForms())
    assert out["withdrawn"]["withdraws"] == j and "decided_by" not in out["withdrawn"]
    from deixon_engine.survey.report import withdrawn_findings
    assert withdrawn_findings(FindingLog(tmp_path))[0]["withdrawn_by"] == "the agent"


def test_an_empty_reason_is_still_refused(tmp_path, tools):
    i = _bug(tmp_path)
    out = _withdraw(tools, tmp_path, i, "  ", NoForms())
    assert out.get("refused") and "needs a reason" in json.dumps(out)


def test_the_shell_cli_withdraws_a_model_level_finding_and_keeps_a_bug(tmp_path):
    """withdraw_finding is async; the shell CLI runs it with no client instead of refusing it."""
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp import cli
    note_stateless(str(tmp_path), "withdrawal tests run outside a run")
    j = _model_level(tmp_path)
    code, out = cli._call(["withdraw_finding", json.dumps({"root": str(tmp_path), "finding": str(j),
                                                           "reason": "retracted"})])
    assert code == 0 and out["withdrawn"]["withdraws"] == j
    i = _bug(tmp_path)
    code, out = cli._call(["withdraw_finding", json.dumps({"root": str(tmp_path), "finding": str(i),
                                                           "reason": "retracted"})])
    assert code == 0 and out["status"] == "kept" and out["recorded_as_open"]
    assert [f["index"] for f in FindingLog(tmp_path).findings()] == [i]

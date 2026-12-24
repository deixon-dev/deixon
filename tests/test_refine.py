"""deixon with Alloy — the requirements reader, the analysis, the question log, and
the MCP server's elicitation-only answers."""

import asyncio
import shutil
from pathlib import Path

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.alloy.text import read_model
from deixon_engine.refine.analysis import analyse_alloy, done
from deixon_engine.refine.questions import AnswerRefused, QuestionLog
from deixon_engine.refine.requirements import read_requirements
from deixon_engine.mcp.server import build_server
from deixon_engine.prereqs import check_prerequisites, java_major


# ---------------------------------------------------------------- requirements document

def test_requirements_reader_accepts_the_documented_forms():
    doc = ("# Doc\n\nR1. One.\n- R2: Two,\n  continued.\n**R3** Three.\nFR-004 Four.\n\n## Module billing\n"
           "R5. Five.\n")
    reqs = read_requirements(doc)
    assert set(reqs.ids) == {"R1", "R2", "R3", "FR-004", "R5"}
    assert reqs.items["R2"].sentence == "Two, continued."
    assert reqs.items["R5"].module == "billing" and reqs.items["R3"].module is None
    assert reqs.duplicates == []


def test_duplicate_ids_refuse_loudly():
    from deixon_engine.refine.requirements import DuplicateRequirement
    with pytest.raises(DuplicateRequirement, match="R1"):
        read_requirements("R1. One.\n\n## Module billing\nR1. Duplicate.\n")


def test_tags_belong_to_the_paragraph_directly_below_them():
    m = read_model("module x\n-- @req R4\nsig Manager in Employee {}\nsig Employee {}\n"
                   "-- @req R1\nfact F { some Employee }\n-- @question ok?\nrun W {} for 3\n")
    tags = {(p.kind, p.name): (p.tags.req, p.tags.question) for p in m.paragraphs}
    assert tags[("sig", "Manager")] == (["R4"], None)
    assert tags[("sig", "Employee")] == ([], None)
    assert tags[("fact", "F")] == (["R1"], None)
    assert tags[("run", "W")] == ([], "ok?")


# ---------------------------------------------------------------- analysis

@pytest.fixture
def library(tmp_path, fix):
    shutil.copy(fix / "refine" / "library.md", tmp_path / "library.md")
    shutil.copy(fix / "refine" / "library.als", tmp_path / "library.als")
    return tmp_path


def _append(path, text):
    path.write_text(path.read_text() + text)


def test_clean_model_has_no_findings_and_is_done(library):
    report = analyse_alloy(library / "library.als", library / "library.md")
    assert report.findings == []
    assert done(report, 0) == (True, [])
    assert done(report, 1)[0] is False


def test_done_requires_asserts_shown_able_to_fail():
    from deixon_engine.refine.analysis import RefineReport
    bare = RefineReport(findings=[], coverage={"R1": ["A"]}, assert_covered={"R1"})
    _, reasons = done(bare, 0)
    assert reasons == ["R1: its Alloy asserts were not shown able to fail"]
    assert done(bare, 0, {"R1"}) == (True, [])
    shown = RefineReport(findings=[], coverage={"R1": ["A"]}, assert_covered={"R1"},
                        alloy_falsified={"R1"})
    assert done(shown, 0) == (True, [])
    facts_only = RefineReport(findings=[], coverage={"R2": ["F"]}, assert_covered=set())
    assert done(facts_only, 0) == (True, [])


def test_analyse_credits_refuted_asserts_and_flags_tautologies(tmp_path):
    ship = (Path(__file__).parent / "fixtures" / "clean" / "shipping.als").read_text()
    (tmp_path / "m.als").write_text(ship + """
-- @req R3
assert Trivial { all o: Order | o in Order }
check Trivial for 3
""")
    (tmp_path / "req.md").write_text("R2. Unpaid orders never ship.\nR3. Every order is itself.\n")
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    assert report.alloy_falsified == {"R2"}
    _, reasons = done(report, 0)
    assert "R3: its Alloy asserts were not shown able to fail" in reasons


def test_contradiction_names_the_conflicting_requirements_with_their_sentences(library):
    _append(library / "library.md", "R5. Every member has at least one loan.\n")
    _append(library / "library.als", "-- @req R5\nfact EveryoneBorrows { all m: Member | some member.m }\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    [c] = report.of("contradiction")
    assert set(c.requirement_ids) == {"R4", "R5"}
    assert c.sentences["R4"] == "Suspended members have no loans."
    # unmasked (F1): no deferral; the checks run on the model minus one core fact, and
    # nothing outside the core fires on this fixture
    assert report.of("never-applies") == [] and report.of("vacuous") == []
    assert report.of("deferred") == []


def test_contradiction_plus_outside_never_applies_both_reported(library):
    _append(library / "library.md", "R5. Every member has at least one loan.\n"
            "R6. Overdue loans are reported to the member.\nR7. Loans are never overdue.\n"
            "R8. Every loan has a member.\n")
    _append(library / "library.als", "-- @req R5\nfact EveryoneBorrows { all m: Member | some member.m }\n"
            "sig Overdue in Loan {}\nsig Reported in Member {}\n"
            "-- @req R6\nfact ReportOverdue { all l: Loan | l in Overdue implies l.member in Reported }\n"
            "-- @req R7\nfact NeverOverdue { no Overdue }\n"
            "-- @req R8\nfact LoanHasMember { all l: Loan | l in Loan implies some l.member }\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    assert sorted(sorted(c.requirement_ids) for c in report.of("contradiction")) == [["R4", "R5"], ["R6", "R7"]]
    assert report.of("never-applies") == []
    assert [f.requirement_ids for f in report.of("vacuous")] == [["R6"], ["R8"]]
    assert report.of("deferred") == []


def test_known_core_members_not_rereported_outside_is(tmp_path):
    (tmp_path / "m.als").write_text(
        "sig Member {}\nsig Loan { member: set Member }\nsig Overdue in Loan {}\nsig Reported in Member {}\n"
        "-- @req R1\nfact SomeLoan { some Loan }\n"
        "-- @req R2\nfact NoLoan { no Loan }\n"
        "-- @req R3\nfact SomeOverdueMember { some l: Loan | l in Overdue and some l.member }\n"
        "-- @req R4\nfact OverdueMemberless { all l: Loan | l in Overdue implies no l.member }\n"
        "-- @req R5\nfact NoOverdue { no Overdue }\n"
        "-- @req R6\nfact ReportOverdue { all l: Loan | l in Overdue implies l.member in Reported }\n"
        "run Witness {} for 3\n")
    (tmp_path / "req.md").write_text("R1. A loan exists.\nR2. No loan exists.\nR3. An overdue loan has a member.\n"
                                     "R4. Overdue loans have no member.\nR5. Nothing is overdue.\n"
                                     "R6. Overdue loans are reported.\n")
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    assert sorted(sorted(c.requirement_ids) for c in report.of("contradiction")) == \
        [["R1", "R2"], ["R2", "R3"], ["R3", "R4"], ["R3", "R5"], ["R5", "R6"]]
    assert report.of("never-applies") == []
    assert [f.requirement_ids for f in report.of("vacuous")] == [["R6"]]
    assert report.of("deferred") == []


def test_trigger_killed_by_another_requirement_reports_contradiction(library):
    _append(library / "library.md", "R6. Overdue loans are reported to the member.\nR7. Loans are never overdue.\n")
    _append(library / "library.als", "sig Overdue in Loan {}\nsig Reported in Member {}\n"
            "-- @req R6\nfact ReportOverdue { all l: Loan | l in Overdue implies l.member in Reported }\n"
            "-- @req R7\nfact NeverOverdue { no Overdue }\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    [c] = report.of("contradiction")
    assert c.requirement_ids == ["R6", "R7"]
    assert c.detail == "R6 and R7 cannot both hold whenever l in Overdue"
    assert report.of("never-applies") == []
    assert [f.requirement_ids for f in report.of("vacuous")] == [["R6"]]


def test_trigger_killed_by_its_own_requirement_stays_never_applies(tmp_path):
    (tmp_path / "m.als").write_text(
        "sig Member {}\nsig Loan { member: set Member }\nsig Overdue in Loan {}\n"
        "-- @req R1\nfact ReportOverdue { all l: Loan | l in Overdue implies some l.member }\n"
        "-- @req R1\nfact NeverOverdue { no Overdue }\n"
        "run Witness {} for 3\n")
    (tmp_path / "req.md").write_text("R1. Overdue loans are reported, and loans are never overdue.\n")
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    assert report.of("contradiction") == []
    assert [f.requirement_ids for f in report.of("never-applies")] == [["R1"]]


def test_trigger_nothing_else_causes_is_a_gap(tmp_path):
    (tmp_path / "m.als").write_text(
        "sig Member {}\nsig Loan { member: set Member }\nsig Overdue in Loan {}\n"
        "-- @req R7\nfact HandleOverflow { all l: Loan | l in Overdue implies some l.member }\n"
        "run Witness {} for 3\n")
    (tmp_path / "req.md").write_text("R7. When a loan is overdue, the handler assigns it.\n")
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    [g] = report.of("gap")
    assert g.requirement_ids == ["R7"] and g.reason == "undefined-trigger"
    assert g.detail == "nothing in the requirements says when l in Overdue happens"
    assert g.element == "fact HandleOverflow"


def test_gap_is_an_askable_checker_kind():
    from deixon_engine.refine.analysis import GAP, QUESTION_KINDS, origin_of
    assert GAP in QUESTION_KINDS and origin_of(GAP) == "checker"


def test_core_classification_stops_after_its_cap(tmp_path, monkeypatch):
    import deixon_engine.refine.analysis as A
    monkeypatch.setattr(A, "_CORE_CAP", 1)
    (tmp_path / "m.als").write_text(
        "sig Member {}\nsig Loan { member: set Member }\nsig Overdue in Loan {}\n"
        "-- @req R6\nfact ReportOverdue { all l: Loan | l in Overdue implies some l.member }\n"
        "-- @req R8\nfact ChaseOverdue { all l: Loan | l in Overdue implies some m: Member | m in l.member }\n"
        "-- @req R7\nfact NeverOverdue { no Overdue }\n"
        "run Witness {} for 3\n")
    (tmp_path / "req.md").write_text("R6. Overdue loans are reported to the member.\n"
                                     "R8. Overdue loans are chased.\nR7. Loans are never overdue.\n")
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    assert [c.requirement_ids for c in report.of("contradiction")] == [["R6", "R7"]]
    assert [f.requirement_ids for f in report.of("never-applies")] == [["R8"]]


def test_trigger_constrained_elsewhere_draws_no_gap(tmp_path):
    (tmp_path / "m.als").write_text(
        "sig Member {}\nsig Loan { member: set Member }\nsig Overdue in Loan {}\n"
        "-- @req R7\nfact HandleOverflow { all l: Loan | l in Overdue implies some l.member }\n"
        "-- @req R8\nfact AuditOverdue { all l: Loan | l in Overdue implies l in Reported }\n"
        "sig Reported in Member {}\n"
        "run Witness {} for 3\n")
    (tmp_path / "req.md").write_text("R7. When a loan is overdue, the handler assigns it.\n"
                                     "R8. Overdue loans are reported.\n")
    report = analyse_alloy(tmp_path / "m.als", tmp_path / "req.md")
    assert report.of("gap") == []


def test_uncovered_requirement(library):
    _append(library / "library.md", "R8. Members are notified when a reserved book returns.\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    assert [f.requirement_ids for f in report.of("uncovered")] == [["R8"]]
    assert done(report, 0)[0] is False


def test_vacuous_requirement(library):
    _append(library / "library.md", "R9. A loan's member is a member.\n")
    _append(library / "library.als", "-- @req R9\nfact MemberIsMember { all l: Loan | l.member in Member }\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    assert [f.requirement_ids for f in report.of("vacuous")] == [["R9"]]


def test_is_this_allowed_question_comes_with_its_situation(library):
    _append(library / "library.als", "-- @req R2\n-- @question May one member hold two loans of different books?\n"
            "run TwoLoans { some m: Member | #member.m = 2 } for 3\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    [a] = report.of("allowed")
    assert a.detail == "May one member hold two loans of different books?"
    assert any(line.startswith("Loan.member:") for line in a.scenario)


def test_unimplied_consequence(library):
    _append(library / "library.md", "R10. No book is ever on loan to a suspended member.\n")
    _append(library / "library.als", "-- @req R10\nassert NoSuspendedLoans { all l: Loan | l.member not in Suspended }\n"
            "check NoSuspendedLoans for 3\n"
            "-- @req R10\nassert EveryBookLent { all b: Book | some book.b }\ncheck EveryBookLent for 3\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    assert [f.element for f in report.of("consequence")] == ["check EveryBookLent"]


# ---------------------------------------------------------------- question log

def test_answers_are_recorded_only_from_elicitation(tmp_path):
    log = QuestionLog(tmp_path)
    q = log.ask("allowed", "May a member hold two loans?", ["R3"])
    with pytest.raises(AnswerRefused):
        log.record_answer(q.id, "yes", via="agent", elicitation=None)
    with pytest.raises(AnswerRefused):
        log.record_answer(q.id, "yes", via="elicitation", elicitation=None)
    with pytest.raises(AnswerRefused):
        log.record_answer("Q-missing", "yes", via="elicitation", elicitation={"action": "accept"})
    log.record_answer(q.id, "yes", via="elicitation", elicitation={"action": "accept"})
    with pytest.raises(AnswerRefused):
        log.record_answer(q.id, "no", via="elicitation", elicitation={"action": "accept"})
    assert log.open() == [] and log.questions()[q.id].answer == "yes"


def test_asking_the_same_question_twice_returns_one_question(tmp_path):
    log = QuestionLog(tmp_path)
    assert log.ask("allowed", "Same?", ["R1"]).id == log.ask("allowed", "Same?", ["R1"]).id
    assert len(log.questions()) == 1


# ---------------------------------------------------------------- MCP server

def _call(server, tool, args, *, elicit=None):
    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return asyncio.run(go())


def _json(result):
    import json
    return json.loads(result.content[0].text)


def test_server_answer_comes_from_the_person_through_elicitation(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "elicitation tests run outside a run")
    async def person(ctx, params):
        return mt.ElicitResult(action="accept", content={"answer": "Yes, two at most."})
    out = _json(_call(build_server(prerequisite_problems=[]), "ask_user",
                      {"root": str(tmp_path), "kind": "allowed", "question": "Two loans?", "requirement_ids": ["R3"]},
                      elicit=person))
    assert out["status"] == "answered" and out["answer"] == "Yes, two at most."
    [q] = QuestionLog(tmp_path).questions().values()
    assert q.answered_via == "elicitation" and q.elicitation["action"] == "accept"


def test_declined_elicitation_leaves_the_question_open(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "elicitation tests run outside a run")
    async def person(ctx, params):
        return mt.ElicitResult(action="decline")
    out = _json(_call(build_server(prerequisite_problems=[]), "ask_user",
                      {"root": str(tmp_path), "kind": "allowed", "question": "Two loans?", "requirement_ids": ["R3"]},
                      elicit=person))
    assert out["status"] == "open" and len(QuestionLog(tmp_path).open()) == 1


def test_client_without_elicitation_cannot_answer(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "elicitation tests run outside a run")
    out = _json(_call(build_server(prerequisite_problems=[]), "ask_user",
                      {"root": str(tmp_path), "kind": "allowed", "question": "Two loans?", "requirement_ids": ["R3"]}))
    assert out["status"] == "open" and "does not support MCP elicitation" in out["reason"]


def test_server_with_unmet_prerequisites_exposes_no_checking_tools():
    async def go():
        async with Client(build_server(prerequisite_problems=["Java 17 or later is required"]), mode="legacy") as c:
            return [t.name for t in (await c.list_tools()).tools]
    # the always-available tools stay (findings, questions, hunt, gate, miner, issue reporting,
    # driver envelope state); checking tools (incl. verify_issue_repro) do not
    assert sorted(asyncio.run(go())) == ["accept_intent_item", "check_report_draft", "collect_issue_bundle",
                                         "driver_envelope_info", "file_issue", "first_look_status", "gate_change",
                                         "gate_hook", "hunt_symptoms", "mine_history", "note_stateless",
                                         "open_questions", "override_block", "override_regen", "prerequisites", "read_skill",
                                         "record_disposition", "redact_issue_bundle", "report_finding", "review_issue_bundle",
                                         "withdraw_finding"]


def test_server_done_check(library):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(library), "done_check runs outside a run in tests")
    out = _json(_call(build_server(prerequisite_problems=[]), "done_check",
                      {"model": str(library / "library.als"), "requirements": str(library / "library.md"),
                       "root": str(library)}))
    assert out == {"done": True, "reasons": []}


# ---------------------------------------------------------------- prerequisites

def test_java_version_parsing():
    assert java_major('openjdk version "25.0.3" 2026-04-21 LTS') == 25
    assert java_major('java version "1.8.0_391"') == 8
    assert java_major("garbage") is None


def test_prerequisites_report_old_python_and_missing_java(monkeypatch):
    from deixon_engine.checker import process
    assert any("Python 3.12" in p for p in check_prerequisites(python_version=(3, 9)))
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.delenv("DEIXON_JAVA", raising=False)
    monkeypatch.setattr(process, "_install_roots", lambda: [])
    monkeypatch.setenv("PATH", "")
    assert any("Java 17" in p for p in check_prerequisites())


def test_prerequisites_pass_on_this_machine():
    assert check_prerequisites() == []


def test_independent_contradictions_are_all_found_and_each_reported_once(library):
    _append(library / "library.md", "R5. Every member has at least one loan.\nR11. The library holds no books.\n")
    _append(library / "library.als", "-- @req R5\nfact EveryoneBorrows { all m: Member | some member.m }\n"
            "-- @req R11\nfact NoBooks { no Book }\n"
            "run SecondWitness { some Loan } for 3\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    cores = sorted(tuple(sorted(c.requirement_ids)) for c in report.of("contradiction"))
    assert ("R4", "R5") in cores and ("R11",) in cores
    assert len(cores) == len(set(cores)), "one contradiction blocking two witnesses must be reported once"


def test_a_question_the_requirements_already_answer_is_reported_as_ruled_out(library):
    _append(library / "library.als", "-- @req R2\n-- @question May two members borrow the same book at once?\n"
            "run SharedBook { some b: Book | #book.b = 2 } for 3\n")
    report = analyse_alloy(library / "library.als", library / "library.md")
    [r] = report.of("ruled-out")
    assert r.detail == "May two members borrow the same book at once?" and r.requirement_ids == ["R2"]
    assert done(report, 0)[0] is True  # an answered-by-the-requirements question does not block done

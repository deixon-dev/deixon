"""A requirement the gates have seen is removed only with the person's yes.

Otherwise the requirements document is the widest escape hatch: deleting a requirement clears every reason
naming it. Mechanism:
1. a gate records what it reads; a removed id is a ``requirement-removed`` reason with the exact question;
2. ``Yes, remove it`` clears it; any other answer holds it; putting the requirement back clears it;
3. through the tools: ``done_check`` and ``refine_done`` hold, ``analyse_behaviour`` with ``root`` records;
4. the question fits the form, quotes the sentence, and its id is fixed by its text;
5. controls: a document the gates never saw, another document's path, an added requirement.
"""

import json
from pathlib import Path

from deixon_engine.refine import ledger as L
from deixon_engine.refine.analysis import QUESTION_KINDS, origin_of
from deixon_engine.refine.questions import FORM_LIMIT, QuestionLog, check_question_text, question_form, question_id
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.layout import state_path

REQ = "R1. Every expense has one owner.\nR2. The approver of an expense is not its owner.\n"
EL = {"action": "accept", "client": "test"}


def _doc(root, text=REQ, name="req.md"):
    p = root / name
    p.write_text(text)
    return p, load_requirements(p)


def _answer(root, rid, sentence, answer):
    log = QuestionLog(root)
    q = log.ask(L.KIND, L.question(rid, sentence), [rid], choices=L.CHOICES)
    log.record_answer(q.id, answer, via="elicitation", elicitation=dict(EL))


def test_the_kind_is_a_question_kind_with_its_own_origin():
    assert L.KIND in QUESTION_KINDS and "ledger" in origin_of(L.KIND)


def test_a_gate_records_what_it_reads_and_a_removed_id_is_a_reason(tmp_path):
    p, reqs = _doc(tmp_path)
    assert L.check(tmp_path, p, reqs) == []
    stored = json.loads(state_path(tmp_path, "requirements-seen.json").read_text())
    assert stored == {"req.md": {"R1": "Every expense has one owner.",
                                 "R2": "The approver of an expense is not its owner."}}
    p, reqs = _doc(tmp_path, REQ.splitlines(keepends=True)[1])
    (reason,) = L.check(tmp_path, p, reqs)
    text = L.question("R1", "Every expense has one owner.")
    assert reason.startswith("requirement-removed: R1") and repr(text) in reason and repr(L.CHOICES) in reason


def test_yes_clears_any_other_answer_holds_and_restoring_clears(tmp_path):
    p, reqs = _doc(tmp_path)
    L.check(tmp_path, p, reqs)
    p, short = _doc(tmp_path, REQ.splitlines(keepends=True)[1])
    _answer(tmp_path, "R1", "Every expense has one owner.", L.NO)
    (held,) = L.check(tmp_path, p, short)
    assert "'No, keep it'" in held and "put it back" in held
    p, reqs = _doc(tmp_path)                                   # put back: nothing owed
    assert L.check(tmp_path, p, reqs) == []


def test_the_persons_yes_clears_the_removal(tmp_path):
    p, reqs = _doc(tmp_path)
    L.check(tmp_path, p, reqs)
    p, short = _doc(tmp_path, REQ.splitlines(keepends=True)[1])
    _answer(tmp_path, "R1", "Every expense has one owner.", L.YES)
    assert L.check(tmp_path, p, short) == []


def test_a_reworded_question_does_not_clear_it(tmp_path):
    p, reqs = _doc(tmp_path)
    L.check(tmp_path, p, reqs)
    p, short = _doc(tmp_path, REQ.splitlines(keepends=True)[1])
    log = QuestionLog(tmp_path)
    q = log.ask(L.KIND, "Can R1 go?", ["R1"], choices=L.CHOICES)
    log.record_answer(q.id, L.YES, via="elicitation", elicitation=dict(EL))
    assert len(L.check(tmp_path, p, short)) == 1


def test_the_question_fits_the_form_and_quotes_the_sentence():
    text = L.question("R1", "Every expense has one owner.")
    assert '"Every expense has one owner."' in text
    check_question_text(text, "", None, L.CHOICES)
    long = L.question("R9", "word " * 200)
    assert len(question_form(long, "", None, L.CHOICES)) <= FORM_LIMIT
    check_question_text(long, "", None, L.CHOICES)
    assert question_id(L.KIND, text) != question_id(L.KIND, L.question("R1", "Every expense has two owners."))


def test_controls_unseen_documents_other_paths_and_additions(tmp_path):
    p, short = _doc(tmp_path, REQ.splitlines(keepends=True)[1])
    assert L.check(tmp_path, p, short) == []                   # never seen with R1: nothing to ask
    p, reqs = _doc(tmp_path, REQ, name="feature-a.md")
    L.check(tmp_path, p, reqs)
    q, other = _doc(tmp_path, REQ.splitlines(keepends=True)[1], name="feature-b.md")
    assert L.check(tmp_path, q, other) == []                   # another document is its own record
    p, more = _doc(tmp_path, REQ + "R3. An expense is paid once.\n", name="feature-a.md")
    assert L.check(tmp_path, p, more) == []                    # an added requirement is fine
    assert "R3" in json.loads(state_path(tmp_path, "requirements-seen.json").read_text())["feature-a.md"]


# --- through the tools -------------------------------------------------------------------------------------------

MODEL = """sig Employee {}
sig Expense { owner: Employee, approver: set Employee }
-- @req R2
fact NoSelf { all e: Expense | no e.approver & e.owner }
run {} for 3
"""


def _tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def test_done_check_holds_when_a_seen_requirement_is_deleted(tmp_path):
    # the hatch: R1 is uncovered, so the agent deletes it. done_check now asks the person instead of passing.
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "ledger tests run outside a run")
    (tmp_path / "m.als").write_text(MODEL)
    p, _ = _doc(tmp_path)
    done_check = _tools()["done_check"].fn
    first = done_check(str(tmp_path / "m.als"), str(p), str(tmp_path))
    assert not first["done"] and any("uncovered" in r or "R1" in r for r in first["reasons"])
    p, _ = _doc(tmp_path, REQ.splitlines(keepends=True)[1])
    out = done_check(str(tmp_path / "m.als"), str(p), str(tmp_path))
    assert not out["done"] and [r for r in out["reasons"] if r.startswith("requirement-removed: R1")]
    _answer(tmp_path, "R1", "Every expense has one owner.", L.YES)
    assert done_check(str(tmp_path / "m.als"), str(p), str(tmp_path)) == {"done": True, "reasons": []}


COUNTER = r"""---- MODULE Counter ----
EXTENDS Naturals
VARIABLES n

Init == n = 0

\* @req R1
Inc == /\ n < 2
       /\ n' = n + 1

\* @saturation
Stay == /\ n = 2
        /\ UNCHANGED n

\* @inputs none: the count is held here
Next == Inc \/ Stay
Spec == Init /\ [][Next]_n

\* @req R1
TypeOK == n \in 0..2
====
"""


def test_refine_done_holds_and_analyse_behaviour_records(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "ledger tests run outside a run")
    (tmp_path / "Counter.tla").write_text(COUNTER)
    (tmp_path / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    p, _ = _doc(tmp_path, "R1. The counter counts to two.\nR2. The counter starts at zero.\n")
    tools = _tools()
    tools["analyse_behaviour"].fn(str(tmp_path / "Counter.tla"), str(tmp_path / "Counter.cfg"), str(p),
                                  root=str(tmp_path))
    assert set(json.loads(state_path(tmp_path, "requirements-seen.json").read_text())["req.md"]) == {"R1", "R2"}
    p, _ = _doc(tmp_path, "R1. The counter counts to two.\n")
    out = tools["refine_done"].fn(str(tmp_path), str(tmp_path / "Counter.tla"), str(tmp_path / "Counter.cfg"), str(p))
    assert not out["done"] and [r for r in out["reasons"] if r.startswith("requirement-removed: R2")]

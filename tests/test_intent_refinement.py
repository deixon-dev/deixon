"""Change-intent refinement (piece a): classify what a bug report / feature request is missing,
ask typed questions, and stop only when gaps and contradictions are settled.

One sparse-intent fixture per category (gap / contradiction / already-true / vacuous /
unformalizable) classifies correctly through ``classify_intent``; the stop rule blocks an unanswered
gap or contradiction and an unformalizable item without the person's yes; the new kinds and origins
are additive; and a questions log written before the change reads back unchanged.

Rule 12, executable: each ``MUTATIONS`` row patches one anchor in a copy of the engine and runs the
one named test in a subprocess. ``test_mutations_replay`` drives every row and runs an unpatched
control first.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.refine.intent import (IntentRefineRefused, classify_intent, completion_reasons,
                                         load_intent)
from deixon_engine.refine.questions import QuestionLog
from deixon_engine.survey.intent import person_accepted, status_error

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

#: one valid non-unformalizable item: the record is the carrier; the model and requirements classify
BLOCKED_ITEM = {"id": "i1", "text": "the change", "status": "blocked", "reason": "not yet refined"}


def _intent(tmp_path: Path, items: list[dict]) -> Path:
    p = tmp_path / "intent.json"
    p.write_text(json.dumps({"kind": "feature", "prose": "a change", "items": items}))
    return p


# ---------------------------------------------------------------- the five fixtures

GAP_MODEL = """module intent_gap

sig Member {}
sig Loan { member: set Member }
sig Overdue in Loan {}

-- @req R1
fact HandleOverflow { all l: Loan | l in Overdue implies some l.member }

run Witness {} for 3
"""
GAP_REQ = "R1. When a loan is overdue, the handler assigns it.\n"

CONTRADICTION_MODEL = """module intent_contradiction

sig Member {}
sig Loan { member: one Member }
sig Overdue in Loan {}
sig Reported in Member {}

-- @req R1
fact SomeOverdue { some Overdue }

-- @req R1
fact ReportOverdue { all l: Loan | l in Overdue implies l.member in Reported }

-- @req R2
fact NoOverdue { no Overdue }

run Witness {} for 3
"""
CONTRADICTION_REQ = ("R1. At least one loan is overdue, and every overdue loan is reported to its member.\n"
                     "R2. No loan is ever overdue.\n")

ALREADY_TRUE_MODEL = """module intent_already_true

sig Book {}
sig Member {}
sig Suspended in Member {}
sig Loan { member: one Member }

-- @req C1
fact SuspendedBorrowNothing { all m: Suspended | no member.m }

-- @req R1
assert NoSuspendedLoans { all l: Loan | l.member not in Suspended }
check NoSuspendedLoans for 3
"""
ALREADY_TRUE_REQ = ("## Context\nC1. Suspended members hold no loans.\n\n"
                    "R1. No loan belongs to a suspended member.\n")

VACUOUS_MODEL = """module intent_vacuous

sig Book {}
sig Member {}
sig Suspended in Member {}

-- @req R1
sig Loan { book: one Book, member: one Member }

-- @req R2
fact MemberIsMember { all l: Loan | l.member in Member }

run Witness { some Loan } for 3
"""
VACUOUS_REQ = ("R1. Each loan is for exactly one book and exactly one member.\n"
               "R2. A loan's member is a member.\n")

#: an assert whose trigger the base (context) facts rule out entirely: the negation is unsat for the
#: vacuous reason, not because the base implies the statement, so it must be vacuous, not already-true.
VACUOUS_ASSERT_MODEL = """module intent_vacuous_assert

sig Member {}
sig Loan { member: set Member }
sig Overdue in Loan {}
sig Reported in Member {}

-- @req C1
fact NoOverdue { no Overdue }

-- @req R1
assert OverdueReported { all l: Loan | l in Overdue implies l.member in Reported }
check OverdueReported for 3
"""
VACUOUS_ASSERT_REQ = ("## Context\nC1. No loan is overdue.\n\n"
                      "R1. Every overdue loan is reported to its member.\n")


def _write(tmp_path: Path, model_text: str, req_text: str) -> tuple[Path, Path]:
    model = tmp_path / "m.als"
    requirements = tmp_path / "req.md"
    model.write_text(model_text)
    requirements.write_text(req_text)
    return model, requirements


# ---------------------------------------------------------------- question-class detection

def _kinds(findings):
    return [f.kind for f in findings]


def test_a_sparse_gap_fixture_classifies_as_gap(tmp_path):
    model, requirements = _write(tmp_path, GAP_MODEL, GAP_REQ)
    intent = _intent(tmp_path, [dict(BLOCKED_ITEM)])
    findings = classify_intent(intent, model, requirements)
    assert "gap" in _kinds(findings)
    [g] = [f for f in findings if f.kind == "gap"]
    assert g.requirement_ids == ["R1"]


def test_a_sparse_contradiction_fixture_classifies_as_contradiction(tmp_path):
    model, requirements = _write(tmp_path, CONTRADICTION_MODEL, CONTRADICTION_REQ)
    intent = _intent(tmp_path, [dict(BLOCKED_ITEM)])
    findings = classify_intent(intent, model, requirements)
    assert any(f.kind == "contradiction" and sorted(f.requirement_ids) == ["R1", "R2"] for f in findings)


def test_an_already_true_statement_classifies(tmp_path):
    model, requirements = _write(tmp_path, ALREADY_TRUE_MODEL, ALREADY_TRUE_REQ)
    intent = _intent(tmp_path, [dict(BLOCKED_ITEM)])
    findings = classify_intent(intent, model, requirements)
    a = next((f for f in findings if f.kind == "already-true"), None)
    assert a is not None, "the already-true statement was not classified"
    assert a.requirement_ids == ["R1"]
    assert "no model change is needed" in a.detail


def test_a_vacuously_true_assert_is_not_already_true(tmp_path):
    model, requirements = _write(tmp_path, VACUOUS_ASSERT_MODEL, VACUOUS_ASSERT_REQ)
    intent = _intent(tmp_path, [dict(BLOCKED_ITEM)])
    findings = classify_intent(intent, model, requirements)
    assert not any(f.kind == "already-true" and f.requirement_ids == ["R1"] for f in findings), \
        "a vacuous assert must not be read as already-true"
    v = next((f for f in findings if f.kind == "vacuous" and f.requirement_ids == ["R1"]), None)
    assert v is not None, "the vacuous assert was not classified as vacuous"
    assert "checks nothing" in v.detail


def test_a_vacuous_requirement_classifies(tmp_path):
    model, requirements = _write(tmp_path, VACUOUS_MODEL, VACUOUS_REQ)
    intent = _intent(tmp_path, [dict(BLOCKED_ITEM)])
    findings = classify_intent(intent, model, requirements)
    assert [f.requirement_ids for f in findings if f.kind == "vacuous"] == [["R2"]]


def test_an_unformalizable_item_classifies(tmp_path):
    intent = _intent(tmp_path, [{"id": "i1", "text": "the scheduler should be fast",
                                 "status": "unformalizable", "reason": "fast has no bound"}])
    findings = classify_intent(intent)
    assert _kinds(findings) == ["unformalizable"]
    assert findings[0].element == "item i1"


# ---------------------------------------------------------------- the new kind and its origin

def test_unformalizable_and_already_true_are_additive_kinds():
    from deixon_engine.refine.analysis import ORIGINS, QUESTION_KINDS, origin_of
    assert "unformalizable" in QUESTION_KINDS and "already-true" in QUESTION_KINDS
    assert ORIGINS["unformalizable"] == "agent"
    assert origin_of("unformalizable") == "agent"
    assert origin_of("already-true") == "checker"
    # the existing kinds and origins are unchanged
    for k in ("contradiction", "allowed", "vacuous", "gap", "begin"):
        assert k in QUESTION_KINDS
    assert ORIGINS["gap"] == "checker" and ORIGINS["custom"] == "agent"


# ---------------------------------------------------------------- answer recording + stop rule

def test_an_unanswered_gap_blocks_completion(tmp_path):
    model, requirements = _write(tmp_path, GAP_MODEL, GAP_REQ)
    rec = json.loads(_intent(tmp_path, [dict(BLOCKED_ITEM)]).read_text())
    findings = classify_intent(_intent(tmp_path, [dict(BLOCKED_ITEM)]), model, requirements)
    assert any(f.kind == "gap" for f in findings)
    reasons = completion_reasons(tmp_path, findings, rec)
    assert reasons, "an unresolved gap finding must block"
    assert any("gap:" in r for r in reasons)
    # the gap is asked, and its open question blocks too
    QuestionLog(tmp_path).ask("gap", "When does a loan become overdue?", ["R1"])
    reasons = completion_reasons(tmp_path, findings, rec)
    assert any("is unanswered" in r and "gap question" in r for r in reasons)


def test_no_model_never_reads_done(tmp_path):
    rec = {"kind": "feature", "prose": "x", "items": [dict(BLOCKED_ITEM)]}
    reasons = completion_reasons(tmp_path, [], rec, model_given=False)
    assert any("checks never ran" in r for r in reasons), reasons
    # with a model, the same (no findings, no open questions) is done
    assert completion_reasons(tmp_path, [], rec, model_given=True) == []


def test_an_unformalizable_item_without_the_persons_yes_blocks(tmp_path):
    from dataclasses import asdict
    item = {"id": "i1", "text": "fast", "status": "unformalizable", "reason": "no bound"}
    rec = {"kind": "feature", "prose": "x", "items": [item]}
    findings = classify_intent(_intent(tmp_path, [item]))
    reasons = completion_reasons(tmp_path, findings, rec)
    assert any("unformalizable with no record of the person's yes" in r for r in reasons)
    assert all("property" not in asdict(f) for f in findings)  # never a checkable property
    # the person's yes clears it, and the item stays labelled unformalizable
    item["acceptance"] = {"by": "the person", "date": "2026-12-17",
                          "decided_by": {"action": "accept", "request_id": "r", "client": "c"}}
    assert person_accepted(item)
    assert status_error(item, {"supported": []}) is None
    assert completion_reasons(tmp_path, findings, rec) == []


def test_status_error_needs_the_persons_record_for_unformalizable():
    bare = {"id": "i1", "status": "unformalizable", "reason": "no bound"}
    assert "no record of the person's yes" in status_error(bare, {"supported": []})
    backed = {**bare, "acceptance": {"by": "the person", "date": "2026-12-17",
                                     "decided_by": {"action": "accept", "request_id": "r", "client": "c"}}}
    assert status_error(backed, {"supported": []}) is None and person_accepted(backed)


def test_an_agent_supplied_answer_is_refused(tmp_path):
    from deixon_engine.refine.questions import AnswerRefused
    log = QuestionLog(tmp_path)
    q = log.ask("gap", "When does a loan become overdue?", ["R1"])
    with pytest.raises(AnswerRefused):
        log.record_answer(q.id, "yes", via="agent", elicitation=None)


# ---------------------------------------------------------------- existing logs read unchanged

def test_existing_logs_read_unchanged(tmp_path):
    from deixon_engine.layout import state_path
    p = state_path(tmp_path, "questions.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"event": "asked", "at": 0.0, "question": {
        "id": "Q-old", "kind": "gap", "text": "when does the trigger happen?",
        "requirement_ids": ["R1"], "scenario": [], "status": "open", "answer": None,
        "answered_via": None, "answered_at": None, "elicitation": None,
        "details": "", "choices": []}}, sort_keys=True) + "\n")
    qs = QuestionLog(tmp_path).questions()
    assert qs["Q-old"].kind == "gap" and qs["Q-old"].text == "when does the trigger happen?"


# ---------------------------------------------------------------- refusals

def test_classify_refuses_a_model_without_requirements(tmp_path):
    model, _ = _write(tmp_path, GAP_MODEL, GAP_REQ)
    intent = _intent(tmp_path, [dict(BLOCKED_ITEM)])
    with pytest.raises(IntentRefineRefused, match="go together"):
        classify_intent(intent, model, None)


def test_load_intent_refuses_bad_or_invalid(tmp_path):
    with pytest.raises(IntentRefineRefused, match="not a file"):
        load_intent(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(IntentRefineRefused, match="cannot read intent"):
        load_intent(bad)
    no_prose = _intent(tmp_path, [dict(BLOCKED_ITEM)])
    rec = json.loads(no_prose.read_text())
    rec["prose"] = ""
    no_prose.write_text(json.dumps(rec))
    with pytest.raises(IntentRefineRefused, match="invalid intent"):
        load_intent(no_prose)


# ---------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "already-true-probe-branch-removed": (
        "refine/intent.py",
        '            "already-true", ids, _sentences(reqs, ids),\n',
        '            "gap", ids, _sentences(reqs, ids),  # mutation: the already-true branch is removed\n',
        "test_an_already_true_statement_classifies",
    ),
    "unformalizable-classification-branch-removed": (
        "refine/intent.py",
        "        if it.get(\"status\") == \"unformalizable\":\n",
        "        if False:  # mutation: an unformalizable item is read as checkable\n",
        "test_an_unformalizable_item_classifies",
    ),
    "assume-an-unanswered-gap": (
        "refine/intent.py",
        "BLOCKING_KINDS = (\"gap\", \"contradiction\")\n",
        "BLOCKING_KINDS = (\"contradiction\",)  # mutation: an unanswered gap is assumed, not blocked\n",
        "test_an_unanswered_gap_blocks_completion",
    ),
    "treat-unformalizable-as-property": (
        "refine/intent.py",
        "        if it.get(\"status\") == \"unformalizable\" and not person_accepted(it):\n",
        "        if False:  # mutation: an unformalizable item no longer needs the person's yes\n",
        "test_an_unformalizable_item_without_the_persons_yes_blocks",
    ),
    "vacuous-trigger-probe-removed": (
        "refine/intent.py",
        "        if _assert_trigger_unsat(base, a.body, scope, timeout):\n",
        "        if False:  # mutation: a vacuous assert is read as already-true again\n",
        "test_a_vacuously_true_assert_is_not_already_true",
    ),
    "no-model-checker-skip-reads-done": (
        "refine/intent.py",
        "    if not model_given:\n",
        "    if False:  # mutation: a skipped checker still reads done\n",
        "test_no_model_never_reads_done",
    ),
}


def test_mutations_are_six_rows_with_unique_anchors():
    assert set(MUTATIONS) == {
        "already-true-probe-branch-removed",
        "unformalizable-classification-branch-removed",
        "assume-an-unanswered-gap",
        "treat-unformalizable-as-property",
        "vacuous-trigger-probe-removed",
        "no-model-checker-skip-reads-done",
    }
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

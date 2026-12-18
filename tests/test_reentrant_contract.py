"""The reentrant/lifecycle/pool contract question (A7): three choices, no silent default."""

from __future__ import annotations

import pytest

from deixon_engine import catalogue
from deixon_engine.catalogue.reentrant import CHOICES, reentrant_contract


def test_three_choices_map_to_distinct_obligations():
    c = reentrant_contract()
    assert c.choices == ("refuse", "serialize", "independent-resources")
    assert len(c.obligation) == 3
    obligations = {c.for_answer(a) for a in c.choices}
    assert len(obligations) == 3 and all(obligations)


def test_no_silent_default():
    c = reentrant_contract()
    with pytest.raises(ValueError):
        c.for_answer("maybe")
    with pytest.raises(ValueError):
        c.for_answer("")


def test_question_and_choices_are_plain_words():
    from deixon_engine.refine.questions import check_question_text
    c = reentrant_contract()
    check_question_text(c.question, choices=list(c.choices))  # refuses spec syntax / long forms


def test_the_reentrant_meta_patterns_carry_the_contract_and_the_signal():
    by_id = {m.id: m for m in catalogue.load()}
    for mid in ("reentrant-resource-lifecycle", "reentrant-resource-shape"):
        m = by_id[mid]
        assert "pattern:reentrant-protocol-mutates-shared-resource" in m.code_signals
    # the lifecycle entry's first question is the three-choice contract, in the person's words
    q = by_id["reentrant-resource-lifecycle"].questions[0]
    assert "refuse" in q and "serialize" in q and "independent resources" in q
    assert "reentrant-protocol-mutates-shared-resource" not in q  # no spec/tool syntax in the question


def test_no_lean_pattern_module_was_added():
    import importlib.util
    assert importlib.util.find_spec("deixon_engine.facts.lean_patterns") is None


def test_the_subject_is_a_typed_question_and_accepts_only_the_three_choices():
    from deixon_engine.catalogue.reentrant import QUESTION, reentrant_subject
    from deixon_engine.deploy.answers import resolve_typed, validate
    from deixon_engine.errors import Refusal

    subject = reentrant_subject("pkg.Pool._workers")
    got_subject, kind, text = resolve_typed(None, subject)
    assert (got_subject, kind) == (subject, "reentrant")
    assert text == QUESTION
    for answer in ("refuse", "serialize", "independent-resources"):
        assert validate(subject, answer) == answer
    with pytest.raises(Refusal):
        validate(subject, "maybe")


def test_each_branch_records_and_selects_a_distinct_obligation(tmp_path):
    from deixon_engine.catalogue.reentrant import QUESTION, reentrant_contract, reentrant_subject
    from deixon_engine.deploy.answers import QuestionAnswers

    c = reentrant_contract()
    qa = QuestionAnswers(tmp_path)
    subject = reentrant_subject("pkg.Pool._workers")
    for answer in c.choices:
        qa.record(subject, QUESTION, answer, via="elicitation", elicitation={"action": "accept"})
    obligations = {a: c.for_answer(a) for a in c.choices}
    assert len(set(obligations.values())) == 3
    # each branch maps to the spec obligation it becomes (the person's words, not spec syntax)
    assert "refuses" in obligations["refuse"] and "guard" in obligations["refuse"]
    assert "lock or queue" in obligations["serialize"]
    assert "fresh pool" in obligations["independent-resources"]


def test_a_reentrant_slice_emits_the_contract_question(tmp_path):
    import shutil
    from collections import namedtuple
    from pathlib import Path

    from deixon_engine.catalogue.reentrant import CHOICES, QUESTION, reentrant_subject
    from deixon_engine.index.python import build_index
    from deixon_engine.survey.slices import propose_slices

    Pat = namedtuple("Pattern", "kind function file line state property evidence")
    root = tmp_path / "single"
    shutil.copytree(Path(__file__).parent / "fixtures" / "slices" / "single", root)
    pats = [Pat("reentrant-protocol-mutates-shared-resource", "svc.box.Box.bump", "svc/box.py", 20,
                "svc.box.Box.count", "exactly-once", "reentrant protocol method")]
    res = propose_slices(build_index(root), root=root, patterns=lambda index: pats, history_root=None)
    questions = [q for p in res for q in p.sharing_questions if q.get("kind") == "reentrant-contract"]
    assert questions, [p.sharing_questions for p in res]
    (q,) = questions
    assert q["id"] == reentrant_subject("svc.box.Box.count")
    assert q["question"] == QUESTION and q["choices"] == list(CHOICES)
    assert set(q["obligations"]) == set(CHOICES)

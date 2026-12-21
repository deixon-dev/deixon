"""The reentrant/lifecycle/pool contract question (A7): three choices, no silent default."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from deixon_engine import catalogue
from deixon_engine.catalogue import reentrant as reentrant_mod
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


# ----------------------------------------------------------------------------- mutation rows and replay

REENTRANT_SRC = Path(reentrant_mod.__file__)

#: One textual patch per row over the shipped ``catalogue/reentrant.py``; each row's named test passes on the
#: shipped module and fails on the patched copy (loaded under a scratch name and swapped in for the test).
MUTANTS = {
    "for_answer: every answer returns the same obligation": (
        "        return self.obligation[answer]",
        "        return next(iter(self.obligation.values()))",
        "test_three_choices_map_to_distinct_obligations",
    ),
    "reentrant_contract: serialize obligation dropped": (
        "    return ReentrantContract(QUESTION, CHOICES, dict(OBLIGATION))",
        "    return ReentrantContract(QUESTION, CHOICES,\n"
        "                              {k: v for k, v in OBLIGATION.items() if k != \"serialize\"})",
        "test_three_choices_map_to_distinct_obligations",
    ),
    "for_answer: unknown answers are defaulted": (
        "            raise ValueError(f\"answer must be one of {self.choices}, got {answer!r}\")",
        "            return self.obligation[\"refuse\"]",
        "test_no_silent_default",
    ),
}


def _load_reentrant_mutant(source: str):
    """Import ``source`` as a scratch copy of ``catalogue/reentrant.py``."""
    name = "deixon_engine.catalogue._reentrant_mutant"
    mod = types.ModuleType(name)
    mod.__package__ = "deixon_engine.catalogue"
    sys.modules[name] = mod
    try:
        exec(compile(source, str(REENTRANT_SRC) + " (mutant)", "exec"), mod.__dict__)
    finally:
        sys.modules.pop(name, None)
    return mod


def test_mutants_have_unique_anchors_and_named_tests():
    assert len(MUTANTS) == 3
    for label, (old, new, named) in MUTANTS.items():
        text = REENTRANT_SRC.read_text()
        assert text.count(old) == 1, f"{label}: anchor matches {text.count(old)} times in {REENTRANT_SRC}"
        assert new != old, label
        assert callable(globals().get(named)), (label, named)


def test_mutants_replay(monkeypatch):
    """Each row's named test passes on the shipped contract and fails on the patched copy."""
    for label, (old, new, named) in sorted(MUTANTS.items()):
        source = REENTRANT_SRC.read_text()
        assert source.count(old) == 1, f"{label}: anchor matches {source.count(old)} times, not once"
        globals()[named]()                                   # healthy: the named test passes
        mutant = _load_reentrant_mutant(source.replace(old, new, 1))
        with monkeypatch.context() as mp:
            mp.setattr(sys.modules[__name__], "reentrant_contract", mutant.reentrant_contract)
            # ``pytest.raises`` reports an unmet expectation as ``Failed`` (a BaseException), so the
            # replay accepts any exception: the named test must stop passing, not fail one fixed way.
            with pytest.raises(BaseException):
                globals()[named]()

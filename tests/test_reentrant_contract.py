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

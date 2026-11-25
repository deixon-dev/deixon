"""The _derived union key set (structural moved in; containers/preconditions recorded)."""

from __future__ import annotations

from pathlib import Path

from deixon_engine.facts.contract import derive, from_python
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.index.structure import python_structural
from deixon_engine.survey.slices import _structural_track

FIX = Path(__file__).parent / "fixtures" / "python" / "structural"


def _native():
    index = build_index(FIX)
    facts = concurrency_facts(index)
    return index, facts


def test_derive_carries_the_union_tail():
    _, facts = _native()
    derived = derive(facts._engine)
    assert derived["containers"] == []
    assert derived["preconditions"] == {}
    assert isinstance(derived["structural"], list)


def test_structural_comes_from_derived():
    index, facts = _native()
    assert derive(facts._engine)["structural"] == python_structural(index)
    assert _structural_track(index, facts)


def test_facts_without_the_key_fall_back_to_compute():
    index, facts = _native()
    from_python(index, facts)
    assert _structural_track(index, facts)
    del facts._derived["structural"]
    assert _structural_track(index, facts)  # old serialized docs behave as before

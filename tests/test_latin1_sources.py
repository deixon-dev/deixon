"""A source file in a PEP 263 non-UTF-8 encoding (old Python 2 code: ``# -*- coding: latin-1 -*-``) must not
crash the index, the facts, the census or the proposer."""

from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.census import census
from deixon_engine.survey.slices import propose_slices

ROOT = Path(__file__).parent / "fixtures" / "latin1"


def test_a_latin1_source_is_indexed_and_analysed():
    assert b"\xe9" in (ROOT / "l1pkg" / "mod.py").read_bytes()
    index = build_index(ROOT)
    assert any(s.name.endswith("Box.bump") for s in index.symbols.values())
    facts = concurrency_facts(index)
    assert facts is not None
    census(index)
    propose_slices(index, root=ROOT)

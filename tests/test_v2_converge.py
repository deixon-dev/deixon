"""Engine-branch vs index-only equivalence, one test per converted consumer."""

from __future__ import annotations

from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.census import _module_dotted

ROOT = Path(__file__).parent
TREES = [
    "fixtures/v2diff/t01_empty",
    "fixtures/v2diff/t03_class",
    "fixtures/v2diff/t06_script",
    "fixtures/v2diff/t10_unparse",
    "fixtures/py2pkg/wire",
    "fixtures/latin1/l1pkg",
    "fixtures/shop/shop",
    "fixtures/python/structural",
]


def test_module_dotted_matches_engine_files():
    """3b/census: the index-only mapping equals the engine's on every tree shape."""
    for rel in TREES:
        index = build_index(ROOT / rel)
        facts = concurrency_facts(index)
        want = {f.rel: f.dotted for f in facts._engine.e.files.values()}
        assert _module_dotted(index) == want, rel


def _owners_pair(index, facts):
    from deixon_engine.survey.census import _module_dotted

    return ({s.name for s in index.symbols.values() if s.kind == "class"},
            set(_module_dotted(index).values()))


def test_owners_match_engine_classes_and_modules():
    """3b/sharing: the cached _owners equal the engine tables on every tree shape."""
    for rel in TREES:
        index = build_index(ROOT / rel)
        facts = concurrency_facts(index)
        eng = facts._engine
        assert _owners_pair(index, facts) == (set(eng.e.classes), set(eng.e.dotted_rel)), rel


def test_resolve_prefers_owners_identically():
    """3b/sharing: owners-path and engine-path resolve the same ids the same way."""
    from deixon_engine import sharing
    from deixon_engine.errors import Refusal

    for rel in TREES:
        index = build_index(ROOT / rel)
        facts = concurrency_facts(index)
        ids = set()
        for s in index.symbols.values():
            if s.kind == "class":
                ids.add(f"sharing:{s.name}")
        ids.update(f"sharing:{m}" for m in index.modules)
        ids.add("sharing:no.such.thing.anywhere")
        for qid in sorted(ids):
            try:
                eng_out = sharing.resolve_question(facts, qid)
                eng_err = None
            except Refusal as e:
                eng_out, eng_err = None, str(e)
            facts._owners = _owners_pair(index, facts)
            try:
                own_out = sharing.resolve_question(facts, qid)
                own_err = None
            except Refusal as e:
                own_out, own_err = None, str(e)
            finally:
                del facts._owners
            assert (own_out, own_err) == (eng_out, eng_err), (rel, qid)

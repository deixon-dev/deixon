"""Row completeness on the Span fixture (Fact B / L1): every access yields a row.

`shareCommon` gives structurally-equal subterms one object, so a visit memo
keyed by pointer alone drops the second use-site (`b` rows went missing).
Asserted as sets: row order is not a contract.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "lean" / "span"


@pytest.fixture(scope="module")
def raw():
    from conftest import lean_facts_doc
    return lean_facts_doc(FIX)


def _rows(raw, fn):
    fns = {f["q"]: f for f in raw["functions"]}
    return {(a["rw"], a["state"], a["op"]) for a in fns[fn]["accesses"]}


def test_two_refs_yield_both_rows(raw):
    assert _rows(raw, "twoGets") == {("read", "VAR(a)", "ST.Ref.get"),
                                     ("read", "VAR(b)", "ST.Ref.get")}
    assert _rows(raw, "twoSets") == {("write", "VAR(a)", "ST.Ref.swap"),
                                     ("write", "VAR(b)", "ST.Ref.swap")}
    assert _rows(raw, "bumpTwo") == {("read", "VAR(a)", "ST.Ref.get"),
                                     ("read", "VAR(b)", "ST.Ref.get"),
                                     ("write", "VAR(a)", "ST.Ref.set"),
                                     ("write", "VAR(b)", "ST.Ref.set")}


def test_order_and_spelling_variants_keep_both_rows(raw):
    both = {("read", "VAR(a)", "ST.Ref.get"), ("read", "VAR(b)", "ST.Ref.get")}
    assert _rows(raw, "swappedOrder") == both
    assert _rows(raw, "pipedBinds") == both
    assert _rows(raw, "namedArgs") == both
    assert _rows(raw, "two") == set()


@pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                    reason="needs the Lean toolchain")
def test_extraction_is_byte_identical_across_runs():
    import json

    from conftest import run_lean_exporter
    from deixon_engine.index import lean
    lean._ensure_build(FIX)
    first = json.dumps(run_lean_exporter(FIX), sort_keys=True)
    second = json.dumps(run_lean_exporter(FIX), sort_keys=True)
    assert first == second

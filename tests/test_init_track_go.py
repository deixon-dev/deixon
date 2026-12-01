"""The init track on Go: ``init_providers.go_facts`` behind the init seam.

Fixture: ``tests/fixtures/go/inittrack``. The grammar import skips the file when
tree-sitter-go is absent; integration needs the Go toolchain to build the helper.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter_go", reason="needs tree-sitter-go")

from deixon_engine.index import patterns
from deixon_engine.index.go import go_inputs
from deixon_engine.index.init_providers import go_facts

FIX = Path(__file__).parent / "fixtures" / "go" / "inittrack"

needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")

_START = {"sync": 4, "guards": 4, "cache": 4, "wrap": 16, "wrap-inner": 4, "store": 4}


def _facts(stem, cls):
    key, stem = (stem, stem.split("-", 1)[0]) if "-" in stem else (stem, stem)
    p = FIX / f"{stem}.go"
    return go_facts(p.read_text(), _START[key], cls, p.name)


def test_provider_surface_and_baseline():
    c = _facts("sync", "Sync")
    assert c.initializer == "NewSync"
    assert c.methods["NewSync"] == 11 and c.methods["Connect_file"] == 24
    assert c.writes("NewSync") >= {"est", "freq", "clock", "limit"}
    assert c.direct_writes("CopyFrom") == set()   # another instance is not this one
    assert c.direct_writes("Shadow") == set()
    assert c.readers("est") == ["GetClock", "Peek"]
    assert "CopyFrom" not in c.readers("est") and "Shadow" not in c.readers("est")


def test_transitive_writes_through_receiver_calls():
    c = _facts("sync", "Sync")
    assert c.direct_writes("ConnectAll") == set()
    assert c.writes("ConnectAll") == {"est", "freq", "clock"}


def test_zero_divisors_and_comparisons():
    sync, guards, cache = _facts("sync", "Sync"), _facts("guards", "Guards"), _facts("cache", "Cache")
    assert sync.zero == {"freq", "clock"}
    assert guards.zero == {"rate", "size", "band"}
    assert cache.zero == set()
    assert sync.divs == {"freq": {"Tick"}, "limit": {"Use"}}
    assert guards.divs == {"rate": {"Speed"}}      # guarded, &&-guarded, set-first closed
    assert cache.divs == {}
    assert sync.cmp == {}
    assert guards.cmp == {"Guarded": {"rate"}}
    assert cache.cmp == {"Cachem": {"values"}, "Peek": {"values"}, "Resync": {"counts"}}


def test_embedded_fields_and_first_segments():
    inner, wrap = _facts("wrap-inner", "Inner"), _facts("wrap", "Wrap")
    assert inner.zero == {"n"} and inner.methods["Set"] == 12
    assert wrap.methods["Touch"] == 25
    assert wrap.direct_writes("Touch") == {"Inner", "name"}


def test_multi_result_constructors_builtins_and_method_values():
    c = _facts("store", "Store")
    assert c.methods["NewStore"] == 11
    assert c.writes("NewStore") >= {"total", "items", "ready"}   # the IIFE runs at construction
    assert c.direct_writes("Put") == {"items"}
    assert c.direct_writes("Drop") == {"items"}     # delete mutates the map
    assert c.direct_writes("Clear") == {"items"}    # clear mutates the map
    assert c.direct_writes("Note") == {"seen"}
    assert c.writes("Run") >= {"items"}             # the bound method runs Put


def test_no_provider_without_a_constructor_or_struct():
    assert go_facts("package p\n\ntype Plain struct {\n\tx int\n}\n", 3, "Plain", "p.go") is None
    assert go_facts("package p\n\nfunc f() {}\n", 3, "Plain", "p.go") is None


@needs_go
def test_candidates_over_a_real_index():
    got = patterns.init_candidates(go_inputs(str(FIX)).index)
    by = lambda rule: {(c["class"].rsplit(".", 1)[-1], tuple(c["fields"]))
                       for c in got if c["rule"] == rule}
    assert by("R1") == {("Sync", ("clock",))}
    assert by("R2") == {("Sync", ("freq",)), ("Guards", ("rate",))}
    assert by("R3") == {("Cache", ("values",)), ("Cache", ("counts",))}
    assert [c["rule"] for c in got] == ["R2", "R2", "R3", "R3", "R1"]
    r1 = next(c for c in got if c["rule"] == "R1")
    assert r1["functions"] == ["Sync.Connect", "Sync.Connect_file"]
    assert r1["readers"] == ["Sync.GetClock"]
    r2 = next(c for c in got if c["fields"] == ["rate"])
    assert r2["functions"] == ["Guards.Load", "Guards.Speed"]

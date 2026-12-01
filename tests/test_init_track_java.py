"""The init track on Java: ``init_providers.java_facts`` behind the init seam.

Fixture: ``tests/fixtures/java/inittrack``. The provider-level tests need only the
pinned tree-sitter grammar; the integration test needs the Java toolchain and jar.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter_java", reason="needs tree-sitter-java")

from deixon_engine.index import patterns
from deixon_engine.index.init_providers import java_facts
from deixon_engine.index.java import JAR, java_inputs

FIX = Path(__file__).parent / "fixtures" / "java" / "inittrack"
SRC = FIX / "src" / "main" / "java" / "it"
M = "it"

needs_java = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


def _facts(cls):
    return java_facts((SRC / f"{cls}.java").read_text(), 4, cls)


def test_provider_surface_and_baseline_union():
    c = _facts("Sync")
    assert c.initializer == "<init>"
    assert c.methods["<init>"] == 21 and c.methods["connect_file"] == 37
    # the baseline unions field initializers, the init block and every constructor
    assert c.writes("<init>") >= {"est", "freq", "clock", "tag"}
    assert "total" not in c.writes("<init>")          # statics are not instance state
    assert c.direct_writes("reset") == set()
    assert c.direct_writes("shadow") == set()         # the local shadows the field
    assert "shadow" not in c.readers("freq")


def test_transitive_writes_through_this_calls():
    c = _facts("Sync")
    assert c.direct_writes("connectAll") == set()
    assert c.writes("connectAll") == {"est", "freq", "clock"}


def test_zero_divisors_and_comparisons():
    sync, guards, mux = _facts("Sync"), _facts("Guards"), _facts("Mux")
    assert sync.zero == {"freq", "clock"}             # ctor-assigned 0; `limit = 5` excluded
    assert guards.zero == {"rate", "size", "band", "total"}
    assert mux.zero == set()
    assert sync.divs == {"freq": {"tick"}, "limit": {"use"}}
    assert guards.divs == {"rate": {"speed"}}         # guarded, &&-guarded, set-first closed
    assert mux.divs == {}
    assert sync.cmp == {}
    assert guards.cmp == {"guarded": {"rate"}}
    assert mux.cmp == {"cachem": {"values"}, "peek": {"values"}, "resync": {"counts"}}


def test_no_provider_for_a_file_without_the_class():
    assert java_facts("package it;\npublic class Other {}\n", 2, "Sync") is None


@needs_java
def test_candidates_over_a_real_index():
    got = patterns.init_candidates(java_inputs(str(FIX)).index)
    by = lambda rule: {(c["class"].rsplit(".", 1)[-1], tuple(c["fields"]))
                       for c in got if c["rule"] == rule}
    assert by("R1") == {("Sync", ("clock",))}
    assert by("R2") == {("Sync", ("freq",)), ("Guards", ("rate",))}
    assert by("R3") == {("Mux", ("values",)), ("Mux", ("counts",))}
    assert [c["rule"] for c in got] == ["R2", "R2", "R3", "R3", "R1"]
    r1 = next(c for c in got if c["rule"] == "R1")
    assert r1["functions"] == [f"{M}.Sync.connect", f"{M}.Sync.connect_file"]
    assert r1["readers"] == [f"{M}.Sync.get_clock"]
    r2 = next(c for c in got if c["fields"] == ["rate"])
    assert r2["functions"] == [f"{M}.Guards.load", f"{M}.Guards.speed"]

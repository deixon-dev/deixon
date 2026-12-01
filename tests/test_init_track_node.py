"""The init track on Node: ``init_providers.node_facts`` behind the init seam.

Fixture: ``tests/fixtures/node/inittrack``. The grammar imports skip the file when
the pinned tree-sitter grammars are absent; integration needs no toolchain beyond them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("tree_sitter_javascript", reason="needs tree-sitter-javascript")
pytest.importorskip("tree_sitter_typescript", reason="needs tree-sitter-typescript")

from deixon_engine.index import patterns
from deixon_engine.index.init_providers import node_facts
from deixon_engine.index.node import node_inputs

FIX = Path(__file__).parent / "fixtures" / "node" / "inittrack"


def _facts(stem, cls):
    for suffix in (".js", ".ts"):
        p = FIX / f"{stem}{suffix}"
        if p.is_file():
            return node_facts(p.read_text(), 2, cls, p.name)
    raise AssertionError(f"no fixture for {stem}")


def test_provider_surface_and_baseline():
    c = _facts("sync", "Sync")
    assert c.initializer == "constructor"
    assert c.methods["constructor"] == 23 and c.methods["connect_file"] == 34
    assert c.writes("constructor") >= {"est", "clock", "freq", "limit", "handler", "ready", "prepared"}
    assert "saved" not in c.writes("constructor")   # field arrows run on call, not at build
    assert "saved" not in c.zero
    assert "total" not in c.writes("constructor")   # statics are not instance state
    assert c.direct_writes("reset") == set()
    assert c.direct_writes("shadow") == set()        # the local shadows the field
    assert "shadow" not in c.readers("freq")
    assert "observe" not in c.readers("est")        # destructuring binds a local
    assert c.readers("count") == ["readCount"]      # the static reader does not read it


def test_transitive_writes_and_inline_callbacks():
    c = _facts("sync", "Sync")
    assert c.direct_writes("connectAll") == set()
    assert c.writes("connectAll") == {"est", "freq", "clock"}
    assert c.direct_writes("tick2") == {"est"}      # callbacks in methods walk inline


def test_zero_divisors_and_comparisons():
    sync, guards, cache = _facts("sync", "Sync"), _facts("guards", "Guards"), _facts("cache", "Cache")
    assert sync.zero == {"freq", "clock"}
    assert guards.zero == {"rate", "size", "band"}
    assert cache.zero == set()
    assert sync.divs == {"freq": {"tick"}, "limit": {"use"}}
    assert guards.divs == {"rate": {"speed"}}        # guarded, &&-guarded, set-first closed
    assert cache.divs == {}
    assert sync.cmp == {}
    assert guards.cmp == {"guarded": {"rate"}}
    assert cache.cmp == {"cachem": {"values"}, "peek": {"values"}, "resync": {"counts"}}


def test_typescript_parameter_properties():
    c = _facts("device", "Device")
    assert c.writes("constructor") >= {"label", "id", "kind", "retries"}
    assert "name" not in c.writes("constructor")    # a plain parameter is not a field
    assert c.zero == {"retries"}
    assert c.divs == {"retries": {"ratio"}}


def test_no_provider_for_a_file_without_the_class():
    assert node_facts("class Other {}\n", 1, "Sync", "sync.js") is None


def test_candidates_over_a_real_index():
    got = patterns.init_candidates(node_inputs(str(FIX)).index)
    by = lambda rule: {(c["class"].rsplit(".", 1)[-1], tuple(c["fields"]))
                       for c in got if c["rule"] == rule}
    assert by("R1") == {("Sync", ("clock",))}
    assert by("R2") == {("Sync", ("freq",)), ("Guards", ("rate",)), ("Device", ("retries",))}
    assert by("R3") == {("Cache", ("values",)), ("Cache", ("counts",))}
    assert [c["rule"] for c in got] == ["R2", "R2", "R2", "R3", "R3", "R1"]
    r1 = next(c for c in got if c["rule"] == "R1")
    assert r1["functions"] == ["sync.Sync.connect", "sync.Sync.connect_file"]
    assert r1["readers"] == ["sync.Sync.getClock"]
    r2 = next(c for c in got if c["fields"] == ["rate"])
    assert r2["functions"] == ["guards.Guards.load", "guards.Guards.speed"]

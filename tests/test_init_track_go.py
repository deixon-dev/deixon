"""The init track on Go: ``init_providers.go_facts`` behind the init seam.

Fixture: ``tests/fixtures/go/inittrack``. The grammar import skips the file when
tree-sitter-go is absent; integration needs the Go toolchain to build the helper.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter_go", reason="needs tree-sitter-go")

from deixon_engine.index import patterns
from deixon_engine.index.go import go_inputs
from deixon_engine.index.init_providers import go_facts

FIX = Path(__file__).parent / "fixtures" / "go" / "inittrack"

needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")

_START = {"sync": 4, "guards": 4, "cache": 4, "wrap": 16, "wrap-inner": 4, "store": 4, "iface": 13,
          "iface-cache": 46, "iface-dual": 62, "iface-ambig": 86, "iface-solo": 106, "iface-neg": 123,
          "iface-mixed": 143}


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


def test_interface_named_constructor_binds_from_return_site():
    c = _facts("iface", "memStore")
    assert c.initializer == "NewIStore"
    assert c.methods["NewIStore"] == 20
    assert c.writes("NewIStore") >= {"items", "total", "ready", "seen"}
    assert c.direct_writes("Put") == {"items"}
    assert c.direct_writes("Wipe") == {"total"}


def test_direct_literal_single_result_binds():
    c = _facts("iface-cache", "memCache")
    assert c.initializer == "NewICache"
    assert c.methods["NewICache"] == 50
    assert c.writes("NewICache") == {"values"}


def test_conventional_constructor_wins_over_interface_named():
    c = _facts("iface-dual", "Conv")
    assert c.initializer == "NewConv"
    assert "NewAltConv" not in c.methods


def test_two_qualifying_constructors_bind_nothing():
    assert _facts("iface-ambig", "Ambig") is None


def test_bare_return_and_non_literal_bind_nothing():
    assert _facts("iface-solo", "Solo") is None
    assert _facts("iface-neg", "Neg") is None


def test_mixed_bare_and_value_returns_bind_nothing():
    assert _facts("iface-mixed", "Mixed") is None


@needs_go
def test_fixture_folder_builds():
    r = subprocess.run(["go", "build", "./..."], cwd=FIX, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_struct_named_constructor_with_interface_results_binds():
    src = ("package p\n\ntype Iface interface {\n\tRun()\n}\n\ntype Thing struct {\n\tn int\n}\n\n"
           "func NewThing() Iface {\n\treturn &Thing{n: 1}\n}\n\n"
           "func (t *Thing) Run() {\n\tt.n++\n}\n")
    c = go_facts(src, 7, "Thing", "p.go")
    assert c.initializer == "NewThing"
    assert c.writes("NewThing") == {"n"}


def test_results_naming_the_struct_exclude_path_b():
    src = ("package p\n\ntype Box struct {\n\tn int\n}\n\n"
           "func NewDefault() *Box {\n\treturn &Box{n: 1}\n}\n")
    assert go_facts(src, 3, "Box", "p.go") is None


def test_a_goroutine_started_by_the_initializer_adds_no_writes():
    src = ("package p\n\n"
           "type Sink interface {\n\tDrain()\n}\n\n"
           "type tank struct {\n\tlevel int\n\tflow  chan int\n}\n\n"
           "func NewTank() Sink {\n"
           "\tt := &tank{level: 1}\n"
           "\tgo t.pump()\n"
           "\treturn t\n"
           "}\n\n"
           "func (t *tank) pump() {\n"
           "\tt.flow = make(chan int)\n"
           "}\n\n"
           "func (t *tank) Drain() {\n"
           "\tt.level = 0\n"
           "}\n")
    c = go_facts(src, 7, "tank", "p.go")
    assert c.initializer == "NewTank"
    assert c.direct_writes("NewTank") == {"level"}
    assert c.writes("NewTank") == {"level"}
    assert c.writes("pump") == {"flow"}

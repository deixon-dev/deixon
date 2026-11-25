"""Go package-level vars as resolvable symbols.

The extractor emits ``vars`` rows (v2); ``_members`` builds ``global``
symbols from them so ``@code pkg.Var`` resolves. v1-shaped documents
(no ``vars`` key) behave byte-identically to before.
"""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

import pytest

import deixon_engine.index.go as G
from deixon_engine.facts.raw import inputs_from_raw
from deixon_engine.survey.slices import propose_slices

FIX = Path(__file__).parent / "fixtures" / "go" / "vars"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def raw():
    return G.extract(FIX)


def test_vars_rows_emitted(raw):
    assert raw["dxfacts_raw"] == 2
    by_name = {v["name"]: v for v in raw["vars"]}
    assert sorted(by_name) == ["Current", "sub.Current", "sub.Label"]
    assert (by_name["Current"]["file"], by_name["Current"]["line"]) == ("main.go", 5)
    assert (by_name["sub.Label"]["file"], by_name["sub.Label"]["line"]) == ("sub/pkg.go", 3)
    assert by_name["sub.Current"]["type"] == "int"
    assert all(v["public"] for v in by_name.values())


def test_package_var_resolves():
    index = G.go_inputs(FIX).index
    hit = index.resolve("sub.Label")
    assert hit is not None and (hit.file, hit.start, hit.kind) == ("sub/pkg.go", 3, "global")
    assert index.resolve("Current").file == "main.go"          # root package: bare name, exact
    assert index.resolve("sub.Current").file == "sub/pkg.go"   # qualified beats the shared suffix
    assert index.resolve("Label").name == "sub.Label"          # unique suffix still resolves
    assert index.resolve("Missing") is None


def test_vars_rows_drive_resolution():
    """Mutant: without the rows, the symbols are gone (nothing else resolves them)."""
    raw = G.extract(FIX)
    stripped = copy.deepcopy(raw)
    stripped.pop("vars", None)
    stripped["dxfacts_raw"] = 1
    index = inputs_from_raw(stripped, FIX).index
    assert index.resolve("sub.Label") is None
    assert index.resolve("Current") is None


def test_malformed_vars_rows_are_skipped():
    raw = G.extract(FIX)
    raw["vars"] = [{"name": "Broken"}, "not-a-row", {"name": "", "file": "main.go", "line": 1},
                   {"name": "sub.Label", "file": "sub/pkg.go", "line": 3}]
    index = inputs_from_raw(raw, FIX).index   # must not raise
    assert index.resolve("sub.Label").file == "sub/pkg.go"
    assert index.resolve("Broken") is None


def test_contracts_rows_emitted(raw):
    rows = {(r["target"], r["kind"], r["on"]) for r in raw["contracts"]}
    assert rows == {("SafeCache", "concurrent-safe", "type"),
                    ("LooseCache", "exclusive-use", "type"),
                    ("Padded", "exclusive-use", "type"),
                    ("Poll", "concurrent-safe", "func"),
                    ("Drain", "exclusive-use", "func")}
    by_target = {r["target"]: r for r in raw["contracts"]}
    assert by_target["LooseCache"]["phrase"] == "not thread-safe"
    assert by_target["SafeCache"]["file"] == "contracts.go"
    assert by_target["SafeCache"]["line"] == 3


def test_v1_v2_parity_downstream():
    """Stripping v2 rows changes no proposal: new keys perturb nothing existing."""
    raw = G.extract(FIX)
    v1 = copy.deepcopy(raw)
    v1.pop("vars", None)
    v1.pop("contracts", None)
    v1["dxfacts_raw"] = 1
    outs = []
    for doc in (raw, v1):
        inp = inputs_from_raw(doc, FIX)
        res = propose_slices(inp.index, root=FIX, facts=inp.facts, patterns=lambda ix: list(inp.patterns),
                             history_root=None, census_risk=[])
        d = res.to_dict()
        d["sources"].pop("seconds", None)      # wall time is not behavior
        outs.append(d)
    assert outs[0] == outs[1]

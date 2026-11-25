"""Java stated thread-safety contracts (JCIP annotations) as rows.

The extractor emits ``contracts`` rows (v2); the contract consumer reads them
(hints + demotion), so stripping them changes downstream output
exactly by the mapping (``test_v2_contracts.py``), while v1 shape
and mangled rows stay contract-free and crash-free.
"""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

import pytest

from deixon_engine.facts.raw import inputs_from_raw
from deixon_engine.index.java import JAR, extract
from deixon_engine.survey.slices import propose_slices

FIX = Path(__file__).parent / "fixtures" / "java" / "contracts"

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


@pytest.fixture(scope="module")
def raw():
    return extract(FIX)


def test_contracts_rows_emitted(raw):
    assert raw["dxfacts_raw"] == 2
    rows = {(r["target"], r["kind"], r["on"]) for r in raw["contracts"]}
    assert rows == {("fx.Guarded", "ThreadSafe", "class"),
                    ("fx.Guarded.count", "GuardedBy", "field"),
                    ("fx.Guarded.bump", "GuardedBy", "method"),
                    ("fx.Frozen", "Immutable", "class"),
                    ("fx.Loose", "NotThreadSafe", "class"),
                    # the caller-only trio's contracts (same race shape, +/-/no contract)
                    ("fx.SafeBox", "ThreadSafe", "class"),
                    ("fx.LooseBox", "NotThreadSafe", "class")}
    by_target = {r["target"]: r for r in raw["contracts"]}
    assert by_target["fx.Guarded.count"]["value"] == '"this"'
    assert by_target["fx.Guarded.bump"]["value"] == '"this"'
    assert by_target["fx.Guarded"]["file"] == "src/main/java/fx/Guarded.java"
    assert by_target["fx.Guarded"]["line"] == 7


def test_same_named_user_annotation_is_not_a_contract(raw):
    assert all(r["target"] != "fx.Decoy" for r in raw["contracts"])


def _propose(doc):
    inp = inputs_from_raw(doc, FIX)
    res = propose_slices(inp.index, root=FIX, facts=inp.facts, patterns=lambda ix: list(inp.patterns),
                         history_root=None, census_risk=[])
    d = res.to_dict()
    d["sources"].pop("seconds", None)      # wall time is not behavior
    return d


def test_contracts_absent_or_mangled_behave_contract_free(raw):
    """Rebless: contracts now feed hints + demotion (the earlier 'no consumer yet' premise is
    voided on purpose), so v1 shape and mangled rows equal the contract-free output -- not the raw one."""
    v1 = copy.deepcopy(raw)
    v1.pop("contracts", None)
    v1["dxfacts_raw"] = 1
    mangled = copy.deepcopy(raw)
    mangled["contracts"] = [{"bogus": 1}, "not-a-row", {"target": "fx.Guarded"}]
    assert _propose(v1) == _propose(mangled)
    base = {tuple(p["state"]): p for p in _propose(raw)["scored_proposals"]}
    assert base[("fx.SafeBox.n",)]["score"] > base[("fx.PlainBox.n",)]["score"]

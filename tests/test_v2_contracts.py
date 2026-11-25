"""Stated-contract rows feed proposal hints + intent demotion (Java/Go).

Carriage: ``_Build`` places the extractor rows normalized as
``derived["contracts"]`` (``{target, on, kind, value, phrase, file,
line}``, sorted, malformed rows skipped, absent key means none).
Consumption (the polarity mapping, the claim-dict feed, the
demotion-save) is tested below the carriage line.
"""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

import pytest

import deixon_engine.index.go as G
from deixon_engine.facts.raw import inputs_from_raw
from deixon_engine.index.java import JAR, extract

JF = Path(__file__).parent / "fixtures" / "java" / "contracts"
GF = Path(__file__).parent / "fixtures" / "go" / "vars"

needs_java = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
needs_go = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


def _derived(doc, root):
    return inputs_from_raw(doc, root).facts._derived


@needs_java
def test_contracts_placed_in_derived_java():
    got = _derived(extract(JF), JF)["contracts"]
    assert got == [
        {"target": "fx.Frozen", "on": "class", "kind": "Immutable", "value": "",
         "phrase": "", "file": "src/main/java/fx/Frozen.java", "line": 4},
        {"target": "fx.Guarded", "on": "class", "kind": "ThreadSafe", "value": "",
         "phrase": "", "file": "src/main/java/fx/Guarded.java", "line": 7},
        {"target": "fx.Guarded.bump", "on": "method", "kind": "GuardedBy", "value": '"this"',
         "phrase": "", "file": "src/main/java/fx/Guarded.java", "line": 12},
        {"target": "fx.Guarded.count", "on": "field", "kind": "GuardedBy", "value": '"this"',
         "phrase": "", "file": "src/main/java/fx/Guarded.java", "line": 9},
        {"target": "fx.Loose", "on": "class", "kind": "NotThreadSafe", "value": "",
         "phrase": "", "file": "src/main/java/fx/Loose.java", "line": 6},
        {"target": "fx.LooseBox", "on": "class", "kind": "NotThreadSafe", "value": "",
         "phrase": "", "file": "src/main/java/fx/LooseBox.java", "line": 6},
        {"target": "fx.SafeBox", "on": "class", "kind": "ThreadSafe", "value": "",
         "phrase": "", "file": "src/main/java/fx/SafeBox.java", "line": 6},
    ]


@needs_go
def test_contracts_placed_in_derived_go():
    got = _derived(G.extract(GF), GF)["contracts"]
    assert {(r["target"], r["on"], r["kind"]) for r in got} == {
        ("Drain", "func", "exclusive-use"), ("LooseCache", "type", "exclusive-use"),
        ("Padded", "type", "exclusive-use"), ("Poll", "func", "concurrent-safe"),
        ("SafeCache", "type", "concurrent-safe")}
    by_target = {r["target"]: r for r in got}
    assert by_target["SafeCache"]["phrase"] == "safe for concurrent use"
    assert by_target["Drain"]["phrase"] == "must not be called concurrently"
    assert by_target["Drain"]["file"] == "contracts.go"
    assert all(set(r) == {"target", "on", "kind", "value", "phrase", "file", "line"} for r in got)
    assert [(r["target"], r["kind"], r["line"]) for r in got] == \
        sorted((r["target"], r["kind"], r["line"]) for r in got)


@needs_java
def test_contracts_absent_means_empty():
    doc = copy.deepcopy(extract(JF))
    doc.pop("contracts", None)
    doc["dxfacts_raw"] = 1
    assert _derived(doc, JF)["contracts"] == []


@needs_java
def test_mangled_contract_rows_are_skipped():
    doc = copy.deepcopy(extract(JF))
    doc["contracts"] = [{"bogus": 1}, "not-a-row", {"target": "fx.Guarded"},
                        {"target": "fx.Guarded", "on": "class"}]
    assert _derived(doc, JF)["contracts"] == []


# --- 3c/2: consumption (polarity, rendering, matching, demotion) ---

from types import SimpleNamespace  # noqa: E402

from deixon_engine.survey.slices import (  # noqa: E402
    _Intent,
    contract_claims,
    contract_polarity,
    contract_text,
)

TS = {"target": "fx.Guarded", "on": "class", "kind": "ThreadSafe", "value": "",
      "phrase": "", "file": "src/main/java/fx/Guarded.java", "line": 7}
GB = {"target": "fx.Guarded.count", "on": "field", "kind": "GuardedBy", "value": '"this"',
      "phrase": "", "file": "src/main/java/fx/Guarded.java", "line": 9}
NTS = {"target": "fx.Loose", "on": "class", "kind": "NotThreadSafe", "value": "",
       "phrase": "", "file": "src/main/java/fx/Loose.java", "line": 6}
SAFE = {"target": "SafeCache", "on": "type", "kind": "concurrent-safe", "value": "",
        "phrase": "safe for concurrent use", "file": "contracts.go", "line": 3}
EXCL = {"target": "Drain", "on": "func", "kind": "exclusive-use", "value": "",
        "phrase": "must not be called concurrently", "file": "contracts.go", "line": 23}
WEIRD = {"target": "fx.Odd", "on": "class", "kind": "EventuallyConsistent", "value": "",
         "phrase": "", "file": "fx/Odd.java", "line": 1}


def test_contract_polarity_mapping():
    assert [(contract_polarity(k), k) for k in
            ("ThreadSafe", "Immutable", "GuardedBy", "concurrent-safe")] == \
        [(True, k) for k in ("ThreadSafe", "Immutable", "GuardedBy", "concurrent-safe")]
    assert [contract_polarity(k) for k in ("NotThreadSafe", "exclusive-use")] == [False, False]
    assert contract_polarity("EventuallyConsistent") is False  # unknown: hint-only, never saves


def test_contract_text_rendering():
    assert contract_text(TS) == "@ThreadSafe on fx.Guarded"
    assert contract_text(GB) == '@GuardedBy("this") on fx.Guarded.count'
    assert contract_text(SAFE) == 'doc of SafeCache: "safe for concurrent use"'
    assert contract_text(WEIRD) == "EventuallyConsistent on fx.Odd"


class _NoSrc:
    def claims(self, func):
        return []


def _intent(contracts):
    facts = SimpleNamespace(_engine=None, _derived={"intent": {}, "mro": {}, "subclasses": {},
                                                    "contracts": contracts})
    return _Intent(facts, _NoSrc(), {})


def test_intent_of_saves_on_positive_contract():
    assert "ThreadSafe" in _intent([TS]).of("fx.Guarded.x", ["fx.Guarded.bump"])
    assert "GuardedBy" in _intent([GB]).of("fx.Guarded.count", ["fx.Guarded.bump"])
    assert "safe for concurrent use" in _intent([SAFE]).of("SafeCache.items", ["Poll"])


def test_intent_of_ignores_negative_and_unknown_contracts():
    assert _intent([NTS]).of("fx.Loose.x", ["fx.Loose.bump"]) == ""
    assert _intent([EXCL]).of("Drain.n", ["Drain"]) == ""
    assert _intent([WEIRD]).of("fx.Odd.x", ["fx.Odd.bump"]) == ""


def test_contract_claims_matching_and_dedup():
    got = contract_claims([TS, GB, NTS, SAFE, EXCL], ["fx.Guarded.bump", "Poll", "Drain"],
                          ["fx.Guarded.count"])
    by_kind = {(c["kind"], c["function"]) for c in got}
    assert ("annotation", "fx.Guarded.count") in by_kind      # field contract on proposal state
    assert ("doc-contract", "Drain") in by_kind                # func contract on involved func
    assert ("doc-contract", "Poll") not in by_kind            # class/type contracts: of(), not the feed
    assert all(c["label"] for c in got) and all(c["where"] for c in got)
    dup = contract_claims([GB, dict(GB)], ["fx.Guarded.bump"], ["fx.Guarded.count"])
    assert len(dup) == 1
    assert contract_claims([TS, NTS], ["fx.Guarded.bump"], ["fx.Loose.x"]) == []  # class-only: no feed


# --- 3c/2 end to end: the mapping on racy fixtures ---

from deixon_engine.survey.slices import propose_slices  # noqa: E402


def _propose(doc, root):
    inp = inputs_from_raw(doc, root)
    res = propose_slices(inp.index, root=root, facts=inp.facts, patterns=lambda ix: list(inp.patterns),
                         history_root=None, census_risk=[])
    return {tuple(p["state"]): p for p in res.to_dict()["scored_proposals"]}


def _stripped(doc):
    v1 = copy.deepcopy(doc)
    v1.pop("contracts", None)
    return v1


@needs_java
def test_positive_class_contract_saves_from_demotion():
    props = _propose(extract(JF), JF)
    safe = props[("fx.SafeBox.n",)]["score"]
    plain = props[("fx.PlainBox.n",)]["score"]
    loose = props[("fx.LooseBox.n",)]["score"]
    assert safe > plain == loose  # positive saves; negative demotes like the control
    bare = _propose(_stripped(extract(JF)), JF)
    assert bare[("fx.SafeBox.n",)]["score"] == bare[("fx.PlainBox.n",)]["score"] == plain


@needs_go
def test_func_contracts_hint_and_score():
    rf = GF.parent / "races"
    props = _propose(G.extract(rf), rf)
    bare = _propose(_stripped(G.extract(rf)), rf)
    for st, word in ((("count",), "safe for concurrent use"),
                     (("seen",), "must not be called concurrently")):
        hints = [h for h in props[st]["hints"] if h["kind"] == "doc-contract"]
        assert len(hints) == 1 and word in hints[0]["text"]
        assert bare[st]["hints"] == []
        assert round(props[st]["score"] - bare[st]["score"], 3) == 0.2  # one claim, under the cap

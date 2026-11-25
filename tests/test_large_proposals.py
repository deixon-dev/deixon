"""A large tree's proposals stay readable (at most MAX_EVIDENCE
evidence signals shown, one more counting the rest), and its Java inputs are built without repeating work (resolve's
top-level answers kept; ``_Build`` made once). Fixtures are read statically, never run."""

from __future__ import annotations

import shutil
from collections import namedtuple
from pathlib import Path

import pytest

from deixon_engine.facts import raw as R
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import MAX_EVIDENCE, propose_slices

FIX = Path(__file__).resolve().parent / "fixtures" / "slices"
REPO = Path(__file__).resolve().parents[1]
Pattern = namedtuple("Pattern", "kind function file line state property evidence")


@pytest.fixture(scope="module")
def lone():
    pats = [Pattern("lock-order-cycle", "svc.box.Elsewhere.f", "svc/box.py", 1, None, None, f"A{i} then B{i}")
            for i in range(MAX_EVIDENCE + 10)]
    res = propose_slices(build_index(FIX / "single"), root=FIX / "single", patterns=lambda index: pats,
                         history_root=None)
    return next(p for p in res if "svc.box.Elsewhere.f" in p.functions)


def test_a_proposal_shows_at_most_max_evidence_signals_and_counts_the_rest(lone):
    assert sum(s.kind == "pattern" for s in lone.signals) == MAX_EVIDENCE
    (more,) = [s for s in lone.signals if s.kind == "more"]
    assert more.detail.startswith("10 more evidence signals not shown (10 pattern)")
    assert lone.track == "pattern"


def test_the_breakdown_lists_max_evidence_contributions_and_the_count_of_the_rest(lone):
    shown = lone.score_breakdown.split("(evidence ", 1)[1].split(", and ", 1)[0].split(", ")
    assert len(shown) == MAX_EVIDENCE
    assert ", and 10 more" in lone.score_breakdown


def _chain_raw(n: int) -> dict:
    """``main`` passes ``new:p.X`` to ``f0``, and each ``f<i>`` passes its parameter on to ``f<i+1>``."""
    def fn(q, calls):
        return {"q": q, "kind": "method", "public": False, "file": "p/C.java", "calls": calls}

    def call(t, arg):
        return {"status": "proj", "targets": [t], "args": [arg], "line": 1}
    fns = [fn("p.C.main", [call("p.C.f0", "new:p.X")])]
    fns += [fn(f"p.C.f{i}", [call(f"p.C.f{i + 1}", f"param:p.C.f{i}#0")] if i + 1 < n else []) for i in range(n)]
    return {"dxfacts_raw": R.RAW_VERSION, "language": "java", "functions": fns, "classes": [], "starts": []}


def test_resolve_keeps_its_top_level_answers_and_they_match_the_recursion(monkeypatch):
    r = R._Raw(_chain_raw(9), Path("."))
    assert r.resolve("param:p.C.f8#0") == ["?"]                  # eight callers up: past depth 6
    calls = []
    real = R._Raw._resolve
    monkeypatch.setattr(R._Raw, "_resolve", lambda self, *a: calls.append(a) or real(self, *a))
    assert r.resolve("param:p.C.f1#0") == ["new:p.X"]            # two callers up, though f8's walk passed it at depth 7
    n = len(calls)
    assert r.resolve("param:p.C.f1#0") == ["new:p.X"] and len(calls) == n      # kept: no recursion again
    assert R._Raw(_chain_raw(9), Path(".")).resolve("param:p.C.f1#0") == ["new:p.X"]


@pytest.mark.skipif(shutil.which("java") is None or not R.__dict__.get("_Build"), reason="needs java")
def test_inputs_from_raw_builds_the_race_pairing_once(monkeypatch):
    from deixon_engine.index.java import JAR, extract
    if not JAR.exists():
        pytest.skip("needs the Java extractor jar")
    root = REPO / "tests" / "fixtures" / "java" / "deadlock"
    raw = extract(root)
    made = []
    real = R._Build

    class Counted(real):
        def __init__(self, *a, **k):
            made.append(1)
            super().__init__(*a, **k)
    monkeypatch.setattr(R, "_Build", Counted)
    R.inputs_from_raw(raw, root)
    assert len(made) == 1


def _hier_raw() -> dict:
    """A three-deep hierarchy: ``B`` and ``C`` extend ``A``; ``D`` extends ``B``."""
    fns = [{"q": f"p.{c}.m", "kind": "method", "public": False, "file": "p/C.java", "calls": []}
           for c in ("A", "B", "C", "D")]
    classes = [{"name": f"p.{c}", "file": "p/C.java", "bases": bases}
               for c, bases in (("A", []), ("B", ["p.A"]), ("C", ["p.A"]), ("D", ["p.B"]))]

    return {"dxfacts_raw": R.RAW_VERSION, "language": "java", "functions": fns,
            "classes": classes, "starts": []}


def test_subclasses_and_dispatch_keep_their_answers():
    # on a large Java tree closure() spent 45+ minutes re-walking the hierarchy per call site per
    # visit (4049 megamorphic sites); the answers depend on the unchanging facts alone, so they are kept
    r = R._Raw(_hier_raw(), Path("."))
    assert r.subclasses("p.A") == {"p.B", "p.C", "p.D"}
    assert r.subclasses("p.A") is r.subclasses("p.A")
    assert r.dispatch(["p.A.m"]) == ["p.A.m", "p.B.m", "p.C.m", "p.D.m"]
    assert r.dispatch(["p.A.m"]) is r.dispatch(["p.A.m"])


def _fanin_raw(n: int) -> dict:
    """``n`` callers pass the same value to ``target``'s parameter (megamorphic fan-in)."""
    fns = [{"q": "p.C.target", "kind": "method", "public": False, "file": "p/C.java", "calls": []}]
    for i in range(n):
        fns.append({"q": f"p.C.caller{i}", "kind": "method", "public": False, "file": "p/C.java",
                    "calls": [{"status": "proj", "targets": ["p.C.target"], "args": ["new:p.X"],
                               "line": 1, "held": []}]})
    return {"dxfacts_raw": R.RAW_VERSION, "language": "java", "functions": fns,
            "classes": [], "starts": []}


def test_resolve_collapses_duplicate_values_from_megamorphic_fan_in():
    # on a large Java tree one parameter resolved through thousands of call sites repeated the same
    # values millions of times down depth 6, spiking past 4 GB; every consumer reduces answers to a set,
    # so distinct values (first-seen order) decide what anything downstream can see
    r = R._Raw(_fanin_raw(2000), Path("."))
    assert r.resolve("param:p.C.target#0") == ["new:p.X"]


def _chain_fanin_raw(n: int) -> dict:
    """``n`` callers pass ``src``'s parameter on to ``target`` (same argument, thousands of sites)."""
    fns = [{"q": "p.C.target", "kind": "method", "public": False, "file": "p/C.java", "calls": []},
           {"q": "p.C.src", "kind": "method", "public": True, "file": "p/C.java", "calls": []}]
    for i in range(n):
        fns.append({"q": f"p.C.caller{i}", "kind": "method", "public": False, "file": "p/C.java",
                    "calls": [{"status": "proj", "targets": ["p.C.target"], "args": ["param:p.C.src#0"],
                               "line": 1, "held": []}]})
    return {"dxfacts_raw": R.RAW_VERSION, "language": "java", "functions": fns,
            "classes": [], "starts": []}


def test_resolve_visits_each_distinct_argument_once_per_depth(monkeypatch):
    # collapsing values is not enough -- the traversal itself must not walk thousands of sites
    # passing the same argument (identical context per site, so one visit decides the answer)
    r = R._Raw(_chain_fanin_raw(2000), Path("."))
    real = R._Raw._resolve
    seen = []
    monkeypatch.setattr(R._Raw, "_resolve", lambda self, *a: seen.append(a[0]) or real(self, *a))
    assert r.resolve("param:p.C.target#0") == ["?"]
    assert seen.count("param:p.C.src#0") == 1, len(seen)


def _wide_fanin_raw(n: int) -> dict:
    """``n`` callers pass ``n`` distinct values to ``target``'s parameter."""
    fns = [{"q": "p.C.target", "kind": "method", "public": False, "file": "p/C.java", "calls": []}]
    for i in range(n):
        fns.append({"q": f"p.C.caller{i}", "kind": "method", "public": False, "file": "p/C.java",
                    "calls": [{"status": "proj", "targets": ["p.C.target"], "args": [f"new:p.X{i}"],
                               "line": 1, "held": []}]})
    return {"dxfacts_raw": R.RAW_VERSION, "language": "java", "functions": fns,
            "classes": [], "starts": []}


def test_resolve_caps_distinct_values_per_call_and_counts_the_cap():
    # inner calls are path-sensitive (seen), so no exact memoization bounds them; the cap does.
    # Overflow degrades to "?" (unknown): narrowing gives up to full dispatch and ownership to "owned
    # nowhere known" -- the recall-preserving direction -- and the cap is counted, never silent
    r = R._Raw(_wide_fanin_raw(R.MAX_RESOLVE_VALUES + 100), Path("."))
    ans = r.resolve("param:p.C.target#0")
    assert len(ans) == R.MAX_RESOLVE_VALUES + 1 and ans[-1] == "?"
    assert ans[:3] == ["new:p.X0", "new:p.X1", "new:p.X2"]
    assert (r.resolve_caps, r.resolve_calls) == (1, 1)
    assert r.resolve("param:p.C.target#0") == ans and (r.resolve_caps, r.resolve_calls) == (1, 1)


def test_fresh_keeps_its_answers_and_they_match_the_recursion(monkeypatch):
    raw = _chain_raw(9)
    plain = R._Raw(raw, Path("."))
    want = {v: plain._fresh_now(v) for v in ("new:p.X", "param:p.C.f1#0", "param:p.C.f8#0")}
    assert want == {"new:p.X": True, "param:p.C.f1#0": True, "param:p.C.f8#0": False}
    r = R._Raw(raw, Path("."))
    assert {v: r.fresh(v) for v in want} == want
    calls = []
    real = R._Raw._fresh_now
    monkeypatch.setattr(R._Raw, "_fresh_now", lambda self, v: calls.append(v) or real(self, v))
    assert {v: r.fresh(v) for v in want} == want and calls == []

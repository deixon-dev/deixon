"""A race in a project container class also names the container's first callers outside its family, and those
callers join ``functions`` before every snapshot (the 0.8.0 container-callers design): the snapshots move, by an
enumerated amount; the membership and the markers do not.

Fixtures: ``tests/fixtures/java/container`` (``ct.*``, one package), ``container_snapshot`` (``fs.*``, two
packages), ``container_render`` (``fr.*``, a renderer-only reader) and ``container_pattern`` (``fp.*``, a
pattern-track proposal) and ``container_mixed`` (``fm.*``, one group with a pattern member and a race member). The ``MUTATIONS`` rows at the bottom replay the design's bite proof: each patches one
anchor of a symlinked copy of the engine and runs the test it names in a subprocess."""

from __future__ import annotations

import copy
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.survey.slices import propose_slices

JAVA = Path(__file__).parent / "fixtures" / "java"
ROOT = JAVA / "container"
REPO = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
FAMILY = ("ct.Bag.", "ct.Stack.")


def _proposals(inp, root: Path = ROOT) -> list[dict]:
    d = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns, census_risk=inp.census_risk,
                       root=root, history_root=None, limit=None).to_dict()
    return d["scored_proposals"] + d["pattern_proposals"]


def _off(inp):
    """The same tree with no project containers: today's snapshots, the golden's baseline."""
    off = copy.copy(inp.facts)
    off._derived = dict(inp.facts._derived, containers=[])
    return type(inp)(inp.language, inp.index, off, inp.patterns, inp.census_risk)


def _off_on(inp, root: Path) -> tuple[dict, dict]:
    """``({state: proposal} off, {state: proposal} on)``, with the ids asserted equal by name first."""
    before, after = _proposals(_off(inp), root), _proposals(inp, root)
    assert sorted(p["id"] for p in before) == sorted(p["id"] for p in after)
    assert all(p["container_callers"] == {} for p in before)
    by = lambda ps: {".".join(p["state"]) if len(p["state"]) > 1 else p["state"][0]: p for p in ps}
    off, on = by(before), by(after)
    assert len(off) == len(before) and len(on) == len(after)
    assert all(off[k]["id"] == on[k]["id"] for k in on)
    return off, on


def _moved(off: dict, on: dict, k: str) -> set:
    return {f for f in set(off[k]) | set(on[k]) if off[k].get(f) != on[k].get(f)}


_TERM = {t: re.compile(rf"\b{t}=([0-9.]+)") for t in ("E", "B", "H", "P", "r_max")}


def _terms(p: dict) -> dict:
    """``E``, ``B``, ``H``, ``P`` and ``r_max`` of ``score_breakdown``, as numbers. Never its ``r=`` term: at
    ``d4b6623`` the remedy loop rebinds ``r`` before the breakdown is formatted, so that term can print a remedy
    sentence (a separate item), and no golden here compares the breakdown as a whole string."""
    return {t: float(rx.search(p["score_breakdown"]).group(1)) for t, rx in _TERM.items()}


def _shared_fns(p: dict) -> dict:
    return {k["id"]: k["shared"]["functions"] for k in p["discounted_kin"]}


#: the markers' fields: equal off and on, for every proposal of every fixture (the markers keep their input)
MARKER_FIELDS = ("markers", "demotion", "screen_assist")


@pytest.fixture(scope="module")
def inp():
    return java_inputs(ROOT)


@pytest.fixture(scope="module")
def props(inp):
    return {p["state"][0]: p for p in _proposals(inp)}


def test_containers_are_collections_and_their_subclasses(inp):
    assert inp.facts._derived["containers"] == ["ct.Bag", "ct.Stack"]


def test_the_outside_callers_join_the_location(props):
    p = props["ct.Bag.size"]
    assert p["container_callers"] == {"ct.Bag.push": ["ct.Holder.scan", "ct.Holder.stackIt", "ct.Holder.track"],
                                      "ct.Bag.remove": ["ct.Holder.untrack"]}
    assert {"ct.Holder.track", "ct.Holder.untrack", "ct.Holder.scan", "ct.Holder.stackIt"} <= set(p["functions"])


def test_the_family_is_climbed_through_not_reported(props):
    # push is called only by Bag.add, Bag.Cursor.stepIn (a nested class) and, through add, Stack.pushTwice (a
    # subclass): each is climbed through to the first caller outside the family
    callers = {g for v in props["ct.Bag.size"]["container_callers"].values() for g in v}
    assert not any(g.startswith(FAMILY) for g in callers)


def test_a_class_that_is_no_container_keeps_its_location(props):
    p = props["ct.Counter.n"]
    assert p["container_callers"] == {} and p["functions"] == ["ct.Counter.bump"]


def test_container_callers_enumerated_movement_golden(inp):
    """``ct.*``, one package: the callers join before the snapshots, so subsystems, relations and kin catch up,
    diversity discounts ``ct.Holder.tracked`` as kin of the top proposal, and three ranks move. Exact."""
    off, on = _off_on(inp, ROOT)
    # membership: today's values, literal
    callers = {"ct.Bag.push": ["ct.Holder.scan", "ct.Holder.stackIt", "ct.Holder.track"],
               "ct.Bag.remove": ["ct.Holder.untrack"]}
    holders = {"ct.Holder.scan": ["items"], "ct.Holder.stackIt": ["stack"], "ct.Holder.track": ["items"],
               "ct.Holder.untrack": ["items"]}
    fns = ["ct.Bag.push", "ct.Bag.remove", "ct.Holder.scan", "ct.Holder.stackIt", "ct.Holder.track",
           "ct.Holder.untrack"]
    for k in ("ct.Bag.size", "ct.Bag.data"):
        assert on[k]["functions"] == fns and on[k]["container_callers"] == callers
        assert on[k]["container_holders"] == holders
    assert on["ct.Holder.tracked"]["functions"] == ["ct.Holder.track"]
    assert on["ct.Counter.n"]["functions"] == ["ct.Counter.bump"]
    # the allow-lists, as equalities
    snap = {"functions", "container_callers", "container_holders", "code_hash", "subsystems", "relations"}
    ranks = {"rank", "track_rank", "fix_rank", "eval_rank", "disposition"}
    assert _moved(off, on, "ct.Bag.size") == snap | {"discounted_kin"}
    assert _moved(off, on, "ct.Holder.tracked") == ranks | {"score", "diversity", "eligible_why"}
    assert _moved(off, on, "ct.Counter.n") == ranks
    assert _moved(off, on, "ct.Bag.data") == snap | ranks | {"diversity"}
    # exact deltas
    assert [(k, off[k]["rank"], on[k]["rank"]) for k in sorted(on)] == [
        ("ct.Bag.data", 4, 3), ("ct.Bag.size", 1, 1), ("ct.Counter.n", 3, 2), ("ct.Holder.tracked", 2, 4)]
    assert [(k, off[k]["disposition"], on[k]["disposition"]) for k in sorted(on)] == [
        ("ct.Bag.data", "screen", "eval"), ("ct.Bag.size", "fix", "fix"), ("ct.Counter.n", "eval", "fix"),
        ("ct.Holder.tracked", "fix", "screen")]
    assert (off["ct.Holder.tracked"]["score"], on["ct.Holder.tracked"]["score"]) == (5.34, 3.56)
    assert {k: (on[k]["score"], on[k]["score_raw"]) for k in on} == {
        "ct.Bag.size": (7.962, 7.962), "ct.Holder.tracked": (3.56, 5.34), "ct.Counter.n": (5.34, 5.34),
        "ct.Bag.data": (4.748, 7.122)}
    assert all(off[k]["score_raw"] == on[k]["score_raw"] and off[k]["rank_raw"] == on[k]["rank_raw"] for k in on)
    for k in ("ct.Bag.size", "ct.Bag.data"):
        assert (off[k]["subsystems"], on[k]["subsystems"]) == (["ct.Bag"], ["ct.Bag", "ct.Holder"])
        assert on[k]["relations"]["accesses"] == ["ct.Bag.data", "ct.Bag.size", "ct.Holder.items",
                                                  "ct.Holder.stack", "ct.Holder.tracked"]
        assert set(on[k]["relations"]["accesses"]) - set(off[k]["relations"]["accesses"]) == {
            "ct.Holder.items", "ct.Holder.stack", "ct.Holder.tracked"}
        assert off[k]["relations"]["calls"] == []
        assert on[k]["relations"]["calls"] == [
            ["ct.Holder.scan", "ct.Bag.Cursor.stepIn", 20], ["ct.Holder.scan", "ct.Bag.cursor", 20],
            ["ct.Holder.stackIt", "ct.Stack.pushTwice", 24], ["ct.Holder.track", "ct.Bag.add", 11],
            ["ct.Holder.untrack", "ct.Bag.remove", 16]]
    data, tracked = on["ct.Bag.data"]["id"], on["ct.Holder.tracked"]["id"]
    assert _shared_fns(off["ct.Bag.size"]) == {data: ["ct.Bag.push", "ct.Bag.remove"]}
    assert _shared_fns(on["ct.Bag.size"]) == {data: fns, tracked: ["ct.Holder.track"]}
    # the markers do not move; the run actually moved
    assert all(off[k][f] == on[k][f] for k in on for f in MARKER_FIELDS)
    assert any(off[k]["rank"] != on[k]["rank"] for k in on)


def test_t1_a_java_why_names_the_memory_model_not_the_gil(props):
    # Java has no interpreter lock
    for p in props.values():
        assert "GIL" not in p["why"] and "Java memory model" in p["why"]


def test_o1a_each_container_caller_names_its_holder(props):
    # the receiver each caller reaches the container through
    assert props["ct.Bag.size"]["container_holders"] == {"ct.Holder.scan": ["items"], "ct.Holder.stackIt": ["stack"],
                                                         "ct.Holder.track": ["items"], "ct.Holder.untrack": ["items"]}
    assert props["ct.Counter.n"]["container_holders"] == {}


def test_o1a_call_holder_reads_the_receiver_as_written():
    from deixon_engine.survey.slices import call_holder
    assert call_holder("openStatements.add(statement)") == "openStatements"
    assert call_holder("this.items.cursor().stepIn(s)") == "items"
    assert call_holder("push(t)") is None


# ------------------------------------------------------------------ the cross-package fixture (fs.*)

FS = JAVA / "container_snapshot"
FR = JAVA / "container_render"
FP = JAVA / "container_pattern"
FM = JAVA / "container_mixed"


@pytest.fixture(scope="module")
def fs_inp():
    return java_inputs(FS)


@pytest.fixture(scope="module")
def fr_inp():
    return java_inputs(FR)


@pytest.fixture(scope="module")
def fp_inp():
    return java_inputs(FP)


@pytest.fixture(scope="module")
def fm_inp():
    return java_inputs(FM)


def test_cross_package_callers_join_the_snapshots_golden(fs_inp):
    """``fs.*``, two packages: modules, ``needs_composition``, subsystems, relations, the claim ``B`` and the
    census ``P`` catch up with the callers; no rank moves. Exact."""
    off, on = _off_on(fs_inp, FS)
    size, data, n = "fs.store.Bag.size", "fs.store.Bag.data", "fs.app.Counter.n"
    assert set(on) == {size, data, n}
    assert on[size]["functions"] == ["fs.app.Holder.show", "fs.app.Holder.track", "fs.store.Bag.count",
                                     "fs.store.Bag.push"]
    assert on[size]["container_callers"] == {"fs.store.Bag.count": ["fs.app.Holder.show"],
                                             "fs.store.Bag.push": ["fs.app.Holder.track"]}
    assert on[size]["container_holders"] == {"fs.app.Holder.show": ["items"], "fs.app.Holder.track": ["items"]}
    assert on[data]["functions"] == ["fs.app.Holder.track", "fs.store.Bag.push"]
    assert on[data]["container_callers"] == {"fs.store.Bag.push": ["fs.app.Holder.track"]}
    assert on[data]["container_holders"] == {"fs.app.Holder.track": ["items"]}
    assert (on[n]["functions"], on[n]["container_callers"], on[n]["container_holders"]) == (
        ["fs.app.Counter.bump"], {}, {})
    assert not any({"fs.app.Holder.ping", "fs.store.Bag.ready"} & set(p["functions"]) for p in on.values())
    common = {"functions", "container_callers", "container_holders", "code_hash", "modules", "needs_composition",
              "subsystems", "relations", "hints", "signals", "score", "score_raw", "score_breakdown",
              "eligible_why"}
    assert _moved(off, on, size) == common | {"discounted_kin"}
    assert _moved(off, on, data) == common | {"diversity"}
    assert _moved(off, on, n) == set()
    for k in (size, data):
        assert (off[k]["modules"], on[k]["modules"]) == (["fs.store"], ["fs.app", "fs.store"])
        assert (off[k]["needs_composition"], on[k]["needs_composition"]) == (False, True)
        assert (off[k]["subsystems"], on[k]["subsystems"]) == (["fs.store.Bag"], ["fs.app.Holder", "fs.store.Bag"])
        assert set(on[k]["relations"]["accesses"]) - set(off[k]["relations"]["accesses"]) == {"fs.app.Holder.items"}
        assert off[k]["relations"]["calls"] == []
        assert (len(off[k]["hints"]), len(on[k]["hints"])) == (0, 1)
        assert on[k]["hints"][0]["text"] == '@GuardedBy("items") on fs.app.Holder.track'
        assert on[k]["hints"][0]["where"] == "src/main/java/fs/app/Holder.java:10"
        assert (len(off[k]["signals"]), len(on[k]["signals"])) == (4, 5)
        assert [s["effect"] for s in on[k]["signals"] if s["kind"] == "claim"] == ["+0.20"]
        assert [s["effect"] for s in off[k]["signals"] if s["kind"] == "census"] == ["x1.067"]
        assert [s["effect"] for s in on[k]["signals"] if s["kind"] == "census"] == ["x1.200"]
        assert off[k]["rank"] == on[k]["rank"] and off[k]["rank_raw"] == on[k]["rank_raw"]
    assert on[size]["relations"]["calls"] == [["fs.app.Holder.show", "fs.store.Bag.count", 16],
                                              ["fs.app.Holder.track", "fs.store.Bag.add", 12]]
    assert on[data]["relations"]["calls"] == [["fs.app.Holder.track", "fs.store.Bag.add", 12]]
    assert (_terms(off[size]), _terms(on[size])) == (
        {"E": 5.819, "B": 0.0, "H": 1.0, "P": 1.067, "r_max": 6.0},
        {"E": 5.819, "B": 0.2, "H": 1.0, "P": 1.2, "r_max": 6.0})
    assert (_terms(off[data]), _terms(on[data])) == (
        {"E": 3.98, "B": 0.0, "H": 1.0, "P": 1.067, "r_max": 6.0},
        {"E": 3.98, "B": 0.2, "H": 1.0, "P": 1.2, "r_max": 6.0})
    assert (off[size]["score"], on[size]["score"]) == (6.207, 7.223)
    assert (off[data]["score_raw"], on[data]["score_raw"], off[data]["score"], on[data]["score"]) == (
        4.246, 5.016, 2.831, 3.344)
    assert _shared_fns(off[size]) == {on[data]["id"]: ["fs.store.Bag.push"]}
    assert _shared_fns(on[size]) == {on[data]["id"]: ["fs.app.Holder.track", "fs.store.Bag.push"]}
    assert [(k, on[k]["rank"]) for k in sorted(on)] == [(n, 2), (data, 3), (size, 1)]
    assert all(off[k][f] == on[k][f] for k in on for f in MARKER_FIELDS)
    assert all(on[k]["markers"] == [] for k in on)
    assert any(off[k]["needs_composition"] != on[k]["needs_composition"] for k in on)


def test_a_non_container_race_is_byte_identical(fs_inp):
    off, on = _off_on(fs_inp, FS)
    assert off["fs.app.Counter.n"] == on["fs.app.Counter.n"]
    assert on["fs.app.Counter.n"]["container_callers"] == {}


# ------------------------------------------------------------------ the markers keep their input (fr.*)

def test_the_markers_hold_when_callers_join_golden(fr_inp):
    """``fr.*``: ``Bag.size``'s only non-writer reader is ``toString``, so BENIGN-RENDER demotes it x0.3. Its
    outside callers (``track`` through ``add``, ``show`` through ``toString``) join ``functions`` but not the
    markers' input, so the demotion, the score and every rank hold."""
    off, on = _off_on(fr_inp, FR)
    size, data = "fr.store.Bag.size", "fr.store.Bag.data"
    assert set(on) == {size, data}
    assert on[size]["functions"] == ["fr.app.Holder.show", "fr.app.Holder.track", "fr.store.Bag.push",
                                     "fr.store.Bag.toString"]
    assert on[size]["container_callers"] == {"fr.store.Bag.push": ["fr.app.Holder.track"],
                                             "fr.store.Bag.toString": ["fr.app.Holder.show"]}
    assert on[data]["functions"] == ["fr.app.Holder.track", "fr.store.Bag.push"]
    snap = {"functions", "container_callers", "container_holders", "code_hash", "modules", "needs_composition",
            "subsystems", "relations"}
    assert _moved(off, on, size) == snap | {"diversity"}
    assert _moved(off, on, data) == snap | {"discounted_kin"}
    assert (on[size]["markers"], on[size]["demotion"]) == (["BENIGN-RENDER"], "x0.3 (BENIGN-RENDER)")
    assert len(on[size]["screen_assist"]) == 1 and "toString" in on[size]["screen_assist"][0]
    assert all(off[k][f] == on[k][f] for k in on for f in MARKER_FIELDS)
    assert (on[size]["score_raw"], on[size]["score"], on[size]["rank"], on[size]["disposition"]) == (
        2.095, 1.571, 2, "eval")
    assert (on[data]["score"], on[data]["rank"], on[data]["disposition"]) == (4.776, 1, "fix")
    assert all(off[k][f] == on[k][f] for k in on for f in ("score", "score_raw", "rank", "rank_raw", "disposition"))
    for k in (size, data):
        assert (off[k]["modules"], on[k]["modules"]) == (["fr.store"], ["fr.app", "fr.store"])
        assert (off[k]["needs_composition"], on[k]["needs_composition"]) == (False, True)
        assert on[k]["subsystems"] == ["fr.app.Holder", "fr.store.Bag"]
        assert set(on[k]["relations"]["accesses"]) - set(off[k]["relations"]["accesses"]) == {"fr.app.Holder.items"}
        assert _terms(on[k])["P"] == _terms(off[k])["P"] == 1.2
    assert on[size]["relations"]["calls"] == [["fr.app.Holder.show", "fr.store.Bag.toString", 14],
                                              ["fr.app.Holder.track", "fr.store.Bag.add", 10]]
    assert on[data]["relations"]["calls"] == [["fr.app.Holder.track", "fr.store.Bag.add", 10]]


@pytest.mark.parametrize("fixture", ["container", "container_snapshot", "container_render"])
def test_each_proposal_is_marked_with_its_pre_caller_functions(fixture, monkeypatch):
    """The marker-input pin: the ``fns`` each proposal is marked with, keyed by its ``state`` (not by its place in
    ``out``), equals the ``functions`` of the off-run proposal with that ``state``. Keying by state makes it an order
    pin too: a list handed to another group's proposal fails here even when the lengths match."""
    from deixon_engine.survey import markers
    root = JAVA / fixture
    inp = java_inputs(root)
    off = {tuple(p["state"]): p["functions"] for p in _proposals(_off(inp), root)}
    seen: dict = {}
    real = markers.mark

    def recording(p, *a, fns=None, **k):
        seen[tuple(p.state)] = sorted(fns if fns is not None else p.functions)
        return real(p, *a, fns=fns, **k)

    monkeypatch.setattr(markers, "mark", recording)
    on = _proposals(inp, root)
    assert set(seen) == set(off) == {tuple(p["state"]) for p in on}
    assert {k: v for k, v in seen.items() if v != off[k]} == {}
    assert any(set(p["functions"]) - set(off[tuple(p["state"])]) for p in on)   # the callers did join


def test_apply_markers_refuses_a_function_list_of_another_length():
    from types import SimpleNamespace
    from deixon_engine.survey import markers
    ps = [SimpleNamespace(id=f"p{i}", state=[f"m.C.s{i}"], functions=[f"m.C.f{i}"], properties=[], signals=[],
                          score=1.0, score_raw=1.0, writers={}, demotion="", markers=[], screen_assist=[])
          for i in range(2)]
    # a short list and an over-long one are both refused, each by the length check itself: any other exception
    # (a short list's index running out) fails the assertion, not the test's setup
    for fns_of, n in (([["m.C.f0"]], 1), ([["m.C.f0"], ["m.C.f1"], ["m.C.f2"]], 3)):
        with pytest.raises(Exception) as exc:
            markers.apply_markers(ps, SimpleNamespace(functions={}), fns_of=fns_of)
        assert exc.type is ValueError, f"{n} lists for 2 proposals: {exc.type.__name__}, not the refusal"
        assert str(exc.value) == f"apply_markers: {n} function lists for 2 proposals"


def test_apply_markers_hands_each_proposal_its_own_list(monkeypatch):
    from types import SimpleNamespace
    from deixon_engine.survey import markers
    ps = [SimpleNamespace(id=f"p{i}", state=[f"m.C.s{i}"], functions=[f"m.C.f{i}"], properties=[], signals=[],
                          score=1.0, score_raw=1.0, writers={}, demotion="", markers=[], screen_assist=[])
          for i in range(3)]
    got = []
    monkeypatch.setattr(markers, "mark", lambda p, *a, fns=None, **k: (got.append((p.id, fns)), ([], []))[1])
    markers.apply_markers(ps, SimpleNamespace(functions={}), fns_of=[["a"], ["b"], ["c"]])
    assert got == [("p0", ["a"]), ("p1", ["b"]), ("p2", ["c"])]
    got.clear()
    markers.apply_markers(ps, SimpleNamespace(functions={}))
    assert got == [("p0", None), ("p1", None), ("p2", None)]


# ------------------------------------------------------------------ the pattern track gains nothing (fp.*)

def test_a_pattern_proposal_on_a_container_state_gains_nothing(fp_inp):
    off, on = _off_on(fp_inp, FP)
    assert "fp.Bag.size" in on, "the fixture no longer yields the pattern proposal on fp.Bag.size"
    p = on["fp.Bag.size"]
    assert p["track"] == "pattern"
    assert p["container_callers"] == {} and p["functions"] == ["fp.Bag.push"]
    assert p["markers"] == ["SAME-LOCK"] and p["score"] == 1.8
    assert off["fp.Bag.size"] == p


def test_a_mixed_pattern_and_race_group_gains_nothing(fm_inp):
    """One group with a race member and a pattern member on ``fm.Bag.size``: one pattern member is enough to keep
    the callers out (the guard is ``any``, not ``all``), though ``Holder.track`` and ``Holder.clear`` call in."""
    off, on = _off_on(fm_inp, FM)
    assert set(on) == {"fm.Bag.size"}, "the fixture no longer yields the one mixed proposal"
    p = on["fm.Bag.size"]
    assert {"pattern", "race"} <= {s["kind"] for s in p["signals"]}, "the group is no longer mixed"
    assert p["track"] == "pattern"
    assert p["container_callers"] == {} and p["container_holders"] == {}
    assert p["functions"] == ["fm.Bag.push", "fm.Bag.reset"]
    assert off["fm.Bag.size"] == p


# ------------------------------------------------------------------ the climb runs after the reader union

def test_the_climb_starts_from_the_reader_union(fs_inp, monkeypatch):
    """A family function only the reader union brings in (``Bag.ready`` touches no state): only a climb that
    starts after the union finds its outside caller ``Holder.ping``."""
    from deixon_engine.survey import slices
    real = slices._reader_union

    def widened(*a, **k):
        out = real(*a, **k)
        out.setdefault("fs.store.Bag.size", set()).add("fs.store.Bag.ready")
        return out

    monkeypatch.setattr(slices, "_reader_union", widened)
    p = next(p for p in _proposals(fs_inp, FS) if p["state"] == ["fs.store.Bag.size"])
    assert "fs.store.Bag.ready" in p["functions"]
    assert p["container_callers"].get("fs.store.Bag.ready") == ["fs.app.Holder.ping"]
    assert "fs.app.Holder.ping" in p["functions"]


# ------------------------------------------------------------------ the bite proof: mutation rows and replay

_LOOP_GUARD = '        if cc_ctx is not None and not any(m["signal"].kind == "pattern" for m in members):\n'
_RELATED = '                x.related.append({"id": y.id, "how": how})\n'

MUTATIONS = {
    "callers-join-after-the-rank-pass": (
        "survey/slices.py",
        [(_LOOP_GUARD, '        if False:\n'),
         (_RELATED, _RELATED + "    _cx = _container_context(facts)\n"
                    "    for p in (out if _cx is not None else ()):\n"
                    "        if p.track != \"pattern\":\n"
                    "            f, h = _container_callers_for(p.functions, p.state, facts, _cx)\n"
                    "            if f:\n"
                    "                p.container_callers, p.container_holders = f, h\n"
                    "                p.functions = sorted(set(p.functions) | {g for v in f.values() for g in v})\n")],
        "test_cross_package_callers_join_the_snapshots_golden"),
    "callers-join-after-the-rank-pass-ct": (
        "survey/slices.py",
        [(_LOOP_GUARD, '        if False:\n'),
         (_RELATED, _RELATED + "    _cx = _container_context(facts)\n"
                    "    for p in (out if _cx is not None else ()):\n"
                    "        if p.track != \"pattern\":\n"
                    "            f, h = _container_callers_for(p.functions, p.state, facts, _cx)\n"
                    "            if f:\n"
                    "                p.container_callers, p.container_holders = f, h\n"
                    "                p.functions = sorted(set(p.functions) | {g for v in f.values() for g in v})\n")],
        "test_container_callers_enumerated_movement_golden"),
    "pattern-guard-dropped": (
        "survey/slices.py",
        [(_LOOP_GUARD, '        if cc_ctx is not None:\n')],
        "test_a_pattern_proposal_on_a_container_state_gains_nothing"),
    "pattern-guard-any-to-all": (
        "survey/slices.py",
        [(_LOOP_GUARD, _LOOP_GUARD.replace("not any(", "not all("))],
        "test_a_mixed_pattern_and_race_group_gains_nothing"),
    "markers-read-the-widened-functions": (
        "survey/slices.py",
        [("    apply_markers(out, facts, fns_of=marker_fns)\n", "    apply_markers(out, facts)\n")],
        "test_the_markers_hold_when_callers_join_golden"),
    "markers-read-the-widened-functions-pin": (
        "survey/slices.py",
        [("    apply_markers(out, facts, fns_of=marker_fns)\n", "    apply_markers(out, facts)\n")],
        "test_each_proposal_is_marked_with_its_pre_caller_functions and container_render"),
    "marker-lists-out-of-order": (
        "survey/slices.py",
        [("    apply_markers(out, facts, fns_of=marker_fns)\n",
          "    apply_markers(out, facts, fns_of=marker_fns[1:] + marker_fns[:1])\n")],
        "test_each_proposal_is_marked_with_its_pre_caller_functions and container_render"),
    "climb-before-the-reader-union": (
        "survey/slices.py",
        [("            cc_found, cc_holders = _container_callers_for(funcs, states, facts, cc_ctx)\n",
          "            cc_found, cc_holders = _container_callers_for(\n"
          "                sorted(set().union(*(m[\"functions\"] for m in members))), states, facts, cc_ctx)\n")],
        "test_the_climb_starts_from_the_reader_union"),
    "length-refusal-dropped": (
        "survey/markers.py",
        [('        raise ValueError(f"apply_markers: {len(fns_of)} function lists for {len(out)} proposals")\n',
          "        pass\n")],
        "test_apply_markers_refuses_a_function_list_of_another_length"),
    "length-refusal-short-only": (
        "survey/markers.py",
        [("    if fns_of is not None and len(fns_of) != len(out):\n",
          "    if fns_of is not None and len(fns_of) < len(out):\n")],
        "test_apply_markers_refuses_a_function_list_of_another_length"),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"callers-join-after-the-rank-pass", "callers-join-after-the-rank-pass-ct",
                              "pattern-guard-dropped", "markers-read-the-widened-functions",
                              "markers-read-the-widened-functions-pin", "marker-lists-out-of-order",
                              "climb-before-the-reader-union", "length-refusal-dropped",
                              "pattern-guard-any-to-all", "length-refusal-short-only"}
    for name, (rel, edits, selection) in MUTATIONS.items():
        text = (REPO / "src" / "deixon_engine" / rel).read_text()
        for old, new in edits:
            assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
            assert new != old, name
        assert callable(globals().get(selection.split()[0])), (name, selection)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file, which is a real patched copy."""
    if rel in patches:
        text = src.read_text()
        for old, new in patches[rel]:
            assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times"
            text = text.replace(old, new, 1)
        dst.write_text(text)
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    _link(REPO / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(selection: str, mutant: Path) -> subprocess.CompletedProcess:
    """Named test(s) of this file, in a subprocess importing the engine from ``mutant`` and never the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=REPO, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", selection, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-p", "no:randomly", "-q", "--no-header"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def test_mutations_replay(tmp_path):
    """Every row fails the test it names; an unpatched copy passes every named test."""
    survived = []
    for name, (rel, edits, selection) in MUTATIONS.items():
        result = _pytest(selection, _mutant(tmp_path / name, {rel: edits}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {selection}: {_summary(out)}")
        if result.returncode == 0 or " failed" not in out:
            survived.append(f"{name}: {selection} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(f"({row[2]})" for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived


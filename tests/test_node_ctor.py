"""Constructor/prototype-`this` as shared state (callback-era factories)."""

from __future__ import annotations

from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "ctor"


@pytest.fixture()
def raw():
    from deixon_engine.index.node import extract
    return extract(str(FIX))


def _fn(raw, q):
    return next(f for f in raw["functions"] if f["q"] == q)


def _accs(raw, q):
    f = _fn(raw, q)
    return [(a["state"], a["rw"], a["line"]) for a in f["accesses"]]


def _full_accs(raw, q):
    return _fn(raw, q)["accesses"]


def test_prototype_linkage_renames_and_classes(raw):
    for m in ("acquire", "release", "watch", "restock"):
        f = _fn(raw, f"proto.Pool.{m}")
        assert f["class"] == "proto.Pool"
        assert f["kind"] == "method"
    assert not any(f["q"].startswith("proto.$init.") and f["q"] != "proto.$init.version"
                   for f in raw["functions"])
    ctor = _fn(raw, "proto.Pool")
    assert ctor["class"] == "proto.Pool"


def test_prototype_this_emits_with_construction(raw):
    writes = [a for a in _full_accs(raw, "proto.Pool") if a["rw"] == "write"]
    by_state = {(a["state"], a["line"]): a["construction"] for a in writes}
    assert by_state[("proto.Pool.limit", 5)] is True
    assert by_state[("proto.Pool.free", 6)] is True
    accs = _accs(raw, "proto.Pool.acquire")
    assert ("proto.Pool.free", "read", 10) in accs
    assert ("proto.Pool.free", "write", 10) in accs
    assert _fn(raw, "proto.Pool.acquire")["awaits"] == [9]
    assert _fn(raw, "proto.Pool.release")["awaits"] == [13]
    cb = next(f["q"] for f in raw["functions"] if f["q"].startswith("proto.Pool.watch$"))
    assert ("proto.Pool.free", "read", 18) in _accs(raw, cb)
    assert ("proto.Pool.free", "write", 25) in _accs(raw, "proto.Pool.restock")


def test_new_resolves_to_ctor(raw):
    inits = _fn(raw, "proto.$init")["calls"]
    news = [c for c in inits if c["targets"] == ["proto.Pool"]]
    assert news and all(c["status"] == "proj" for c in news)
    guard = [c for c in _fn(raw, "proto.Pool")["calls"] if c["targets"] == ["proto.Pool"]]
    assert guard and all(c["status"] == "proj" for c in guard)


def test_prototype_object_links(raw):
    f = _fn(raw, "protoobj.Cache.get")
    assert f["class"] == "protoobj.Cache"
    assert ("protoobj.Cache.map", "read", 8) in _accs(raw, "protoobj.Cache.get")
    assert ("protoobj.Cache.map", "write", 12) in _accs(raw, "protoobj.Cache.set")
    assert ("protoobj.Cache.map", "write", 16) in _accs(raw, "protoobj.Cache.clear")


def test_singleton_literal_unifies_with_member_rule(raw):
    f = _fn(raw, "single.stats.bump")
    assert f["class"] == "single.stats"
    assert ("single.stats.count", "write", 5) in _accs(raw, "single.stats.bump")
    assert ("single.stats.count", "read", 8) in _accs(raw, "single.stats.read")
    assert ("single.stats.count", "write", 13) in _accs(raw, "single.reset")


def test_factory_literal_links(raw):
    f = _fn(raw, "factory.createCounter.counter.inc")
    assert f["class"] == "factory.createCounter.counter"
    assert ("factory.createCounter.counter.n", "write", 6) in _accs(raw, f["q"])
    assert ("factory.createCounter.counter.n", "write", 10) in _accs(
        raw, "factory.createCounter.counter.dec")


def test_cross_file_new_marks_ctor(raw):
    assert _fn(raw, "lonely.Lonely")["class"] == "lonely.Lonely"
    assert ("lonely.Lonely.v", "write", 2) in _accs(raw, "lonely.Lonely")
    calls = _fn(raw, "user.make")["calls"]
    assert any(c["targets"] == ["lonely.Lonely"] and c["status"] == "proj" for c in calls)


def test_object_method_assigns_link(raw):
    f = _fn(raw, "box.ns.utils.helper")
    assert f["class"] == "box.ns.utils"
    assert ("box.ns.utils.tag", "write", 5) in _accs(raw, f["q"])
    assert ("box.ns.utils.tag", "read", 8) in _accs(raw, "box.ns.utils.read")
    assert ("box.ns.utils.tag", "write", 12) in _accs(raw, "box.ns.utils.clear")


def test_statics_on_ctors_stay_silent(raw):
    # A static's `this` is the ctor itself, not an instance: linking it would conflate.
    states = {a["state"] for f in raw["functions"] for a in f["accesses"]}
    assert "proto.Pool.tag" not in states
    assert _fn(raw, "proto.$init.version")["class"] == ""


def test_plain_and_namespace_this_stay_silent(raw):
    states = {a["state"] for f in raw["functions"] if f["q"].startswith("negative.")
              for a in f["accesses"]}
    assert not any(s.endswith((".value", ".x")) for s in states)
    assert _fn(raw, "negative.$init.m")["class"] == ""


def test_ctor_pairs_form_candidates(tmp_path, monkeypatch):
    import shutil
    from deixon_engine.index.node import node_inputs
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "ctor"
    shutil.copytree(FIX, root)
    facts = node_inputs(str(root)).facts
    states = {c.state for c in facts.candidates}
    assert "proto.Pool.free" in states
    assert "protoobj.Cache.map" in states
    assert "single.stats.count" in states
    assert "factory.createCounter.counter.n" in states
    assert "box.ns.utils.tag" in states
    assert "proto.Pool.limit" not in states
    assert "lonely.Lonely.v" not in states

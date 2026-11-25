"""Pair demonstration: reverse-edge helper + marker assist. Synthetic only."""

from types import SimpleNamespace

from deixon_engine.facts.java_patterns import _rev_status
from deixon_engine.survey.markers import mark


def test_rev_hit_returns_site():
    es = {("B", "A"): [("mod.F", 12, "takes A")]}
    assert _rev_status(es, "A", "B") == ("mod.F", 12)


def test_rev_miss_returns_none():
    assert _rev_status({("A", "B"): [("mod.F", 12, "x")]}, "A", "B") == (None, None)
    assert _rev_status({}, "A", "B") == (None, None)


def test_rev_transitive_site_never_demonstrates_a3():
    es = {("B", "A"): [("mod.F", 12, "calls mod.G, which takes A")]}
    assert _rev_status(es, "A", "B") == (None, None)


def test_rev_direct_beats_transitive_a3():
    es = {("B", "A"): [("mod.F", 12, "calls mod.G, which takes A"),
                       ("mod.H", 20, "takes A")]}
    assert _rev_status(es, "A", "B") == ("mod.H", 20)


def _p(**kw):
    d = dict(properties=["deadlock freedom"], state=[], functions=[], writers={},
             contexts=[], cycle_pairs=[])
    d.update(kw)
    return SimpleNamespace(**d)


def test_assist_lists_status():
    p = _p(cycle_pairs=[("L.A", "L.B", "m.F", 10), ("L.B", "L.A", None, None)])
    _, a = mark(p, {}, {})
    cw = [x for x in a if "reverse edge" in x]
    assert len(cw) == 1 and "1 of 2" in cw[0] and "F:10" in cw[0]


def test_zero_demonstrated():
    p = _p(cycle_pairs=[("L.A", "L.B", None, None)])
    _, a = mark(p, {}, {})
    cw = [x for x in a if "reverse edge" in x]
    assert len(cw) == 1 and "0 of 1" in cw[0]


def test_silent_without_pairs():
    _, a = mark(_p(), {}, {})
    assert not [x for x in a if "reverse edge" in x]


def test_silent_without_deadlock():
    p = _p(properties=["lost update"],
           cycle_pairs=[("L.A", "L.B", "m.F", 10)])
    _, a = mark(p, {}, {})
    assert not [x for x in a if "reverse edge" in x]

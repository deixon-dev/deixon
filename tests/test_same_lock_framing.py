"""Same-lock framing: demote race framings, annotate deadlock ones."""

from types import SimpleNamespace

from deixon_engine.survey.markers import mark


def _p(**kw):
    d = dict(properties=["lost update"], state=["fx.C.x"], functions=["fx.C.a", "fx.C.b"],
             writers={"fx.C.x": ["fx.C.a"]}, contexts=[], cycle_pairs=[])
    d.update(kw)
    return SimpleNamespace(**d)


def _fns(*specs):
    out = {}
    for q, locks in specs:
        out[q] = {"entry_locks": [],
                  "accesses": [{"state": "fx.C.x", "rw": "write", "locks": list(locks),
                                "locks_with_entry": list(locks)}],
                  "calls": []}
    return out


def test_same_lock_race_demotes():
    fns = _fns(("fx.C.a", ["fx.C.L"]), ("fx.C.b", ["fx.C.L"]))
    m, a = mark(_p(), fns, {})
    assert "SAME-LOCK" in m and any("fx.C.L" in x or "L" in x for x in a)


def test_different_locks_silent():
    fns = _fns(("fx.C.a", ["fx.C.L1"]), ("fx.C.b", ["fx.C.L2"]))
    m, _ = mark(_p(), fns, {})
    assert "SAME-LOCK" not in m


def test_one_unlocked_access_silent():
    fns = _fns(("fx.C.a", ["fx.C.L"]), ("fx.C.b", []))
    m, _ = mark(_p(), fns, {})
    assert "SAME-LOCK" not in m


def test_unknown_fn_silent():
    fns = _fns(("fx.C.a", ["fx.C.L"]))
    m, _ = mark(_p(), fns, {})
    assert "SAME-LOCK" not in m


def test_no_state_access_silent():
    fns = {"fx.C.a": {"entry_locks": [], "accesses": [
        {"state": "fx.C.x", "rw": "write", "locks": ["fx.C.L"], "locks_with_entry": ["fx.C.L"]}],
        "calls": []},
        "fx.C.b": {"entry_locks": [], "accesses": [
            {"state": "fx.C.y", "rw": "read", "locks": ["fx.C.L"], "locks_with_entry": ["fx.C.L"]}],
            "calls": []}}
    m, _ = mark(_p(), fns, {})
    assert "SAME-LOCK" not in m


def test_deadlock_annotates_without_demoting():
    p = _p(properties=["deadlock freedom"])
    fns = _fns(("fx.C.a", ["fx.C.L"]), ("fx.C.b", ["fx.C.L"]))
    m, a = mark(p, fns, {})
    assert "SHARED-LOCK" in m and "SAME-LOCK" not in m
    assert any("interleaving" in x for x in a)

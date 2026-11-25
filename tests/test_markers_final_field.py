"""Final-field marker: demote iff every state is a final field with reference-only traffic."""

from types import SimpleNamespace

from deixon_engine.survey.markers import build_field_finality, mark


def _p(**kw):
    d = dict(properties=["lost update"], state=["fx.C.x"], functions=["fx.C.a", "fx.C.b"],
             writers={"fx.C.x": ["fx.C.a"]}, contexts=[], cycle_pairs=[])
    d.update(kw)
    return SimpleNamespace(**d)


def _acc(state="fx.C.x", rw="read", final=True, via="attribute"):
    return {"state": state, "rw": rw, "locks": [], "locks_with_entry": [], "final": final, "via": via}


def _fns(*acc_lists):
    return {q: {"entry_locks": [], "accesses": acc, "calls": []}
            for q, acc in zip(("fx.C.a", "fx.C.b", "fx.C.c"), acc_lists)}


def test_final_reference_only_demotes():
    fns = _fns([_acc(rw="write")], [_acc(rw="read")])
    ff = build_field_finality(fns)
    m, a = mark(_p(), fns, {}, field_final=ff)
    assert "FINAL-FIELD" in m and any("final" in x for x in a)


def test_non_final_access_silent():
    fns = _fns([_acc(rw="write")], [_acc(rw="read", final=False)])
    m, _ = mark(_p(), fns, {}, field_final=build_field_finality(fns))
    assert "FINAL-FIELD" not in m


def test_item_access_silent():
    fns = _fns([_acc(rw="write")], [_acc(rw="read", via="item")])
    m, _ = mark(_p(), fns, {}, field_final=build_field_finality(fns))
    assert "FINAL-FIELD" not in m


def test_iter_access_silent():
    fns = _fns([_acc(rw="write")], [_acc(rw="read", via="iter")])
    m, _ = mark(_p(), fns, {}, field_final=build_field_finality(fns))
    assert "FINAL-FIELD" not in m


def test_item_write_silent_frozen_shape():
    # eab88e8fbf: final field, but an element write in start() - lifecycle dud, not finality.
    fns = _fns([_acc(rw="write")], [_acc(rw="read"), _acc(rw="write", final=False, via="item")])
    m, _ = mark(_p(), fns, {}, field_final=build_field_finality(fns))
    assert "FINAL-FIELD" not in m


def test_construction_via_allowed():
    # Pre-freeze traffic (incl. element writes in the ctor) is benign: the freeze covers ctor-end state.
    fns = _fns([dict(_acc(rw="write"), via="construction")], [_acc(rw="read")])
    m, _ = mark(_p(), fns, {}, field_final=build_field_finality(fns))
    assert "FINAL-FIELD" in m


def test_unknown_state_silent():
    fns = _fns([_acc(rw="write")], [_acc(rw="read")])
    m, _ = mark(_p(state=["fx.C.y"]), fns, {}, field_final=build_field_finality(fns))
    assert "FINAL-FIELD" not in m


def test_deadlock_framing_silent():
    # finality says nothing about lock order; deadlock vehicles are never demoted.
    fns = _fns([_acc(rw="write")], [_acc(rw="read")])
    m, _ = mark(_p(properties=["deadlock freedom"]), fns, {},
                field_final=build_field_finality(fns))
    assert "FINAL-FIELD" not in m


def test_no_param_silent():
    m, _ = mark(_p(), _fns([_acc()], [_acc()]), {})
    assert "FINAL-FIELD" not in m


def test_builder_tolerates_missing_keys():
    fns = {"fx.C.a": {"accesses": [{"state": "fx.C.x", "rw": "read"}]}, "fx.C.b": {}}
    assert build_field_finality(fns) == {"fx.C.x": False}
    assert build_field_finality({}) == {}

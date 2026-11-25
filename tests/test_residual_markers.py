"""Residual markers (survey/markers.py): benign-render, wide-pattern
challenge (5-9 fns), foreign-scope; the voided slot-contained-writers rule pin. Synthetic facts."""

from types import SimpleNamespace

from deixon_engine.survey.markers import apply_markers, caller_map, mark


def _p(**kw):
    d = dict(properties=[], state=[], functions=[], writers={}, contexts=["caller"],
             markers=[], screen_assist=[], demotion="", score=4.0)
    d.update(kw)
    return SimpleNamespace(**d)


def _calls(**targets):
    return {q: {"calls": [{"targets": t} for t in ts]} for q, ts in targets.items()}


def test_tostring_reader_marks_and_demotes():
    p = _p(state=["fx.F.result"], functions=["fx.F.setValue", "fx.F.toString"],
           writers={"fx.F.result": ["fx.F.setValue"]})
    fns = _calls(**{"fx.F.setValue": [], "fx.F.toString": [],
                    "fx.F.run": ["fx.F.setValue"]})
    m, a = mark(p, fns, caller_map(fns))
    assert m == ["BENIGN-RENDER"] and a
    apply_markers([p], SimpleNamespace(functions=fns))
    assert p.score == 1.2 and p.demotion.startswith("x0.3")


def test_getter_reader_silent():
    p = _p(state=["fx.F.result"], functions=["fx.F.setValue", "fx.F.getResult"],
           writers={"fx.F.result": ["fx.F.setValue"]})
    fns = _calls(**{"fx.F.setValue": [], "fx.F.getResult": []})
    m, _ = mark(p, fns, caller_map(fns))
    assert "BENIGN-RENDER" not in m


def test_no_writer_silent():
    p = _p(state=["fx.F.result"], functions=["fx.F.toString"], writers={})
    fns = _calls(**{"fx.F.toString": []})
    m, _ = mark(p, fns, caller_map(fns))
    assert "BENIGN-RENDER" not in m


def test_mutating_tostring_silent():
    p = _p(state=["fx.F.cache"], functions=["fx.F.toString"],
           writers={"fx.F.cache": ["fx.F.toString"]})
    fns = _calls(**{"fx.F.toString": []})
    m, _ = mark(p, fns, caller_map(fns))
    assert "BENIGN-RENDER" not in m


def test_deadlock_5fns_marks_without_demoting():
    fns5 = [f"fx.C.m{i}" for i in range(5)]
    p = _p(properties=["deadlock freedom"], state=["fx.C.lock"],
           functions=fns5, writers={"fx.C.lock": fns5[:1]})
    fns = _calls(**{q: [] for q in fns5})
    m, a = mark(p, fns, caller_map(fns))
    assert "OVER-MERGED" in m and any("challenge" in x for x in a)
    apply_markers([p], SimpleNamespace(functions=fns))
    assert p.score == 4.0 and p.demotion == ""


def test_deadlock_4fns_unmarked():
    fns4 = [f"fx.C.m{i}" for i in range(4)]
    p = _p(properties=["deadlock freedom"], state=["fx.C.lock"],
           functions=fns4, writers={"fx.C.lock": fns4[:1]})
    fns = _calls(**{q: [] for q in fns4})
    m, _ = mark(p, fns, caller_map(fns))
    assert "OVER-MERGED" not in m


def test_foreign_state_marks_and_demotes():
    p = _p(state=["org.vendor.lib.Native.flag"], functions=["org.vendor.lib.Native.initialize"],
           writers={"org.vendor.lib.Native.flag": ["org.vendor.lib.Native.initialize"]})
    fns = _calls(**{"org.vendor.lib.Native.initialize": []})
    m, a = mark(p, fns, caller_map(fns), modal="org.project.core")
    assert m == ["FOREIGN-SCOPE"] and a
    out = [_p(state=["org.project.core.cfg.A.x"], functions=["org.project.core.cfg.A.m"]),
           _p(state=["org.project.core.cfg.B.y"], functions=["org.project.core.cfg.B.n"]),
           p]
    apply_markers(out, SimpleNamespace(functions=fns))
    assert p.score == 2.0 and p.demotion.startswith("x0.5")


def test_project_state_silent():
    p = _p(state=["org.project.core.cfg.A.x"], functions=["org.project.core.cfg.A.m"],
           writers={"org.project.core.cfg.A.x": ["org.project.core.cfg.A.m"]})
    fns = _calls(**{"org.project.core.cfg.A.m": []})
    m, _ = mark(p, fns, caller_map(fns), modal="org.project.core")
    assert "FOREIGN-SCOPE" not in m


def test_no_modal_silent():
    p = _p(state=["org.vendor.lib.Native.flag"], functions=["org.vendor.lib.Native.initialize"],
           writers={"org.vendor.lib.Native.flag": ["org.vendor.lib.Native.initialize"]})
    fns = _calls(**{"org.vendor.lib.Native.initialize": []})
    m, _ = mark(p, fns, caller_map(fns))
    assert "FOREIGN-SCOPE" not in m


def test_shallow_state_silent():
    p = _p(state=["svc.box.Tally.flag"], functions=["svc.box.Tally.toggle"],
           writers={"svc.box.Tally.flag": ["svc.box.Tally.toggle"]})
    fns = _calls(**{"svc.box.Tally.toggle": []})
    m, _ = mark(p, fns, caller_map(fns), modal="svc.box.Box")
    assert "FOREIGN-SCOPE" not in m


def test_monitor_only_state_silent():
    p = _p(state=["monitor:org.project.core.A"], functions=["org.project.core.A.m"],
           writers={})
    fns = _calls(**{"org.project.core.cfg.A.m": []})
    m, _ = mark(p, fns, caller_map(fns), modal="org.project.core")
    assert "FOREIGN-SCOPE" not in m


def test_voided_open_path_writer_unmarked():
    p = _p(properties=["mutual exclusion", "lost update"],
           state=["fx.Channel.out"],
           functions=["fx.Channel.closePath", "fx.Channel.prepareCommand"],
           writers={"fx.Channel.out": ["fx.Channel.prepareCommand"]})
    fns = _calls(**{"fx.Channel.prepareCommand": [], "fx.Channel.closePath": [],
                    "fx.Channel.runPath": ["fx.Channel.prepareCommand"]})
    m, _ = mark(p, fns, caller_map(fns))
    assert m == []

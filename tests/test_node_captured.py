"""Closure-captured locals across deferral edges are shared state (timer/.then callbacks)."""

from __future__ import annotations

from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "captured"


@pytest.fixture()
def raw():
    from deixon_engine.index.node import extract
    return extract(str(FIX))


def _accs(raw, q):
    f = next(f for f in raw["functions"] if f["q"] == q)
    return [(a["state"], a["rw"], a["line"]) for a in f["accesses"]]


def test_timer_capture_emits_shared_state(raw):
    accs = _accs(raw, "timers.scheduleJob")
    assert ("timers.scheduleJob.pending", "write", 10) in accs
    cb = next(f["q"] for f in raw["functions"] if f["q"].startswith("timers.scheduleJob$"))
    assert ("timers.scheduleJob.pending", "read", 5) in _accs(raw, cb)


def test_then_capture_emits_shared_state(raw):
    accs = _accs(raw, "chains.process")
    assert ("chains.process.token", "write", 7) in accs
    cb = next(f["q"] for f in raw["functions"] if f["q"].startswith("chains.process$"))
    assert ("chains.process.token", "read", 4) in _accs(raw, cb)


def test_sync_capture_emits_but_never_pairs(raw):
    # the sync shape is deterministic — emission stays (visibility), pairing must not fire.
    assert ("sync.runSync.ready", "write", 8) in _accs(raw, "sync.runSync")
    cb = next(f["q"] for f in raw["functions"] if f["q"].startswith("sync.runSync$"))
    assert ("sync.runSync.ready", "read", 4) in _accs(raw, cb)


def test_sync_closures_emit_no_captured_state(raw):
    states = {a["state"] for f in raw["functions"] for a in f["accesses"]}
    assert not any(s.endswith((".sum", ".t")) for s in states)


def test_parenless_arrow_params_bind(raw):
    # `x => …` carries its parameter as a direct child (no formal_parameters node).
    cb = next(f for f in raw["functions"] if f["q"].startswith("chains.process$"))
    assert cb["params"] == ["result"]
    states = {a["state"] for f in raw["functions"] for a in f["accesses"]}
    assert "chains.result" not in states


def test_shadowed_outer_local_never_captures(raw):
    # the inner reads see the arrow's own `status` param,
    # so the outer binding is never captured and emits nothing at all.
    states = {a["state"] for f in raw["functions"] for a in f["accesses"]}
    assert "shadowarrow.check.status" not in states


def test_module_scope_never_binds_closure(raw):
    # module lets are the module rule's — no `$init` second name, even with an edge.
    states = {a["state"] for f in raw["functions"] for a in f["accesses"]}
    assert "negative.$init.TAG" not in states


def test_param_capture_emits_and_pairs(raw):
    accs = _accs(raw, "params.rotate")
    assert ("params.rotate.item", "write", 6) in accs
    cb = next(f["q"] for f in raw["functions"] if f["q"].startswith("params.rotate$"))
    assert ("params.rotate.item", "read", 3) in _accs(raw, cb)


def test_captured_pairs_form_candidates(tmp_path, monkeypatch):
    import shutil
    from deixon_engine.index.node import node_inputs
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / "captured"
    shutil.copytree(FIX, root)
    facts = node_inputs(str(root)).facts
    states = {c.state for c in facts.candidates}
    assert "timers.scheduleJob.pending" in states
    assert "chains.process.token" in states
    assert "params.rotate.item" in states
    assert "sync.runSync.ready" not in states
    assert "sync.runEarly.armed" not in states
    # awaits on both sides must still not pair: the await gate is positional, and caller
    # pairs need two writer functions (closure states have exactly one: the binder).
    assert "sync.runAwaited.flag" not in states

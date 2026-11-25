"""Propose on Node drops $init-only candidates and frames loop re-entrancy (synthetic facts)."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.index.concurrency import Access, Candidate, ConcurrencyFacts, Context
from deixon_engine.index.node import node_inputs
from deixon_engine.survey.slices import propose_slices

FIX = Path(__file__).parent / "fixtures" / "node" / "async"


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")


def _acc(fn, rw, line, ctx="caller"):
    return Access("store.pending", rw, fn, "store.js", line, [], "attribute", context=ctx, path=[])


def _cand(state, pairs, kind="caller-read-then-write", caller_pairs=None):
    return Candidate(state=state, kind=kind, contexts=["caller"], pairs=pairs,
                     accesses=[a for p in pairs for a in p], common_lockset=[], windows=[], gil="reachable",
                     gil_note="", depends_on_sharing=False, caller_caller=bool(caller_pairs),
                     caller_pairs=caller_pairs or [], caller_gil="reachable" if caller_pairs else "")


def _facts(*cands):
    ctx = Context("caller", "caller", "threads", ["store.fetchIt"], [])
    return ConcurrencyFacts(str(FIX), None, "node", "none: node (no interpreter lock)", [ctx], list(cands),
                            [], {"resolved": 0}, 0, 0.0, [], runtime="node", functions={})


def test_init_only_candidates_never_propose():
    ix = node_inputs(FIX).index
    only = _cand("store.pending", [[_acc("store.$init", "read", 2), _acc("store.$init", "write", 3)]])
    res = propose_slices(ix, root=FIX, facts=_facts(only), history_root=None).to_dict()
    assert res.get("scored_proposals", res.get("proposals", [])) == []


def test_init_functions_drop_from_mixed_proposals():
    ix = node_inputs(FIX).index
    mixed = _cand("store.pending", [[_acc("store.$init", "read", 2), _acc("store.fetchIt", "write", 7)]])
    res = propose_slices(ix, root=FIX, facts=_facts(mixed), history_root=None).to_dict()
    ps = res.get("scored_proposals", res.get("proposals", []))
    assert ps and all("store.$init" not in (p.get("functions") or []) for p in ps)
    assert any("store.fetchIt" in (p.get("functions") or []) for p in ps)


def test_caller_detail_names_loop_reentrancy():
    ix = node_inputs(FIX).index
    cps = [[_acc("store.fetchIt", "read", 5), _acc("store.fetchIt", "write", 7)]]
    main = [[_acc("store.fetchIt", "read", 5), _acc("store.fetchIt", "write", 7)]]
    c = _cand("store.pending", main, kind="cross-context", caller_pairs=cps)
    c.contexts = ["caller", "thread:m.$init"]
    res = propose_slices(ix, root=FIX, facts=_facts(c), history_root=None).to_dict()
    blob = __import__("json").dumps(res.get("scored_proposals", res.get("proposals", [])))
    assert "re-enters through awaits" in blob
    assert "two user threads in the caller context" not in blob


def test_caller_pair_why_uses_node_framing_not_gil():
    # Node caller-caller pairs rendered CPython/GIL text.
    ix = node_inputs(FIX).index
    pairs = [[_acc("store.fetchIt", "read", 5), _acc("store.fetchIt", "write", 7)]]
    c = _cand("store.pending", pairs, kind="caller-caller", caller_pairs=pairs)
    res = propose_slices(ix, root=FIX, facts=_facts(c), history_root=None).to_dict()
    why = res.get("scored_proposals", res.get("proposals", []))[0]["why"]
    assert "CPython" not in why and "GIL" not in why
    assert "separate heaps" in why and "event loop" in why

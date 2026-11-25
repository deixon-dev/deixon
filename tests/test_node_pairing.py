"""Heap-aware Node pairing on synthetic raw docs (SAB/wd-only across contexts, await-gated loops)."""

from __future__ import annotations

from deixon_engine.facts.raw import inputs_from_raw

SAB = "m.sab.9"


def _acc(state, rw, line, via="attribute"):
    return {"state": state, "rw": rw, "line": line, "locks": [], "locks_with_entry": [], "held": [],
            "via": via, "recv": "?", "construction": False, "final": False, "static": False, "sync": False,
            "value": "?", "volatile": False}


def _fn(q, start, end, accesses, public=True, awaits=(), kind="method"):
    return {"q": q, "file": "m.js", "module": "m", "start": start, "end": end, "kind": kind, "class": "",
            "public": public, "static": False, "abstract": False, "params": [], "recv": "", "async": True,
            "generator": False, "awaits": list(awaits), "digest": "d" * 16, "calls": [], "accesses": accesses,
            "acquires": [], "synchronized": False, "anon_type": None, "returns_new": False,
            "returns_new_classes": [], "returns_self": False, "publishes_self": False, "throws": False,
            "throw_lines": [], "tries": [], "switch_points": [], "handoffs": [], "blocking": [],
            "blocks_via": [], "entry_locks": []}


def _raw():
    return {"dxfacts_raw": 2, "language": "node", "files": [{"path": "m.js", "package": "", "error": None}],
            "functions": [
                _fn("m.main", 1, 10, [_acc("m.count", "read", 3), _acc("m.count", "write", 7)],
                    awaits=[5]),
                _fn("m.other", 11, 14, [_acc("m.count", "write", 12)]),
                _fn("m.second", 15, 19, [_acc("m.count", "read", 16), _acc("m.count", "write", 18)],
                    awaits=[17]),
                _fn("m.touch", 19, 22, [_acc(SAB, "read", 20, via="item"),
                                        _acc("wd:buf", "read", 21, via="item")]),
                _fn("m.wmain", 23, 28, [_acc(SAB, "write", 24, via="item"),
                                        _acc("wd:buf", "write", 25, via="item"),
                                        _acc("m.flag", "write", 26)], public=False),
                _fn("m.setflag", 29, 31, [_acc("m.flag", "write", 30)]),
            ],
            "classes": [],
            "starts": [{"api": "worker_threads.Worker", "kind": "thread", "file": "m.js",
                        "function": "m.main", "line": 2, "entry": "m.js", "worker_data": {},
                        "worker": "w", "executor": "", "targets": ["m.wmain"], "text": "new Worker",
                        "workers": 1}],
            "shared": {"allocs": [], "views": [], "ops": []},
            "messages": {"channels": [], "sends": [], "handlers": []},
            "imports": {"m.js": []}, "calls": {"resolved": 0, "external": 0, "unresolved": 0}}


def _by_state():
    return {c.state: c for c in inputs_from_raw(_raw(), ".").facts.candidates}


def test_sab_and_wd_pair_across_contexts_but_module_state_does_not():
    cs = _by_state()
    assert cs[SAB].kind == "cross-context" and cs["wd:buf"].kind == "cross-context"
    assert "m.flag" not in cs      # separate heaps: the worker's write pairs with nothing


def test_thread_pairs_are_bare_reachable_with_no_windows_or_questions():
    cs = _by_state()
    for st in (SAB, "wd:buf"):
        assert cs[st].gil == "reachable" and cs[st].windows == []
        assert cs[st].depends_on_sharing is False and cs[st].question == ""


def test_loop_pairs_need_an_await_between_or_on_both_sides():
    cs = _by_state()
    c = cs["m.count"]
    assert c.kind == "caller-read-then-write" and c.gil == "reachable"
    assert c.depends_on_sharing is False and c.question == ""
    got = {(a.function, a.rw, a.line) for p in c.pairs for a in p}
    assert ("m.main", "read", 3) in got and ("m.main", "write", 7) in got
    assert ("m.second", "read", 16) in got
    assert not [a for p in c.pairs for a in p if a.function == "m.other"]


def test_loop_windows_cite_the_awaits():
    c = _by_state()["m.count"]
    same = [w for w in c.windows if w.function == "m.main" and "between them" in w.reason]
    assert any((w.first, w.second) == ("read m.count at line 3", "write m.count at line 7") for w in same)
    assert all(w.model == "node-loop" and w.switch is True for w in same)
    assert any(w.reason == "an await at line 5 suspends the loop between them" for w in same)
    across = [w for w in c.windows if w.function == "m.second" and "across calls" in w.reason]
    assert across and all(w.model == "node-loop" and w.switch is True for w in across)

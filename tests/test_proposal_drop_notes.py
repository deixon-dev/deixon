"""Proposal-drop notes and the structural twin key (0.8.0 coverage D9).

The accepted ``0.8.0-proposal-drop-notes`` design: orphan check-then-act links
ride on the survivor proposal (both-missing ride top-level), node ``$init``-only
drops read as top-level ``node lifecycle`` lines with a conditional
``sources["node_init"]`` aggregate, and the structural twin key is
``(class, file, line, rules, evidence)``.

Constructed ``fx.*`` fixtures only, in two existing styles: A4/A5 as
synthetic-facts node tests beside ``test_node_propose.py`` (the dropped side
needs a real drop path, and ``$init``-only gives one without deployment
answers), A6 as a constructed Python package through the real
``python_structural`` path plus constructed ``_derived["structural"]`` lists
for the union-only rows. Each item fails if its own clause is removed; the
item numbers mirror the design's §5.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from deixon_engine.index.concurrency import Access, Candidate, ConcurrencyFacts, Context, Window
from deixon_engine.index.node import node_inputs
from deixon_engine.index.patterns import Pattern
from deixon_engine.index.structure import python_structural
from deixon_engine.index.tree import tree_index
from deixon_engine.survey.slices import propose_slices

NODE_FIX = Path(__file__).parent / "fixtures" / "node" / "async"

S1 = "fx.mailbox.ready"
S2 = "fx.queue.depth"
S3 = "fx.store.slot"


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")


def _acc(state, fn, rw, line, ctx="caller"):
    return Access(state, rw, fn, "store.js", line, [], "attribute", context=ctx, path=[])


def _cand(state, pairs, kind="caller-read-then-write", caller_pairs=None, windows=None):
    return Candidate(state=state, kind=kind, contexts=["caller"], pairs=pairs,
                     accesses=[a for p in pairs for a in p], common_lockset=[],
                     windows=windows or [], gil="reachable",
                     gil_note="", depends_on_sharing=False, caller_caller=bool(caller_pairs),
                     caller_pairs=caller_pairs or [], caller_gil="reachable" if caller_pairs else "")


def _facts(*cands):
    ctx = Context("caller", "caller", "threads", ["store.fetchIt"], [])
    return ConcurrencyFacts(str(NODE_FIX), None, "node", "none: node (no interpreter lock)", [ctx],
                            list(cands), [], {"resolved": 0}, 0, 0.0, [], runtime="node", functions={})


def _win(fn, s1, s2):
    return Window(fn, "store.js", f"read {s1} at line 5", f"write {s2} at line 7",
                  "threads", True, "constructed check-then-act window")


def _node_index():
    return node_inputs(NODE_FIX).index


def _all(res):
    return res["scored_proposals"] + res["pattern_proposals"]


def _by_state(res):
    return {tuple(p["state"]): p for p in _all(res)}


WHOLE = ("node lifecycle: dropped the race candidate on {s}: every function its conflicting pairs "
         "and windows reach is a module top-level ($init), which never proposes")
SIGNAL = ("node lifecycle: dropped the caller-vs-caller signal on {s}: its caller pairs reach only "
          "module top-level ($init) functions, which never propose; the candidate's other signals stand")


def _assert_orphan_invariant(res):
    """Item 5 as a helper over the battery (review R1): every state named in any
    ``related_dropped`` entry or both-missing line has a matching top-level drop
    line. Returns the orphan states checked (empty when the tree has no orphan)."""
    orphans = [e["state"] for p in _all(res) for e in p.get("related_dropped", [])]
    for n in res["notes"]:
        m = re.match(r"dropped the check-then-act link between (\S+) and (\S+):", n)
        if m:
            orphans.extend(m.groups())
    for s in orphans:
        assert any(re.match(rf"(deployment answers|node lifecycle): dropped the race candidate "
                            rf"on {re.escape(s)}:", n) for n in res["notes"]), \
            f"orphaned {s} names no matching top-level drop line"
    return orphans


def _dropped_link_lines(res):
    return [n for n in res["notes"] if n.startswith("dropped the check-then-act link between ")]


def test_1_linked_control_carries_links_and_no_drop_field():
    c1 = _cand(S1, [[_acc(S1, "fx.mailbox.check", "read", 5), _acc(S1, "fx.mailbox.poll", "write", 7)]],
               windows=[_win("fx.mailbox._call", S1, S2)])
    c2 = _cand(S2, [[_acc(S2, "fx.queue.get", "read", 5), _acc(S2, "fx.queue.put", "write", 7)]])
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(c1, c2),
                         history_root=None).to_dict()
    ps = _by_state(res)
    a, b = ps[(S1,)], ps[(S2,)]
    assert a["related"] == [{"id": b["id"], "how": f"reads {S1}, then writes {S2}"}]
    assert b["related"] == [{"id": a["id"], "how": f"{S1} is read before {S2} is written"}]
    assert "related_dropped" not in a and "related_dropped" not in b
    assert _dropped_link_lines(res) == []
    assert _assert_orphan_invariant(res) == []


def test_2_orphan_survivor_names_the_missing_state():
    c1 = _cand(S1, [[_acc(S1, "fx.mailbox.check", "read", 5), _acc(S1, "fx.mailbox.poll", "write", 7)]],
               windows=[_win("fx.mailbox._call", S1, S2)])
    c2 = _cand(S2, [[_acc(S2, "fx.queue.$init", "read", 2), _acc(S2, "fx.queue.$init", "write", 3)]])
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(c1, c2),
                         history_root=None).to_dict()
    assert [tuple(p["state"]) for p in _all(res)] == [(S1,)]
    survivor = _all(res)[0]
    assert survivor.get("related") == []
    assert survivor["related_dropped"] == [
        {"state": S2, "how": f"reads {S1}, then writes {S2}; no proposal covers {S2}"}]
    assert WHOLE.format(s=S2) in res["notes"]
    assert _assert_orphan_invariant(res) == [S2]


def test_2b_orphan_on_the_second_side_mirrors_the_how():
    c1 = _cand(S1, [[_acc(S1, "fx.mailbox.$init", "read", 2), _acc(S1, "fx.mailbox.$init", "write", 3)]])
    c2 = _cand(S2, [[_acc(S2, "fx.queue.get", "read", 5), _acc(S2, "fx.queue.put", "write", 7)]],
               windows=[_win("fx.queue.relay", S1, S2)])
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(c1, c2),
                         history_root=None).to_dict()
    assert [tuple(p["state"]) for p in _all(res)] == [(S2,)]
    survivor = _all(res)[0]
    assert survivor.get("related") == []
    assert survivor["related_dropped"] == [
        {"state": S1, "how": f"{S1} is read before {S2} is written; no proposal covers {S1}"}]
    assert WHOLE.format(s=S1) in res["notes"]
    assert _assert_orphan_invariant(res) == [S1]


def test_3_same_proposal_window_stays_silent():
    shared = "fx.shared.touch"
    c1 = _cand(S1, [[_acc(S1, shared, "read", 5), _acc(S1, "fx.mailbox.poll", "write", 7)]],
               windows=[_win("fx.mailbox._call", S1, S2)])
    c2 = _cand(S2, [[_acc(S2, shared, "read", 5), _acc(S2, "fx.queue.put", "write", 7)]])
    pat = Pattern(kind="lock-order-cycle", function=shared, file="store.js", line=9, state="",
                  property="deadlock freedom",
                  evidence="a function-keyed pattern joining the two races on one proposal")
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(c1, c2), history_root=None,
                         patterns=lambda ix: [pat]).to_dict()
    assert [tuple(p["state"]) for p in _all(res)] == [(S1, S2)]
    assert all("related_dropped" not in p for p in _all(res))
    assert _dropped_link_lines(res) == []
    assert _assert_orphan_invariant(res) == []


def test_4_both_missing_names_the_link_top_level():
    d1 = _cand(S1, [[_acc(S1, "fx.mailbox.$init", "read", 2), _acc(S1, "fx.mailbox.$init", "write", 3)]])
    d2 = _cand(S2, [[_acc(S2, "fx.queue.$init", "read", 2), _acc(S2, "fx.queue.$init", "write", 3)]])
    # the window needs a surviving carrier: links are read off proposed candidates' windows,
    # and the carrier is not a side, so it carries no drop field
    c3 = _cand(S3, [[_acc(S3, "fx.store.load", "read", 5), _acc(S3, "fx.store.save", "write", 7)]],
               windows=[_win("fx.store.relay", S1, S2)])
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(d1, d2, c3),
                         history_root=None).to_dict()
    assert [tuple(p["state"]) for p in _all(res)] == [(S3,)]
    assert all("related_dropped" not in p for p in _all(res))
    assert (f"dropped the check-then-act link between {S1} and {S2}: neither state has a proposal "
            f"(reads {S1}, then writes {S2})") in res["notes"]
    assert sorted(_assert_orphan_invariant(res)) == sorted([S1, S2])


def test_5_every_orphan_has_a_matching_drop_line():
    c1 = _cand(S1, [[_acc(S1, "fx.mailbox.check", "read", 5), _acc(S1, "fx.mailbox.poll", "write", 7)]],
               windows=[_win("fx.mailbox._call", S1, S2)])
    c2 = _cand(S2, [[_acc(S2, "fx.queue.$init", "read", 2), _acc(S2, "fx.queue.$init", "write", 3)]])
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(c1, c2),
                         history_root=None).to_dict()
    assert _assert_orphan_invariant(res) != []


def test_6_whole_candidate_note_and_still_no_proposal():
    only = _cand("store.pending",
                 [[_acc("store.pending", "store.$init", "read", 2),
                   _acc("store.pending", "store.$init", "write", 3)]])
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(only),
                         history_root=None).to_dict()
    assert _all(res) == []
    assert WHOLE.format(s="store.pending") in res["notes"]
    assert _assert_orphan_invariant(res) == []


def test_7_caller_signal_note_while_the_proposal_stands():
    main = [[_acc(S1, "fx.mailbox.check", "read", 5), _acc(S1, "fx.mailbox.poll", "write", 7)]]
    cps = [[_acc(S1, "fx.mailbox.$init", "read", 2), _acc(S1, "fx.mailbox.$init", "write", 3)]]
    c = _cand(S1, main, kind="cross-context", caller_pairs=cps)
    c.contexts = ["caller", "thread:m.$init"]
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(c),
                         history_root=None).to_dict()
    assert [tuple(p["state"]) for p in _all(res)] == [(S1,)]
    sources = [s["source"] for s in _all(res)[0]["signals"]]
    assert f"concurrency_facts candidate {S1}" in sources
    assert f"concurrency_facts caller-vs-caller pairs of {S1}" not in sources
    assert SIGNAL.format(s=S1) in res["notes"]
    assert _assert_orphan_invariant(res) == []


def test_8_mixed_candidate_strips_quietly():
    mixed = _cand("store.pending",
                  [[_acc("store.pending", "store.$init", "read", 2),
                    _acc("store.pending", "store.fetchIt", "write", 7)]])
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(mixed),
                         history_root=None).to_dict()
    ps = _all(res)
    assert ps and all("store.$init" not in (p.get("functions") or []) for p in ps)
    assert not [n for n in res["notes"] if "node lifecycle" in n]
    assert "node_init" not in res["sources"]
    assert _assert_orphan_invariant(res) == []


def test_9_non_node_tree_has_no_node_init_key(tmp_path):
    root = tmp_path / "t"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text("X = 1\n")
    ix = tree_index(root)
    assert ix.language == "python"
    c = _cand("pkg.m.X", [[_acc("pkg.m.X", "pkg.m.$init", "read", 1),
                           _acc("pkg.m.X", "pkg.m.use", "write", 2)]])
    ctx = Context("caller", "caller", "threads", ["pkg.m.use"], [])
    facts = ConcurrencyFacts(str(root), None, "python", "n/a", [ctx], [c], [], {"resolved": 0},
                             0, 0.0, [], runtime="cpython-gil", functions={})
    res = propose_slices(ix, root=root, facts=facts, history_root=None).to_dict()
    assert _all(res) != []
    assert not [n for n in res["notes"] if "node lifecycle" in n]
    assert "node_init" not in res["sources"]


def test_10_aggregate_names_both_counts():
    dropped = _cand(S2, [[_acc(S2, "fx.queue.$init", "read", 2), _acc(S2, "fx.queue.$init", "write", 3)]])
    main = [[_acc(S1, "fx.mailbox.check", "read", 5), _acc(S1, "fx.mailbox.poll", "write", 7)]]
    cps = [[_acc(S1, "fx.mailbox.$init", "read", 2), _acc(S1, "fx.mailbox.$init", "write", 3)]]
    sig = _cand(S1, main, kind="cross-context", caller_pairs=cps)
    sig.contexts = ["caller", "thread:m.$init"]
    res = propose_slices(_node_index(), root=NODE_FIX, facts=_facts(dropped, sig),
                         history_root=None).to_dict()
    assert res["sources"]["node_init"] == ("node lifecycle: 1 race candidate(s) dropped as "
                                           "$init-only, 1 caller-vs-caller signal(s) dropped as $init-only")
    assert _assert_orphan_invariant(res) == []


_CACHE_BODY = '''class {name}:
    """A tiny write-through cache."""

    def __init__(self):
        self.by_id = {{}}
        self.by_name = {{}}

    def store(self, key, value):
        self.by_id[key] = value
        self.by_name[key] = value

    def rename(self, key, name):
        self.by_name[name] = self.by_name.pop(key)
'''


def _twin_package(root: Path, names=("Cache", "Cache")):
    """Two same-shape ``Cache`` classes in ``fx.a`` and ``fx.b``: same short class
    name, same rules, byte-identical evidence — the old key's collision."""
    for pkg in ("fx", "fx/a", "fx/b"):
        (root / pkg).mkdir(parents=True, exist_ok=True)
        (root / pkg / "__init__.py").write_text("")
    (root / "fx" / "a" / "cache.py").write_text(_CACHE_BODY.format(name=names[0]))
    (root / "fx" / "b" / "cache.py").write_text(_CACHE_BODY.format(name=names[1]))
    return root


def _empty_py_facts(root):
    ctx = Context("caller", "caller", "threads", [], [])
    return ConcurrencyFacts(str(root), None, "python", "n/a", [ctx], [], [], {"resolved": 0},
                            0, 0.0, [], runtime="cpython-gil", functions={})


def test_11_same_short_name_twins_split_through_the_real_path(tmp_path):
    root = _twin_package(tmp_path / "t")
    ix = tree_index(root)
    cands = {c["class"]: c for c in python_structural(ix)}
    a, b = cands["fx.a.cache.Cache"], cands["fx.b.cache.Cache"]
    assert a["class"].rsplit(".", 1)[-1] == b["class"].rsplit(".", 1)[-1] == "Cache"
    assert (a["rules"], a["evidence"]) == (b["rules"], b["evidence"])
    assert a["file"] != b["file"]
    res = propose_slices(ix, root=root, facts=_empty_py_facts(root),
                         history_root=None).to_dict()
    st = res["structural_proposals"]
    assert {p["structure"]["class"] for p in st} == {"fx.a.cache.Cache", "fx.b.cache.Cache"}
    for p in st:
        cls = p["structure"]["class"]
        assert p["state"] == [f"{cls}.by_id", f"{cls}.by_name"]
        assert p["functions"] == sorted([f"{cls}.rename", f"{cls}.store"])
    assert len({p["id"] for p in st}) == 2


def _one_cache_entry(tmp_path):
    root = tmp_path / "t"
    (root / "fx").mkdir(parents=True)
    (root / "fx" / "__init__.py").write_text("")
    (root / "fx" / "cache.py").write_text(_CACHE_BODY.format(name="Cache"))
    ix = tree_index(root)
    (entry,) = python_structural(ix)
    return ix, root, entry


def test_12_true_twins_collapse_silently(tmp_path):
    ix, root, entry = _one_cache_entry(tmp_path)
    doubled = [entry, copy.deepcopy(entry)]

    def run(entries):
        facts = _empty_py_facts(root)
        facts._derived = {"structural": copy.deepcopy(entries)}
        return propose_slices(ix, root=root, facts=facts, history_root=None).to_dict()

    one, two = run([entry]), run(doubled)
    assert len(one["structural_proposals"]) == len(two["structural_proposals"]) == 1
    assert two["structural_proposals"] == one["structural_proposals"]
    assert two["notes"] == one["notes"]
    assert {k: v for k, v in two["sources"].items() if k != "seconds"} == \
        {k: v for k, v in one["sources"].items() if k != "seconds"}


def test_13_same_class_different_files_split(tmp_path):
    ix, root, entry = _one_cache_entry(tmp_path)
    other = copy.deepcopy(entry)
    other["file"] = "fx/overlay/cache.py"
    facts = _empty_py_facts(root)
    facts._derived = {"structural": [entry, other]}
    res = propose_slices(ix, root=root, facts=facts, history_root=None).to_dict()
    st = res["structural_proposals"]
    # the anchor stays structural:{class}:{state}, so the split pair shares its
    # id; the pin is the count — two analyzed definitions, two proposals
    assert len(st) == 2
    assert {p["structure"]["class"] for p in st} == {entry["class"]}


def test_14_version_skew_stays_distinct(tmp_path):
    ix, root, entry = _one_cache_entry(tmp_path)
    skewed = copy.deepcopy(entry)
    skewed["rules"] = ["parent link"]
    facts = _empty_py_facts(root)
    facts._derived = {"structural": [entry, skewed]}
    res = propose_slices(ix, root=root, facts=facts, history_root=None).to_dict()
    assert len(res["structural_proposals"]) == 2


def test_15_key_equal_pair_is_first_wins_and_byte_stable(tmp_path):
    ix, root, entry = _one_cache_entry(tmp_path)
    other = copy.deepcopy(entry)
    other["functions"] = ["fx.cache.Cache.zap"]

    def run(entries):
        facts = _empty_py_facts(root)
        facts._derived = {"structural": copy.deepcopy(entries)}
        return propose_slices(ix, root=root, facts=facts, history_root=None).to_dict()

    first = run([entry, other])
    assert len(first["structural_proposals"]) == 1
    assert first["structural_proposals"][0]["functions"] == sorted(entry["functions"])
    flipped = run([other, entry])
    assert len(flipped["structural_proposals"]) == 1
    assert flipped["structural_proposals"][0]["functions"] == ["fx.cache.Cache.zap"]
    again = run([entry, other])
    drop_seconds = lambda r: {**r, "sources": {k: v for k, v in r["sources"].items() if k != "seconds"}}
    assert json.dumps(drop_seconds(again), sort_keys=True) == json.dumps(drop_seconds(first), sort_keys=True)


def _neutrality_inputs(tmp_path):
    """Item 16 tree: an orphan (S1 survives, S2 drops ``$init``-only), a plain
    survivor (S3), and a structural twin pair plus a lower-scoring third entry so
    the specified insertion shift lands on it."""
    root = _twin_package(tmp_path / "t")
    entries = {c["class"]: c for c in python_structural(tree_index(root))}
    twin_a = copy.deepcopy(entries["fx.a.cache.Cache"])
    twin_b = copy.deepcopy(entries["fx.b.cache.Cache"])
    low = copy.deepcopy(twin_a)
    low.update({
        "rules": ["invariant doc"], "rule": "invariant doc",
        "class": "fx.c.cache.Ledger", "pattern": "consistency-coherence",
        "fields": ["total"], "state": ["fx.c.cache.Ledger.total"],
        "writers": {"fx.c.cache.Ledger.total": ["fx.c.cache.Ledger.seal"]},
        "partial": [], "functions": ["fx.c.cache.Ledger.seal"],
        "invariant": "Every entry is in exactly one account.",
        "file": "fx/c/cache.py", "line": 1,
        "evidence": 'its doc states: "Every entry is in exactly one account."',
        "fenced": ["property-less: doc/shape with no co-write group"],
    })
    c1 = _cand(S1, [[_acc(S1, "fx.mailbox.check", "read", 5), _acc(S1, "fx.mailbox.poll", "write", 7)]],
               windows=[_win("fx.mailbox._call", S1, S2)])
    c2 = _cand(S2, [[_acc(S2, "fx.queue.$init", "read", 2), _acc(S2, "fx.queue.$init", "write", 3)]])
    c3 = _cand(S3, [[_acc(S3, "fx.store.load", "read", 5), _acc(S3, "fx.store.save", "write", 7)]])
    facts = _facts(c1, c2, c3)
    facts._derived = {"structural": [twin_a, twin_b, low]}
    return _node_index(), facts


# Captured from the base commit (no fix): every previously emitted proposal on
# the item 16 tree. The test fails if anything but the specified movements move.
GOLDEN_16 = {
    "s1": {
        "code_hash": "e50cb07433bf5348",
        "disposition": "eval",
        "eligible": True,
        "id": "sl-ca136d0258",
        "rank": 2,
        "relations": {"accesses": [], "calls": [], "runs_in": [], "waits": []},
        "score": 1.5,
        "score_raw": 1.5,
        "track_rank": 2,
        "why": "`mailbox.ready` is written by 0 functions and reached from several user callers, "
               "if one object is shared with no lock in common; no interpreter lock: worker threads "
               "run on separate heaps (only SharedArrayBuffers cross them); on one event loop another "
               "task can run at a suspension (await) inside the window.; also read by mailbox.check (linked readers)",
    },
    "s3": {
        "code_hash": "d61e3a16f028a284",
        "disposition": "fix",
        "eligible": True,
        "id": "sl-a8d59c7495",
        "rank": 1,
        "relations": {"accesses": [], "calls": [], "runs_in": [], "waits": []},
        "score": 1.5,
        "score_raw": 1.5,
        "track_rank": 1,
        "why": "`store.slot` is written by 0 functions and reached from several user callers, "
               "if one object is shared with no lock in common; no interpreter lock: worker threads "
               "run on separate heaps (only SharedArrayBuffers cross them); on one event loop another "
               "task can run at a suspension (await) inside the window.; also read by store.load (linked readers)",
    },
    "twinA": {
        "code_hash": "4abfc9a409abf112",
        "disposition": "",
        "eligible": True,
        "id": "sl-6e0c05ba74",
        "rank": 1,
        "relations": {},
        "score": 2.312,
        "score_raw": 0.0,
        "track_rank": 1,
        "why": "one method writes by_id, by_name together; rename writes only part of them.",
    },
    "twinC": {
        "code_hash": "69f27810af082e24",
        "disposition": "",
        "eligible": False,
        "id": "sl-dd546c59d4",
        "rank": 2,
        "relations": {},
        "score": 0.25,
        "score_raw": 0.0,
        "track_rank": 2,
        "why": 'its doc states: "Every entry is in exactly one account.".',
    },
}


def test_16_neutrality_golden(tmp_path):
    ix, facts = _neutrality_inputs(tmp_path)
    res = propose_slices(ix, root=NODE_FIX, facts=facts, history_root=None).to_dict()
    by_state = {tuple(p["state"]): p for p in _all(res)}
    assert set(by_state) == {(S1,), (S3,)}
    s1p, s3p = by_state[(S1,)], by_state[(S3,)]
    st = {p["structure"]["class"]: p for p in res["structural_proposals"]}
    assert set(st) == {"fx.a.cache.Cache", "fx.b.cache.Cache", "fx.c.cache.Ledger"}
    twin_a, twin_b, twin_c = st["fx.a.cache.Cache"], st["fx.b.cache.Cache"], st["fx.c.cache.Ledger"]
    for key, p in (("s1", s1p), ("s3", s3p), ("twinA", twin_a), ("twinC", twin_c)):
        for f in ("id", "score", "score_raw", "rank", "track_rank", "why", "eligible",
                  "disposition", "relations", "code_hash"):
            if key == "twinC" and f in ("rank", "track_rank"):
                continue  # the one specified movement, pinned below (review R2)
            assert p[f] == GOLDEN_16[key][f], (key, f)
    # the twin inserts by the existing (-score, input index) sort; twinC below it
    # shifts exactly one place in rank and track_rank, and nothing else about it moves
    assert (twin_b["rank"], twin_b["track_rank"]) == (2, 2)
    assert twin_c["rank"] == GOLDEN_16["twinC"]["rank"] + 1
    assert twin_c["track_rank"] == GOLDEN_16["twinC"]["track_rank"] + 1
    # the specified movements, and only they
    assert s1p["related_dropped"] == [
        {"state": S2, "how": f"reads {S1}, then writes {S2}; no proposal covers {S2}"}]
    assert "related_dropped" not in s3p
    assert twin_a["id"] != twin_b["id"]
    assert WHOLE.format(s=S2) in res["notes"]
    assert res["sources"]["node_init"] == ("node lifecycle: 1 race candidate(s) dropped as "
                                           "$init-only, 0 caller-vs-caller signal(s) dropped as $init-only")
    assert _assert_orphan_invariant(res) == [S2]


# ------------------------------------------------- B-drop wording shapes (W2-03…W2-06)
#
# The B-drop drop-naming wordings ride beside the D9 rows: exact strings, so a wording
# change breaks here first. Behaviour (counts, records, controls) lives in
# ``test_bdrop_pairing_drops.py``, which also owns the builders imported below.

from test_bdrop_pairing_drops import (  # noqa: E402  (builders stay in one module)
    _cand as _bd_cand,
    _facts as _bd_facts,
    flag_tree as _bd_flag_tree,
    flag_vanish_tree as _bd_flag_vanish_tree,
    script_tree as _bd_script_tree,
    session_lonely_tree as _bd_session_lonely_tree,
    session_tree as _bd_session_tree,
    widget_tree as _bd_widget_tree,
)


def test_bdrop_w2_03_private_owner_wording(tmp_path):
    c = _bd_cand(_bd_facts(_bd_session_tree(tmp_path / "t")), "fx.session.Session.ready")
    a = "thread:fx.session.Service._run_a"
    b = "thread:fx.session.Service._run_b"
    assert c.notes[1:] == [
        f"private owner fresh:fx.session.Session@fx/session.py:21 in two contexts ({a}, {b}): "
        f"2 pair(s) dropped (an object only one context can reach)",
        f"private owner fresh:fx.session.Session@fx/session.py:26 in two contexts ({a}, {b}): "
        f"2 pair(s) dropped (an object only one context can reach)",
    ]
    facts = _bd_facts(_bd_session_lonely_tree(tmp_path / "t2"))
    assert [r["count"] for r in facts.process_facts["private_owner_dropped"]] == [1, 1]


def test_bdrop_w2_04_kept_sample_wording(tmp_path):
    c = _bd_cand(_bd_facts(_bd_widget_tree(tmp_path / "t")), "fx.proto.Widget.level")
    assert ("12 more pair(s) need an object used outside its owner "
            "(fx.threaded.Holder.widget): kept in escaped_pairs (3 total)") in c.notes
    c = _bd_cand(_bd_facts(_bd_script_tree(tmp_path / "t2")), "fx.lib.Counter.n")
    assert ("script threads not counted (started outside the package): "
            "thread:fx.lib.Counter.calibrate") in c.notes


def test_bdrop_w2_05_erase_wording(tmp_path):
    c = _bd_cand(_bd_facts(_bd_flag_tree(tmp_path / "t")), "fx.flag.Flag.ticks")
    assert ("caller pairs erased from scoring (GIL verdict unreachable): 64 pair(s) dropped; "
            "caller_pairs_total is the pre-erase count") in c.notes
    facts = _bd_facts(_bd_flag_vanish_tree(tmp_path / "t2"))
    (rec,) = facts.process_facts["caller_caller_dropped"]
    assert (rec["state"], rec["caller_pairs_total"]) == ("fx.flag.Flag.mode", 28)


# W2-06 adds pairs, no words: its §5 rows (pair shapes, controls, surfacing) live in
# test_bdrop_pairing_drops.py, and the rank-movement golden there enumerates the moves.

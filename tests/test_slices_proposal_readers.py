"""Pre-snapshot reader union (Form H): proposals name their conflict's read side before the
snapshots are built.

A group with a race or loop member gains, per state, the verified read-side functions of its
member race candidates' recorded accesses plus the surviving loop candidates' readers — in the
``readers`` map and in ``functions`` — before modules, score, history, ``why``, ``relations``,
diversity and eligibility are computed, so those snapshots are honest by construction.
``id`` does not move: anchors are member signal anchors and readers are not anchors.
Fixtures: ``tests/fixtures/java/readers`` (constructed ``fx.*`` classes, one shape per item);
the cross-module unpaired-reader (item 11), start-shared (item 12) and process-shared (item 13)
shapes are pinned inline in Python packages. Each item fails if its own clause is removed.
"""

from __future__ import annotations

import json
import shutil
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.index.concurrency import Access, Candidate
from deixon_engine.index.java import JAR, java_inputs
from deixon_engine.survey.slices import (
    SliceChoiceRefused,
    SliceProposal,
    _reader_union,
    choose_slices,
    propose_slices,
    write_proposals,
)

ROOT = Path(__file__).parent / "fixtures" / "java" / "readers"
needs_java = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


def _run(inp, root=None):
    d = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                       census_risk=inp.census_risk, root=ROOT if root is None else root,
                       history_root=None, limit=None).to_dict()
    d.get("sources", {}).pop("seconds", None)
    return d


def _off(monkeypatch):
    """The reader union disabled: the run the golden and controls compare against."""
    import deixon_engine.survey.slices as s
    monkeypatch.setattr(s, "_reader_union", lambda *a, **k: {})


def _one(prefix, names):
    hits = [f for f in names if f.startswith(prefix)]
    assert len(hits) == 1, (prefix, names)
    return hits[0]


@pytest.fixture(scope="module")
def inp():
    return java_inputs(ROOT)


@pytest.fixture(scope="module")
def by_state(inp):
    d = _run(inp)
    return {p["state"][0]: p for p in d["scored_proposals"] + d["pattern_proposals"]}


# ------------------------------------------------------------------ items 1, 2: positives


@needs_java
def test_item1_caller_shape_reader_is_linked(inp, by_state, monkeypatch):
    p = by_state["fx.Ledger.total"]
    assert "fx.Ledger.tally" in p["functions"]
    assert "fx.Ledger.tally" in p["readers"]["fx.Ledger.total"]
    _off(monkeypatch)
    off = {x["state"][0]: x for x in _run(inp)["scored_proposals"]}
    assert "fx.Ledger.tally" not in off["fx.Ledger.total"]["functions"]
    assert "fx.Ledger.total" not in off["fx.Ledger.total"]["readers"]


@needs_java
def test_item2_cross_context_unpaired_reader_is_linked(inp, by_state, monkeypatch):
    p = by_state["fx.Cross.level"]
    assert "fx.Cross.check" in p["functions"]
    assert p["readers"]["fx.Cross.level"] == ["fx.Cross.check", "fx.Cross.sense"]
    _off(monkeypatch)
    off = {x["state"][0]: x for x in _run(inp)["scored_proposals"]}["fx.Cross.level"]
    assert "fx.Cross.sense" in off["functions"]          # the paired reader was already named
    assert "fx.Cross.check" not in off["functions"]      # the unpaired one was not
    assert "fx.Cross.level" not in off["readers"]


# ------------------------------------------------------------------ item 3: Form H golden


def _all(d):
    return d["scored_proposals"] + d["pattern_proposals"] + d["sequential_proposals"] + \
        d["structural_proposals"]


# Form H (honest snapshots): the union runs before the snapshots, so exactly these fields may
# move; anything else must not. ``id`` is deliberately excluded — anchors are member signal
# anchors and readers are not anchors, so id must not move.
_MOVABLE = {
    "functions", "readers", "code_hash", "modules", "needs_composition", "subsystems",
    "relations", "why", "hints", "signals", "score", "rank", "track_rank",
    "diversity", "discounted_kin", "eligible", "eligible_why",
}


def _diffs(a, b):
    return [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]


@needs_java
def test_item3_form_h_enumerated_movement_golden(inp, monkeypatch):
    _off(monkeypatch)
    before = _run(inp)
    monkeypatch.undo()
    after = _run(inp)
    before_all = _all(before)
    after_all = _all(after)
    after_by_id = {p["id"]: p for p in after_all}
    assert sorted(p["id"] for p in before_all) == sorted(after_by_id)
    for p in before_all:
        q = after_by_id[p["id"]]
        assert p["id"] == q["id"]                       # id stability, named (readers are not anchors)
        assert set(_diffs(p, q)) <= _MOVABLE, (p["state"], _diffs(p, q))
    # the golden compares a run that actually linked
    led = [p for p in after_all if p["state"] == ["fx.Ledger.total"] and p["readers"]][0]
    assert led["readers"]["fx.Ledger.total"] == ["fx.Ledger.append", "fx.Ledger.tally"]
    # named movement: exactly one score moves (fx.Pair.alpha, via its diversity discount) and no rank moves
    alpha_id = [p["id"] for p in before_all if p["state"] == ["fx.Pair.alpha"]][0]
    score_moved = [p["id"] for p in before_all if p["score"] != after_by_id[p["id"]]["score"]]
    rank_moved = [p["id"] for p in before_all if p["rank"] != after_by_id[p["id"]]["rank"]]
    assert score_moved == [alpha_id]
    assert rank_moved == []


@needs_java
def test_item3_a_falsified_linked_proposal_lapses_while_an_unlinked_one_matches(inp, tmp_path,
                                                                                monkeypatch):
    _off(monkeypatch)
    before = _run(inp, root=tmp_path)
    monkeypatch.undo()
    hashes = {p["id"]: p["code_hash"] for p in before["scored_proposals"]}
    by = {p["state"][0]: p for p in before["scored_proposals"]}
    led, latch = by["fx.Ledger.total"], by["fx.Latch.armed"]
    d = tmp_path / ".deixon" / "slices"
    d.mkdir(parents=True)
    (d / "choices.jsonl").write_text(json.dumps(
        {"screen": [{"id": led["id"], "verdict": "falsified", "reason": "second look: shared"},
                    {"id": latch["id"], "verdict": "falsified", "reason": "second look: shared"}],
         "code_hashes": {led["id"]: hashes[led["id"]], latch["id"]: hashes[latch["id"]]},
         "time": "2026-12-23T00:00:00Z"}) + "\n")
    after = {p["state"][0]: p for p in _run(inp, root=tmp_path)["scored_proposals"]}
    assert after["fx.Ledger.total"]["settled"]["lapsed"] is True
    assert after["fx.Ledger.total"]["settled"]["code_hash_matches"] is False
    assert after["fx.Ledger.total"]["settled"]["was_code_hash"] == hashes[led["id"]]
    assert after["fx.Latch.armed"]["settled"]["code_hash_matches"] is True
    assert "lapsed" not in after["fx.Latch.armed"]["settled"]


# ------------------------------------------------------------------ item 4: verification


@needs_java
def test_item4_java_subclass_self_read_is_kept(by_state):
    p = by_state["fx.Inherit.Base.quota"]
    assert p["readers"]["fx.Inherit.Base.quota"] == ["fx.Inherit.Sub.remaining"]


def _pkg(tmp_path: Path, src: str, name: str = "r"):
    root = tmp_path / "rlink"
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / f"{name}.py").write_text(textwrap.dedent(src))
    return root


STOCK = """\
import threading


class Bin:
    def __init__(self):
        self.stock = 0

    def restock(self):
        self.stock = 10

    def count(self):
        return self.stock


class Auditor(Bin):
    def __init__(self):
        super().__init__()
        self.stock = 0
        self.t = threading.Thread(target=self._audit)
        self.t.start()

    def _audit(self):
        self.stock = 1

    def check(self):
        return self.stock
"""


def test_item4_python_subclass_self_read_is_excluded(tmp_path):
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    root = _pkg(tmp_path, STOCK)
    index = build_index(root)
    facts = concurrency_facts(index)
    props = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    by = {p.state[0]: p for p in props}
    assert by["pkg.r.Bin.stock"].readers["pkg.r.Bin.stock"] == ["pkg.r.Bin.count"]


VAULT = """\
class Vault:
    def __init__(self):
        self.gold = 0


class Till(Vault):
    def __init__(self):
        self.gold = 0

    def skim_own(self):
        return self.gold

    def skim_any(self, box):
        return box.gold
"""


def test_verified_readers_keeps_other_receiver_reads_and_drops_own_ones(tmp_path):
    from deixon_engine.index.python import build_index
    from deixon_engine.skeleton.tla import verified_readers
    index = build_index(_pkg(tmp_path, VAULT, name="v"))
    out = verified_readers(index, {"pkg.v.Vault.gold": {"pkg.v.Till.skim_own", "pkg.v.Till.skim_any"}})
    assert out == {"pkg.v.Vault.gold": {"pkg.v.Till.skim_any"}}


# ------------------------------------------------------------------ items 5, 6: untouched


@needs_java
def test_item5_a_state_with_no_recorded_read_adds_nothing(inp, monkeypatch):
    _off(monkeypatch)
    before = {p["state"][0]: p for p in _run(inp)["scored_proposals"]}
    monkeypatch.undo()
    after = {p["state"][0]: p for p in _run(inp)["scored_proposals"]}
    assert before["fx.Latch.armed"] == after["fx.Latch.armed"]
    assert after["fx.Latch.armed"]["readers"] == {}


@needs_java
def test_item6_pure_pattern_sequential_and_structural_gain_nothing(inp, monkeypatch):
    _off(monkeypatch)
    before = _run(inp)
    monkeypatch.undo()
    after = _run(inp)
    pat = lambda d: {p["state"][0]: p for p in d["pattern_proposals"]}  # noqa: E731
    assert before["pattern_proposals"] and pat(before)["fx.Orders.first"] == pat(after)["fx.Orders.first"]
    assert pat(after)["fx.Orders.first"]["readers"] == {}
    assert before["sequential_proposals"] == after["sequential_proposals"]
    assert before["structural_proposals"] == after["structural_proposals"]
    assert all(p["readers"] == {} for p in after["structural_proposals"])


def _prop(*, state, functions=(), readers=None, structure=None, track="scored"):
    return SliceProposal(id="sl-unit", rank=1, score=1.0, why="w", properties=["lost update"],
                         state=list(state), functions=list(functions), writers={}, contexts=[],
                         modules=["m"], needs_composition=False, sharing_questions=[], gil="reachable",
                         signals=[], track=track, track_rank=1, structure=dict(structure or {}),
                         readers=dict(readers or {}))


def _cand(state, accesses):
    return Candidate(state=state, kind="cross-context", contexts=["caller"], pairs=[],
                     accesses=list(accesses), common_lockset=[], windows=[], gil="reachable",
                     gil_note="", depends_on_sharing=False)


def _acc(state, rw, function):
    return Access(state=state, rw=rw, function=function, file="f", line=1, locks=[], via="attribute")


def _facts(*cands):
    return SimpleNamespace(candidates=list(cands))


def _blank_index():
    return SimpleNamespace(symbols={})   # nothing resolves: the check keeps every read


def test_item5_preset_loop_readers_stay_exact_when_nothing_is_recorded():
    c = _cand("fx.Other.y", [_acc("fx.Other.y", "read", "fx.Other.get")])   # raced elsewhere
    checked = _reader_union(_facts(c), _blank_index(), {}, {"fx.Loop.x": {"fx.Loop.tick"}})
    assert checked["fx.Loop.x"] == {"fx.Loop.tick"}
    assert checked["fx.Other.y"] == {"fx.Other.get"}


def test_item5_preset_loop_readers_union_never_overwrite():
    c = _cand("fx.Loop.x", [_acc("fx.Loop.x", "read", "fx.Loop.serve"),
                            _acc("fx.Loop.x", "write", "fx.Loop.tick")])
    checked = _reader_union(_facts(c), _blank_index(), {}, {"fx.Loop.x": {"fx.Loop.tick"}})
    assert checked["fx.Loop.x"] == {"fx.Loop.serve", "fx.Loop.tick"}


def test_reader_union_ignores_a_state_with_no_read_access():
    c = _cand("fx.Cross.level", [_acc("fx.Cross.level", "write", "fx.Cross.drive")])
    assert _reader_union(_facts(c), _blank_index(), {}, {}) == {}


def test_node_init_readers_never_link():
    # uncovered by fixture (no $init exists outside node trees): pinned at the unit level
    c = _cand("nd.App.cache", [_acc("nd.App.cache", "read", "nd.App.$init"),
                               _acc("nd.App.cache", "read", "nd.App.serve")])
    assert _reader_union(_facts(c), _blank_index(), {}, {}) == {"nd.App.cache": {"nd.App.serve"}}


# ------------------------------------------------------------------ item 11: cross-module unpaired reader (F1/C2)

MOD_A = """\
import threading


class Latch:
    def __init__(self):
        self.armed = False

    def arm(self):
        self.armed = True
        from fxb.mod_b import _poll
        _poll(self)

    def sense(self):
        return self.armed

    def launch(self):
        t1 = threading.Thread(target=self.arm)
        t2 = threading.Thread(target=self.sense)
        t1.start()
        t2.start()
"""

MOD_B = """\
def _poll(latch):
    return latch.armed
"""


def _unpaired_pkg(tmp_path: Path):
    root = tmp_path / "unpaired"
    (root / "fxa").mkdir(parents=True, exist_ok=True)
    (root / "fxa" / "__init__.py").write_text("")
    (root / "fxa" / "mod_a.py").write_text(textwrap.dedent(MOD_A))
    (root / "fxb").mkdir(parents=True, exist_ok=True)
    (root / "fxb" / "__init__.py").write_text("")
    (root / "fxb" / "mod_b.py").write_text(textwrap.dedent(MOD_B))
    return root


def test_item11_cross_module_unpaired_reader_flips_needs_composition(tmp_path, monkeypatch):
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    root = _unpaired_pkg(tmp_path)
    index = build_index(root)
    facts = concurrency_facts(index)
    armed = [c for c in facts.candidates if c.state == "fxa.mod_a.Latch.armed"]
    assert len(armed) == 1, f"expected one latch candidate, got {[c.state for c in facts.candidates]}"
    c = armed[0]
    reads = {a.function for a in c.accesses if a.rw == "read"}
    paired = {a.function for p in c.pairs for a in p}
    # F1/C2 pre-assertions: the reader is an unpaired read at HEAD, so the flip is not vacuous
    assert "fxb.mod_b._poll" in reads
    assert "fxb.mod_b._poll" not in paired
    assert set(index.bundles) >= {("fxa",), ("fxb",)}     # the reader lives in a second bundle

    on = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    by = {p.state[0]: p for p in on}
    p = by["fxa.mod_a.Latch.armed"]
    assert p.needs_composition is True
    assert "fxb.mod_b._poll" in p.functions
    assert p.readers["fxa.mod_a.Latch.armed"] == ["fxa.mod_a.Latch.sense", "fxb.mod_b._poll"]
    assert "linked readers" in p.why and "mod_b._poll" in p.why
    assert p.relations["accesses"] == ["fxa.mod_a.Latch.armed"]

    _off(monkeypatch)
    off = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    q = {p.state[0]: p for p in off}["fxa.mod_a.Latch.armed"]
    assert q.needs_composition is False
    assert "fxb.mod_b._poll" not in q.functions
    assert q.readers == {}


# ------------------------------------------------------------------ item 12: start-shared reader reaches the union (D6)

START_SHARED = """\
import threading


def worker(buf):
    return len(buf)


def main():
    buf = [1, 2, 3]
    t = threading.Thread(target=worker, args=(buf,))
    t.start()
    buf.append(4)
    t.join()
"""


def test_item12_start_shared_reader_reaches_the_union(tmp_path):
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    root = tmp_path / "start"
    (root / "spkg").mkdir(parents=True, exist_ok=True)
    (root / "spkg" / "__init__.py").write_text("")
    (root / "spkg" / "mod.py").write_text(textwrap.dedent(START_SHARED))
    index = build_index(root)
    facts = concurrency_facts(index)
    # D6 loud gate: the fixture must produce the start-shared candidate, not silently pass
    cands = [c for c in facts.candidates if c.state == "spkg.mod.main.buf@9"]
    assert cands, "start-shared fixture produced no candidate (D6: fail loudly, not skip)"
    # the reader union reads candidate accesses, which already carry start-/process-shared rows
    checked = _reader_union(facts, index, {}, {})
    assert checked.get("spkg.mod.main.buf@9") == {"spkg.mod.worker"}
    # end to end: the start-shared reader joins functions and relations.accesses (the three-list fix)
    res = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    by = {p.state[0]: p for p in res}
    p = by["spkg.mod.main.buf@9"]
    assert "spkg.mod.worker" in p.functions
    assert p.readers["spkg.mod.main.buf@9"] == ["spkg.mod.worker"]
    assert "spkg.mod.main.buf@9" in p.relations["accesses"]


# ------------------------------------------------------------------ item 13: process-shared candidate (F4)

PROCESS_SHARED = """\
import multiprocessing


def worker(v):
    v.value = 2


def main():
    v = multiprocessing.Value("i", 1)
    p = multiprocessing.Process(target=worker, args=(v,))
    p.start()
    v.value = 3
    p.join()
"""


def test_item13_process_shared_fixture_produces_a_candidate(tmp_path):
    # F4: the process-shared variant must fail loudly (assert) if the fixture yields no candidate,
    # not skip or pass silently
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    root = tmp_path / "proc"
    (root / "ppkg").mkdir(parents=True, exist_ok=True)
    (root / "ppkg" / "__init__.py").write_text("")
    (root / "ppkg" / "mod.py").write_text(textwrap.dedent(PROCESS_SHARED))
    index = build_index(root)
    facts = concurrency_facts(index)
    process = [c for c in facts.candidates if c.gil == "n/a (separate processes)"]
    assert process, "process-shared fixture produced no candidate (F4: fail loudly, not skip)"


# ------------------------------------------------------------------ _relations: three-list accesses + linked-reader calls

def test_relations_accesses_include_start_and_process_shared():
    from deixon_engine.survey.slices import _relations
    facts = SimpleNamespace(functions={
        "m.A.f": {
            "accesses": [{"state": "m.A.plain", "via": "attribute"}],
            "start_shared": [{"state": "m.Buf.items", "via": "attribute"}],
            "process_shared": [{"state": "m.Shm.cell", "via": "attribute"}],
            "calls": [],
        },
    })
    rel = _relations(facts, SimpleNamespace(ctx_of={}), ["m.A.f"])
    assert rel["accesses"] == ["m.A.plain", "m.Buf.items", "m.Shm.cell"]


def test_relations_accesses_exclude_construction():
    from deixon_engine.survey.slices import _relations
    facts = SimpleNamespace(functions={
        "m.A.f": {
            "accesses": [{"state": "m.A.ctor", "via": "construction"}],
            "start_shared": [{"state": "m.Buf.items", "via": "construction"}],
            "process_shared": [{"state": "m.Shm.cell", "via": "construction"}],
            "calls": [],
        },
    })
    rel = _relations(facts, SimpleNamespace(ctx_of={}), ["m.A.f"])
    assert rel["accesses"] == []


def test_relations_names_a_call_from_a_linked_reader():
    from deixon_engine.survey.slices import _relations
    facts = SimpleNamespace(functions={
        "fxb.mod_b._poll": {
            "accesses": [],
            "start_shared": [],
            "process_shared": [],
            "calls": [{"status": "proj", "targets": ["fxb.mod_b.emit"], "line": 7}],
        },
    })
    rel = _relations(facts, SimpleNamespace(ctx_of={}), ["fxb.mod_b._poll"])
    assert ["fxb.mod_b._poll", "fxb.mod_b.emit", 7] in rel["calls"]


# ------------------------------------------------------------------ P2: why-text totals

def _hub_src(n_bare: int) -> str:
    """The P2 shape: one shared field, two locked accessors and ``n_bare`` unlocked readers,
    plus a thread writer so the engine forms a cross-context candidate (see the P2 report §Fixture)."""
    bare = "".join(f"    def bare_read_{i}(self):\n        return self.value\n"
                   for i in range(1, n_bare + 1))
    return (
        "import threading\n\n\n"
        "class Hub:\n"
        "    def __init__(self):\n"
        "        self._lock = threading.Lock()\n"
        "        self.value = 0\n"
        "        self._t = threading.Thread(target=self._writer)\n"
        "        self._t.start()\n\n"
        "    def locked_read(self):\n"
        "        with self._lock:\n"
        "            return self.value\n\n"
        "    def locked_write(self):\n"
        "        with self._lock:\n"
        "            self.value = self.value + 1\n\n"
        "    def _writer(self):\n"
        "        while True:\n"
        "            self.locked_write()\n\n"
        + bare
    )


def _hub_proposal(tmp_path: Path, n_bare: int):
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    root = tmp_path / "whytext"
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "hub.py").write_text(_hub_src(n_bare))
    index = build_index(root)
    facts = concurrency_facts(index)
    cands = [c for c in facts.candidates if c.state == "pkg.hub.Hub.value"]
    assert len(cands) == 1, f"expected one Hub.value candidate, got {[c.state for c in facts.candidates]}"
    props = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    by = {p.state[0]: p for p in props}
    return cands[0], by["pkg.hub.Hub.value"]


def test_p2_whytext_linked_readers_carry_total_when_access_cap_binds(tmp_path):
    # 25 bare readers: the 20-access cap binds, so the why text names 20 readers and must say
    # "20 of 27" (20 readers shown of the candidate's 27 pre-cap read-side functions: the 25 bare
    # readers plus ``locked_read`` and ``locked_write`` -- the same read side ``_reader_union`` derives).
    c, p = _hub_proposal(tmp_path, 25)
    assert c.accesses_total == 30
    assert c.readers_total == 27
    assert len(c.accesses) == 20
    assert len(p.readers["pkg.hub.Hub.value"]) == 20
    assert p.why.endswith("(20 of 27 linked readers shown)")


def test_p2_whytext_linked_readers_unchanged_when_no_cap_binds(tmp_path):
    # 5 bare readers (7 readers with the two locked ones): the cap does not bind, nothing is cut,
    # so the wording stays exactly as before -- no "N of M" suffix (the candidate note is also
    # absent at non-binding sizes).
    c, p = _hub_proposal(tmp_path, 5)
    assert c.accesses_total == 10
    assert len(c.accesses) == 10
    assert len(p.readers["pkg.hub.Hub.value"]) == 7
    assert p.why.endswith("(linked readers)")
    assert "linked readers shown" not in p.why


# ------------------------------------------------------------------ items 8, 9, 10


@needs_java
def test_item8_a_shared_linked_reader_links_companions(inp, tmp_path, monkeypatch):
    res = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                         census_risk=inp.census_risk, root=ROOT, history_root=None, limit=None)
    write_proposals(tmp_path, res)
    by = {p.state[0]: p for p in res}
    a, b = by["fx.Pair.alpha"], by["fx.Pair.beta"]
    d = res.to_dict()
    ids = [p["id"] for p in d["scored_proposals"] + d["pattern_proposals"] + d["structural_proposals"]]
    screen = [{"id": i, "verdict": "survivor", "reason": "read it: a glance could not falsify it"}
              for i in ids]
    tail = [{"id": i, "reason": "x"} for i in ids if i not in (a.id, b.id)]
    out = choose_slices(tmp_path, [], tail, companions=[[a.id, b.id]], screened=screen)
    [link] = out["record"]["companion_links"]
    assert link["how"] == "share function or writer fx.Pair.total"
    # control: without the linked reader (the union disabled) the pair is refused; under Form H
    # the reader also reaches relations.accesses, so stripping only ``functions`` would not unlink it
    _off(monkeypatch)
    write_proposals(tmp_path, propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                                             census_risk=inp.census_risk, root=ROOT, history_root=None,
                                             limit=None))
    with pytest.raises(SliceChoiceRefused, match="not linked"):
        choose_slices(tmp_path, [], tail, companions=[[a.id, b.id]], screened=screen)


@needs_java
def test_item9_a_read_modify_write_writer_is_its_own_reader(inp, by_state):
    p = by_state["fx.Tally.n"]
    bump = _one("fx.Tally.bump$lambda@", p["functions"])
    assert bump in p["readers"]["fx.Tally.n"]


@needs_java
def test_item10_write_only_functions_are_excluded(inp, by_state, monkeypatch):
    p = by_state["fx.Tally.n"]
    reset = _one("fx.Tally.reset$lambda@", p["functions"])
    assert reset not in p["readers"]["fx.Tally.n"]
    _off(monkeypatch)
    before = {x["state"][0]: x for x in _run(inp)["scored_proposals"]}["fx.Tally.n"]
    added = set(p["functions"]) - set(before["functions"])
    assert reset not in added
    assert by_state["fx.Mailbox.slot"]["readers"] == {"fx.Mailbox.slot": ["fx.Mailbox.peek"]}

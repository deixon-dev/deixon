"""Post-rank proposer reader-linking: race proposals name their conflict's read side.

A scored or pattern proposal with a race member gains, per state, the verified read-side
functions of its member race candidates' recorded accesses — in the ``readers`` map and in
``functions`` — while scores, ranks, ids, ``why``, eligibility and dispositions stay put.
Fixture: ``tests/fixtures/java/readers`` (constructed ``fx.*`` classes, one shape per item);
item 4's exclusion half is pinned in an inline Python package, the mirror of the writers
check. Each item fails if its own clause is removed.
"""

from __future__ import annotations

import copy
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
    _add_proposal_readers,
    choose_slices,
    propose_slices,
    slices_dir,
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
    """The linking pass disabled: the run the golden compares against."""
    import deixon_engine.survey.slices as s
    monkeypatch.setattr(s, "_add_proposal_readers", lambda *a: None)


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


# ------------------------------------------------------------------ item 3: rank neutrality


def _canon(d):
    """The proposal output minus the three fields linking is allowed to move."""
    d = copy.deepcopy(d)
    for p in d["scored_proposals"] + d["pattern_proposals"] + d["sequential_proposals"] + \
            d["structural_proposals"]:
        del p["functions"]
        del p["readers"]
        del p["code_hash"]
    return d


@needs_java
def test_item3_rank_neutrality_golden(inp, monkeypatch):
    _off(monkeypatch)
    before = _run(inp)
    monkeypatch.undo()
    after = _run(inp)
    assert _canon(before) == _canon(after)
    moved = [p["state"] for a, b in zip(before["scored_proposals"], after["scored_proposals"])
             for p in (a,) if a["functions"] != b["functions"] or a["readers"] != b["readers"]]
    assert ["fx.Ledger.total"] in moved      # the golden compares a run that actually linked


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
    p = _prop(state=["fx.Loop.x"], functions=["fx.Loop.tick"],
              readers={"fx.Loop.x": ["fx.Loop.tick"]}, structure={"fx.Loop.x": {}})
    c = _cand("fx.Other.y", [_acc("fx.Other.y", "read", "fx.Other.get")])   # raced elsewhere
    _add_proposal_readers([p], _facts(c), _blank_index())
    assert p.readers == {"fx.Loop.x": ["fx.Loop.tick"]}
    assert p.functions == ["fx.Loop.tick"]


def test_item5_preset_loop_readers_union_never_overwrite():
    p = _prop(state=["fx.Loop.x"], functions=["fx.Loop.tick"],
              readers={"fx.Loop.x": ["fx.Loop.tick"]}, structure={"fx.Loop.x": {}})
    c = _cand("fx.Loop.x", [_acc("fx.Loop.x", "read", "fx.Loop.serve"),
                            _acc("fx.Loop.x", "write", "fx.Loop.tick")])
    _add_proposal_readers([p], _facts(c), _blank_index())
    assert p.readers == {"fx.Loop.x": ["fx.Loop.serve", "fx.Loop.tick"]}
    assert p.functions == ["fx.Loop.serve", "fx.Loop.tick"]


def test_item6_guard_skips_a_pure_pattern_proposal_on_a_raced_state():
    p = _prop(state=["fx.Cross.level"], functions=["fx.Cross.drive"], track="pattern", structure={})
    c = _cand("fx.Cross.level", [_acc("fx.Cross.level", "read", "fx.Cross.check"),
                                 _acc("fx.Cross.level", "write", "fx.Cross.drive")])
    _add_proposal_readers([p], _facts(c), _blank_index())
    assert p.readers == {}
    assert p.functions == ["fx.Cross.drive"]


def test_node_init_readers_never_link():
    # uncovered by fixture (no $init exists outside node trees): pinned at the unit level
    p = _prop(state=["nd.App.cache"], functions=["nd.App.serve"], structure={"nd.App.cache": {}})
    c = _cand("nd.App.cache", [_acc("nd.App.cache", "read", "nd.App.$init"),
                               _acc("nd.App.cache", "read", "nd.App.serve")])
    _add_proposal_readers([p], _facts(c), _blank_index())
    assert p.readers == {"nd.App.cache": ["nd.App.serve"]}
    assert p.functions == ["nd.App.serve"]


# ------------------------------------------------------------------ items 8, 9, 10


@needs_java
def test_item8_a_shared_linked_reader_links_companions(inp, tmp_path):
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
    # control: without the linked reader the pair is refused
    p = slices_dir(tmp_path) / "proposals.json"
    data = json.loads(p.read_text())
    for x in data["scored_proposals"]:
        x["functions"] = [f for f in x["functions"] if f != "fx.Pair.total"]
    p.write_text(json.dumps(data))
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

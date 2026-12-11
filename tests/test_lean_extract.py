"""The Lean extractor's document, via the committed facts file, plus regeneration.

Covers the raw document's shape, the trust inventory's plants, the race
rows, join rows and sane positions. Only the regeneration test needs the
toolchain (it rebuilds and re-exports); the rest read `facts.json`.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from conftest import lean_facts_doc, run_lean_exporter

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"
SPAN = Path(__file__).parent / "fixtures" / "lean" / "span"


@pytest.fixture(scope="module")
def raw():
    return lean_facts_doc(FIX)


def test_is_lean_tree_needs_a_package():
    from deixon_engine.index.lean import is_lean_tree
    assert is_lean_tree(FIX)
    assert not is_lean_tree(FIX.parent)
    assert not is_lean_tree(Path(__file__).parent / "fixtures" / "go")


def test_doc_shape(raw):
    assert raw["dxfacts_raw"] == 1 and raw["language"] == "lean"
    fns = {f["q"]: f for f in raw["functions"]}
    assert {"Confirm.incr", "Confirm.readCounter", "Confirm.race"} <= set(fns)
    assert {c["name"] for c in raw["classes"]} >= {"Confirm.Acct", "Confirm.Ledger", "Confirm.Chain"}
    assert raw["files"] and all("error" in f for f in raw["files"])


def test_trust_inventory_plants(raw):
    t = raw["lean_trust"]
    assert t["sorry_direct"] == ["Confirm.badWF", "Confirm.badWF.eq_def", "Confirm.sorryNum"]
    assert t["sorry_trans"] == t["sorry_direct"]
    assert any(u["decl"] == "Confirm.usesAx" and u["axioms"] == ["Confirm.myAx"] for u in t["axioms"])
    assert "Confirm.unsafeWrite" in t["unsafe"]
    assert "Confirm.ploop" in t["partial"]
    assert t["native_lines"].get("Confirm.lean") == [37]
    assert "Confirm.wfLog" not in t["partial"]
    assert "Confirm.badWF" in t["sorry_trans"]
    ext = {e["decl"]: e for e in t["extern"]}
    assert ext["Confirm.goodExt"]["sym"] == "lean_confirm_good"
    assert ext["Confirm.arityExt"]["lean_arity"] == 2
    assert ext["Confirm.missingExt"]["sym"] == "lean_confirm_missing"


def test_race_rows(raw):
    fns = {f["q"]: f for f in raw["functions"]}
    acc = {(a["rw"], a["state"], a["op"]) for a in fns["Confirm.incr"]["accesses"]}
    assert ("read", "VAR(r)", "ST.Ref.get") in acc
    assert ("write", "VAR(r)", "ST.Ref.set") in acc
    assert [(a["rw"], a["state"]) for a in fns["Confirm.readCounter"]["accesses"]] == [("read", "VAR(r)")]
    assert len(raw["starts"]) == 1
    s = raw["starts"][0]
    assert (s["kind"], s["function"], s["targets"]) == ("thread", "Confirm.race", ["Confirm.incr"])


def test_join_rows(raw):
    fns = {f["q"]: f for f in raw["functions"]}
    joins = {(j["function"], j["text"], j["value"]) for j in raw["task_joins"]}
    assert joins == {("Confirm.race", "Task.get", "VAR(t)"),
                     ("Confirm.awaitTask", "Task.get", "VAR(t)"),
                     ("Confirm.waitTask", "IO.wait", "VAR(t)"),
                     ("Confirm.waitAnyTask", "IO.waitAny", "VAR(ts)"),
                     ("Confirm.waitRestTask", "IO.waitAny'", "VAR(ts)")}
    for j in raw["task_joins"]:
        assert j["file"] == "Confirm.lean" and j["line"] == fns[j["function"]]["start"]
    assert "Confirm.runAwait" not in {j["function"] for j in raw["task_joins"]}


def test_positions_point_into_the_fixture(raw):
    for f in raw["functions"]:
        if not f["file"]:
            continue
        p = FIX / f["file"]
        assert p.is_file()
        assert 1 <= f["start"] <= f["end"] <= len(p.read_text().splitlines())
    fns = {f["q"]: f for f in raw["functions"]}
    assert fns["Confirm.sorryNum"]["start"] == 11
    assert fns["Confirm.race"]["file"] == "Confirm.lean"


def test_inputs_and_race_proposal(raw):
    from deixon_engine.facts.raw import inputs_from_raw
    from deixon_engine.survey.slices import propose_slices
    inp = inputs_from_raw(raw, FIX)
    assert inp.language == "lean"
    props = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                           census_risk=inp.census_risk)
    race = [s for s in props if "VAR(r)" in (s.state or [])]
    assert len(race) == 1
    assert set(race[0].functions) >= {"Confirm.incr", "Confirm.readCounter"}
    assert "mutual exclusion" in race[0].properties or "lost update" in race[0].properties


# elaborated hygiene spellings that read as email addresses to the leak
# scans: the committed fixtures store them renamed (review-ordered, so no
# allow-list entry exists); regeneration normalizes fresh output alike.
# Exact tokens only, built without literals (a literal here would trip the
# scan itself) — anything else email-shaped still fails loudly.
def _scrubbed():
    pairs = []
    for n in (1, 2):
        pairs.append(("x%d._" % n + "@" + ".Init.WF", "x%d._AT_.Init.WF" % n))
    return tuple(pairs)


_SCRUBBED = _scrubbed()


def _scrub(doc):
    import json
    text = json.dumps(doc, sort_keys=True)
    for old, new in _SCRUBBED:
        text = text.replace(old, new)
    return text


@pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                    reason="needs the Lean toolchain")
@pytest.mark.parametrize("fix", [FIX, SPAN])
def test_regeneration_matches_checked_in_facts(fix):
    from deixon_engine.index import lean
    lean._ensure_build(fix)
    assert _scrub(run_lean_exporter(fix)) == _scrub(lean_facts_doc(fix))


def test_fixture_lock_keyed_by_root(tmp_path):
    from deixon_engine.index.lean import _fixture_lock_path
    a = tmp_path / "a"
    a.mkdir()
    assert _fixture_lock_path(a) == _fixture_lock_path(a)
    assert _fixture_lock_path(a) != _fixture_lock_path(tmp_path)


def test_ensure_build_takes_the_fixture_lock(tmp_path, monkeypatch):
    import subprocess
    from contextlib import contextmanager

    import deixon_engine.registry.folder as folder
    from deixon_engine.index import lean
    events = []
    monkeypatch.setattr("shutil.which", lambda c: "/fake/lake" if c == "lake" else None)

    def fake_run(cmd, **kw):
        events.append(("run", kw.get("cwd")))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subprocess.run", fake_run)

    @contextmanager
    def fake_lock(path):
        events.append(("lock", str(path)))
        yield

    monkeypatch.setattr(folder, "locked_file", fake_lock)
    lean._ensure_build(tmp_path)
    assert events == [("lock", str(lean._fixture_lock_path(tmp_path))), ("run", tmp_path)]


def test_fixture_lock_excludes(tmp_path):
    import errno
    import fcntl

    from deixon_engine.index.lean import _fixture_lock_path
    from deixon_engine.registry.folder import locked_file
    p = tmp_path / "x"
    p.mkdir()
    with locked_file(_fixture_lock_path(p)):
        with open(_fixture_lock_path(p), "a+b") as f:
            with pytest.raises(OSError) as e:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            assert e.value.errno in (errno.EACCES, errno.EAGAIN)


def test_the_committed_export_carries_source_hashes(raw):
    """Option D step 2 shape: a provenance stamp and one hash per source, equal to what ingestion
    recomputes (``lean_hash.source_hash_int``) — a hashless document is refused by the choke."""
    from deixon_engine.index.lean_hash import source_hash_int
    assert raw["provenance"] == {"reader": "lean-extract"}
    rels = sorted(f["path"] for f in raw["files"])
    assert sorted(raw["source_hashes"]) == rels
    for rel in rels:
        assert raw["source_hashes"][rel] == "%016x" % source_hash_int((FIX / rel).read_bytes()), rel


@pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                    reason="needs the Lean toolchain")
def test_the_exporter_hashes_the_bytes_ingestion_will():
    """The regenerating e2e's hash half: a fresh export's hashes are the ones ``source_hash_int``
    computes over the tree, so the person's command and the choke cannot drift apart."""
    from deixon_engine.index import lean
    from deixon_engine.index.lean_hash import source_hash_int
    lean._ensure_build(FIX)
    fresh = run_lean_exporter(FIX)
    assert fresh["source_hashes"] == {rel: "%016x" % source_hash_int((FIX / rel).read_bytes())
                                      for rel in fresh["source_hashes"]}

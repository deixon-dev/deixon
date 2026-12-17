"""Slice (d): the requirement <-> property provenance map and report.

One block per change: every intent item mapped to its property binding and verdict, or labelled
``unformalizable`` with the person's recorded yes; every finding (a touched or affected slice, a broken or
restored property) mapped to the intent item that requests it, or labelled ``unrequested change``; and the
recorded gaps/questions/answers from piece (a) with their origins. ``review_diff`` and ``gate_change`` carry
the block; there is no separate report file.

Rule 12, executable: each ``MUTATIONS`` row patches one anchor in a copy of the engine and runs the one
named test in a subprocess; ``test_mutations_replay`` drives every row and runs an unpatched control.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.review import ReviewRefused
from deixon_engine.review.diff import _origins, _read_intent, review
from deixon_engine.review.provenance import (UNREQUESTED_CHANGE, map_implication, map_proposal,
                                             provenance, questions_provenance, requirement_property_map)

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
FIX = ROOT / "tests" / "fixtures" / "python" / "touched"


def _item(**kw) -> dict:
    base = {"id": "I1", "text": "the change", "status": "grounded"}
    base.update(kw)
    return base


# ---------------------------------------------------------------- the requirement <-> property map

def test_requirement_property_map_maps_every_item():
    items = [
        _item(id="I1", property={"id": "P", "kind": "bugfix",
                                 "base": {"fails": True}, "head": {"holds": True}}),
        _item(id="I2", property={"id": "Q", "kind": "feature",
                                 "head": {"holds": True, "witness": {"trace": ["s0"]}}}),
        _item(id="I3", status="unformalizable", reason="fast has no bound",
              acceptance={"by": "the person", "date": "2026-12-17",
                          "decided_by": {"action": "accept", "request_id": "r", "client": "c"}}),
    ]
    m = requirement_property_map(items)
    assert set(m) == {"I1", "I2", "I3"}
    assert m["I1"]["verdict"] == "PASS" and m["I1"]["property"]["id"] == "P"
    assert m["I2"]["verdict"] == "PASS" and m["I2"]["property"]["id"] == "Q"
    assert m["I3"]["verdict"] == "not-checked" and m["I3"]["unformalizable"] is True
    assert m["I3"]["person_accepted"] is True and m["I3"]["property"] is None


def test_unformalizable_without_persons_yes_is_labelled_and_never_a_property():
    m = requirement_property_map([_item(status="unformalizable", reason="fast has no bound")])
    e = m["I1"]
    assert e["unformalizable"] is True and e["person_accepted"] is False
    assert e["property"] is None and e["verdict"] == "not-checked"
    assert "contributes no property" in e["reason"]


# ---------------------------------------------------------------- finding -> intent item mapping

def test_map_proposal_grounds_by_slice_and_catalogue_property():
    items = [
        _item(id="I1", grounding={"slices": ["S1"], "bundles": []}),
        _item(id="I2", properties=["mutual exclusion"]),
        _item(id="I3", properties=["lost update"]),
    ]
    assert map_proposal({"id": "S1", "properties": []}, items) == ["I1"]
    assert map_proposal({"id": "S2", "properties": ["mutual exclusion"]}, items) == ["I2"]
    grounds = {"I3": {"grounded_by": {"slices": {"S3": ["lost update"]}, "bundles": {}}}}
    assert map_proposal({"id": "S3", "properties": []}, items, grounds) == ["I3"]


def test_map_proposal_unmapped_is_empty():
    assert map_proposal({"id": "S9", "properties": []}, [_item()]) == []


def test_map_implication_matches_the_property_binding():
    items = [_item(property={"id": "Golden.X", "kind": "feature"})]
    assert map_implication({"property": "Golden.X"}, items) == ["I1"]
    assert map_implication({"property": "Golden.Y"}, items) == []


# ---------------------------------------------------------------- the block, and the unrequested-change label

def test_provenance_labels_unmapped_findings_unrequested_change():
    items = [_item(grounding={"slices": ["S1"], "bundles": []})]
    block = provenance(
        items,
        proposals=[{"id": "S1", "how": "writes its state"},
                   {"id": "S2", "how": "writes its state"}],
        implications=[{"spec": "x", "property": "P", "effect": "breaks"}])
    proposals = block["findings"]["proposals"]
    assert proposals[0]["intent_items"] == ["I1"] and "origin" not in proposals[0]
    assert proposals[1]["intent_items"] == [] and proposals[1]["origin"] == UNREQUESTED_CHANGE
    [imp] = block["findings"]["implications"]
    assert imp["intent_items"] == [] and imp["origin"] == UNREQUESTED_CHANGE
    assert block["requirement_property_map"]["I1"]["id"] == "I1"


def test_questions_provenance_records_each_origin(tmp_path):
    from deixon_engine.refine.questions import QuestionLog
    QuestionLog(tmp_path).ask("gap", "When does a loan become overdue?", ["R1"])
    QuestionLog(tmp_path).ask("unformalizable", "Is 'fast' bounded?", [])
    qs = questions_provenance(tmp_path)
    assert any(v["kind"] == "gap" and v["origin"] == "checker" for v in qs.values())
    assert any(v["kind"] == "unformalizable" and v["origin"] == "agent" for v in qs.values())


def test_origins_counts_unrequested_change():
    out = {"modules": [], "touched_proposals": {"proposals": []},
           "provenance": {"findings": {"proposals": [{"id": "S2", "origin": UNREQUESTED_CHANGE}],
                                       "implications": [{"origin": UNREQUESTED_CHANGE}]}}}
    o = _origins(out)
    assert o["counts"].get(UNREQUESTED_CHANGE) == 2
    assert f"2 {UNREQUESTED_CHANGE}" in o["summary"]


# ---------------------------------------------------------------- refusals

def test_read_intent_refuses_missing_unreadable_or_invalid(tmp_path):
    with pytest.raises(ReviewRefused, match="not a file"):
        _read_intent(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(ReviewRefused, match="cannot read intent"):
        _read_intent(bad)
    invalid = tmp_path / "invalid.json"
    invalid.write_text(json.dumps({"kind": "bogus"}))
    with pytest.raises(ReviewRefused, match="invalid intent"):
        _read_intent(invalid)


# ---------------------------------------------------------------- review_diff carries the block

def _intent(tmp_path: Path, items: list[dict]) -> Path:
    p = tmp_path / "intent.json"
    p.write_text(json.dumps({"kind": "feature", "prose": "a change", "items": items}))
    return p


def test_review_carries_provenance_and_maps_touched_proposal(tmp_path):
    intent = _intent(tmp_path, [_item(id="I1", grounding={"slices": ["sl-15abba112f"], "bundles": []})])
    r = review(FIX / "base", FIX / "head", service="svc", intent=intent)
    assert r["provenance"] is not None
    proposals = r["provenance"]["findings"]["proposals"]
    assert any(p["id"] == "sl-15abba112f" and p["intent_items"] == ["I1"] for p in proposals)
    assert r["provenance"]["requirement_property_map"]["I1"]["verdict"] == "BLOCK"  # unrefined


def test_review_labels_a_finding_no_item_requests(tmp_path):
    intent = _intent(tmp_path, [_item(id="I1", grounding={"slices": ["S9"], "bundles": []})])
    r = review(FIX / "base", FIX / "head", service="svc", intent=intent)
    proposals = r["provenance"]["findings"]["proposals"]
    assert any(p["id"] == "sl-15abba112f" and p["origin"] == UNREQUESTED_CHANGE for p in proposals)
    assert UNREQUESTED_CHANGE in r["origins"]["summary"]


def test_review_without_intent_has_no_provenance_block():
    r = review(FIX / "base", FIX / "head", service="svc")
    assert r["provenance"] is None


# ---------------------------------------------------------------- gate_change carries the block

def test_gate_carries_provenance_and_maps_the_affected_slice(tmp_path):
    from deixon_engine.index.python import build_index
    from deixon_engine.survey.gate import gate
    from deixon_engine.survey.store import SpecStore

    T_PY = """import threading

bus = None

def setup():
    bus.connect(handler)
    t = threading.Thread(target=handler)
    t.start()

def handler(event):
    print(event)
"""
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "t.py").write_text(T_PY)
    index = build_index(tmp_path)
    mod = next(s.name for s in index.symbols.values() if s.kind == "module" and s.file == "pkg/t.py")
    store = SpecStore(tmp_path / "store")
    snap = {"proposals": [{"id": "S1", "functions": [f"{mod}.setup"], "modules": [mod],
                           "meta_patterns": ["mutual-exclusion"]}], "pattern_proposals": []}
    fp = store.save_snapshot(tmp_path, snap)["fingerprint"]
    diff = "--- a/pkg/t.py\n+++ b/pkg/t.py\n@@ -7,1 +7,1 @@\n"
    intent = tmp_path / "intent.json"
    intent.write_text(json.dumps({"kind": "feature", "prose": "add a worker", "items": [
        {"id": "I1", "text": "one holder", "properties": ["mutual-exclusion"],
         "status": "grounded", "grounding": {"slices": ["S1"], "bundles": []},
         "property": {"id": "Golden.mutual-exclusion", "kind": "feature",
                      "head": {"holds": True, "witness": {"trace": ["s0", "s1"]}}}}]}))
    report = gate(store=store, baseline=fp, root=tmp_path, diff=diff, intent_path=intent)
    assert report["provenance"] is not None
    assert report["provenance"]["requirement_property_map"]["I1"]["verdict"] == "PASS"
    proposals = report["provenance"]["findings"]["proposals"]
    assert any(p["id"] == "S1" and p["intent_items"] == ["I1"] for p in proposals)


# ---------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "invalid-intent-refusal-removed": (
        "review/diff.py",
        '        raise ReviewRefused("invalid intent: " + "; ".join(errors))\n',
        '        pass  # mutation: an invalid intent record is read, not refused\n',
        "test_read_intent_refuses_missing_unreadable_or_invalid",
    ),
    "unrequested-label-dropped": (
        "review/provenance.py",
        '    entry = {"id": proposal.get("id"), "how": proposal.get("how"), "intent_items": mapped}\n'
        '    if not mapped:\n'
        '        entry["origin"] = UNREQUESTED_CHANGE\n',
        '    entry = {"id": proposal.get("id"), "how": proposal.get("how"), "intent_items": mapped}\n'
        '    if False:  # mutation: an unmapped finding is not labelled\n'
        '        entry["origin"] = UNREQUESTED_CHANGE\n',
        "test_provenance_labels_unmapped_findings_unrequested_change",
    ),
    "unformalizable-person-yes-dropped": (
        "review/provenance.py",
        '            entry["person_accepted"] = person_accepted(it)\n',
        '            entry["person_accepted"] = True  # mutation: the person\'s yes is always recorded\n',
        "test_unformalizable_without_persons_yes_is_labelled_and_never_a_property",
    ),
    "review-provenance-unwired": (
        "review/diff.py",
        '    provenance_block = provenance(\n'
        '        intent_record["items"],\n'
        '        proposals=tp["proposals"],\n'
        '        implications=implications,\n'
        '        grounds=None,\n'
        '        root=str(base_root)) if intent_record is not None else None\n',
        '    provenance_block = None  # mutation: the review never carries the provenance block\n',
        "test_review_carries_provenance_and_maps_touched_proposal",
    ),
    "gate-provenance-unwired": (
        "survey/gate.py",
        '            provenance_block = provenance(\n'
        '                intent["items"],\n'
        '                proposals=[{"id": a["id"], "how": a.get("tier", "affected")} for a in mapping["affected"]],\n'
        '                implications=(),\n'
        '                grounds=grounds,\n'
        '                root=root)\n',
        '            provenance_block = None  # mutation: the gate never carries the provenance block\n',
        "test_gate_carries_provenance_and_maps_the_affected_slice",
    ),
    "origins-unrequested-not-counted": (
        "review/diff.py",
        '    for f in (out.get("provenance") or {}).get("findings", {}).get("proposals") or []:\n',
        '    for f in []:  # mutation: provenance proposal findings are not counted as unrequested change\n',
        "test_origins_counts_unrequested_change",
    ),
}


def test_mutations_are_six_rows_with_unique_anchors():
    assert set(MUTATIONS) == {
        "invalid-intent-refusal-removed",
        "unrequested-label-dropped",
        "unformalizable-person-yes-dropped",
        "review-provenance-unwired",
        "gate-provenance-unwired",
        "origins-unrequested-not-counted",
    }
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

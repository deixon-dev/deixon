"""Intent item -> falsifiable property binding (piece b): PASS/BLOCK per item from a property's
verdicts, never from the item's own status string.

An item's ``property`` is the falsifiable binding: a bug-fix item passes only when its property is
violated at base and clean at head; a feature item only when clean at head with a witness (a vacuous
hold is not a witness). An item with no binding reads BLOCK ``unrefined``; a binding with no verdict
reads BLOCK ``unverified``; an unformalizable item is declared not-checked and contributes no property.
The merge gate reports that per-item verdict column alongside the existing structural grounding.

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

from deixon_engine.survey.intent import item_verdict, validate_intent

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()


def _item(**kw) -> dict:
    base = {"id": "i1", "text": "the change", "status": "grounded"}
    base.update(kw)
    return base


# ---------------------------------------------------------------- the binding mapping

def test_bugfix_passes_only_when_fails_at_base_and_holds_at_head():
    binding = {"id": "P", "kind": "bugfix", "base": {"fails": True}, "head": {"holds": True}}
    assert item_verdict(_item(property=binding))["verdict"] == "PASS"
    assert item_verdict(_item(property={**binding, "head": {"holds": False}}))["verdict"] == "BLOCK"
    assert item_verdict(_item(property={**binding, "base": {"fails": False}}))["verdict"] == "BLOCK"


def test_feature_passes_only_when_clean_at_head_with_witness():
    binding = {"id": "P", "kind": "feature",
               "head": {"holds": True, "witness": {"trace": ["s0", "s1"]}}}
    assert item_verdict(_item(property=binding))["verdict"] == "PASS"
    assert item_verdict(_item(property={**binding, "head": {"holds": True}}))["verdict"] == "BLOCK"
    assert item_verdict(_item(property={**binding, "head": {"holds": False}}))["verdict"] == "BLOCK"


def test_bugfix_missing_verdict_reads_unverified():
    v = item_verdict(_item(property={"id": "P", "kind": "bugfix", "base": {"fails": True}}))
    assert v["verdict"] == "BLOCK" and v["checked"] is False
    assert "unverified" in v["reason"]


def test_feature_missing_verdict_reads_unverified():
    v = item_verdict(_item(property={"id": "P", "kind": "feature", "head": {}}))
    assert v["verdict"] == "BLOCK" and "unverified" in v["reason"]


def test_feature_hold_without_witness_reads_block():
    v = item_verdict(_item(property={"id": "P", "kind": "feature", "head": {"holds": True}}))
    assert v["verdict"] == "BLOCK" and "no witness" in v["reason"]


def test_feature_truthy_non_shape_witness_reads_block():
    # a truthy value that is not a run/falsifiable assert (a bare note, True, an empty trace) is not a witness
    for bad in (True, "note", {}, {"trace": []}, {"trace": "s0"}, 1):
        v = item_verdict(_item(property={"id": "P", "kind": "feature",
                                         "head": {"holds": True, "witness": bad}}))
        assert v["verdict"] == "BLOCK" and "no witness" in v["reason"], bad


def test_no_property_reads_unrefined():
    # a self-mark ("grounded") without any property verdict reads BLOCK, never PASS
    v = item_verdict(_item(status="grounded"))
    assert v["verdict"] == "BLOCK" and "unrefined" in v["reason"]


def test_unformalizable_is_not_checked():
    it = _item(status="unformalizable", reason="fast has no bound")
    v = item_verdict(it)
    assert v["verdict"] == "not-checked" and v["checked"] is False
    assert "contributes no property" in v["reason"]


# ---------------------------------------------------------------- stored format (migration)

def test_validate_intent_still_accepts_records_without_the_new_fields():
    rec = {"kind": "feature", "prose": "x", "items": [
        {"id": "i1", "text": "t", "status": "blocked", "reason": "r"}]}
    assert validate_intent(rec) == []          # structural-only, unrefined — valid, never assumed


def test_validate_intent_checks_the_new_fields():
    rec = {"kind": "feature", "prose": "x", "items": [
        {"id": "i1", "text": "t", "status": "blocked", "reason": "r",
         "requirements": "  ",
         "property": {"id": "P", "kind": "bogus"}}]}
    errs = validate_intent(rec)
    assert any("requirements" in e for e in errs)
    assert any("property.kind" in e for e in errs)


# ---------------------------------------------------------------- the gate reads verdicts

def test_gate_reports_per_item_verdicts_from_verdicts_not_self_marks(tmp_path):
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
    # a self-marked "grounded" item whose property verdict is BLOCK (a vacuous hold, no witness)
    intent.write_text(json.dumps({"kind": "feature", "prose": "add a worker", "items": [
        {"id": "I1", "text": "one holder", "properties": ["mutual-exclusion"],
         "status": "grounded", "grounding": {"slices": ["S1"], "bundles": []},
         "property": {"id": "Golden.mutual-exclusion", "kind": "feature",
                      "head": {"holds": True}}}]}))
    report = gate(store=store, baseline=fp, root=tmp_path, diff=diff, intent_path=intent)
    assert report["verdict"] == "BLOCK"                       # the self-mark does not override the verdict
    assert report["guardrails"]["items"]["I1"]["verdict"] == "BLOCK"
    assert any("no witness" in r for r in report["reasons"])
    # the same item with a witness passes, and the verdict column says so
    intent.write_text(json.dumps({"kind": "feature", "prose": "add a worker", "items": [
        {"id": "I1", "text": "one holder", "properties": ["mutual-exclusion"],
         "status": "grounded", "grounding": {"slices": ["S1"], "bundles": []},
         "property": {"id": "Golden.mutual-exclusion", "kind": "feature",
                      "head": {"holds": True, "witness": {"trace": ["s0", "s1"]}}}}]}))
    report = gate(store=store, baseline=fp, root=tmp_path, diff=diff, intent_path=intent)
    assert report["verdict"] == "PASS"
    assert report["guardrails"]["items"]["I1"]["verdict"] == "PASS"


# ---------------------------------------------------------------- check_grounding grounds feature items (piece b)

def _stage_counter_feature(tmp_path: Path):
    """Stage the feat-grounded fixture with its published interface and a ``@req``-tagged property, so a
    feature intent item can ground its property against the delta requirement model."""
    import shutil
    fix = ROOT / "tests" / "fixtures" / "fx" / "feat-grounded"
    home = tmp_path / ".deixon" / "features" / "counter-feat"
    home.mkdir(parents=True)
    for f in ("CounterI.tla", "FeatureCheck.tla", "FeatureCheck.cfg", "golden.json", "requirements.md"):
        shutil.copy(fix / f, home / f)
    store = tmp_path / ".deixon" / "interfaces" / "counter"
    store.mkdir(parents=True)
    shutil.copy(fix / "CounterI.tla", store / "CounterI.tla")
    p = home / "FeatureCheck.tla"
    p.write_text(p.read_text().replace("\\* R1, checked against",
                                       "\\* @req R1\n\\* R1, checked against"))
    p.write_text(p.read_text().replace("Rising == [][n' >= n]_n",
                                       "Rising == [][n' >= n]_n\n\nTypesOK == n \\in 0..2"))
    c = home / "FeatureCheck.cfg"
    c.write_text(c.read_text() + "INVARIANT TypesOK\n")
    return tmp_path, home


def test_read_intent_refuses_a_missing_unreadable_or_invalid_record(tmp_path):
    from deixon_engine.workflow.grounding import GroundingRefused, _read_intent
    with pytest.raises(GroundingRefused, match="not a file"):
        _read_intent(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(GroundingRefused, match="cannot read intent"):
        _read_intent(bad)
    invalid = tmp_path / "invalid.json"
    invalid.write_text(json.dumps({"kind": "bogus"}))
    with pytest.raises(GroundingRefused, match="invalid intent"):
        _read_intent(invalid)


def test_check_grounding_grounds_feature_item_against_delta_properties(tmp_path):
    from deixon_engine.errors import Refusal
    from deixon_engine.workflow.grounding import check_grounding
    root, home = _stage_counter_feature(tmp_path)
    intent = tmp_path / "intent.json"

    def _call():
        return check_grounding(root, "counter-feat", home / "FeatureCheck.tla",
                               home / "FeatureCheck.cfg", store=home / "golden.json", intent=intent)

    intent.write_text(json.dumps({"kind": "feature", "prose": "counter rises", "items": [
        {"id": "I1", "text": "rising", "status": "grounded",
         "grounding": {"slices": ["S1"], "bundles": []},
         "requirements": "requirements.md",
         "property": {"id": "Rising", "kind": "feature",
                      "head": {"holds": True, "witness": {"trace": ["s0", "s1"]}}}}]}))
    out = _call()
    assert out["intent_items"]["I1"]["grounded"] is True
    assert out["intent_items"]["I1"]["property"] == "Rising"
    assert out["intent_items"]["I1"]["requirements"] == "requirements.md"
    # a feature item whose property names no @req property of the delta model is refused, never assumed
    intent.write_text(json.dumps({"kind": "feature", "prose": "counter rises", "items": [
        {"id": "I1", "text": "rising", "status": "grounded",
         "grounding": {"slices": ["S1"], "bundles": []},
         "property": {"id": "NotAProperty", "kind": "feature",
                      "head": {"holds": True, "witness": {"trace": ["s0", "s1"]}}}}]}))
    with pytest.raises(Refusal, match="not grounded"):
        _call()


# ---------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "bugfix-unverified-guard-removed": (
        "survey/intent.py",
        "        if fails_at_base is None or holds_at_head is None:\n",
        "        if False:  # mutation: a bug-fix item with no verdict reads checked, not unverified\n",
        "test_bugfix_missing_verdict_reads_unverified",
    ),
    "feature-witness-removed": (
        "survey/intent.py",
        "        if holds_at_head is True and has_witness:\n",
        "        if holds_at_head is True:  # mutation: a vacuous hold counts as a witness\n",
        "test_feature_hold_without_witness_reads_block",
    ),
    "feature-witness-shape-not-validated": (
        "survey/intent.py",
        "    return isinstance(witness, dict) and isinstance(witness.get(\"trace\"), list) and bool(witness[\"trace\"])\n",
        "    return bool(witness)  # mutation: any truthy value (a note or True) counts as a witness\n",
        "test_feature_truthy_non_shape_witness_reads_block",
    ),
    "treat-unformalizable-as-property": (
        "survey/intent.py",
        "    if item.get(\"status\") == \"unformalizable\":\n",
        "    if False:  # mutation: an unformalizable item is read as checkable\n",
        "test_unformalizable_is_not_checked",
    ),
    "report-pass-unrefined": (
        "survey/intent.py",
        '        return {"verdict": "BLOCK", "checked": False,\n'
        '                "reason": "unrefined: no falsifiable property binding"}\n',
        '        return {"verdict": "PASS", "checked": False,  # mutation: an unrefined item passes\n'
        '                "reason": "unrefined: no falsifiable property binding"}\n',
        "test_no_property_reads_unrefined",
    ),
    "grounding-ungrounded-feature-not-refused": (
        "workflow/grounding.py",
        "            if not grounded:\n",
        "            if False:  # mutation: an ungrounded feature property is reported grounded, never refused\n",
        "test_check_grounding_grounds_feature_item_against_delta_properties",
    ),
}


def test_mutations_are_six_rows_with_unique_anchors():
    assert set(MUTATIONS) == {
        "bugfix-unverified-guard-removed",
        "feature-witness-removed",
        "feature-witness-shape-not-validated",
        "treat-unformalizable-as-property",
        "report-pass-unrefined",
        "grounding-ungrounded-feature-not-refused",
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

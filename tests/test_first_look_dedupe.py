"""One ``.deixon`` serves every module beside it, so a shared spec is visited under
each bundle it touches. ``first_look`` used to emit one depth entry per visit (36 entries for 12 pairs, the shared specs
attributed to every bundle that visited them), count
each repeat visit as a cache reuse, and append one recheck per visit to a recorded finding. Now a pair
emits one entry whose bundle list folds every visiting bundle in, and the finding's rechecks hold one
``where`` per pair.

The checker itself is stubbed: these tests pin the report loop (visits, cache counts, emission), not TLC.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from deixon_engine.repro import FindingLog
from deixon_engine.survey import report as flr


MOD = '''import threading


class {name}:
    def __init__(self):
        self._lock = threading.Lock()
        self.val = 0
'''

SPEC = '''---- MODULE Sh ----
EXTENDS Integers
VARIABLE x
Init == x = 0
Next == x' = x + 1
Spec == Init /\\ [][Next]_x
TypeOK == x \\in Nat
====
'''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\n"


def _write(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "a.py").write_text(MOD.format(name="A"))
    (root / "b.py").write_text(MOD.format(name="B"))
    sv = root / ".deixon"
    sv.mkdir(parents=True, exist_ok=True)
    (sv / "Sh.tla").write_text(SPEC)
    (sv / "Sh.cfg").write_text(CFG)
    return root


def _stub(monkeypatch, outcome, calls, *, violated="NoLost", subject="A", falsified=None):
    def fake_check(index, bundle, spec, cfg, profile, timeout=None):
        calls.append(bundle)
        return SimpleNamespace(outcome=outcome, violated=violated, subject=subject, strength=lambda: "spec",
                               falsified={"TypeOK": "m1"} if falsified is None else falsified,
                               unrefuted=()), object(), []

    monkeypatch.setattr(flr, "check_module_spec", fake_check)
    monkeypatch.setattr(flr, "run_warnings", lambda run, mod, cfg: [])


def test_a_shared_spec_emits_one_entry_with_every_bundle(tmp_path, monkeypatch):
    calls = []
    _stub(monkeypatch, "holds", calls)
    out = flr.first_look(_write(tmp_path / "sh"), service="svc")
    assert len(calls) == 1, calls   # the pair is checked once
    checked = out["depth"]["checked"]
    assert len(checked) == 1, checked
    assert sorted(checked[0]["bundle"]) == ["a", "b"], checked[0]
    assert (out["budget"]["rechecked"], out["budget"]["reused_from_cache"]) == (1, 0)


def test_a_shared_violation_is_explained_once(tmp_path, monkeypatch):
    calls = []
    _stub(monkeypatch, "violated", calls)
    out = flr.first_look(_write(tmp_path / "sh"), service="svc")
    assert len(out["depth"]["checked"]) == 1
    section2 = out["sections"]["2_model_level_findings"]
    assert len(section2) == 1, section2
    assert sorted(section2[0]["bundle"]) == ["a", "b"], section2[0]


def test_a_recorded_finding_is_rechecked_once_per_pair(tmp_path, monkeypatch):
    root = _write(tmp_path / "sh")
    FindingLog(root).report(title="t", status="model-level finding", subject="A", property="NoLost",
                            catalogue="atomicity")
    calls = []
    _stub(monkeypatch, "violated", calls)
    out = flr.first_look(root, service="svc")
    (checked,) = out["depth"]["checked"]
    assert checked["explained_by"] == "a recorded model-level finding (section 2)"
    (entry,) = [e for e in out["sections"]["2_model_level_findings"] if e["source"] == "report_finding"]
    assert len(entry["rechecked"]) == 1, entry["rechecked"]
    assert sorted(entry["rechecked"][0]["bundle"]) == ["a", "b"], entry["rechecked"][0]


def test_ow1_a_shared_vacuous_spec_leaves_every_bundle_it_serves_owed(tmp_path, monkeypatch):
    """The one check of a shared spec decides every bundle it serves; vacuous, all stay owed."""
    calls = []
    _stub(monkeypatch, "clean", calls, falsified={})
    out = flr.first_look(_write(tmp_path / "sh"), service="svc")
    owed = {o["module"]: o["reason"] for o in out["depth"]["owed"]}
    assert set(owed) >= {"a", "b"} and all("no property was shown able to fail" in owed[m] for m in ("a", "b"))


def test_ow1_a_shared_real_spec_clears_every_bundle_it_serves(tmp_path, monkeypatch):
    calls = []
    _stub(monkeypatch, "clean", calls)
    out = flr.first_look(_write(tmp_path / "sh"), service="svc")
    assert not {"a", "b"} & {o["module"] for o in out["depth"]["owed"]}

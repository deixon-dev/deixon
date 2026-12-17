"""Counterexample bound minimisation (design 2026-12-16-counterexample-minimisation).

``minimise_bounds`` lowers a cfg's numeric bounds one step at a time, re-running the checker
at each step, and reports the smallest configuration at which the same violation still
reproduces. The verdict never changes; only the reported config shrinks. A search the budget
stops reports the original bounds and says so, never a runner-up called minimal.
"""

import shutil
import tempfile
from pathlib import Path

import pytest

from deixon_engine.falsify import minimise_bounds, run_variant
from deixon_engine.repro import FindingLog
from deixon_engine.tla.cfg import TlcConfig, load_cfg
from deixon_engine.tla.text import load_module

# violation needs x to reach AtLeast, with Max as the room: survives at Max=3, vanishes at Max=2
THREADS = """---- MODULE ThreadsMin ----
EXTENDS Naturals
CONSTANT Threads
VARIABLES x
vars == <<x>>
Init == x = 0
Step == x < Threads /\\ x' = x + 1
Top == x = Threads /\\ UNCHANGED x
Next == Step \\/ Top
Spec == Init /\\ [][Next]_vars
TypeOK == x \\in 0..Threads
Enough == x # 3
====
"""
THREADS_CFG = "SPECIFICATION Spec\nCONSTANT Threads = 5\nINVARIANT TypeOK\nINVARIANT Enough\n"


def _run(mod, cfg):
    return run_variant(mod, mod.text, cfg, timeout=120, deadlock=True)


def _threads(tmp_path, value=5):
    (tmp_path / "ThreadsMin.tla").write_text(THREADS)
    (tmp_path / "ThreadsMin.cfg").write_text(THREADS_CFG.replace("Threads = 5", f"Threads = {value}"))
    return load_module(tmp_path / "ThreadsMin.tla"), load_cfg(tmp_path / "ThreadsMin.cfg")


def test_violation_surviving_at_threads_3_reports_3_as_minimal(tmp_path):
    mod, cfg = _threads(tmp_path)
    base = _run(mod, cfg)
    assert (base.outcome, base.violated) == ("invariant", "Enough")
    m = minimise_bounds(mod, cfg, base, timeout=120)
    assert m.status == "minimal" and m.shortened is True
    assert m.bounds == {"Threads": "3"} and m.original == {"Threads": "5"}
    assert "Threads 5 -> 3" in m.note and m.runs >= 3
    # the reported bound in fact reproduces, and one lower in fact holds: not a stale run
    low = TlcConfig(**{**cfg.__dict__, "constants": {"Threads": "3"}})
    assert (_run(mod, low).outcome, _run(mod, low).violated) == ("invariant", "Enough")
    lower = TlcConfig(**{**cfg.__dict__, "constants": {"Threads": "2"}})
    assert _run(mod, lower).outcome == "clean"


def test_minimal_bound_is_unchanged_when_already_lowest(tmp_path):
    mod, cfg = _threads(tmp_path, value=3)
    m = minimise_bounds(mod, cfg, _run(mod, cfg), timeout=120)
    assert m.status == "minimal" and m.shortened is False
    assert m.bounds == {"Threads": "3"} and m.runs == 1


def test_budget_stopped_search_reports_original_and_says_so(tmp_path):
    mod, cfg = _threads(tmp_path)
    m = minimise_bounds(mod, cfg, _run(mod, cfg), timeout=120, budget=1)
    assert m.status == "budget-stopped" and m.shortened is False
    assert m.bounds == m.original == {"Threads": "5"} and m.runs == 1
    assert "not minimised" in m.note and "minimal" not in m.note.rsplit("not minimised", 1)[0].split("bounds are reported, not ")[-1]


def test_deadline_stopped_search_is_budget_stopped(tmp_path):
    import time
    mod, cfg = _threads(tmp_path)
    m = minimise_bounds(mod, cfg, _run(mod, cfg), timeout=120, deadline=time.monotonic() - 1)
    assert m.status == "budget-stopped" and m.bounds == m.original and m.runs == 0


def test_no_violation_and_no_numeric_bound_are_unchanged(tmp_path):
    mod, cfg = _threads(tmp_path, value=2)          # Enough holds at Threads=2
    base = _run(mod, cfg)
    assert base.outcome == "clean"
    m = minimise_bounds(mod, cfg, base, timeout=120)
    assert m.status == "unchanged" and m.shortened is False and m.bounds == {"Threads": "2"}

    bare = TlcConfig(specification="Spec", constants={"Names": "{a, b}"}, invariants=["Enough"])
    m2 = minimise_bounds(mod, bare, _run(mod, cfg), timeout=120)
    assert m2.status == "unchanged" and m2.bounds == {"Names": "{a, b}"}


def test_hidden_above_minimises_to_its_planted_bound(fix, tmp_path):
    d = tmp_path / "ha"
    d.mkdir()
    for f in (fix / "seeded").glob("HiddenAbove.*"):
        shutil.copy(f, d)
    (d / "HiddenAbove.cfg").write_text(
        (fix / "seeded" / "HiddenAbove.cfg").read_text().replace("Max = 3", "Max = 5"))
    mod, cfg = load_module(d / "HiddenAbove.tla"), load_cfg(d / "HiddenAbove.cfg")
    base = _run(mod, cfg)
    assert (base.outcome, base.violated) == ("invariant", "NoOverflow")
    m = minimise_bounds(mod, cfg, base, timeout=120)
    assert m.status == "minimal" and m.bounds == {"Max": "4"} and m.shortened is True


def test_a_finding_carries_its_confirmed_minimal_bounds(tmp_path):
    mod, cfg = _threads(tmp_path)
    m = minimise_bounds(mod, cfg, _run(mod, cfg), timeout=120)
    from dataclasses import asdict
    log = FindingLog(tmp_path / "root")
    log.record_confirmation_record({
        "id": "c-min", "verdict": "confirmed", "kind": "undetermined", "kind_reason": "",
        "kind_order": [], "schedule": [], "assumptions": [], "not_checked": [], "depends_on": [],
        "runtime": "cpython3", "minimal_bounds": asdict(m)})
    assert log.confirmed_minimal_bounds("c-min")["bounds"] == {"Threads": "3"}
    assert log.confirmed_minimal_bounds("absent") == {}
    rec = log.report(title="t", status="model-level finding", subject="ThreadsMin",
                     property="Enough", catalogue="data-consistency", confirmation_id="c-min")
    assert rec["minimal_bounds"]["bounds"] == {"Threads": "3"}
    assert rec["minimal_bounds"]["status"] == "minimal"


# --- rule 12: mutation rows. Each mutant must make its named test above go red. ---

MUTATIONS = {
    "reports-the-non-minimal-bound": (
        '    bounds = {**original, **{k: str(v) for k, v in sorted(current.items())}}\n',
        '    bounds = {**original, **{k: str(v) for k, v in sorted(current.items())}}  '
        '# mutation: report the base bound, not the minimal one\n'
        '    bounds = dict(original)\n',
        "test_violation_surviving_at_threads_3_reports_3_as_minimal",
    ),
    "budget-stop-called-minimal": (
        'status="budget-stopped", shortened=False, runs=runs,',
        'status="minimal", shortened=False, runs=runs,  # mutation: a stopped search called minimal\n',
        "test_budget_stopped_search_reports_original_and_says_so",
    ),
    "finding-drops-minimal-bounds": (
        '            if conf.get("minimal_bounds"):\n                rec["minimal_bounds"] = conf["minimal_bounds"]\n',
        '',
        "test_a_finding_carries_its_confirmed_minimal_bounds",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"reports-the-non-minimal-bound", "budget-stop-called-minimal",
                              "finding-drops-minimal-bounds"}
    src = Path(__file__).resolve().parent.parent / "src" / "deixon_engine"
    files = {"reports-the-non-minimal-bound": "falsify.py", "budget-stop-called-minimal": "falsify.py",
             "finding-drops-minimal-bounds": "repro.py"}
    for name, (old, new, test_name) in MUTATIONS.items():
        text = (src / files[name]).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)

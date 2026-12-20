"""The product-SIM single-project log: append/supersede, both read points, and the two refusals.

The log is one append-only ``.deixon/sim-log.jsonl`` per target project, written from existing
artefacts (a person's disposition rulings, and golden intake), read at two points: the proposer
skills surface it, and the golden-review sheet shows the same-problem entries beside the candidate.
The log records; it never decides and never approves, and corrections supersede rather than edit.

The ``MUTATIONS`` rows at the bottom are the rule-12 half: each patches one anchor in a copy of the
engine and runs the one named test in a subprocess. ``test_mutations_replay`` drives every row and
runs an unpatched control first.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import deixon_engine
from deixon_engine.findings.store import DispositionLog
from deixon_engine.guard.jit import (
    SIM_PROBLEMS,
    SimLogRefused,
    _sim_lines,
    _sim_validate,
    append_sim_entry,
    sim_entry_from_intake,
    sim_entry_from_ruling,
    sim_selector_lines,
    sim_surface,
    sync_sim,
)
from deixon_engine.layout import state_path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
ENGINE = Path(deixon_engine.__file__).parent


def _ruling(**overrides):
    line = {"fingerprint": "fp-made-up", "id": "made-up-ruling-id", "disposition": "withdrawn-by-person",
            "who": "A. Person", "round": "r1", "reason": "the detector was noisy here"}
    line.update(overrides)
    return line


def _findings_root(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".deixon" / "findings").mkdir(parents=True)
    return root


def _disposition_log(root: Path) -> DispositionLog:
    return DispositionLog(root / ".deixon" / "findings" / "dispositions.jsonl")


# ----------------------------------------------------------------- negative tests (Rule 2)

def test_sim_writers_and_readers_refuse(tmp_path):
    """The five refusing functions are named inside ``pytest.raises`` (Rule 2)."""
    with pytest.raises(SimLogRefused):
        sim_entry_from_ruling({"fingerprint": "", "id": ""})
    with pytest.raises(SimLogRefused):
        sim_entry_from_intake({"spec": "", "cfg": ""})
    with pytest.raises(SimLogRefused):
        _sim_validate({"id": "x"})
    badline = tmp_path / "badline"
    (badline / ".deixon").mkdir(parents=True)
    (badline / ".deixon" / "sim-log.jsonl").write_text("{not json}\n")
    with pytest.raises(SimLogRefused):
        _sim_lines(badline)
    root = tmp_path / "duplicate"
    good = sim_entry_from_ruling(_ruling())
    append_sim_entry(root, good)
    with pytest.raises(SimLogRefused):
        append_sim_entry(root, good)


# ----------------------------------------------------------------- the log's own discipline

def test_sim_log_path_is_declared():
    assert state_path("/tmp", "sim-log.jsonl").name == "sim-log.jsonl"


def test_entry_from_ruling_copies_predicted():
    e = sim_entry_from_ruling(_ruling(disposition="owner-ruled"))
    assert e["predicted"] == "owner-ruled"          # record-copied, not invented


def test_append_is_append_only(tmp_path):
    root = tmp_path / "project"
    entry = sim_entry_from_ruling(_ruling())
    append_sim_entry(root, entry)
    with pytest.raises(SimLogRefused):
        append_sim_entry(root, entry)


def test_superseded_entry_is_replaced_in_reads(tmp_path):
    root = _findings_root(tmp_path)
    log = _disposition_log(root)
    r1 = log.append(_ruling(disposition="withdrawn-by-person"))
    sync_sim(root)
    id1 = sim_entry_from_ruling(r1)["id"]
    assert id1 in sim_surface(root, "detector precision tuning")
    r2 = log.append(_ruling(disposition="owner-ruled", round="r2", supersedes=r1["id"]))
    sync_sim(root)
    id2 = sim_entry_from_ruling(r2)["id"]
    surface = sim_surface(root, "detector precision tuning")
    assert id2 in surface
    assert id1 not in surface


def test_silence_reads_none(tmp_path):
    assert sim_surface(tmp_path / "empty", "wording") == "none"


def test_entry_from_a_ruling_appears_at_both_read_points(tmp_path):
    root = _findings_root(tmp_path)
    log = _disposition_log(root)
    ruling = log.append(_ruling())
    entry_id = sim_entry_from_ruling(ruling)["id"]
    # read point A: the shared surface the proposer skills name
    surface = sim_surface(root, "detector precision tuning")
    assert surface == f"same-problem tuning memory: {entry_id}"
    # read point B: the selector's review-sheet block beside the candidate
    lines = sim_selector_lines(root, "detector precision tuning")
    assert lines[0] == surface
    assert any(entry_id in ln for ln in lines)


def test_golden_intake_entry_appears_at_both_read_points(tmp_path):
    root = tmp_path / "project"
    entry = sim_entry_from_intake({"spec": "Spec.tla", "cfg": "Spec.cfg", "lang": "tla",
                                   "verdict": "holds"}, ref="abc123", store_name="golden.json")
    append_sim_entry(root, entry)
    assert entry["problem"] == "golden intake"
    surface = sim_surface(root, "golden intake")
    assert entry["id"] in surface
    assert any(entry["id"] in ln for ln in sim_selector_lines(root, "golden intake"))


def test_undeclared_state_refusal_still_fires_for_other_paths():
    with pytest.raises(Exception) as exc:
        state_path("/tmp", "sim-log.jsonl", "deeper")
    assert "undeclared" in str(exc.value).lower() or "sim-log.jsonl" in str(exc.value)
    with pytest.raises(Exception):
        state_path("/tmp", "other.json")


def test_skills_surface_the_sim_log():
    skills = ENGINE / "skills"
    first_look = (skills / "first-look.md").read_text()
    change_guard = (skills / "change-guard.md").read_text()
    for text in (first_look, change_guard):
        assert ".deixon/sim-log.jsonl" in text
        assert "same-problem tuning memory" in text
        assert "not an approval" in text


def test_no_minimum_n_floor_constant_is_encoded():
    """Slice 1 must not pick the promotion floor; entries carry denominator slots for a later gate."""
    src = (ENGINE / "guard" / "jit.py").read_text()
    assert "SIM_MIN" not in src and "MIN_N" not in src
    e = sim_entry_from_ruling(_ruling())
    assert e["observed"]["counts"] == {"confirmed": None, "refuted": None, "n": None}


# ------------------------------------------------------------------ rule 12: mutation rows and replay

MUTATIONS = {
    "ruling-predicted-invented": (
        "guard/jit.py",
        '        "predicted": str(ruling.get("disposition") or "not-recorded"),\n',
        '        "predicted": "invented",\n',
        "test_entry_from_ruling_copies_predicted",
    ),
    "supersede-chain-ignored": (
        "guard/jit.py",
        '    superseded = {e.get("supersedes") for e in lines if e.get("supersedes")}\n',
        '    superseded = set()\n',
        "test_superseded_entry_is_replaced_in_reads",
    ),
    "silence-not-none": (
        "guard/jit.py",
        '    if not entries:\n        return "none"\n',
        '    if not entries:\n        return ""\n',
        "test_silence_reads_none",
    ),
    "append-rewrites-duplicate": (
        "guard/jit.py",
        '    if entry["id"] in ids:\n        raise SimLogRefused(f"a sim entry is written once: {entry[\'id\']}")\n',
        '    if entry["id"] in ids:\n        return entry\n',
        "test_append_is_append_only",
    ),
    "skill-prose-removed": (
        "skills/first-look.md",
        "   - **Same-problem tuning memory.** Read `.deixon/sim-log.jsonl` before you\n"
        "     choose or propose. It is the append-only record the engine writes from\n"
        "     disposition rulings and golden intake; for the problem your proposal\n"
        "     addresses, list the live entries as `same-problem tuning memory: <ids>`,\n"
        "     or say `none` when there are none. The log is a record, not an approval.\n",
        "   - **Same-problem tuning memory.** (removed)\n",
        "test_skills_surface_the_sim_log",
    ),
    "sim-log-undeclared": (
        "layout.py",
        '    (("sim-log.jsonl",), "repo", "tree", "jsonl", "guard/jit.py"),\n',
        "",
        "test_sim_log_path_is_declared",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {
        "ruling-predicted-invented",
        "supersede-chain-ignored",
        "silence-not-none",
        "append-rewrites-duplicate",
        "skill-prose-removed",
        "sim-log-undeclared",
    }
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times"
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
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(selection: str, mutant: Path) -> subprocess.CompletedProcess:
    """Named test(s) of this file, in a subprocess importing the engine from ``mutant`` and never the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", selection, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    errors = [ln.strip() for ln in lines
              if ln.startswith("E ") and ("Error" in ln or "assert " in ln)]
    if errors:
        return errors[-1]
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row fails the test it names; an unpatched copy passes every named test."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

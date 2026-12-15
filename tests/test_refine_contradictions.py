"""Contradiction detection on a constructed contradictory prose pair.

Two requirement sentences that cannot both hold -- R1 "At least one loan is overdue, and every
overdue loan is reported to its member." and R2 "No loan is ever overdue." -- are modelled
faithfully as tagged Alloy facts. ``analyse_alloy`` must report the conflict naming both
requirement ids and both sentences: the unsatisfiable witness's core and the trigger whose
core blames the other requirement both surface as contradictions. ``done`` must refuse the pair.

The pair is shared by the two tests, and a compatible control (two sentences that can both
hold) stays quiet. Covers two ledger rows in this one file: rank 22/C3.2
(``MUTATIONS[contradiction-detector-branch-removed]``) and rank 26/C3.3
(``MUTATIONS[contradictory-pair-read-as-compatible]``), battery cell
``full:tests/test_refine_contradictions.py``.

Rule 12, executable: each ``MUTATIONS`` row patches one anchor in a copy of the engine -- the
anchor is asserted to match the shipped source exactly once -- and runs the one named test in
a subprocess. ``test_mutations_replay`` drives every row and runs an unpatched control first.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from deixon_engine.refine.analysis import RefineFinding, analyse_alloy, done
from deixon_engine.refine.requirements import load_requirements

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

#: the constructed contradictory prose pair: two requirement sentences that cannot both hold
SENTENCE_R1 = "At least one loan is overdue, and every overdue loan is reported to its member."
SENTENCE_R2 = "No loan is ever overdue."
REQUIREMENTS = f"# Loans\n\nR1. {SENTENCE_R1}\nR2. {SENTENCE_R2}\n"

#: each sentence carried faithfully by its tagged fact: a witness exists when either holds
#: alone, and no situation satisfies both
MODEL = """module loans

sig Member {}
sig Loan { member: one Member }
sig Overdue in Loan {}
sig Reported in Member {}

-- @req R1
fact SomeOverdue { some Overdue }

-- @req R1
fact ReportOverdue { all l: Loan | l in Overdue implies l.member in Reported }

-- @req R2
fact NoOverdue { no Overdue }

run Witness {} for 3
"""

#: the control: two sentences that can both hold, modelled faithfully
COMPATIBLE_SENTENCE_R1 = "At least one loan is overdue."
COMPATIBLE_SENTENCE_R2 = "Every overdue loan is reported to its member."
COMPATIBLE_REQUIREMENTS = (
    f"# Loans\n\nR1. {COMPATIBLE_SENTENCE_R1}\nR2. {COMPATIBLE_SENTENCE_R2}\n"
)
COMPATIBLE_MODEL = """module loans_compatible

sig Member {}
sig Loan { member: one Member }
sig Overdue in Loan {}
sig Reported in Member {}

-- @req R1
fact SomeOverdue { some Overdue }

-- @req R2
fact ReportOverdue { all l: Loan | l in Overdue implies l.member in Reported }

run Witness { some Loan } for 3
"""


def _construct_pair(tmp_path: Path) -> tuple[Path, Path]:
    """Write the shared contradictory pair: the requirements document and its Alloy model."""
    model = tmp_path / "loans.als"
    requirements = tmp_path / "requirements.md"
    model.write_text(MODEL)
    requirements.write_text(REQUIREMENTS)
    return model, requirements


def _contradictions_by_requirement(findings: list[RefineFinding]) -> dict[str, list[RefineFinding]]:
    """The contradiction findings grouped by the requirement id each one names."""
    grouped: dict[str, list[RefineFinding]] = {}
    for finding in findings:
        if finding.kind != "contradiction":
            continue
        for rid in finding.requirement_ids:
            grouped.setdefault(rid, []).append(finding)
    return grouped


def test_constructed_contradictory_prose_pair_names_the_ids_and_the_contradiction(tmp_path):
    """Rank 22/C3.2: the two sentences, their ids and the contradiction the detector reports."""
    model, requirements = _construct_pair(tmp_path)
    reqs = load_requirements(requirements)
    assert reqs.sentences() == {"R1": SENTENCE_R1, "R2": SENTENCE_R2}

    report = analyse_alloy(model, requirements)
    contradictions = report.of("contradiction")
    assert contradictions, "the contradictory pair produced no contradiction finding"
    witness_cores = [f for f in contradictions if f.element == "run Witness"]
    assert len(witness_cores) == 1, (
        f"the unsatisfiable-witness contradiction is missing; got "
        f"{[(f.element, f.detail) for f in contradictions]}")
    witness_core = witness_cores[0]
    assert witness_core.requirement_ids == ["R1", "R2"]
    assert witness_core.sentences == {"R1": SENTENCE_R1, "R2": SENTENCE_R2}
    assert witness_core.detail == "no situation satisfies all of: SomeOverdue, NoOverdue"
    assert all(sorted(f.requirement_ids) == ["R1", "R2"] for f in contradictions)

    ok, reasons = done(report, 0)
    assert not ok
    assert any(r.startswith("contradiction: run Witness: no situation satisfies all of:")
               for r in reasons), reasons


def test_the_contradictory_pair_is_reported_by_requirement_id(tmp_path):
    """Rank 26/C3.3: the pair from rank 22 is found by requirement id, never missed as compatible."""
    model, requirements = _construct_pair(tmp_path)
    assert load_requirements(requirements).sentences() == {"R1": SENTENCE_R1, "R2": SENTENCE_R2}

    report = analyse_alloy(model, requirements)
    grouped = _contradictions_by_requirement(report.findings)
    assert set(grouped) == {"R1", "R2"}, f"the contradiction is missed by requirement id: {sorted(grouped)}"
    expected_detail = "R1 and R2 cannot both hold whenever l in Overdue"
    for rid in ("R1", "R2"):
        matches = [f for f in grouped[rid]
                   if f.element == "fact ReportOverdue" and f.detail == expected_detail]
        assert len(matches) == 1, (
            f"{rid}: the trigger-classified contradiction is missing; got "
            f"{[(f.element, f.detail) for f in grouped[rid]]}")
        assert matches[0].sentences == {"R1": SENTENCE_R1, "R2": SENTENCE_R2}
    assert report.of("never-applies") == []


def test_a_compatible_pair_is_not_reported_as_a_contradiction(tmp_path):
    """Control: two sentences that can both hold produce no contradiction and pass done."""
    model = tmp_path / "compatible.als"
    requirements = tmp_path / "compatible.md"
    model.write_text(COMPATIBLE_MODEL)
    requirements.write_text(COMPATIBLE_REQUIREMENTS)
    assert load_requirements(requirements).sentences() == {
        "R1": COMPATIBLE_SENTENCE_R1, "R2": COMPATIBLE_SENTENCE_R2}
    report = analyse_alloy(model, requirements)
    assert report.findings == []
    assert done(report, 0) == (True, [])


# ------------------------------------------------------------------ rule 12: mutation rows and replay

#: Both rows patch ``refine/analysis.py`` in a copy of the engine. The first removes the branch
#: that reports contradictions from unsatisfiable witness cores, so the pair is no longer named
#: with its contradiction. The second makes the trigger classification ignore the requirement
#: blamed by its core, so the contradictory pair is read as a dead rule (compatible) instead.
MUTATIONS = {
    "contradiction-detector-branch-removed": (
        "refine/analysis.py",
        "    for c in run.commands:\n"
        "        if c.check or c.label in questions or c.sat is not False:\n"
        "            continue\n"
        "        for core in all_cores(model, c.label, timeout=timeout):\n",
        "    for c in ():  # mutation: the contradiction detector branch is removed\n"
        "        if c.check or c.label in questions or c.sat is not False:\n"
        "            continue\n"
        "        for core in all_cores(model, c.label, timeout=timeout):\n",
        "test_constructed_contradictory_prose_pair_names_the_ids_and_the_contradiction",
    ),
    "contradictory-pair-read-as-compatible": (
        "refine/analysis.py",
        "                others = [r for r in core_reqs if r not in p.tags.req]\n",
        "                others = []  # mutation: a contradictory pair is read as compatible\n",
        "test_the_contradictory_pair_is_reported_by_requirement_id",
    ),
}


def test_mutations_are_two_rows_with_unique_anchors():
    """One row per rank, both named, and each anchor matches shipped source exactly once."""
    assert set(MUTATIONS) == {
        "contradiction-detector-branch-removed",
        "contradictory-pair-read-as-compatible",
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
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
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
    """Every row makes its named test fail; an unpatched copy passes the control first."""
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

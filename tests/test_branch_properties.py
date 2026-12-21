"""Branch-condition properties as Alloy verdicts: cover, disjoint, implies, unreachable.

Fixtures are small constructed Python trees in the ``test_branch_*`` pattern: a spec whose
``@code`` tags map variables to fields, and guards the ``branches`` shapes decide. Every verdict
comes from ``gates.check_alloy``; a guard with no witness is ``unreachable (no witness)`` with its
fact core, never a cover. Rule 12's replay at the end mutates the witness and region-count paths.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.survey.branch_properties import (
    BranchPropertyRefused,
    branch_properties,
    build_model,
    guard_shapes,
    owns_witness,
)

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

CODE = '''
class Gate:
    def __init__(self):
        self.count = 0
        self.closed = False
        self.done = 0

    def take(self):
        if self.count < 0:
            self.done = 1
        if self.count == 0:
            self.done = 2
        if self.count > 0:
            self.done = 3

    def overlap(self):
        if self.count >= 0:
            self.done = 1
        if self.count > 0:
            self.done = 2

    def dead(self):
        if self.count < 0 and self.count > 0:
            self.done = 1
        if self.count == 0:
            self.done = 2

    def with_call(self):
        if self.ready():
            self.done = 1
        if self.count == 0:
            self.done = 2

    def ready(self):
        return True
'''

SPEC = """---- MODULE Gate ----
EXTENDS Integers
VARIABLES
    \\* @code pkg.gate.Gate.count
    cnt,
    \\* @code pkg.gate.Gate.closed
    closed,
    \\* @code pkg.gate.Gate.done
    x,
    pc
vars == <<cnt, closed, x, pc>>
Init == cnt = 0 /\\ closed = FALSE /\\ x = 0 /\\ pc = [t \\in {"p"} |-> "a"]
Next == UNCHANGED vars
TypeOK == x \\in 0..3 /\\ cnt \\in -3..3
====
"""


def _tree(tmp_path: Path, code: str = CODE):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries
    from deixon_engine.tla.text import read_module

    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "gate.py").write_text(textwrap.dedent(code))
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    return q, read_module(SPEC)


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    return _tree(tmp_path_factory.mktemp("branchprops"))


def test_cover_and_disjoint_hold_over_the_modelled_guards(tree):
    q, mod = tree
    guards, nm = guard_shapes(q, mod, "pkg.gate.Gate.take")
    assert [g["text"] for g in guards] == ["self.count < 0", "self.count == 0", "self.count > 0"]
    assert nm == []
    out = branch_properties(q, mod, "pkg.gate.Gate.take")
    assert out["verdicts"] == {"RegionsCover": "holds", "RegionsDisjoint": "holds"}
    assert out["outcome"] == "clean"
    assert "@code pkg.gate.Gate.take" in out["model"]
    assert "run WitnessG0" in out["model"] and "check RegionsCover" in out["model"]


def test_an_overlapping_pair_is_violated_not_disjoint(tree):
    q, mod = tree
    out = branch_properties(q, mod, "pkg.gate.Gate.overlap")
    assert out["verdicts"]["RegionsDisjoint"] == "violated"
    assert out["verdicts"]["RegionsCover"] == "violated"  # count < 0 is outside both guards


def test_a_guard_that_implies_another_holds_and_its_converse_is_violated(tree):
    q, mod = tree
    guards, _ = guard_shapes(q, mod, "pkg.gate.Gate.overlap")
    assert len(guards) == 2
    out = branch_properties(q, mod, "pkg.gate.Gate.overlap", implies=((1, 0),))
    assert out["verdicts"]["Guard1ImpliesGuard0"] == "holds"
    out = branch_properties(q, mod, "pkg.gate.Gate.overlap", implies=((0, 1),))
    assert out["verdicts"]["Guard0ImpliesGuard1"] == "violated"


def test_an_unreachable_guard_is_reported_with_its_core(tree):
    q, mod = tree
    out = branch_properties(q, mod, "pkg.gate.Gate.dead")
    assert out["outcome"] == "unreachable"
    assert out["verdicts"] == {"WitnessG0": "unreachable (no witness)"}
    assert out["core"] == {"WitnessG0": ["Region0"]}


def test_a_call_guard_is_not_modelled_and_said_so(tree):
    q, mod = tree
    guards, nm = guard_shapes(q, mod, "pkg.gate.Gate.with_call")
    assert [g["text"] for g in guards] == ["self.count == 0"]
    assert nm and "calls code" in nm[0]["why"]
    out = branch_properties(q, mod, "pkg.gate.Gate.with_call")
    assert out["not_modelled"] == nm
    assert out["verdicts"]["RegionsCover"] == "violated"  # over the modelled guard only


def test_no_guard_means_no_model_and_no_verdict():
    guards = []
    with pytest.raises(BranchPropertyRefused, match="no modelled branch condition"):
        build_model(guards)


def test_an_unknown_claim_is_refused():
    g = [{"where": "pkg.mod.Fn:1", "text": "x", "parts": [("n", ("cmp", "==", 0))],
          "function": "pkg.mod.Fn"}]
    with pytest.raises(BranchPropertyRefused, match="unknown branch claim"):
        build_model(g, claims=("complete",))


def test_an_implies_pair_out_of_range_is_refused():
    g = [{"where": "pkg.mod.Fn:1", "text": "x", "parts": [("n", ("cmp", "==", 0))],
          "function": "pkg.mod.Fn"}]
    with pytest.raises(BranchPropertyRefused, match="names guard 3"):
        build_model(g, implies=((0, 3),))


def test_a_function_with_no_decidable_guard_is_refused(tree):
    q, mod = tree
    with pytest.raises(BranchPropertyRefused, match="no modelled branch condition"):
        branch_properties(q, mod, "pkg.gate.Gate.ready")


def test_a_cover_verdict_with_no_witness_is_refused():
    class _Cmd:
        def __init__(self, check, sat):
            self.check, self.sat = check, sat

    assert owns_witness([_Cmd(False, True), _Cmd(True, False)]) is True
    assert owns_witness([_Cmd(True, False)]) is False          # no run at all
    assert owns_witness([_Cmd(False, False), _Cmd(True, False)]) is False  # an unsat witness
    assert owns_witness([]) is False


def test_the_output_carries_no_region_count_or_listing(tree):
    q, mod = tree
    out = branch_properties(q, mod, "pkg.gate.Gate.take")
    assert "regions" not in out
    blob = out["model"] + str(out["verdicts"]) + str(out["guards"]) + str(out["not_modelled"])
    for banned in ("region count", "regions:", "num_regions", '"regions"'):
        assert banned not in blob.lower(), banned


# ---------------------------------------------------------------- rule 12: mutation replay

MUTATIONS = {
    "cover-without-a-witness-reported": (
        "survey/branch_properties.py",
        '    runs = [c for c in commands if not c.check]\n    return bool(runs) and all(c.sat is True for c in runs)\n',
        '    runs = [c for c in commands if not c.check]\n    return True  # mutation: a cover verdict needs no witness\n',
        "test_a_cover_verdict_with_no_witness_is_refused",
    ),
    "region-count-emitted": (
        "survey/branch_properties.py",
        '    return {"model": text, "guards": guards, "not_modelled": not_modelled,\n'
        '            "verdicts": verdicts, "core": core, "bounds": dict(verdict.bounds or {}),\n'
        '            "outcome": verdict.outcome}\n',
        '    return {"model": text, "guards": guards, "not_modelled": not_modelled,\n'
        '            "regions": len(guards),\n'
        '            "verdicts": verdicts, "core": core, "bounds": dict(verdict.bounds or {}),\n'
        '            "outcome": verdict.outcome}  # mutation: an open-ended region count\n',
        "test_the_output_carries_no_region_count_or_listing",
    ),
    "cover-asks-for-inputs-in-no-region": (
        "survey/branch_properties.py",
        '                  "assert RegionsCover { all i: Input | " +\n'
        '                  " or ".join(f"i.in_G{n} = BTrue" for n in range(len(guards))) + " }"]\n',
        '                  "assert RegionsCover { all i: Input | " +\n'
        '                  " or ".join(f"i.in_G{n} = BFalse" for n in range(len(guards))) + " }"]  # mutation: cover over no region\n',
        "test_cover_and_disjoint_hold_over_the_modelled_guards",
    ),
    "disjoint-asks-for-inputs-in-no-region": (
        "survey/branch_properties.py",
        '                         f"(i.in_G{a} = BTrue and i.in_G{b} = BTrue)"\n',
        '                         f"(i.in_G{a} = BTrue or i.in_G{b} = BTrue)"  # mutation: no input in any region\n',
        "test_cover_and_disjoint_hold_over_the_modelled_guards",
    ),
    "implication-read-as-equivalence": (
        "survey/branch_properties.py",
        '        lines.append(f"assert Guard{a}ImpliesGuard{b} {{ all i: Input | i.in_G{a} = BTrue implies i.in_G{b} = BTrue }}")\n',
        '        lines.append(f"assert Guard{a}ImpliesGuard{b} {{ all i: Input | i.in_G{a} = BTrue iff i.in_G{b} = BTrue }}")  # mutation: implication read as equivalence\n',
        "test_a_guard_that_implies_another_holds_and_its_converse_is_violated",
    ),
    "unreachable-core-dropped": (
        "survey/branch_properties.py",
        '        core = {label: [f.name for f in facts] for label, facts in exc.core.items()}\n',
        '        core = {label: [] for label, facts in exc.core.items()}  # mutation: the unreachable core is dropped\n',
        "test_an_unreachable_guard_is_reported_with_its_core",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor_and_a_named_test():
    assert set(MUTATIONS) == {"cover-without-a-witness-reported", "region-count-emitted",
                              "cover-asks-for-inputs-in-no-region", "disjoint-asks-for-inputs-in-no-region",
                              "implication-read-as-equivalence", "unreachable-core-dropped"}
    assert len(MUTATIONS) == 6
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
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
    env["PYTHONPATH"] = f"{mutant}:{ROOT / 'shims' / 'python'}"
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Each row fails its named test; an unpatched copy passes every named test."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _mutant(tmp_path / "control", {})
    for control_name in sorted({row[3] for row in MUTATIONS.values()}):
        healthy = _pytest(control_name, control)
        print(f"\n[mutation] control -> {control_name}: {_summary(healthy.stdout)}")
        assert healthy.returncode == 0, (
            f"the harness fails the control without any mutation: {_summary(healthy.stdout)}\n"
            f"{healthy.stdout[-3000:]}\n{healthy.stderr[-2000:]}")
    assert survived == [], survived

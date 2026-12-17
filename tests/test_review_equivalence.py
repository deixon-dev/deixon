"""Version-to-version behaviour comparison in a change review (``review/equivalence.py``).

For a paired base/head slice, ``review_diff`` asks whether every head trace stays within
the base trace set. The fixtures are constructed Python trees under ``enc/`` (specs in the
module's own ``enc/.deixon/``, where the review discovers them): both specs define
``Bump`` and a located ``Reset`` (resetting writes ``n = 0`` in both trees' code); the
base spec's ``Next`` admits no ``Reset``, the head's does. That new behaviour preserves
every property either spec declares (both are clean under ``TypeOK`` alone) yet diverges
— the case per-property comparison cannot see. ``Reset`` ends at the terminal ``done``
label, so a one-actor confirmation's last-step region is bounded. ``Done`` is enabled at
``"bumped"`` as well as ``"done"`` (``UNCHANGED n``, ``pc' = "done"``): without it the
base spec deadlocks at ``"bumped"`` and the review would report a deadlock-freedom
restore beside the divergence, a different finding than the one under test.

The head-spec mutation (rule 12): deleting ``Reset``'s conjunct from the head spec, or
dropping the equivalence line in ``review/diff.py``, must fail the named tests. An
unconfirmed divergence (the base tree's code has no ``reset``) must never read as a
confirmed ``diverges``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.interfaces import check_version_equivalence
from deixon_engine.errors import SpecError
from deixon_engine.review.diff import review
from deixon_engine.review.equivalence import check_pair, shared_mapping

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

CODE = '''class Pad:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = 1

    def reset(self):
        self.n = 0
'''

# Both versions' reset writes ``n = 0``: the divergence is the base spec's ``Next``
# admitting no Reset step at all, not a code difference. The unconfirmable fixture
# below swaps the head code's reset for a no-op instead.
BASE_CODE = CODE

SPEC = r"""---- MODULE Pad ----
\* @origin agent
\* The pad counter: bump sets it, and the base behaviour stops there.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code enc.pad.Pad.n
    n,
    \* @origin agent
    \* @ghost
    pc

\* @origin agent
vars == <<n, pc>>

\* @origin agent
TypeOK == n \in 0..1 /\ pc \in {"start", "bumped", "done"}

\* @origin agent
Init == n = 0 /\ pc = "start"

\* @origin agent
\* @code enc.pad.Pad.bump
\* @at enc/pad.py: self.n = 1 within Pad.bump
Bump == pc = "start" /\ n' = 1 /\ pc' = "bumped"

\* @origin agent
Done == pc \in {"bumped", "done"} /\ n' = n /\ pc' = "done"

\* @origin agent
Next == NEXT_ACTIONS

\* @origin agent
Spec == Init /\ [][Next]_vars
====
"""

HEAD_SPEC = (SPEC.replace("NEXT_ACTIONS", r"Bump \/ Reset \/ Done")
             .replace("Done ==", r"""\* @origin agent
\* @code enc.pad.Pad.reset
\* @at enc/pad.py: self.n = 0 within Pad.reset
Reset == pc = "bumped" /\ n' = 0 /\ pc' = "done"

Done =="""))

BASE_SPEC = (SPEC.replace("NEXT_ACTIONS", r"Bump \/ Done")
             .replace("Done ==", r"""\* @origin agent
\* @code enc.pad.Pad.reset
\* @at enc/pad.py: self.n = 0 within Pad.reset
\* @not-checked defined and located, but the base Next admits no Reset step
Reset == pc = "bumped" /\ n' = 0 /\ pc' = "done"

Done =="""))

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\n"


def _tree(root: Path, code: str, spec: str) -> Path:
    (root / "enc").mkdir(parents=True, exist_ok=True)
    (root / "enc" / "pad.py").write_text(code)
    (root / "enc" / "__init__.py").write_text("")
    # the review discovers a bundle's specs in its module's own .deixon/ (enc/.deixon)
    dx = root / "enc" / ".deixon"
    dx.mkdir(parents=True, exist_ok=True)
    (dx / "Pad.tla").write_text(spec)
    (dx / "Pad.cfg").write_text(CFG)
    return root


@pytest.fixture()
def trees(tmp_path):
    """A base tree (no reset behaviour) and a head tree (reset added), same spec name."""
    base = _tree(tmp_path / "base", BASE_CODE, BASE_SPEC)
    head = _tree(tmp_path / "head", CODE, HEAD_SPEC)
    return base, head


def _module(res: dict, rel: str = "enc/.deixon/Pad.tla") -> dict:
    return next(m for m in res["modules"] if rel in m["specs"])


# ------------------------------------------------------------------- the wrapper itself

def test_wrapper_clean_when_identical(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    (d / "Pad.tla").write_text(BASE_SPEC)
    (d / "PadBase.tla").write_text(BASE_SPEC)
    (d / "Pad.cfg").write_text(CFG)
    v, run, base_name = check_version_equivalence(d / "PadBase.tla", d / "Pad.tla", d / "Pad.cfg", profile="none")
    assert v.outcome == "clean"
    assert base_name == "Pad"
    assert v.violated is None
    assert run.distinct_states == 3


def test_wrapper_violated_when_head_adds_a_trace(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    (d / "Pad.tla").write_text(HEAD_SPEC)
    (d / "PadBase.tla").write_text(BASE_SPEC)
    (d / "Pad.cfg").write_text(CFG)
    v, run, _ = check_version_equivalence(d / "PadBase.tla", d / "Pad.tla", d / "Pad.cfg", profile="none")
    assert v.outcome == "violated"
    assert v.violated == "RefinesBase"
    assert [s.action for s in run.trace] == ["Init", "Bump", "Reset"]


def test_wrapper_refuses_a_pair_without_a_shared_mapping(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    (d / "Pad.tla").write_text(HEAD_SPEC)
    widened = BASE_SPEC.replace("    n,\n", "    n,\n    extra,\n").replace("vars == <<n, pc>>", "vars == <<n, pc, extra>>")
    (d / "PadBase.tla").write_text(widened)
    (d / "Pad.cfg").write_text(CFG)
    with pytest.raises(SpecError, match="identity mapping"):
        check_version_equivalence(d / "PadBase.tla", d / "Pad.tla", d / "Pad.cfg", profile="none")


def test_shared_mapping_names_the_mismatch():
    from deixon_engine.tla.text import read_module
    a = read_module(BASE_SPEC)
    b = read_module(BASE_SPEC.replace("    n,\n", "    n,\n    extra,\n"))
    assert shared_mapping(a, a) is None
    assert "extra" in (shared_mapping(b, a) or "")


# ------------------------------------------------------------------- check_pair outcomes

def test_head_adding_a_trace_diverges_and_confirms(trees):
    """The head-spec mutation: Reset is a trace the base spec does not admit, in both trees' code."""
    from deixon_engine.index.python import build_index
    base, head = trees
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=build_index(str(base)), head_index=build_index(str(head)))
    assert out["status"] == "diverges"
    entry = out["entry"]
    assert entry["effect"] == "breaks"
    assert entry["origin"] == "introduced"
    assert entry["property"] == "HeadTracesWithinBase"
    assert entry["equivalence"]["status"] == "diverges"
    assert entry["equivalence"]["head_confirmation"]["verdict"] == "confirmed"
    assert entry["equivalence"]["base_confirmation"]["verdict"] == "confirmed"
    steps = entry["counterexample"]["steps"]
    assert any("Reset" in s for s in steps)


def test_unconfirmable_divergence_is_never_confirmed(trees):
    """A head spec with a trace the head code cannot place: diverges-unconfirmed."""
    from deixon_engine.index.python import build_index
    base, head = trees
    # Head spec's Reset cites a write head code does not make (reset is a no-op here):
    # replace head code's reset body with ``pass``. The base side still confirms (base
    # code writes); the head side cannot place the trace, so the pair is unconfirmed.
    (head / "enc" / "pad.py").write_text(
        CODE.replace("    def reset(self):\n        self.n = 0\n", "    def reset(self):\n        pass\n"))
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=build_index(str(base)), head_index=build_index(str(head)))
    assert out["status"] == "diverges-unconfirmed"
    assert out["entry"]["effect"] == "diverges-unconfirmed"
    assert out["entry"]["origin"] is None
    assert out["entry"]["equivalence"]["head_confirmation"]["verdict"] != "confirmed"
    assert out["entry"]["equivalence"]["base_confirmation"]["verdict"] == "confirmed"


def test_divergence_unconfirmed_when_base_cannot_confirm(tmp_path):
    """Mirror of the head-side case: the head trace confirms against head code, but the
    base side cannot confirm it (base reset is a no-op there) — two-sided confirmation
    means the pair is unconfirmed, never a confirmed divergence."""
    from deixon_engine.index.python import build_index
    noop = CODE.replace("    def reset(self):\n        self.n = 0\n", "    def reset(self):\n        pass\n")
    base_spec = BASE_SPEC.replace("@at enc/pad.py: self.n = 0 within Pad.reset",
                                  "@at enc/pad.py: pass within Pad.reset")
    base = _tree(tmp_path / "base", noop, base_spec)
    head = _tree(tmp_path / "head", CODE, HEAD_SPEC)
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=build_index(str(base)), head_index=build_index(str(head)))
    assert out["status"] == "diverges-unconfirmed"
    assert out["entry"]["effect"] == "diverges-unconfirmed"
    assert out["entry"]["origin"] is None
    assert out["entry"]["equivalence"]["head_confirmation"]["verdict"] == "confirmed"
    assert out["entry"]["equivalence"]["base_confirmation"]["verdict"] != "confirmed"


def test_equivalent_carry_bounds(trees):
    """Identical specs: equivalent, and the line carries its bounds (rule: never unqualified)."""
    from deixon_engine.index.python import build_index
    base, head = trees
    (head / "enc" / ".deixon" / "Pad.tla").write_text(BASE_SPEC)
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=build_index(str(base)), head_index=build_index(str(head)))
    assert out["status"] == "equivalent"
    assert "behaviour-preserving within bounds" in out["line"]
    assert "within bounds (" in out["line"]


def test_mismatched_pair_is_omitted_not_passed(tmp_path):
    from deixon_engine.index.python import build_index
    base = _tree(tmp_path / "base", BASE_CODE, BASE_SPEC)
    widened = HEAD_SPEC.replace("    n,\n", "    n,\n    extra,\n").replace("vars == <<n, pc>>", "vars == <<n, pc, extra>>")
    head = _tree(tmp_path / "head", CODE, widened)
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=build_index(str(base)), head_index=build_index(str(head)))
    assert out["status"] == "omitted"
    assert "identity mapping" in out["entry"]["equivalence"]["reason"]


# ------------------------------------------------------------------- review wiring

def test_review_carries_the_equivalence_line(trees):
    base, head = trees
    res = review(base, head, service="enc")
    m = _module(res)
    eq = m["equivalence"]["enc/.deixon/Pad.tla"]
    assert eq["status"] == "diverges"
    assert eq["entry"]["effect"] == "breaks"
    assert eq["entry"]["origin"] == "introduced"
    assert eq["entry"]["equivalence"]["head_confirmation"]["verdict"] == "confirmed"
    assert eq["entry"]["equivalence"]["base_confirmation"]["verdict"] == "confirmed"
    assert any(e["property"] == "HeadTracesWithinBase" for e in res["implications"])
    assert m["origins"]["enc/.deixon/Pad.tla"] == "introduced"


def test_review_equivalent_line_carries_bounds(trees):
    base, head = trees
    (head / "enc" / ".deixon" / "Pad.tla").write_text(BASE_SPEC)
    # the review enters on a code diff under a cited symbol: touch bump's body text
    # (same behaviour) so the identical-spec pair is reviewed, not skipped as unchanged
    (base / "enc" / "pad.py").write_text(
        (base / "enc" / "pad.py").read_text().replace("        self.n = 1\n", "        self.n = 1  # v1\n"))
    (head / "enc" / "pad.py").write_text(
        (head / "enc" / "pad.py").read_text().replace("        self.n = 1\n", "        self.n = 1  # v2\n"))
    res = review(base, head, service="enc")
    m = _module(res)
    eq = m["equivalence"]["enc/.deixon/Pad.tla"]
    assert eq["status"] == "equivalent"
    assert "behaviour-preserving within bounds" in eq["line"]
    # no property broke or restored: the divergence question is beside, not instead of
    assert res["breaks"] == [] and res["restores"] == []


def test_review_report_owes_a_sentence_for_a_divergence(trees):
    """The confirmed divergence is an implications entry: the report gate owes its sentence."""
    from deixon_engine.review.report import check_report
    base, head = trees
    res = review(base, head, service="enc")
    entry = next(e for e in res["implications"] if e["property"] == "HeadTracesWithinBase")
    report = {"entries": [{"spec": entry["spec"], "property": entry["property"],
                           "effect": entry["effect"],
                           "sentence": "Resetting the pad is a behaviour the base never allowed. "
                                       + entry["claim"],
                           "scenario": entry["counterexample"]["scenario"]}],
              "touched": []}
    out = check_report(res, report)
    assert out["pass"] is True, out["reasons"]


def test_unconfirmed_divergence_is_named_not_owed(trees):
    """Design s2/s4: an unconfirmed divergence stays model-level in the equivalence
    lines only — it never joins implications, so the report gate owes no sentence."""
    from deixon_engine.review.report import check_report
    base, head = trees
    # Head reset is a no-op in code but the head spec still writes n = 0: point its
    # @at at the no-op line so the head check stays modelled (clean under TypeOK)
    # while the head-side confirmation mismatches — the existing
    # test_unconfirmable_divergence_is_never_confirms fixture, through review().
    (head / "enc" / "pad.py").write_text(
        CODE.replace("    def reset(self):\n        self.n = 0\n", "    def reset(self):\n        pass\n"))
    (head / "enc" / ".deixon" / "Pad.tla").write_text(
        HEAD_SPEC.replace("@at enc/pad.py: self.n = 0 within Pad.reset",
                          "@at enc/pad.py: pass within Pad.reset"))
    res = review(base, head, service="enc")
    m = _module(res)
    eq = m["equivalence"]["enc/.deixon/Pad.tla"]
    assert eq["status"] == "diverges-unconfirmed"
    assert eq["entry"]["effect"] == "diverges-unconfirmed"
    assert not any(e["property"] == "HeadTracesWithinBase" for e in res["implications"])
    assert check_report(res, {"entries": [], "touched": []})["pass"] is True


# ------------------------------------------------------------------- Alloy subset case

ALS_BASE = """module PadStruct
-- @origin agent
-- enc.pad.Pad (pattern: consistency-coherence). The pad counter.

open util/ordering[State]

sig State {
  n: Int
}

pred init[s: State] {
  s.n = 0
}

-- @code enc.pad.Pad.bump
pred Op_bump[s, s2: State] {
  s2.n = 1
}

pred step[s, s2: State] {
  Op_bump[s, s2]
}

-- @code enc.pad.Pad.bump enc.pad.Pad.reset
-- the pad changes only through these two methods, from n = 0
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s.n = 1 } for 2 State

-- The counter is never negative.
assert NonNegative {
  all s: State | s.n >= 0
}
check NonNegative for 2 State
"""

ALS_HEAD = ALS_BASE.replace(
    """pred step[s, s2: State] {
  Op_bump[s, s2]
}""",
    """-- @code enc.pad.Pad.reset
pred Op_reset[s, s2: State] {
  s2.n = 0
}

pred step[s, s2: State] {
  Op_bump[s, s2] or Op_reset[s, s2]
}""")


def _als_check(model_text: str, label: str, scope: str) -> dict:
    """Run one Alloy model with a subset assert appended; return its SAT verdict."""
    from deixon_engine.checker.alloy import run_alloy_text
    text = model_text + f"\ncheck {label} for {scope}\n"
    run = run_alloy_text(text)
    assert not run.timed_out
    cmd = run.by_label(label)
    return {"sat": cmd.sat, "counterexample": cmd.counterexample, "instance": cmd.instance}


def test_alloy_subset_case(tmp_path):
    """Alloy arm: the head model admits a trace (reset to 0 after bump) the base forbids.

    The subset question for Alloy in a review is the same shape: an assert over the
    head model requiring every reachable State sequence to be one the base model
    allows. Here the base model's states are {0, 1} with only 0->1; the head adds
    1->0, which the head-side assert (n never returns to 0 after 1) falsifies while
    the base-side assert holds. Both models satisfy their own NonNegative assert, so
    per-assert comparison alone reads no change — the subset check is the missing one.
    """
    from deixon_engine.alloy.text import load_model
    (tmp_path / "b.als").write_text(ALS_BASE)
    (tmp_path / "h.als").write_text(ALS_HEAD)
    assert load_model(tmp_path / "b.als") is not None
    assert load_model(tmp_path / "h.als") is not None

    # Head model: some trace returns n to 0 after reaching 1 (reset), base model: none.
    def returns_to_zero(model_text: str) -> bool:
        from deixon_engine.checker.alloy import run_alloy_text
        text = model_text.replace("run Witness { some s: State | s.n = 1 } for 2 State",
                                  "run Returns { some s: State | s.n = 0 and s in (State - first) } for 3 State")
        run = run_alloy_text(text)
        cmd = run.by_label("Returns")
        return bool(cmd.sat)

    assert returns_to_zero(ALS_HEAD) is True
    assert returns_to_zero(ALS_BASE) is False


# ------------------------------------------------------------------- rule 12: mutation replay

MUTATIONS = {
    "equivalence-line-unbounded": (
        "review/equivalence.py",
        '    return (f"{spec_rel}: equivalent — behaviour-preserving within bounds "\n            f"({_bounds_text(bounds)}); no head trace outside the base trace set was found")',
        '    return (f"{spec_rel}: equivalent")  # mutation: the bounds are dropped',
        "test_equivalent_carry_bounds",
    ),
    "divergence-confirmed-without-base": (
        "review/equivalence.py",
        '    confirmed = head_c.get("verdict") == "confirmed" and base_c.get("verdict") == "confirmed"',
        '    confirmed = head_c.get("verdict") == "confirmed"  # mutation: the base conjunct is dropped',
        "test_divergence_unconfirmed_when_base_cannot_confirm",
    ),
    "unconfirmed-divergence-joined-to-implications": (
        "review/diff.py",
        '                    # diverges-unconfirmed, side-effect-candidate and omitted stay named in\n                    # mr.equivalence only (design s2/s4): only a confirmed divergence or a\n                    # confirmed side-effect candidate joins implications.\n',
        '                    if eq.get("status") == "diverges-unconfirmed":  # mutation: unconfirmed joins implications\n                        implications.append(eq["entry"])\n',
        "test_unconfirmed_divergence_is_named_not_owed",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"equivalence-line-unbounded", "divergence-confirmed-without-base",
                              "unconfirmed-divergence-joined-to-implications"}
    assert len(MUTATIONS) == 3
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


def _pytest(test_name: str, mutant: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=1200)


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

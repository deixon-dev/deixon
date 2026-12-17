"""Three-way review (slice c): base code <-> delta requirement model <-> head code.

The side-effect question is ``head ⊆ base ∪ delta``: every behaviour the head spec allows that
the base spec does not must be justified by the delta requirement model; anything in
``head minus base ∪ delta`` is a side-effect candidate, reported with its statically confirmed
trace. The check is ``check_version_equivalence(..., delta_spec=...)`` — the head spec refines
``base ∪ delta`` (two ``INSTANCE``s disjoined) instead of the base alone. A bug fix passes no
delta and collapses to rec1's ``head ⊆ base``.

The fixtures are constructed Python trees under ``enc/``: the base code has ``bump`` only, the
head adds ``reset``; the base spec admits no ``Reset`` step, the head spec does. The delta
requirement model either allows ``Reset`` (the feature is justified — clean) or forbids it (the
feature is an unjustified new behaviour — side-effect candidate). Because the new behaviour only
exists in the head code, the three-way trace is confirmed against the **head** tree alone.

Rule 12, executable: each ``MUTATIONS`` row patches one anchor in a copy of the engine and runs
the one named test in a subprocess; ``test_mutations_replay`` drives every row and an unpatched
control.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.interfaces import check_version_equivalence
from deixon_engine.errors import SpecError
from deixon_engine.review.diff import review
from deixon_engine.review.equivalence import check_pair

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

BASE_CODE = '''class Pad:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = 1
'''

HEAD_CODE = '''class Pad:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = 1

    def reset(self):
        self.n = 0
'''

BASE_SPEC = r"""---- MODULE Pad ----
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
Next == Bump \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars
====
"""

HEAD_SPEC = (BASE_SPEC.replace("Next == Bump \\/ Done", "Next == Bump \\/ Reset \\/ Done")
             .replace("Done ==", r"""\* @origin agent
\* @code enc.pad.Pad.reset
\* @at enc/pad.py: self.n = 0 within Pad.reset
Reset == pc = "bumped" /\ n' = 0 /\ pc' = "done"

Done =="""))

#: A delta requirement model that justifies the new behaviour: its Next admits Reset.
DELTA_ALLOWS = r"""---- MODULE DeltaPad ----
\* @origin agent
\* The delta requirement model: after a bump, a reset is an allowed new behaviour.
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
Bump == pc = "start" /\ n' = 1 /\ pc' = "bumped"

\* @origin agent
Reset == pc = "bumped" /\ n' = 0 /\ pc' = "done"

\* @origin agent
Done == pc \in {"bumped", "done"} /\ n' = n /\ pc' = "done"

\* @origin agent
Next == Bump \/ Reset \/ Done

\* @origin agent
\* @req R1
Spec == Init /\ [][Next]_vars
====
"""

#: A delta requirement model that does not justify the new behaviour: Reset is outside the delta.
DELTA_FORBIDS = DELTA_ALLOWS.replace("Next == Bump \\/ Reset \\/ Done", "Next == Bump \\/ Done")

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\n"


def _tree(root: Path, code: str, spec: str) -> Path:
    (root / "enc").mkdir(parents=True, exist_ok=True)
    (root / "enc" / "pad.py").write_text(code)
    (root / "enc" / "__init__.py").write_text("")
    dx = root / "enc" / ".deixon"
    dx.mkdir(parents=True, exist_ok=True)
    (dx / "Pad.tla").write_text(spec)
    (dx / "Pad.cfg").write_text(CFG)
    return root


@pytest.fixture()
def trees(tmp_path):
    """Base (bump only) and head (bump + reset) trees, same spec name."""
    base = _tree(tmp_path / "base", BASE_CODE, BASE_SPEC)
    head = _tree(tmp_path / "head", HEAD_CODE, HEAD_SPEC)
    return base, head


def _module(res: dict, rel: str = "enc/.deixon/Pad.tla") -> dict:
    return next(m for m in res["modules"] if rel in m["specs"])


def _delta(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "DeltaPad.tla"
    p.write_text(text)
    return p


def _feature_intent(tmp_path: Path, **kw) -> Path:
    item = {"id": "I1", "text": "reset after bump", "status": "grounded",
            "grounding": {"slices": ["S1"], "bundles": []},
            "requirements": "requirements.md",
            "property": {"id": "Rising", "kind": "feature",
                         "head": {"holds": True, "witness": {"trace": ["s0", "s1"]}}}}
    item.update(kw)
    p = tmp_path / "intent.json"
    p.write_text(json.dumps({"kind": "feature", "prose": "add reset", "items": [item]}))
    return p


# ------------------------------------------------------------------- the wrapper itself

def test_wrapper_delta_clean_when_delta_justifies(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    (d / "Pad.tla").write_text(HEAD_SPEC)
    (d / "PadBase.tla").write_text(BASE_SPEC)
    (d / "DeltaPad.tla").write_text(DELTA_ALLOWS)
    (d / "Pad.cfg").write_text(CFG)
    v, run, base_name = check_version_equivalence(
        d / "PadBase.tla", d / "Pad.tla", d / "Pad.cfg", profile="none",
        delta_spec=d / "DeltaPad.tla")
    assert v.outcome == "clean"
    assert base_name == "Pad"
    assert v.violated is None
    assert "DeltaPad" in v.subject


def test_wrapper_delta_violated_when_delta_does_not_justify(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    (d / "Pad.tla").write_text(HEAD_SPEC)
    (d / "PadBase.tla").write_text(BASE_SPEC)
    (d / "DeltaPad.tla").write_text(DELTA_FORBIDS)
    (d / "Pad.cfg").write_text(CFG)
    v, run, _ = check_version_equivalence(
        d / "PadBase.tla", d / "Pad.tla", d / "Pad.cfg", profile="none",
        delta_spec=d / "DeltaPad.tla")
    assert v.outcome == "violated"
    assert v.violated == "RefinesBaseOrDelta"


def test_wrapper_delta_refuses_without_a_shared_mapping(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    (d / "Pad.tla").write_text(HEAD_SPEC)
    (d / "PadBase.tla").write_text(BASE_SPEC)
    widened = DELTA_ALLOWS.replace("    n,\n", "    n,\n    extra,\n").replace(
        "vars == <<n, pc>>", "vars == <<n, pc, extra>>")
    (d / "DeltaPad.tla").write_text(widened)
    (d / "Pad.cfg").write_text(CFG)
    with pytest.raises(SpecError, match="identity mapping"):
        check_version_equivalence(d / "PadBase.tla", d / "Pad.tla", d / "Pad.cfg", profile="none",
                                  delta_spec=d / "DeltaPad.tla")


def test_spec_parts_refuses_a_spec_without_an_init_conjunct():
    from deixon_engine.compose.interfaces import _spec_parts
    from deixon_engine.tla.text import read_module
    bad = read_module(BASE_SPEC.replace("Spec == Init /\\ [][Next]_vars", "Spec == [][Next]_vars"))
    with pytest.raises(SpecError, match="Init"):
        _spec_parts(bad, "Spec")


def test_spec_parts_refuses_an_extra_spec_conjunct():
    """A spec whose Spec carries []TypeOK beyond Init /\\ [][Next]_vars is refused, not silently
    weakened: the union's Init/Next disjoin would drop the extra conjunct and over-approximate."""
    from deixon_engine.compose.interfaces import _spec_parts
    from deixon_engine.tla.text import read_module
    extra = read_module(BASE_SPEC.replace("Spec == Init /\\ [][Next]_vars",
                                          "Spec == Init /\\ [][Next]_vars /\\ []TypeOK"))
    with pytest.raises(SpecError) as exc:
        _spec_parts(extra, "Spec")
    assert "conjunct" in str(exc.value)
    assert "[]TypeOK" in str(exc.value)


def test_wrapper_delta_refuses_an_extra_spec_conjunct(tmp_path):
    """The refusal surfaces through check_version_equivalence: a delta spec with []TypeOK beyond
    Init /\\ [][Next]_vars is refused before TLC runs, never silently weakened."""
    d = tmp_path / "t"
    d.mkdir()
    (d / "Pad.tla").write_text(HEAD_SPEC)
    (d / "PadBase.tla").write_text(BASE_SPEC)
    widened = DELTA_ALLOWS.replace("Spec == Init /\\ [][Next]_vars",
                                   "Spec == Init /\\ [][Next]_vars /\\ []TypeOK")
    (d / "DeltaPad.tla").write_text(widened)
    (d / "Pad.cfg").write_text(CFG)
    with pytest.raises(SpecError, match="conjunct"):
        check_version_equivalence(d / "PadBase.tla", d / "Pad.tla", d / "Pad.cfg", profile="none",
                                  delta_spec=d / "DeltaPad.tla")


# ------------------------------------------------------------------- check_pair outcomes

def _index(root: Path):
    from deixon_engine.index.python import build_index
    return build_index(str(root))


def test_check_pair_delta_clean_uses_the_three_way_wording(trees, tmp_path):
    base, head = trees
    delta = _delta(tmp_path, DELTA_ALLOWS)
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=_index(base), head_index=_index(head), delta_spec=delta)
    assert out["status"] == "equivalent"
    assert out["delta"] is True
    assert "no unjustified new behaviour within bounds" in out["line"]
    assert "within bounds (" in out["line"]


def test_check_pair_delta_unjustified_is_a_side_effect_candidate(trees, tmp_path):
    base, head = trees
    delta = _delta(tmp_path, DELTA_FORBIDS)
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=_index(base), head_index=_index(head), delta_spec=delta)
    assert out["status"] == "side-effect-candidate"
    entry = out["entry"]
    assert entry["property"] == "HeadTracesWithinBaseOrDelta"
    assert entry["effect"] == "breaks"
    assert entry["origin"] == "introduced"
    assert entry["equivalence"]["side_effect_candidate"] is True
    assert entry["equivalence"]["head_confirmation"]["verdict"] == "confirmed"
    steps = entry["counterexample"]["steps"]
    assert any("Reset" in s for s in steps)


def test_check_pair_delta_unconfirmable_is_never_confirmed(trees, tmp_path):
    """A head spec whose new trace the head code cannot place: diverges-unconfirmed."""
    base, head = trees
    delta = _delta(tmp_path, DELTA_FORBIDS)
    (head / "enc" / "pad.py").write_text(
        HEAD_CODE.replace("    def reset(self):\n        self.n = 0\n",
                          "    def reset(self):\n        pass\n"))
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=_index(base), head_index=_index(head), delta_spec=delta)
    assert out["status"] == "diverges-unconfirmed"
    assert out["entry"]["effect"] == "diverges-unconfirmed"
    assert out["entry"]["origin"] is None
    assert out["entry"]["equivalence"]["side_effect_candidate"] is False


def test_check_pair_without_delta_stays_rec1(trees):
    """Back-compat: no delta supplied keeps rec1's head ⊆ base and its wording/statuses."""
    base, head = trees
    out = check_pair(base / "enc" / ".deixon" / "Pad.tla", head / "enc" / ".deixon" / "Pad.tla",
                     head / "enc" / ".deixon" / "Pad.cfg",
                     base_index=_index(base), head_index=_index(head))
    # base code lacks reset, so rec1's two-sided confirmation cannot place it: unconfirmed, never a
    # side-effect candidate and never clean.
    assert out["status"] == "diverges-unconfirmed"
    assert out["entry"]["property"] == "HeadTracesWithinBase"


# ------------------------------------------------------------------- review wiring

def test_review_feature_clean_with_a_delta(trees, tmp_path):
    base, head = trees
    delta = _delta(tmp_path, DELTA_ALLOWS)
    res = review(base, head, service="enc", intent=_feature_intent(tmp_path), delta_spec=delta)
    m = _module(res)
    eq = m["equivalence"]["enc/.deixon/Pad.tla"]
    assert eq["status"] == "equivalent"
    assert "no unjustified new behaviour within bounds" in eq["line"]
    assert not any(e["property"] == "HeadTracesWithinBaseOrDelta" for e in res["implications"])


def test_review_unjustified_behaviour_is_flagged_as_unrequested_change(trees, tmp_path):
    from deixon_engine.review.provenance import UNREQUESTED_CHANGE
    base, head = trees
    delta = _delta(tmp_path, DELTA_FORBIDS)
    res = review(base, head, service="enc", intent=_feature_intent(tmp_path), delta_spec=delta)
    m = _module(res)
    eq = m["equivalence"]["enc/.deixon/Pad.tla"]
    assert eq["status"] == "side-effect-candidate"
    assert eq["entry"]["equivalence"]["head_confirmation"]["verdict"] == "confirmed"
    imp = next(e for e in res["implications"] if e["property"] == "HeadTracesWithinBaseOrDelta")
    assert imp["effect"] == "breaks"
    # the provenance block maps the side-effect candidate to no item: unrequested change.
    findings = res["provenance"]["findings"]["implications"]
    hit = next(f for f in findings if f["property"] == "HeadTracesWithinBaseOrDelta")
    assert hit["origin"] == UNREQUESTED_CHANGE
    assert UNREQUESTED_CHANGE in res["origins"]["summary"]


def test_review_missing_delta_is_omitted_not_clean(trees, tmp_path):
    """A feature item with no delta supplied is omitted, never silently read as rec1."""
    base, head = trees
    res = review(base, head, service="enc", intent=_feature_intent(tmp_path))
    m = _module(res)
    eq = m["equivalence"]["enc/.deixon/Pad.tla"]
    assert eq["status"] == "omitted"
    assert "delta requirement model" in eq["entry"]["equivalence"]["reason"]
    assert not any(e["property"] == "HeadTracesWithinBaseOrDelta" for e in res["implications"])


def test_review_without_delta_or_intent_is_rec1(trees):
    """No intent and no delta: the equivalence line is the rec1 line, never a three-way line."""
    base, head = trees
    res = review(base, head, service="enc")
    m = _module(res)
    eq = m["equivalence"]["enc/.deixon/Pad.tla"]
    assert eq["status"] in ("equivalent", "diverges", "diverges-unconfirmed", "omitted")
    assert "delta" not in eq


# ------------------------------------------------------------------- rule 12: mutation replay

MUTATIONS = {
    "delta-spec-ignored": (
        "compose/interfaces.py",
        "        wrapper = _delta_refinement_wrapper(head.name, union_name) \\\n"
        "            if delta is not None else version_refinement_wrapper(head.name, base.name, spec_def)\n",
        "        wrapper = version_refinement_wrapper(head.name, base.name, spec_def)  # mutation: the delta is ignored\n",
        "test_wrapper_delta_clean_when_delta_justifies",
    ),
    "side-effect-candidate-read-as-diverges": (
        "review/equivalence.py",
        "        return {\"status\": SIDE_EFFECT_STATUS if confirmed else UNCONFIRMED_STATUS,\n",
        "        return {\"status\": DIVERGES_STATUS if confirmed else UNCONFIRMED_STATUS,  # mutation: not a side-effect candidate\n",
        "test_check_pair_delta_unjustified_is_a_side_effect_candidate",
    ),
    "unconfirmed-delta-read-as-confirmed": (
        "review/equivalence.py",
        "    if delta_spec is not None:\n"
        "        confirmed = head_c.get(\"verdict\") == \"confirmed\"\n",
        "    if delta_spec is not None:\n"
        "        confirmed = True  # mutation: an unconfirmed delta divergence reads confirmed\n",
        "test_check_pair_delta_unconfirmable_is_never_confirmed",
    ),
    "missing-delta-not-omitted": (
        "review/diff.py",
        "                    if expects_delta and delta_path is None:\n",
        "                    if False:  # mutation: a missing delta is not omitted\n",
        "test_review_missing_delta_is_omitted_not_clean",
    ),
    "extra-spec-conjunct-silently-dropped": (
        "compose/interfaces.py",
        "    if len(conjuncts) != 2 or len(next_conjuncts) != 1 or extra:\n",
        "    if False:  # mutation: an extra Spec conjunct is silently dropped\n",
        "test_spec_parts_refuses_an_extra_spec_conjunct",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"delta-spec-ignored", "side-effect-candidate-read-as-diverges",
                              "unconfirmed-delta-read-as-confirmed", "missing-delta-not-omitted",
                              "extra-spec-conjunct-silently-dropped"}
    assert len(MUTATIONS) == 5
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

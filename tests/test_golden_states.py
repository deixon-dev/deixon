"""The golden's states, enumerated: its five definite verdict words, ``refused:`` and ``tlc:*``.

The guard's verdict vocabulary is not one enum in one file: ``guard/jit.py`` keeps the five definite
words in ``_DEFINITE``, ``verdict_from_run`` adds the ``tlc:<outcome>`` shape for a run that is not a
property violation and the ``refused:<reason>`` shape for a counterexample the static confirmation
refuses, and ``confirm.VERDICTS`` names the four confirmation verdicts inside the five. The review
golden's own store block (``review/golden.py``) adds its state words: ``absent``, ``slices-only``,
``current``, ``behind``, ``unrelated`` and ``unverified``, with an empty store a refusal rather than a
state. Those store states are exercised end to end in ``tests/test_review_golden.py``; this file
writes the exact vocabulary out as literals, drives every word shape through the shipped rule with
constructed fixtures, and replays one mutation row per word shape (``MUTATIONS`` at the bottom).

Rule 12, executable: each ``MUTATIONS`` row patches one anchor in a copy of the engine -- the anchor
is asserted to match the shipped source exactly once -- and runs the one named test in a subprocess.
``test_mutations_replay`` drives every row and runs an unpatched control first.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine import confirm
from deixon_engine.confirm import ConfirmRefused
from deixon_engine.guard import jit
from deixon_engine.review import ReviewRefused
from deixon_engine.review import golden as golden_mod

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

# the vocabulary, written out here and not imported: the test is the independent witness.
DEFINITE_WORDS = ("holds", "confirmed", "refuted", "mismatch", "uncertain")
CONFIRM_WORDS = ("confirmed", "refuted", "mismatch", "uncertain")
PREFIX_SHAPES = ("refused:", "tlc:")
WORD_SHAPES = DEFINITE_WORDS + PREFIX_SHAPES

# the review golden block's own state words (review/golden.py), plus the empty-store refusal case.
GOLDEN_STORE_STATES = ("absent", "slices-only", "current", "behind", "unrelated", "unverified")
GOLDEN_STORE_CASES = GOLDEN_STORE_STATES + ("empty",)

SPEC_TLA = "---- MODULE Spec ----\nVARIABLE x\nInit == x = 0\n====\n"
SPEC_CFG = "SPECIFICATION Spec\n"


# -- the verdict words ---------------------------------------------------------------------------

def test_word_shapes_are_the_written_out_vocabulary():
    """The five definite words, the four confirmation words inside them, and the two prefix shapes."""
    assert DEFINITE_WORDS == ("holds", "confirmed", "refuted", "mismatch", "uncertain")
    assert CONFIRM_WORDS == ("confirmed", "refuted", "mismatch", "uncertain")
    assert PREFIX_SHAPES == ("refused:", "tlc:")
    assert WORD_SHAPES == DEFINITE_WORDS + PREFIX_SHAPES
    assert len(set(WORD_SHAPES)) == 7
    assert jit._DEFINITE == DEFINITE_WORDS
    assert confirm.VERDICTS == CONFIRM_WORDS
    assert set(CONFIRM_WORDS) < set(DEFINITE_WORDS)
    for word in DEFINITE_WORDS:
        assert word in jit._DEFINITE
    for shape in PREFIX_SHAPES:
        assert shape.endswith(":") and shape not in jit._DEFINITE


def _run(outcome: str):
    """A constructed checker run: ``verdict_from_run`` reads only ``outcome`` before delegating."""
    return SimpleNamespace(outcome=outcome)


def _verdict(tmp_path: Path, outcome: str) -> str:
    return jit.verdict_from_run(tmp_path, "pkg", "Spec.tla", "Spec.cfg", _run(outcome))


def _confirming(monkeypatch, word: str) -> None:
    monkeypatch.setattr(jit, "_confirm", lambda *a, **k: SimpleNamespace(verdict=word))


def test_word_shape_holds_is_reachable(tmp_path):
    assert _verdict(tmp_path, "clean") == "holds"


def test_word_shape_confirmed_is_reachable(tmp_path, monkeypatch):
    _confirming(monkeypatch, "confirmed")
    assert _verdict(tmp_path, "invariant") == "confirmed"


def test_word_shape_refuted_is_reachable(tmp_path, monkeypatch):
    _confirming(monkeypatch, "refuted")
    assert _verdict(tmp_path, "property") == "refuted"


def test_word_shape_mismatch_is_reachable(tmp_path, monkeypatch):
    _confirming(monkeypatch, "mismatch")
    assert _verdict(tmp_path, "deadlock") == "mismatch"


def test_word_shape_uncertain_is_reachable(tmp_path, monkeypatch):
    _confirming(monkeypatch, "uncertain")
    assert _verdict(tmp_path, "invariant") == "uncertain"


def test_word_shape_refused_is_reachable(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise ConfirmRefused("no trace to confirm")

    monkeypatch.setattr(jit, "_confirm", refuse)
    assert _verdict(tmp_path, "invariant") == "refused:no trace to confirm"


def test_word_shape_tlc_is_reachable(tmp_path):
    assert _verdict(tmp_path, "timeout") == "tlc:timeout"
    assert _verdict(tmp_path, "error") == "tlc:error"


# -- the golden store's own state vocabulary ------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), "-c", "user.name=fixture",
                           "-c", "user.email=fixture@example.com", *args],
                          check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def store_case(tmp_path: Path) -> dict:
    """A tiny real git repository: one base commit, one head commit, and an unrelated lineage."""
    repo = tmp_path / "repo"
    (repo / "pkg" / ".deixon").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / ".deixon" / "Spec.tla").write_text(SPEC_TLA)
    (repo / "pkg" / ".deixon" / "Spec.cfg").write_text(SPEC_CFG)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "pkg" / "__init__.py").write_text("VALUE = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "head")
    head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "other", base)
    (repo / "pkg" / "other.py").write_text("OTHER = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "unrelated")
    other = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-")
    hin = jit.property_inputs(golden_mod.blobs_of(repo), "pkg", "tla")
    return {"repo": repo, "base": base, "head": head, "other": other, "inputs": hin}


def _store(tmp_path: Path, name: str, data: dict) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


def _payload(ref: str, inputs: str, *, with_property: bool = True) -> dict:
    data = {"ref": ref, "pkg": "pkg", "slices": {}, "properties": []}
    if with_property:
        data["properties"] = [{
            "spec": "Spec.tla", "cfg": "Spec.cfg", "lang": "tla",
            "verdict_at_approve": "holds", "claim": "", "inputs": inputs,
        }]
    return data


def _assess(store_case: dict, store: Path | None) -> dict:
    repo = store_case["repo"]
    return golden_mod.assess(repo, repo, store=None if store is None else str(store),
                             pkg="pkg", git_root=repo, head_sha=store_case["head"])


def test_golden_store_states_are_the_written_out_vocabulary(store_case, tmp_path):
    """Every state word the review golden block can report is reachable, and an empty store refuses."""
    data = _payload(store_case["head"], store_case["inputs"])
    blocks = {
        "absent": _assess(store_case, None),
        "slices-only": _assess(store_case, _store(
            tmp_path, "slices-only.json",
            _payload(store_case["head"], store_case["inputs"], with_property=False))),
        "current": _assess(store_case, _store(tmp_path, "current.json", data)),
        "behind": _assess(store_case, _store(
            tmp_path, "behind.json", _payload(store_case["base"], store_case["inputs"]))),
        "unrelated": _assess(store_case, _store(
            tmp_path, "unrelated.json", _payload(store_case["other"], store_case["inputs"]))),
        "unverified": _assess(store_case, _store(
            tmp_path, "unverified.json", _payload("HEAD", store_case["inputs"]))),
    }
    for word, block in blocks.items():
        assert block["state"] == word, (word, block["state"], block["note"])
        assert word in "\n".join(golden_mod.render(block)), word
    assert set(blocks) == set(GOLDEN_STORE_STATES)
    assert blocks["behind"]["behind"] == 1
    assert blocks["unrelated"]["items"] == []
    assert blocks["absent"]["claim"] == "none" and blocks["unverified"]["claim"] == "none"

    empty = _store(tmp_path, "empty.json", {})
    with pytest.raises(ReviewRefused, match="approves nothing"):
        _assess(store_case, empty)
    assert set(blocks) | {"empty"} == set(GOLDEN_STORE_CASES)


# -- rule 12: mutation rows and their replay -----------------------------------------------------

MUTATIONS = {
    "verdict-word-unreachable": (
        "guard/jit.py",
        '    if run.outcome == "clean":\n        return "holds"\n',
        '    if run.outcome == "clean":\n        return "uncertain"\n',
        "test_word_shape_holds_is_reachable",
    ),
    "verdict-word-unreachable:confirmed": (
        "guard/jit.py",
        "    return c.verdict\n",
        '    return "uncertain" if c.verdict == "confirmed" else c.verdict\n',
        "test_word_shape_confirmed_is_reachable",
    ),
    "verdict-word-unreachable:refuted": (
        "guard/jit.py",
        "    return c.verdict\n",
        '    return "uncertain" if c.verdict == "refuted" else c.verdict\n',
        "test_word_shape_refuted_is_reachable",
    ),
    "verdict-word-unreachable:mismatch": (
        "guard/jit.py",
        "    return c.verdict\n",
        '    return "uncertain" if c.verdict == "mismatch" else c.verdict\n',
        "test_word_shape_mismatch_is_reachable",
    ),
    "verdict-word-unreachable:uncertain": (
        "guard/jit.py",
        "    return c.verdict\n",
        '    return "holds" if c.verdict == "uncertain" else c.verdict\n',
        "test_word_shape_uncertain_is_reachable",
    ),
    "verdict-word-unreachable:refused": (
        "guard/jit.py",
        '    except ConfirmRefused as e:\n        return f"refused:{str(e)[:80]}"\n    return c.verdict\n',
        '    except ConfirmRefused:\n        return "uncertain"\n    return c.verdict\n',
        "test_word_shape_refused_is_reachable",
    ),
    "verdict-word-unreachable:tlc": (
        "guard/jit.py",
        '    if run.outcome not in ("invariant", "property", "deadlock"):\n'
        '        return f"tlc:{run.outcome}"\n',
        '    if run.outcome not in ("invariant", "property", "deadlock"):\n'
        '        return "uncertain"\n',
        "test_word_shape_tlc_is_reachable",
    ),
}


def test_mutations_are_seven_rows_with_unique_anchors():
    """Seven word shapes, seven rows, one named row id, and each anchor matches shipped source once."""
    assert len(MUTATIONS) == 7
    assert "verdict-word-unreachable" in MUTATIONS
    assert set(MUTATIONS) == set(
        ["verdict-word-unreachable"]
        + [f"verdict-word-unreachable:{shape.rstrip(':')}" for shape in PREFIX_SHAPES]
        + [f"verdict-word-unreachable:{word}" for word in CONFIRM_WORDS])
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
    """Every row makes its word unreachable and fails its test; an unpatched copy passes the control."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name.replace(":", "-"), {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest("test_word_shape_holds_is_reachable", _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

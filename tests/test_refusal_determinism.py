"""Refusal text is deterministic and carries no host path or pid (C10.5).

A refusal is the message a person reads when a gate turns a call away. It must repeat byte for byte across
runs and never quote the machine's absolute path or its pid, so two people reproducing one refusal read the
same text. ``errors.shown_path`` is the funnel: a path inside the working tree is named relative to it, a
path outside it by its last component, never absolutely.

The equality case runs representative refusal paths in two fresh interpreters under different
``PYTHONHASHSEED`` values and compares the text; each interpreter also asserts its own refusal texts carry
no absolute path (the working tree's or the fixture root's) and no pid.

``MUTATIONS`` at the end is rule 12's executable break-verification: one row leaks the absolute path through
``shown_path``, and the replay proves the no-host-path test reddens on it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import deixon_engine

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
#: The engine source directory, read from the *imported* package so a mutation replay that runs this file
#: under a mirrored PYTHONPATH hands the inner interpreter the mutant, not the worktree.
ENGINE_PARENT = Path(os.path.abspath(deixon_engine.__file__)).parent.parent

# Representative refusal paths, built in a fresh interpreter so a hash-order or environment leak is not
# hidden by reusing one process. The fixture root is handed in; ``shown_path`` is what keeps it out of the
# text, so the two interpreters must print byte-identical texts despite living under different roots.
SCRIPT = textwrap.dedent(r'''
    import json, os, sys
    from pathlib import Path

    from deixon_engine.errors import (LintRejected, OperationRefused, RegistryKindRefused,
                                      UndeclaredState, VersionImmutable, shown_path)

    root = Path(sys.argv[1])
    inside = Path.cwd() / "src" / "deixon_engine" / "errors.py"
    outside = root / "pkg" / "mod.py"
    texts = {
        "operation-inside": str(OperationRefused(f"read failed ({shown_path(inside)})")),
        "operation-outside": str(OperationRefused(f"read failed ({shown_path(outside)})")),
        "lint": str(LintRejected(["TLA-CONSTRAINT: the constraint is unbounded"])),
        "version": str(VersionImmutable(("registry", "app"))),
        "kind": str(RegistryKindRefused("Secrets")),
        "undeclared": str(UndeclaredState(["runs", "x"])),
    }
    forbidden = [str(Path.cwd().resolve()), str(root.resolve()), str(os.getpid())]
    for name, text in texts.items():
        for needle in forbidden:
            assert needle not in text, (name, needle, text)
    print(json.dumps(texts, sort_keys=True))
''')


def _child_env(seed: int) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHASHSEED", "PYTHONPATH")}
    env["PYTHONHASHSEED"] = str(seed)
    env["PYTHONPATH"] = os.pathsep.join([str(ENGINE_PARENT), str(ROOT / "shims" / "python")])
    return env


def _refusal_texts(root: Path, seed: int) -> dict:
    """The representative refusal texts built under one root and one hash seed, asserted in-process to carry
    no host path or pid."""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", SCRIPT, str(root)],
        capture_output=True, text=True, env=_child_env(seed), timeout=300)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout)


def test_refusal_text_is_identical_across_processes_and_carries_no_host_path_or_pid(tmp_path):
    """Two interpreters, two roots, two seeds: the refusal text is the same and machine-independent."""
    first = _refusal_texts(tmp_path / "one", 0)
    second = _refusal_texts(tmp_path / "two", 1)
    assert first == second, (first, second)


# ------------------------------------------------------------------ rule 12: the mutation row and replay

MUTATIONS = {
    "shown-path-leaks-the-absolute-path": (
        "errors.py",
        "    return rel.as_posix()\n",
        "    return str(p.resolve())   # mutation: leak the machine's absolute path\n",
        "test_refusal_text_is_identical_across_processes_and_carries_no_host_path_or_pid",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor():
    assert set(MUTATIONS) == {"shown-path-leaks-the-absolute-path"}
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


def test_mutations_replay(tmp_path):
    """The mutation reddens the named test; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

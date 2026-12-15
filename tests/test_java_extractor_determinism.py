"""The Java extractor names anonymous classes deterministically, across fresh interpreters.

Fixture ``tests/fixtures/java/anon``: an interface's default method returns an anonymous implementation whose methods
call ``Listeners.this.…``, as a cache listener's ``postInitializedOnly`` may. The byte-equality case runs the
extractor in two fresh Python processes under different ``PYTHONHASHSEED`` values, not twice in one process."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract

ROOT = Path(__file__).parent / "fixtures" / "java" / "anon"
REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

EXTRACT_IN_A_PROCESS = """\
import json, sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from deixon_engine.index.java import extract
print(json.dumps(extract(Path(sys.argv[2]), Path(sys.argv[3])), sort_keys=True))
"""


def _extract_in_a_process(seed: int) -> str:
    env = {**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONPATH": str(REPO / "src")}
    run = subprocess.run(
        [sys.executable, "-B", "-c", EXTRACT_IN_A_PROCESS, str(REPO / "src"), str(ROOT), str(JAR)],
        capture_output=True, text=True, env=env, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    return run.stdout


def test_two_extractions_are_byte_identical():
    first = _extract_in_a_process(0)
    second = _extract_in_a_process(1)
    assert first.strip() and second.strip(), "the fixture produced no extraction"
    assert first == second, "two fresh interpreters produced different extractor bytes"


def test_an_anonymous_class_is_named_by_its_place_in_the_source():
    text = json.dumps(extract(ROOT, JAR))
    assert not re.search(r"Anonymous-[0-9a-fA-F-]{36}", text)
    assert set(re.findall(r'"rtype": "([^"]*)"', text)) == {"an.Listeners.Anonymous@10:16"}


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

MUTATIONS = {
    "anonymous-class-named-from-a-uuid": (
        "index/java.py",
        '    return java_cache.cached_raw(root, tool=jar, runtime=binary, argv=_argv(root, jar, binary), timeout=timeout,\n                                 err=JavaError, missing_msg=_missing(jar), failed_msg="the Java extractor failed")\n',
        '    raw = java_cache.cached_raw(root, tool=jar, runtime=binary, argv=_argv(root, jar, binary), timeout=timeout,\n                                err=JavaError, missing_msg=_missing(jar), failed_msg="the Java extractor failed")\n    import re as _re\n    import uuid as _uuid\n\n    def _uuid_name(value):\n        if isinstance(value, str):\n            return _re.sub(r"Anonymous@[0-9]+:[0-9]+", "Anonymous-" + str(_uuid.uuid4()), value)\n        if isinstance(value, list):\n            return [_uuid_name(x) for x in value]\n        if isinstance(value, dict):\n            return {k: _uuid_name(v) for k, v in value.items()}\n        return value\n\n    return _uuid_name(raw)   # mutation: an anonymous class is named from a fresh UUID\n',
        "test_an_anonymous_class_is_named_by_its_place_in_the_source",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"anonymous-class-named-from-a-uuid"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (REPO / "src" / "deixon_engine" / rel).read_text()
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
    _link(REPO / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=REPO, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=900)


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

"""deixon#9: the wheel ships everything an installed user needs.

Go analysis worked from source checkouts and crashed from installed wheels:
the extractor sources lived outside the package and were never shipped, and
the suite (which reads from ``src/``) could not see the gap. This builds the
wheel the supported way and asserts the shipped set: the Go extractor
sources, the Java extractor jar, the skills, the shim package, and the
catalogue.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _build_copy(root: Path, dst: Path) -> Path:
    """A copy of ``root`` to build in. setuptools writes ``build/`` and ``src/*.egg-info`` into the tree it builds, so
    two builds of one tree at once collide (pytest-xdist runs test_compliance_guardrails.py beside this file); each
    build gets its own. Only the build exhaust, caches and ``.git`` stay behind."""
    def ignore(where: str, names: list[str]) -> set[str]:
        skip = {n for n in names if n == "__pycache__" or n.endswith(".egg-info")}
        if Path(where) == root:
            skip |= {".git", "build", "dist", ".venv", "venv", ".pytest_cache"} & set(names)
        return skip
    shutil.copytree(root, dst, ignore=ignore, symlinks=True)
    return dst


def _wheel_names(tmp_path: Path) -> set[str]:
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps",
                        "--no-build-isolation", "-w", str(tmp_path), "-q"],
                       cwd=_build_copy(ROOT, tmp_path / "tree"), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    wheels = sorted(tmp_path.glob("*.whl"))
    assert len(wheels) == 1, wheels
    with zipfile.ZipFile(wheels[0]) as zf:
        return set(zf.namelist())


def test_wheel_ships_the_go_extractor_sources(tmp_path):
    names = _wheel_names(tmp_path)
    for f in ("go.mod", "go.sum", "main.go", "walk.go", "resolve.go", "stmts.go", "locks.go", "guards.go"):
        assert f"deixon_engine/tools/go-extract/{f}" in names, f


def test_wheel_ships_the_lean_extractor_source(tmp_path):
    names = _wheel_names(tmp_path)
    for f in ("Main.lean", "lakefile.lean", "lean-toolchain"):
        assert f"deixon_engine/tools/lean-extract/{f}" in names, f


def test_wheel_ships_jar_skills_shim_and_catalogue(tmp_path):
    names = _wheel_names(tmp_path)
    assert "deixon_engine/tools/dx-java-extract.jar" in names
    assert "deixon_engine/skills/first-look.md" in names
    assert "deixon_engine/catalogue/meta_patterns.yaml" in names
    assert "deixon_engine/judge/__init__.py" in names
    assert "deixon_engine/judge/calibrated.json" in names
    assert any(n.startswith("dxshim/") and n.endswith("__init__.py") for n in names)


def _shipped_data_files() -> set[str]:
    """Every non-source file the package carries in the tree, package-relative.

    The tree is the ground truth of what the package holds: a data file that sits beside
    the code and is read through ``Path(__file__)`` at run time has to reach the wheel.
    Dot-folders are skipped on purpose: they hold stray state (``.deixon/``), not data."""
    out = set()
    for p in (ROOT / "src").rglob("*"):
        if not p.is_file() or p.suffix == ".py":
            continue
        rel = p.relative_to(ROOT / "src").as_posix()
        if any(part.startswith(".") or part == "__pycache__" for part in rel.split("/")):
            continue
        out.add(rel)
    return out


def test_wheel_ships_every_data_file_the_package_carries(tmp_path):
    """The list-shaped guard: whatever data the tree carries ships, so the next added file
    cannot be forgotten the way ``catalogue/bundles.yaml`` was.

    ``survey/bundles.py`` reads that file through ``Path(__file__)``, so the wheel raised
    FileNotFoundError out of ``load_bundles()`` (reached from ``mine_history`` and the survey
    overlay). The suite reads from ``src/``, where the file always exists, so nothing saw it."""
    names = _wheel_names(tmp_path)
    missing = sorted(_shipped_data_files() - names)
    assert not missing, f"the wheel does not ship package data the tree carries: {missing}"


def test_wheel_ships_the_runtime_read_data_files(tmp_path):
    """The two runtime reads named above, asserted by the path the code builds."""
    import deixon_engine
    from deixon_engine.survey import bundles

    names = _wheel_names(tmp_path)
    pkg = Path(deixon_engine.__file__).resolve().parent
    rel = bundles.PATH.resolve().relative_to(pkg).as_posix()
    assert rel == "catalogue/bundles.yaml"
    assert f"deixon_engine/{rel}" in names
    assert "deixon_engine/tools/lean-extract/lake-manifest.json" in names


def test_package_version_matches_pyproject():
    """The wheel's version (pyproject) and the version the engine reports and records (__version__) are one."""
    import tomllib

    import deixon_engine

    declared = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert deixon_engine.__version__ == declared


# ---------------------------------------------------------------- reproducible rebuild and replay


def _commit_epoch() -> str:
    r = subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%ct"], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip().isdigit(), r.stderr
    return r.stdout.strip()


def _wheel_sha(root: Path, dest: Path, epoch: str | None = None) -> str:
    dest.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "SOURCE_DATE_EPOCH": _commit_epoch() if epoch is None else epoch}
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps",
                        "--no-build-isolation", "-w", str(dest), "-q"],
                       cwd=_build_copy(root, dest / "tree"), capture_output=True, text=True, timeout=300, env=env)
    assert r.returncode == 0, r.stderr[-2000:]
    wheels = sorted(dest.glob("*.whl"))
    assert len(wheels) == 1, wheels
    return hashlib.sha256(wheels[0].read_bytes()).hexdigest()


def test_two_wheels_of_the_same_tree_are_one_file(tmp_path):
    epoch = _commit_epoch()
    first = _wheel_sha(ROOT, tmp_path / "first", epoch)
    second = _wheel_sha(ROOT, tmp_path / "second", epoch)
    assert first == second, f"two builds of the same commit differ: {first} != {second}"


def _assert_rebuild_matches(root: Path, work: Path, epoch: str) -> None:
    first = _wheel_sha(root, work / "first", epoch)
    second = _wheel_sha(root, work / "second", epoch)
    assert first == second, f"two builds of the same tree differ: {first} != {second}"


def _copy_build_tree(dst: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("pyproject.toml", "README.md"):
        shutil.copy2(ROOT / name, dst / name)
    shutil.copytree(ROOT / "src", dst / "src",
                    ignore=shutil.ignore_patterns("__pycache__", ".deixon", "*.egg-info"))
    shutil.copytree(ROOT / "shims", dst / "shims", ignore=shutil.ignore_patterns("__pycache__"))
    return dst


MUTATIONS = {
    "wheel-rebuild-embeds-a-timestamp": {
        "patches": [
            ("pyproject.toml",
             'name = "deixon-engine"\nversion = "0.7.0"\n',
             'name = "deixon-engine"\ndynamic = ["version"]\n'),
            ("pyproject.toml",
             "[tool.setuptools.packages.find]\n",
             '[tool.setuptools.dynamic]\nversion = {attr = "deixon_engine.__version__"}\n\n'
             "[tool.setuptools.packages.find]\n"),
            ("src/deixon_engine/__init__.py",
             '__version__ = "0.7.0"\n',
             '__version__ = "0.7." + str(__import__("time").time_ns())   '
             '# mutation: each wheel build embeds the clock\n'),
        ],
        "test": "test_two_wheels_of_the_same_tree_are_one_file",
    },
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"wheel-rebuild-embeds-a-timestamp"}
    assert len(MUTATIONS) == 1
    for name, row in MUTATIONS.items():
        for rel, old, new in row["patches"]:
            text = (ROOT / rel).read_text()
            assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
            assert new != old, name
        assert callable(globals().get(row["test"])), (name, row["test"])


def test_mutation_row_bites(tmp_path):
    epoch = _commit_epoch()
    for name, row in MUTATIONS.items():
        _assert_rebuild_matches(ROOT, tmp_path / name / "healthy", epoch)
        tree = _copy_build_tree(tmp_path / name / "tree")
        for rel, old, new in row["patches"]:
            target = tree / rel
            text = target.read_text()
            assert text.count(old) == 1
            target.write_text(text.replace(old, new, 1))
        with pytest.raises(AssertionError):
            _assert_rebuild_matches(tree, tmp_path / name / "mutant", epoch)

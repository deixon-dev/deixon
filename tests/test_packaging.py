"""deixon#9: the wheel ships everything an installed user needs.

Go analysis worked from source checkouts and crashed from installed wheels:
the extractor sources lived outside the package and were never shipped, and
the suite (which reads from ``src/``) could not see the gap. This builds the
wheel the supported way and asserts the shipped set: the Go extractor
sources, the Java extractor jar, the skills, the shim package, and the
catalogue.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _wheel_names(tmp_path: Path) -> set[str]:
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps",
                        "--no-build-isolation", "-w", str(tmp_path), "-q"],
                       cwd=ROOT, capture_output=True, text=True, timeout=300)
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
    from deixon_engine.survey import bundles

    names = _wheel_names(tmp_path)
    pkg = (ROOT / "src" / "deixon_engine").resolve()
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

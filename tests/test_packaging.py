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


def test_package_version_matches_pyproject():
    """The wheel's version (pyproject) and the version the engine reports and records (__version__) are one."""
    import tomllib

    import deixon_engine

    declared = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert deixon_engine.__version__ == declared

"""The Java extractor ships in the package, beside the checkers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import deixon_engine
from deixon_engine.index import java

REPO = Path(__file__).resolve().parents[1]
PKG = Path(deixon_engine.__file__).resolve().parent


def test_the_jar_resolves_inside_the_package():
    assert java.JAR == PKG / "tools" / "dx-java-extract.jar" and java.JAR.exists()


def test_a_wheel_built_from_the_tree_holds_the_extractor(tmp_path):
    src = tmp_path / "src-copy"                 # setuptools builds in the source tree: build a copy, not the repository
    shutil.copy(REPO / "pyproject.toml", src.mkdir() or src / "pyproject.toml")
    shutil.copytree(REPO / "src", src / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(REPO / "shims" / "python", src / "shims" / "python", ignore=shutil.ignore_patterns("__pycache__"))
    out = tmp_path / "wheel"
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", str(src), "--no-deps", "--no-build-isolation", "-q",
                        "-w", str(out)], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
    names = zipfile.ZipFile(next(out.glob("*.whl"))).namelist()
    assert "deixon_engine/tools/dx-java-extract.jar" in names
    data = zipfile.ZipFile(next(out.glob("*.whl"))).read("deixon_engine/tools/dx-java-extract.jar")
    assert data == java.JAR.read_bytes()


def test_the_environment_still_overrides_the_jar(tmp_path):
    # a fresh interpreter, not importlib.reload: reloading recreates the module's classes, which
    # silently breaks every earlier `from deixon_engine.index.java import JavaError` in the run
    other = tmp_path / "other.jar"
    env = {**os.environ, "DX_JAVA_EXTRACT_JAR": str(other), "PYTHONPATH": str(REPO / "src")}
    r = subprocess.run([sys.executable, "-c", "from deixon_engine.index.java import JAR; print(JAR)"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr[-800:]
    assert r.stdout.strip() == str(other)

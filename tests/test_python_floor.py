"""The engine needs Python 3.12 or later, the oldest release
the GIL switch-point analysis models. ``prereqs.MIN_PYTHON`` and ``pyproject.toml``'s ``requires-python`` say the
same version."""

import re
import sys
import tomllib
from pathlib import Path

import pytest

from deixon_engine import prereqs

ROOT = Path(__file__).resolve().parent.parent


def _python_problems(version):
    return [p for p in prereqs.check_prerequisites(python_version=version) if p.startswith("Python")]


def test_the_floor_is_3_12():
    assert prereqs.MIN_PYTHON == (3, 12)


@pytest.mark.parametrize("version", [(3, 11), (3, 10), (2, 7)])
def test_older_pythons_are_refused(version):
    assert _python_problems(version) == [f"Python 3.12 or later is required; this is {version[0]}.{version[1]}"]


@pytest.mark.parametrize("version", [(3, 12), (3, 13), (3, 14)])
def test_supported_pythons_pass(version):
    assert _python_problems(version) == []


def test_pyproject_and_min_python_name_the_same_floor():
    req = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["requires-python"]
    m = re.fullmatch(r">=\s*(\d+)\.(\d+)", req.strip())
    assert m and (int(m.group(1)), int(m.group(2))) == prereqs.MIN_PYTHON, req


def test_this_interpreter_meets_the_floor():
    assert sys.version_info[:2] >= prereqs.MIN_PYTHON

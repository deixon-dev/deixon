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

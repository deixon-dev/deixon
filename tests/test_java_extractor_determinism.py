"""The Java extractor names anonymous classes deterministically.
Fixture ``tests/fixtures/java/anon``: an interface's default method returns an anonymous implementation whose methods
call ``Listeners.this.…``, as a cache listener's ``postInitializedOnly`` may."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract

ROOT = Path(__file__).parent / "fixtures" / "java" / "anon"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


def test_two_extractions_are_byte_identical():
    a, b = extract(ROOT, JAR), extract(ROOT, JAR)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_an_anonymous_class_is_named_by_its_place_in_the_source():
    text = json.dumps(extract(ROOT, JAR))
    assert not re.search(r"Anonymous-[0-9a-fA-F-]{36}", text)
    assert set(re.findall(r'"rtype": "([^"]*)"', text)) == {"an.Listeners.Anonymous@10:16"}

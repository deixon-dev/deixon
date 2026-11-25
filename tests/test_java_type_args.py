"""The Java extractor keeps a field's type arguments, erased, in ``type_args``; ``type`` stays erased. Fixture ``tests/fixtures/java/generics``."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract

ROOT = Path(__file__).parent / "fixtures" / "java" / "generics"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")


@pytest.fixture(scope="module")
def fields():
    raw = extract(ROOT, JAR)
    return {(c["name"], f["name"]): f for c in raw["classes"] for f in c["fields"]}


def test_a_string_map_keeps_both_arguments_and_an_erased_type(fields):
    f = fields[("g.Node", "parentOf")]
    assert f["type"] == "java.util.Map"
    assert f["type_args"] == ["java.lang.String", "java.lang.String"]


def test_project_arguments_are_qualified_and_nested_generics_erased(fields):
    assert fields[("g.Node", "childrenOf")]["type_args"] == ["java.lang.String", "java.util.List"]
    assert fields[("g.Node", "kids")]["type_args"] == ["g.Node"]


def test_raw_primitive_and_plain_types_have_no_arguments(fields):
    assert fields[("g.Node", "raw")]["type_args"] == []
    assert fields[("g.Node", "depth")]["type_args"] == []
    assert fields[("g.Node", "name")]["type_args"] == []


def test_a_wildcard_stays_as_written(fields):
    assert fields[("g.Node", "weights")]["type_args"] == ["? extends Number"]


def test_a_record_component_is_read_the_same_way(fields):
    assert fields[("g.Edge", "ends")]["type_args"] == ["g.Node"]
    assert fields[("g.Edge", "weight")]["type_args"] == []


def test_an_argument_the_solver_cannot_resolve_is_qualified_by_its_import(fields):
    assert fields[("g.Holder", "items")]["type_args"] == ["org.example.lib.Missing"]

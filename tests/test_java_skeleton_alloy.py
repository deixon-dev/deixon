"""Alloy skeletons for Java classes."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.index.java import extract, java_inputs
from deixon_engine.skeleton.alloy import generate

ROOT = Path(__file__).parent / "fixtures" / "java" / "alloy"


@pytest.fixture(scope="module")
def tree():
    return java_inputs(ROOT).index, extract(ROOT)


def test_a_java_class_gives_typed_fields_public_operations_and_notes(tree):
    index, raw = tree
    sk = generate(index, "al.Registry", pattern="consistency-coherence", raw=raw)
    assert sk.elements["fields"] == ["names", "owners", "size", "version", "slots"]
    assert "names: set Elem" in sk.text and "owners: Elem -> lone Elem" in sk.text and "slots: set Elem" in sk.text   # a map
    assert "size: Int" in sk.text and "version: Int" in sk.text
    assert sk.elements["operations"] == ["register", "remove"]     # no constructor, private or static method
    skipped = " ".join(sk.skipped)
    assert "lock: synchronisation object" in skipped and "instances: static field" in skipped
    assert "label: java.lang.String" in skipped


def test_the_generated_module_parses_in_the_pinned_alloy(tree, tmp_path):
    from deixon_engine.mcp.server import build_server
    index, raw = tree
    sk = generate(index, "al.Registry", pattern="consistency-coherence", raw=raw)
    # completed as an author would: a claim and an assert body; nothing in the stubbed operations keeps it
    model = sk.text.replace("-- TODO claim: <one English sentence stating what must hold, in the reader's terms>",
                            "-- The size always equals the number of registered names.")
    model = model.replace("  all s: State | s = s  -- TODO: the structural claim over the fields above",
                          "  all s: State | s.size = #s.names")
    p = tmp_path / f"{sk.name}.als"
    p.write_text(model)
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    r = tools["alloy_check"].fn(model=str(p), mode="deixon")
    assert "refused" not in r, r                               # parsed, linted and run by the pinned Alloy


def test_a_java_class_with_no_container_or_integer_state_is_refused(tree):
    index, raw = tree
    with pytest.raises(Refusal):
        generate(index, "al.Plain", pattern="consistency-coherence", raw=raw)


def test_a_type_with_type_arguments_is_named_by_its_simple_name():
    # the extractor erases type arguments (java.util.Set), so this guards raw rows that keep them
    from deixon_engine.skeleton.alloy import _java_simple
    assert _java_simple("java.util.Map<String, java.util.List<Integer>>") == "Map" and _java_simple("int") == "int"

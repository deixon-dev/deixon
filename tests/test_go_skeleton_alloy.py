"""Alloy skeletons for Go structs."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.index.go import extract, go_inputs
from deixon_engine.skeleton.alloy import generate

ROOT = Path(__file__).parent / "fixtures" / "go" / "alloy"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def tree():
    return go_inputs(ROOT).index, extract(ROOT)


def test_a_go_struct_gives_typed_fields_public_operations_and_notes(tree):
    index, raw = tree
    sk = generate(index, "Registry", pattern="consistency-coherence", raw=raw)
    assert sk.elements["fields"] == ["names", "owners", "size"]
    assert "names: set Elem" in sk.text and "owners: Elem -> lone Elem" in sk.text
    assert "size: Int" in sk.text
    assert sk.elements["operations"] == ["Register", "Remove", "Reset"]     # no unexported method
    skipped = " ".join(sk.skipped)
    assert "mu: synchronisation object" in skipped
    assert "events: channel" in skipped and "label: string" in skipped


def test_the_generated_module_parses_in_the_pinned_alloy(tree, tmp_path):
    from deixon_engine.mcp.server import build_server
    index, raw = tree
    sk = generate(index, "Registry", pattern="consistency-coherence", raw=raw)
    model = sk.text.replace("-- TODO claim: <one English sentence stating what must hold, in the reader's terms>",
                            "-- The size always equals the number of registered names.")
    model = model.replace("  all s: State | s = s  -- TODO: the structural claim over the fields above",
                          "  all s: State | s.size = #s.names")
    p = tmp_path / f"{sk.name}.als"
    p.write_text(model)
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    r = tools["alloy_check"].fn(model=str(p), mode="deixon")
    assert "refused" not in r, r                               # parsed, linted and run by the pinned Alloy


def test_a_go_struct_with_no_container_or_integer_state_is_refused(tree):
    index, raw = tree
    with pytest.raises(Refusal):
        generate(index, "Plain", pattern="consistency-coherence", raw=raw)

"""The guard counts Go files and Go metadata names as TLA property inputs."""

import pytest

from deixon_engine.guard import jit

BASE = [("pkg/c.py", "a1"), ("pkg/.deixon/Counter.tla", "b1"), ("README.md", "c1")]


def test_go_files_move_the_tla_inputs_only():
    before = BASE + [("pkg/main.go", "g1")]
    after = BASE + [("pkg/main.go", "g2")]
    assert jit.property_inputs(before, "pkg", "tla") != jit.property_inputs(after, "pkg", "tla")
    assert jit.property_inputs(before, "pkg", "alloy") == jit.property_inputs(after, "pkg", "alloy")


@pytest.mark.parametrize("name", jit.GO_METADATA)
def test_go_metadata_moves_the_tla_inputs_at_any_depth(name):
    before = BASE + [(name, "m1")]
    after = BASE + [(name, "m2")]
    assert jit.property_inputs(before, "pkg", "tla") != jit.property_inputs(after, "pkg", "tla")
    assert jit.property_inputs(before, "pkg", "alloy") == jit.property_inputs(after, "pkg", "alloy")
    nested = [(f"sub/{name}", "m1")], [(f"sub/{name}", "m2")]      # nested modules hold their own
    assert jit.property_inputs(BASE + nested[0], "pkg", "tla") != jit.property_inputs(BASE + nested[1], "pkg", "tla")

"""A TLA property's inputs include the project metadata at the tree's root (``pyproject.toml``, ``setup.cfg``,
``setup.py``). The census's ``python_target`` reads them, and it picks the runtime the confirmation's switch analysis
models, so a change to one alone must re-check the property, not replay a cached verdict."""

import pytest

from deixon_engine.guard import jit
from test_verdict_cache import _approved, _change, _spy

BASE = [("pkg/c.py", "a1"), ("pkg/.deixon/Counter.tla", "b1"), ("README.md", "c1")]


@pytest.mark.parametrize("name", jit.PROJECT_METADATA)
def test_root_metadata_moves_the_tla_inputs_only(name):
    before = BASE + [(name, "m1")]
    after = BASE + [(name, "m2")]
    assert jit.property_inputs(before, "pkg", "tla") != jit.property_inputs(after, "pkg", "tla")
    assert jit.property_inputs(before, "pkg", "alloy") == jit.property_inputs(after, "pkg", "alloy")
    if not name.endswith(".py"):                                     # setup.py counts anywhere, as every .py does
        nested = [(f"docs/{name}", "m1")], [(f"docs/{name}", "m2")]  # only the clone root's metadata is read
        assert jit.property_inputs(BASE + nested[0], "pkg", "tla") == jit.property_inputs(BASE + nested[1], "pkg", "tla")


def test_a_metadata_change_alone_rechecks_the_property(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)                     # checked, and cached
    _change(repo, "README.md", "docs only\n")
    calls = _spy(monkeypatch, "property_verdict")
    _, _, st = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert calls == [] and st["properties_cached"] == 1                    # control: no input moved
    _change(repo, "pyproject.toml", '[project]\nrequires-python = ">=2.7"\n')
    _, _, st = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 1 and st["properties_checked"] == 1

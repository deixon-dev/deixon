"""``index.lean_cache`` direct units: the raw-facts cache key, hit/miss and corrupt-entry behaviour.

The module is a thin wrapper over ``index.rawcache`` passing Lean's constants, so these tests
exercise it through the wrapper's own public functions with a minimal one-module tree and no
toolchain.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _cache_on(monkeypatch):
    monkeypatch.setenv("DX_LEAN_CACHE", "1")
    monkeypatch.delenv("DX_LEAN_EXTRACT", raising=False)


def _tree(root: Path) -> Path:
    root.mkdir()
    (root / "M.lean").write_text("def f : Nat := 1\n")
    return root


def _reader(tmp_path: Path) -> Path:
    tool = tmp_path / "reader.py"
    tool.write_text("x = 1\n")
    return tool


def _entry(root: Path, name: str) -> Path:
    return root / ".deixon" / "cache" / name


def test_enabled_follows_the_cache_env_var(monkeypatch):
    from deixon_engine.index import lean_cache
    monkeypatch.setenv("DX_LEAN_CACHE", "1")
    assert lean_cache.enabled() is True
    monkeypatch.setenv("DX_LEAN_CACHE", "0")
    assert lean_cache.enabled() is False


def test_read_returns_the_stored_value_only_under_its_key(tmp_path):
    from deixon_engine.index import lean_cache
    root = _tree(tmp_path / "t")
    lean_cache.write(root, lean_cache.RAW, "key-a", json.dumps({"v": 1}))
    assert lean_cache.read(root, lean_cache.RAW, "key-a") == {"v": 1}
    assert lean_cache.read(root, lean_cache.RAW, "key-b") is None


def test_a_warm_raw_call_returns_the_stored_value_without_producing(tmp_path):
    from deixon_engine.index import lean_cache
    root = _tree(tmp_path / "t")
    tool = _reader(tmp_path)
    calls = []

    def produce():
        calls.append(1)
        return {"raw": "facts"}

    first = lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable,
                                     produce=produce, timeout=1)
    second = lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable,
                                      produce=produce, timeout=1)
    assert first == second == {"raw": "facts"}
    assert calls == [1]
    assert _entry(root, lean_cache.RAW).is_file()


def test_a_changed_source_is_a_raw_miss(tmp_path):
    from deixon_engine.index import lean_cache
    root = _tree(tmp_path / "t")
    tool = _reader(tmp_path)
    calls = []

    def produce():
        calls.append(1)
        return {"raw": "facts"}

    lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable, produce=produce, timeout=1)
    (root / "M.lean").write_text("def f : Nat := 2\n")
    lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable, produce=produce, timeout=1)
    assert calls == [1, 1]


def test_a_corrupt_raw_entry_is_a_miss_and_is_recomputed(tmp_path):
    from deixon_engine.index import lean_cache
    root = _tree(tmp_path / "t")
    tool = _reader(tmp_path)
    calls = []

    def produce():
        calls.append(1)
        return {"raw": "facts"}

    lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable, produce=produce, timeout=1)
    _entry(root, lean_cache.RAW).write_bytes(b"not gzip")
    out = lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable, produce=produce, timeout=1)
    assert out == {"raw": "facts"}
    assert calls == [1, 1]


def test_raw_key_is_deterministic_and_moves_with_sources_and_extra(tmp_path):
    from deixon_engine.index import lean_cache
    root = _tree(tmp_path / "t")
    tool = _reader(tmp_path)
    a = lean_cache.raw_key(root, helper=tool, lean=sys.executable)
    assert a == lean_cache.raw_key(root, helper=tool, lean=sys.executable)
    (root / "M.lean").write_text("def f : Nat := 2\n")
    assert a != lean_cache.raw_key(root, helper=tool, lean=sys.executable)
    assert lean_cache.raw_key(root, helper=tool, lean=sys.executable, extra="a") != \
        lean_cache.raw_key(root, helper=tool, lean=sys.executable, extra="b")


def test_inputs_key_moves_with_the_engine_sources(tmp_path, monkeypatch):
    from deixon_engine.index import lean_cache
    root = _tree(tmp_path / "t")
    tool = _reader(tmp_path)
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(lean_cache, "_ENGINE", engine)
    rkey = lean_cache.raw_key(root, helper=tool, lean=sys.executable)
    k1 = lean_cache.inputs_key(rkey, root)
    (engine / "a.py").write_text("x = 2\n")
    k2 = lean_cache.inputs_key(rkey, root)
    assert k1 != k2


def test_lean_inputs_are_built_once_then_served_from_the_cache(tmp_path, monkeypatch):
    from deixon_engine.index import lean, lean_cache
    root = _tree(tmp_path / "t")
    extracts, builds = [], []
    real_extract, real_build = lean.extract, lean.inputs_from_raw

    def counted_extract(r):
        extracts.append(r)
        return real_extract(r)

    def counted_build(doc, r):
        builds.append(r)
        return real_build(doc, r)

    monkeypatch.setattr(lean, "extract", counted_extract)
    monkeypatch.setattr(lean, "inputs_from_raw", counted_build)
    first = lean.lean_inputs(root)
    second = lean.lean_inputs(root)
    assert first.language == "lean" and second.language == "lean"
    assert len(extracts) == 1 and len(builds) == 1
    assert _entry(root, lean_cache.RAW).is_file() and _entry(root, lean_cache.INPUTS).is_file()

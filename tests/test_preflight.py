"""Fail fast on huge trees instead of grinding into MemoryLimit.

Whole-tree breadth on a tree of about 5,300 files ground 18/32/83 min before
refusing at 4 GB; a tree of about 2,600 indexed files refused propose at 4 GB
while passing at 8 GB. The watchdog fires within 0.5 s of crossing, so
growth is back-loaded: more ``check()`` sprinkles cannot fail fast. The
index layers pre-flight instead: over budget, refuse in under a second
with scoping guidance.
"""

from __future__ import annotations

import pytest

import deixon_engine.memguard as mg


def _py_tree(root, n, prefix="m"):
    for i in range(n):
        (root / f"{prefix}{i}.py").write_text("X = 1\n")
    return root


def test_file_budget_scales_with_the_limit(monkeypatch):
    monkeypatch.setattr(mg, "FILE_BUDGET_PER_GB", 500)
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "4096")
    assert mg.file_budget() == 2000
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "8192")
    assert mg.file_budget() == 4000


def test_file_budget_none_when_disabled(monkeypatch):
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "0")
    assert mg.file_budget() is None


def test_tree_too_large_refusal_names_files_and_scoping():
    exc = mg.TreeTooLarge(n_files=2587, budget=2000, limit=4096)
    body = mg.refusal(exc.peak, exc.limit, kind=exc.kind, reason=exc.reason)
    assert body["refused"] == "TreeTooLarge"
    assert "2587" in body["reason"] and "2000" in body["reason"]
    assert "scope" in body["reason"].lower()


def test_refusal_defaults_keep_memory_limit_shape():
    body = mg.refusal(5000.0, 4096)
    assert body["refused"] == "MemoryLimit"


def test_build_index_refuses_over_budget(tmp_path, monkeypatch):
    # budget 10 files at a 10 GB ceiling: a low ceiling would trip the parse loop's own check() on a
    # long-lived process already past it (the full suite's peak exceeds 1 GB by this file)
    monkeypatch.setattr(mg, "FILE_BUDGET_PER_GB", 1)
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "10240")  # budget: 10 files
    from deixon_engine.index.python import build_index
    with pytest.raises(mg.TreeTooLarge):
        build_index(_py_tree(tmp_path, 11))


def test_build_index_accepts_at_budget(tmp_path, monkeypatch):
    # budget 10 files at a 10 GB ceiling (see refuses_over_budget: a low ceiling trips check())
    monkeypatch.setattr(mg, "FILE_BUDGET_PER_GB", 1)
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "10240")  # budget: 10 files
    from deixon_engine.index.python import build_index
    index = build_index(_py_tree(tmp_path, 10))
    assert sum(len(m.files) for m in index.modules.values()) == 10


def test_build_index_estimate_ignores_test_modules(tmp_path, monkeypatch):
    # budget 10 files at a 10 GB ceiling (see refuses_over_budget: a low ceiling trips check())
    monkeypatch.setattr(mg, "FILE_BUDGET_PER_GB", 1)
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "10240")  # budget: 10 files
    from deixon_engine.index.python import build_index
    _py_tree(tmp_path, 10)
    _py_tree(tmp_path, 5, prefix="test_")
    index = build_index(tmp_path)  # estimate 10, not 15
    assert sum(len(m.files) for m in index.modules.values()) == 10


def test_build_index_skips_preflight_when_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(mg, "FILE_BUDGET_PER_GB", 10)
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "0")
    from deixon_engine.index.python import build_index
    index = build_index(_py_tree(tmp_path, 11))
    assert sum(len(m.files) for m in index.modules.values()) == 11


def test_build_index_real_threshold_refuses_before_parsing(tmp_path, monkeypatch):
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "4096")  # budget: 2000 files
    from deixon_engine.index.python import build_index
    with pytest.raises(mg.TreeTooLarge) as info:
        build_index(_py_tree(tmp_path, 2010))
    assert info.value.n_files == 2010


def test_java_extract_refuses_over_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(mg, "file_budget", lambda: 1)
    for i in range(2):
        (tmp_path / f"C{i}.java").write_text("class C {}\n")
    jar = tmp_path / "dummy.jar"
    jar.write_bytes(b"PCK")
    from deixon_engine.index.java import extract
    with pytest.raises(mg.TreeTooLarge):
        extract(tmp_path, jar=jar)


def test_check_raises_past_the_ceiling(monkeypatch):
    monkeypatch.setattr(mg, "peak_rss_mb", lambda: 5000.0)
    monkeypatch.setenv("DX_MEM_LIMIT_MB", "4096")
    with pytest.raises(mg.MemoryLimitExceeded):
        mg.check()
    monkeypatch.setattr(mg, "peak_rss_mb", lambda: 100.0)
    mg.check()  # under: never raises

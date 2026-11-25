"""A Go tree's raw facts and inputs are kept in its state folder, keyed by its sources, the helper, the
toolchain, its place and the engine; any change is a miss, and the cache never raises (the Java suite's shape)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

import deixon_engine.checker.process as process
import deixon_engine.index.go as G
from deixon_engine.facts.contract import dumps
from deixon_engine.index import go_cache
from deixon_engine.index.go import GoError, extract, go_inputs, helper

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")

FIX = Path(__file__).parent / "fixtures" / "go" / "locks"


@pytest.fixture(autouse=True)
def _cache_on(monkeypatch):
    monkeypatch.setenv("DX_GO_CACHE", "1")


@pytest.fixture(scope="module")
def binary():
    return helper()


@pytest.fixture
def runs(monkeypatch):
    """Every extractor launch, counted (the toolchain's ``version`` probe is not one)."""
    seen, real = [], process.run

    def counted(cmd, **kw):
        if "dx-go-extract" in os.path.basename(cmd[0]):
            seen.append(cmd)
        return real(cmd, **kw)
    monkeypatch.setattr(process, "run", counted)
    return seen


@pytest.fixture
def builds(monkeypatch):
    """Every ``inputs_from_raw`` build, counted."""
    seen, real = [], G.inputs_from_raw

    def counted(raw, root):
        seen.append(root)
        return real(raw, root)
    monkeypatch.setattr(G, "inputs_from_raw", counted)
    return seen


def _tree(root: Path) -> Path:
    shutil.copytree(FIX, root, dirs_exist_ok=True)
    return root


def _entry(root: Path, name: str) -> Path:
    return root / ".deixon" / "cache" / name


def test_a_warm_call_runs_neither_the_extractor_nor_the_build(tmp_path, runs, builds, binary):
    root = _tree(tmp_path / "t")
    cold = go_inputs(root)
    assert len(runs) == 1 and len(builds) == 1
    assert _entry(root, go_cache.RAW).is_file() and _entry(root, go_cache.INPUTS).is_file()
    warm = go_inputs(root)
    assert len(runs) == 1 and len(builds) == 1
    assert dumps(warm) == dumps(cold)
    assert extract(root) == extract(root) and len(runs) == 1


def test_a_changed_source_is_a_miss(tmp_path, runs, builds, binary):
    root = _tree(tmp_path / "t")
    go_inputs(root)
    (root / "counter.go").write_text((root / "counter.go").read_text().replace("bare++", "bare += 1"))
    go_inputs(root)
    assert len(runs) == 2 and len(builds) == 2


def test_another_helper_or_toolchain_is_another_raw_key(tmp_path, binary):
    root = _tree(tmp_path / "t")
    go = process.go()
    other = tmp_path / "helper2"
    shutil.copy2(binary, other)
    other.write_bytes(other.read_bytes() + b"\0")
    assert go_cache.raw_key(root, binary, go) != go_cache.raw_key(root, other, go)
    assert go_cache.raw_key(root, binary, go) == go_cache.raw_key(root, binary, go)
    other_go = tmp_path / "go"
    shutil.copy2(go, other_go)
    other_go.write_bytes(other_go.read_bytes() + b"\0")
    assert go_cache.raw_key(root, binary, go) != go_cache.raw_key(root, binary, str(other_go))


def test_a_changed_engine_rebuilds_the_inputs_from_the_kept_raw_facts(tmp_path, monkeypatch, runs, builds, binary):
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(go_cache, "_ENGINE", engine)
    root = _tree(tmp_path / "t")
    go_inputs(root)
    (engine / "a.py").write_text("x = 2\n")
    go_inputs(root)
    assert len(runs) == 1 and len(builds) == 2


def test_a_moved_tree_reuses_its_raw_facts_and_rebuilds_its_inputs(tmp_path, runs, builds, binary):
    root = _tree(tmp_path / "t")
    go_inputs(root)
    moved = tmp_path / "moved"
    shutil.copytree(root, moved)
    inp = go_inputs(moved)
    assert len(runs) == 1 and len(builds) == 2
    assert inp.facts.root == str(moved.resolve()) and inp.index.root == moved.resolve()

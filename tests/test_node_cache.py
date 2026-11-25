"""A Node tree's raw facts and inputs are kept in its state folder, keyed by its sources (node_modules/
pruned), the extractor, the interpreter, the grammar pins, its place and the engine; any change is a miss."""

from __future__ import annotations

import importlib.metadata as md
import shutil
import sys
import tomllib
from pathlib import Path

import pytest

import deixon_engine.facts.raw as R
import deixon_engine.index.node_extract as NX
from deixon_engine.facts.contract import dumps
from deixon_engine.index import node_cache
from deixon_engine.index.node import extract, node_inputs

FIX = Path(__file__).parent / "fixtures" / "node" / "access"


@pytest.fixture(autouse=True)
def _cache_on(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "1")


@pytest.fixture
def runs(monkeypatch):
    """Every in-process extraction, counted."""
    seen, real = [], NX.extract_tree

    def counted(root):
        seen.append(str(root))
        return real(root)

    monkeypatch.setattr(NX, "extract_tree", counted)
    return seen


@pytest.fixture
def builds(monkeypatch):
    """Every ``inputs_from_raw`` build, counted."""
    seen, real = [], R.inputs_from_raw

    def counted(raw, root):
        seen.append(str(root))
        return real(raw, root)

    monkeypatch.setattr(R, "inputs_from_raw", counted)
    return seen


def _tree(root: Path) -> Path:
    shutil.copytree(FIX, root, dirs_exist_ok=True)
    return root


def _entry(root: Path, name: str) -> Path:
    return root / ".deixon" / "cache" / name


def test_a_warm_call_extracts_nor_builds_nothing(tmp_path, runs, builds):
    root = _tree(tmp_path / "t")
    cold = node_inputs(root)
    assert len(runs) == 1 and len(builds) == 1
    assert _entry(root, node_cache.RAW).is_file() and _entry(root, node_cache.INPUTS).is_file()
    warm = node_inputs(root)
    assert len(runs) == 1 and len(builds) == 1
    assert dumps(warm) == dumps(cold)
    assert extract(root) == extract(root) and len(runs) == 1


def test_a_changed_source_is_a_miss(tmp_path, runs, builds):
    root = _tree(tmp_path / "t")
    node_inputs(root)
    (root / "loads.js").write_text((root / "loads.js").read_text().replace("size: 0", "size: 1"))
    node_inputs(root)
    assert len(runs) == 2 and len(builds) == 2


def test_node_modules_is_pruned_from_the_key(tmp_path, runs, builds):
    root = _tree(tmp_path / "t")
    node_inputs(root)
    vendor = root / "node_modules" / "dep"
    vendor.mkdir(parents=True)
    (vendor / "index.js").write_text("export const x = 1;\n")
    node_inputs(root)
    assert len(runs) == 1 and len(builds) == 1


def test_grammar_versions_in_the_key_change_the_key(tmp_path, monkeypatch):
    root = _tree(tmp_path / "t")
    before = node_cache.raw_key(root)
    assert node_cache.raw_key(root) == before
    monkeypatch.setattr(node_cache, "grammars", lambda: "tree-sitter==0.0.0")
    assert node_cache.raw_key(root) != before


def test_a_grammar_bump_busts_the_cached_raw_facts(tmp_path, monkeypatch, runs):
    root = _tree(tmp_path / "t")
    extract(root)
    extract(root)
    assert len(runs) == 1
    monkeypatch.setattr(node_cache, "grammars", lambda: "tree-sitter==0.0.0")
    extract(root)
    assert len(runs) == 2


def test_a_changed_engine_rebuilds_the_inputs_from_the_kept_raw_facts(tmp_path, monkeypatch, runs, builds):
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(node_cache, "_ENGINE", engine)
    root = _tree(tmp_path / "t")
    node_inputs(root)
    (engine / "a.py").write_text("x = 2\n")
    node_inputs(root)
    assert len(runs) == 1 and len(builds) == 2


def test_a_moved_tree_reuses_its_raw_facts_and_rebuilds_its_inputs(tmp_path, runs, builds):
    root = _tree(tmp_path / "t")
    node_inputs(root)
    moved = tmp_path / "moved"
    shutil.copytree(root, moved)
    inp = node_inputs(moved)
    assert len(runs) == 1 and len(builds) == 2
    assert inp.facts.root == str(moved.resolve()) and inp.index.root == moved.resolve()


def test_the_kill_switch_turns_the_arm_off(tmp_path, monkeypatch, runs):
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = _tree(tmp_path / "t")
    node_inputs(root)
    node_inputs(root)
    assert len(runs) == 2
    assert not _entry(root, node_cache.RAW).exists()


def test_pins_match_pyproject_and_the_imported_grammars():
    pins = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_bytes().decode())["project"][
        "dependencies"]
    for dist, pin in NX.PINS.items():
        assert f"{dist}=={pin}" in pins, dist
        assert md.version(dist) == pin, dist
    assert node_cache.grammars() == ",".join(f"{k}=={v}" for k, v in sorted(NX.PINS.items()))
    assert sys.executable  # the interpreter the raw key records

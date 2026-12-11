"""Option D step 2: the ingestion choke — what it accepts, what it refuses, and its cache domains.

No toolchain: the committed Confirm fixture is already a person-export-shaped document, so every
case here is a file the person could have produced. Two rules the design makes load-bearing are
pinned separately: an executable named by ``DX_LEAN_EXTRACT`` is read as data and never run, and
neither cache domain can answer across a change of facts source.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from conftest import lean_facts_doc, run_lean_exporter

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"
DOC = lean_facts_doc(FIX)


@pytest.fixture()
def tree(tmp_path):
    """A copy of the Confirm fixture, sources and manifest included, so a test can mutate the tree."""
    dst = tmp_path / "pkg"
    shutil.copytree(FIX, dst, ignore=shutil.ignore_patterns(".lake", ".deixon", "c"))
    return dst


@pytest.fixture()
def export(tmp_path):
    """The fixture's own facts as the person's export file, verified against ``tree``'s bytes."""
    p = tmp_path / "lean-facts.json"
    p.write_text(json.dumps(DOC))
    return p


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    """The Lean cache is on by default (only the cache tests turn it on), and the facts source is
    unset before and after every test: a test that points ``DX_LEAN_EXTRACT`` at its own tmp file
    must not leave the next file reading an export that no longer exists."""
    monkeypatch.setenv("DX_LEAN_CACHE", "0")
    monkeypatch.delenv("DX_LEAN_EXTRACT", raising=False)
    yield
    os.environ.pop("DX_LEAN_EXTRACT", None)


def _ingest(tree: Path, export: Path | None):
    from deixon_engine.index.lean import extract
    if export is not None:
        os.environ["DX_LEAN_EXTRACT"] = str(export)
    return extract(tree)


def _assert_refused(tree: Path, export: Path | None, *needles: str):
    from deixon_engine.index.lean import LeanError
    with pytest.raises(LeanError) as exc:
        _ingest(tree, export)
    message = str(exc.value)
    for n in needles:
        assert n in message, message
    return message


# -- accepted --------------------------------------------------------------------------------

def test_the_export_is_the_raw_document(tree, export):
    doc = _ingest(tree, export)
    assert doc["provenance"] == {"reader": "lean-extract"}
    assert doc["lean_trust"]["extern"] and doc["task_joins"]      # elaborated rows arrived


def test_ingested_facts_are_not_weak(tree, export):
    """The weak grade is what every refusal keys on: an ingested document must never look weak."""
    from deixon_engine.index.lean import lean_inputs
    from deixon_engine.index.lean_text import is_weak_facts, is_weak_raw
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    assert is_weak_raw(_ingest(tree, export)) is False
    assert is_weak_facts(lean_inputs(tree).facts) is False


def test_an_unset_variable_is_the_text_path(tree):
    doc = _ingest(tree, None)
    assert doc["provenance"] == {"reader": "lean-text"}
    from deixon_engine.index.lean_text import is_weak_raw
    assert is_weak_raw(doc) is True


# -- condition 1: source_hashes keys == files == the tree's modules, no gaps, no extras --------

def test_a_hashless_export_refuses(tree, export):
    doc = json.loads(export.read_text())
    del doc["source_hashes"]
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "source_hashes")


def test_empty_source_hashes_refuse(tree, export):
    doc = json.loads(export.read_text())
    doc["source_hashes"] = {}
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "source_hashes")


def test_a_files_row_with_no_hash_refuses(tree, export):
    """B1's concrete case: the letter of the design passes vacuously on a short map, so a gap refuses."""
    doc = json.loads(export.read_text())
    doc["files"].append({"path": "Other.lean", "package": "", "error": None})
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "Other.lean")


def test_a_hash_key_with_no_files_row_refuses(tree, export):
    doc = json.loads(export.read_text())
    doc["source_hashes"]["Nope.lean"] = "0" * 16
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "Nope.lean")


def test_a_path_escape_refuses(tree, export):
    doc = json.loads(export.read_text())
    doc["files"][0]["path"] = "../Confirm.lean"
    doc["source_hashes"] = {"../Confirm.lean": doc["source_hashes"]["Confirm.lean"]}
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "outside the tree")


def test_an_absolute_path_refuses(tree, export):
    doc = json.loads(export.read_text())
    doc["files"][0]["path"] = "/etc/Confirm.lean"
    doc["source_hashes"] = {"/etc/Confirm.lean": doc["source_hashes"]["Confirm.lean"]}
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "outside the tree")


def test_a_module_the_tree_lacks_refuses(tree, export):
    doc = json.loads(export.read_text())
    doc["files"].append({"path": "Gone.lean", "package": "", "error": None})
    doc["source_hashes"]["Gone.lean"] = "0" * 16
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "Gone")


def test_a_tree_module_the_export_lacks_refuses(tree, export):
    (tree / "Extra.lean").write_text("def extra : Nat := 1\n")
    _assert_refused(tree, export, "Extra")


def test_a_stale_export_refuses(tree, export):
    """B1's stated hazard: exported Monday, one source edited Tuesday."""
    p = tree / "Confirm.lean"
    p.write_text(p.read_text() + "\n-- edited after the export\n")
    message = _assert_refused(tree, export, "stale", "Confirm.lean")
    assert "export again" in message


def test_a_future_dxfacts_version_refuses(tree, export):
    doc = json.loads(export.read_text())
    doc["dxfacts_raw"] = 99
    export.write_text(json.dumps(doc))
    _assert_refused(tree, export, "dxfacts_raw")


# -- the file is data, never a program (the static-only ruling) --------------------------------

def test_an_executable_at_the_variable_is_read_as_data(tree, tmp_path):
    evil = tmp_path / "evil.sh"
    marker = tmp_path / "MARK-DX"
    evil.write_text(f"#!/bin/sh\ntouch {marker}\n")
    evil.chmod(0o755)
    _assert_refused(tree, evil, "not a JSON")
    assert not marker.exists()


def test_a_missing_export_refuses_rather_than_falling_back(tmp_path, tree):
    _assert_refused(tree, tmp_path / "absent.json", "cannot be read")


# -- condition 2: both cache domains separate on the facts source -----------------------------

def test_set_after_warm_text_reads_the_export(tree, export, monkeypatch):
    """(a) a text read warms the cache; naming an export must not be answered by it."""
    monkeypatch.setenv("DX_LEAN_CACHE", "1")
    assert _ingest(tree, None)["provenance"] == {"reader": "lean-text"}
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    assert _ingest(tree, export)["provenance"] == {"reader": "lean-extract"}


def test_unset_after_warm_export_reads_text(tree, export, monkeypatch):
    """(b) an elaborated read warms the cache; unsetting must not be answered by it."""
    monkeypatch.setenv("DX_LEAN_CACHE", "1")
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    assert _ingest(tree, export)["provenance"] == {"reader": "lean-extract"}
    monkeypatch.delenv("DX_LEAN_EXTRACT", raising=False)
    assert _ingest(tree, None)["provenance"] == {"reader": "lean-text"}


def test_warm_cache_still_refuses_a_mutated_source(tree, export, monkeypatch):
    """The export is re-verified on every load, outside the cache's blind-hit path."""
    monkeypatch.setenv("DX_LEAN_CACHE", "1")
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    assert _ingest(tree, export)["provenance"] == {"reader": "lean-extract"}
    p = tree / "Confirm.lean"
    p.write_text(p.read_text() + "\n-- drift\n")
    _assert_refused(tree, export, "stale")


def test_a_warm_inputs_entry_cannot_outlive_the_export(tree, export, monkeypatch):
    """``lean_inputs`` verifies before the inputs cache is consulted (a warm entry never calls extract)."""
    from deixon_engine.index.lean import lean_inputs
    from deixon_engine.index.lean_text import is_weak_facts
    monkeypatch.setenv("DX_LEAN_CACHE", "1")
    assert is_weak_facts(lean_inputs(tree).facts) is True          # warm, from text
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    assert is_weak_facts(lean_inputs(tree).facts) is False         # the export answers, not the entry
    p = tree / "Confirm.lean"
    p.write_text(p.read_text() + "\n-- drift\n")
    from deixon_engine.index.lean import LeanError
    with pytest.raises(LeanError, match="stale"):
        lean_inputs(tree)


# -- the same door opens the Alloy skeleton (G6) ----------------------------------------------

def test_alloy_skeleton_generates_once_the_export_is_read(tree, export):
    """``generate`` re-extracts through the choke, so the export's structure field types reach it:
    the 119 structural candidates a Lean run proposes can now be turned into a model."""
    from deixon_engine.index.lean import lean_inputs
    from deixon_engine.skeleton.alloy import generate
    os.environ["DX_LEAN_EXTRACT"] = str(export)
    sk = generate(lean_inputs(tree).index, "Confirm.Chain", pattern="hierarchy-containment")
    assert sk.text.startswith("module ChainStruct")
    assert "sig State {" in sk.text and "pred Op_next" in sk.text


def test_alloy_skeleton_still_refuses_a_text_read(tree):
    from deixon_engine.errors import Refusal
    from deixon_engine.index.lean import lean_inputs
    from deixon_engine.skeleton.alloy import generate
    with pytest.raises(Refusal):
        generate(lean_inputs(tree).index, "Confirm.Chain", pattern="hierarchy-containment")


# -- the two walks agree by construction (B4: no walk divergence to document) ----------------

@pytest.mark.skipif(shutil.which("lean") is None or shutil.which("lake") is None,
                    reason="needs the Lean toolchain")
def test_the_exporter_walks_the_same_modules_as_the_product(tmp_path):
    """A custom non-dot ``packagesDir``: what ``_modules`` reads is what the exporter emits, so a tree
    like this cannot refuse ingestion forever over a walk difference (the step-2 review's B4)."""
    from deixon_engine.index.lean import _ensure_build, _modules
    root = tmp_path / "walk"
    root.mkdir()
    (root / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
    (root / "lakefile.lean").write_text(
        'import Lake\nopen Lake DSL\n\npackage walk where\n\n@[default_target]\n'
        'lean_lib Walk where\n  globs := #[.andSubmodules `Walk]\n')
    (root / "lake-manifest.json").write_text(
        '{"version": "1.3.0", "packagesDir": "vendor/deps", "packages": [], "name": "walk"}\n')
    (root / "Walk.lean").write_text("def a : Nat := 1\n")
    (root / "Walk").mkdir()
    (root / "Walk" / "Deep.lean").write_text("def deep : Nat := 3\n")
    deps = root / "vendor" / "deps" / "Dep"
    deps.mkdir(parents=True)
    (deps / "Dep.lean").write_text("def dep : Nat := 4\n")
    _ensure_build(root)
    doc = run_lean_exporter(root)
    rels = sorted(f["path"] for f in doc["files"])
    assert rels == ["Walk.lean", "Walk/Deep.lean"], rels
    assert sorted(r[:-len(".lean")].replace("/", ".") for r in rels) == _modules(root)

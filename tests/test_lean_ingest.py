"""Option D step 2: the ingestion choke — what it accepts, what it refuses, and its cache domains.

No toolchain: the committed Confirm fixture is already a person-export-shaped document, so every
case here is a file the person could have produced. Two rules the design makes load-bearing are
pinned separately: an executable named by ``DX_LEAN_EXTRACT`` is read as data and never run, and
neither cache domain can answer across a change of facts source.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import shutil
from pathlib import Path

import pytest

from conftest import lean_facts_doc, run_lean_exporter

FIX = Path(__file__).parent / "fixtures" / "lean" / "confirm"
ROOT = Path(__file__).resolve().parents[1]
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
    # the needle names the refusal, not the key: "source_hashes" alone is in this test's own
    # tmp_path (pytest names the dir after the test), so it would pass even if the reason changed.
    _assert_refused(tree, export, "hashless export refuses")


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


def test_a_text_readers_document_refuses(tree, tmp_path):
    """A weak (text-read) document has no source_hashes: pointing the variable at one refuses, so the
    door never admits a weak grade as elaborated — the silent-downgrade hazard read in reverse."""
    from deixon_engine.index.lean_text import emit_tree
    sources = {rel: (tree / rel).read_text(errors="replace")
               for rel in sorted(f["path"] for f in DOC["files"])}
    weak = emit_tree(sources)
    assert weak["provenance"] == {"reader": "lean-text"}
    p = tmp_path / "weak-facts.json"
    p.write_text(json.dumps(weak))
    _assert_refused(tree, p, "source_hashes")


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


def test_the_confirm_fixture_yields_fact_rows(tree, export):
    """The per-language fixture is not empty: at least one fact row comes out of it."""
    doc = _ingest(tree, export)
    assert doc["functions"], "the Lean fixture yielded no function fact rows"
    assert doc["classes"], "the Lean fixture yielded no class fact rows"
    assert doc["task_joins"], "the Lean fixture yielded no task-join fact rows"


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

MUTATIONS = {
    "fixture-emptied-of-its-facts": (
        "index/lean.py",
        '        if export is not None:\n            return export\n',
        '        if export is not None:\n            return {**export, "functions": [], "classes": [], "starts": [],\n                    "task_joins": [], "lean_trust": {}}   # mutation: the fixture\'s facts are emptied\n',
        "test_the_confirm_fixture_yields_fact_rows",
    ),
    "missing-export-falls-back-to-text": (
        "index/lean.py",
        '    data, doc = _read_export(path)\n',
        '    try:\n        data, doc = _read_export(path)\n    except LeanError:\n        return None, TEXT_SOURCE  # mutation: a missing export falls back to text\n',
        "test_a_missing_export_refuses_rather_than_falling_back",
    ),
    "hashless-export-admitted": (
        "index/lean.py",
        '    if not isinstance(hashes, dict) or not hashes:\n',
        '    if False:  # mutation: a hashless (weak) document is admitted\n',
        "test_empty_source_hashes_refuse",
    ),
    "wrong-version-export-admitted": (
        "index/lean.py",
        '    if version not in READ_VERSIONS:\n',
        '    if False:  # mutation: the version check is dropped\n',
        "test_a_future_dxfacts_version_refuses",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {
        "fixture-emptied-of-its-facts",
        "missing-export-falls-back-to-text",
        "hashless-export-admitted",
        "wrong-version-export-admitted",
    }
    assert len(MUTATIONS) == 4
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived

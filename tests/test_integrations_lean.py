"""The ``lean`` integration in the shared integrations record: detection, no baseline, lock merge, drift."""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from pathlib import Path

import pytest

from deixon_engine.integrations import record
from deixon_engine.integrations.lean import read_lean_source
from deixon_engine.integrations.record import (
    detect,
    load_record,
    note_egm_sources,
    note_lean_sources,
    note_sdd_sources,
    note_thread_sources,
    record_path,
    set_choice,
)

CORE = '''/-- The total stays nonnegative. -/
theorem total_nonneg (n : Nat) : n + 0 = n := by
  simp
'''


def _lean_tree(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "lakefile.lean").write_text("import Lake\n")
    (root / "Core.lean").write_text(CORE)
    return root


def test_detect_finds_lean_and_offers_it_once(tmp_path):
    root = _lean_tree(tmp_path / "pkg")
    first = detect(root)
    assert {"name": "lean", "detail": "Lean package: 1 module(s)"} in first["found"]
    assert first["offers"].count("lean") == 1
    set_choice(root, "lean", True)
    second = detect(root)
    assert "lean" not in second["offers"]
    assert second["choices"]["lean"] is True


def test_detect_alone_records_no_baseline(tmp_path):
    root = _lean_tree(tmp_path / "pkg")
    detect(root)
    detect(root)
    assert load_record(root)["lean_sources"] == {}
    assert not record_path(root).exists()


def test_note_lean_sources_merges_under_lock(tmp_path):
    root = _lean_tree(tmp_path / "pkg")
    note_egm_sources(root, {"egm.md": "1" * 16})
    note_sdd_sources(root, {"specs/a.md": "2" * 16})
    note_thread_sources(root, {"thread.md": "3" * 16})
    held = []
    real_load = record.load_record

    def probe(where):
        import fcntl, os
        lock = Path(str(record_path(where)) + ".lock")
        fd = os.open(str(lock), os.O_RDWR)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
                held.append(False)
            except BlockingIOError:
                held.append(True)
        finally:
            os.close(fd)
        return real_load(where)

    record.load_record = probe
    try:
        assert note_lean_sources(root, {"Core.lean": "4" * 16}) == {"Core.lean": None}
    finally:
        record.load_record = real_load
    assert held == [True], "note_lean_sources did not hold the record lock during its load"
    rec = load_record(root)
    assert rec["egm_sources"] == {"egm.md": "1" * 16}
    assert rec["sdd_sources"] == {"specs/a.md": "2" * 16}
    assert rec["thread_sources"] == {"thread.md": "3" * 16}
    assert rec["lean_sources"] == {"Core.lean": "4" * 16}
    assert (tmp_path / "pkg" / ".deixon" / "integrations.yaml.lock").exists()


def test_lean_drift_reports_changed_and_removed_after_a_read(tmp_path):
    root = _lean_tree(tmp_path / "pkg")
    set_choice(root, "lean", True)
    detect(root)
    read_lean_source(root)
    assert load_record(root)["lean_sources"] == {
        "Core.lean": record.sha_text(CORE)}
    assert detect(root)["lean_drift"] == []

    (root / "Core.lean").write_text(CORE + "\n-- edited\n")
    assert detect(root)["lean_drift"] == [
        {"file": "Core.lean", "change": "changed since it was read"}]

    (root / "Extra.lean").write_text("def extra : Nat := 1\n")
    assert [d["file"] for d in detect(root)["lean_drift"]] == ["Core.lean"]  # added-file drift deferred
    read_lean_source(root)
    assert load_record(root)["lean_sources"]["Extra.lean"]

    (root / "Core.lean").unlink()
    drift = detect(root)["lean_drift"]
    assert {"file": "Core.lean", "change": "removed"} in drift


# ---------------------------------------------------------------- rule 12: mutation rows and replay

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def _assert_detect_no_baseline(module, tmp_path: Path) -> None:
    root = _lean_tree(tmp_path / "pkg")
    module.detect(root)
    assert module.load_record(root)["lean_sources"] == {}
    assert not module.record_path(root).exists()


def _assert_lean_sources_recorded(module, tmp_path: Path) -> None:
    root = tmp_path / "pkg"
    root.mkdir(parents=True, exist_ok=True)
    module.note_lean_sources(root, {"Core.lean": "a" * 16})
    assert module.load_record(root)["lean_sources"] == {"Core.lean": "a" * 16}


MUTATIONS = {
    "detect-writes-lean-baseline": {
        "module": "deixon_engine.integrations.record",
        "old": ('    from ..index.lean import lean_modules\n'
                '    lean_mods = lean_modules(root)\n'
                '    if lean_mods:\n'
                '        found.append({"name": "lean", "detail": f"Lean package: {len(lean_mods)} module(s)"})\n'),
        "new": ('    from ..index.lean import lean_modules\n'
                '    lean_mods = lean_modules(root)\n'
                '    if lean_mods:\n'
                '        found.append({"name": "lean", "detail": f"Lean package: {len(lean_mods)} module(s)"})\n'
                '        note_lean_sources(root, {m.replace(".", "/") + ".lean": "0" * 16 for m in lean_mods})\n'),
        "test": "test_detect_alone_records_no_baseline",
        "probe": _assert_detect_no_baseline,
    },
    "lean-sources-not-recorded": {
        "module": "deixon_engine.integrations.record",
        "old": '    return note_sources(root, "lean_sources", hashes)\n',
        "new": '    return {}\n',
        "test": "test_note_lean_sources_merges_under_lock",
        "probe": _assert_lean_sources_recorded,
    },
}


def test_every_mutation_row_bites(tmp_path):
    assert set(MUTATIONS) == {"detect-writes-lean-baseline", "lean-sources-not-recorded"}
    assert len(MUTATIONS) == 2
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        shipped = importlib.import_module(row["module"])
        row["probe"](shipped, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)

"""SIM-log compaction: superseded lines fold into the archive, the surface caps at top-k.

``sim_compact`` moves folded lines verbatim to ``sim-log.archive.jsonl`` and leaves a digest line in the
live file, so the live set is unchanged and an audit proves what moved by hashing the archive's tail.
The surfaced ``same-problem tuning memory`` holds the 10 most recent live entries by date, plus a
spillover count; ``none`` still reads when silent.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from deixon_engine.findings.store import DispositionLog
from deixon_engine.guard.jit import (
    SIM_SURFACE_K,
    SimLogRefused,
    _sim_append_if_absent,
    _sim_append_unlocked,
    _sim_archive_ids,
    _sim_check_digest,
    _sim_compact_unlocked,
    _sim_lines,
    _sim_shown,
    append_sim_entry,
    sim_archive_path,
    sim_compact,
    sim_entry_from_ruling,
    sim_path,
    sim_selector_lines,
    sim_surface,
)

PROBLEM = "detector precision tuning"


def _ruling(fp, rid, **overrides):
    line = {"fingerprint": fp, "id": rid, "disposition": "withdrawn-by-person",
            "who": "A. Person", "round": "r1", "reason": "the detector was noisy here"}
    line.update(overrides)
    return line


def _entry(fp, rid, date, **overrides):
    return sim_entry_from_ruling(_ruling(fp, rid, **overrides), date=date)


def _chain(root: Path, fp: str, dates) -> list[str]:
    """One supersede chain on one subject: each line supersedes the last. Returns the ids."""
    ids, prev = [], None
    for i, day in enumerate(dates):
        rid = f"ruling-{fp}-{i}"
        kw = {"supersedes": prev} if prev is not None else {}
        entry = _entry(fp, rid, f"2026-11-{day:02d}T10:00:00+00:00", **kw)
        append_sim_entry(root, entry)
        ids.append(entry["id"])
        prev = rid
    return ids


def _live_file(root: Path) -> list[dict]:
    return [json.loads(ln) for ln in sim_path(root).read_text().splitlines() if ln.strip()]


def _archive_file(root: Path) -> list[dict]:
    return [json.loads(ln) for ln in sim_archive_path(root).read_text().splitlines() if ln.strip()]


# ------------------------------------------------------------------ compaction mechanics


def test_compact_keeps_the_live_set_plus_a_digest_and_shrinks(tmp_path):
    root = tmp_path / "project"
    first, second = _chain(root, "fp-one", (3, 9))
    lone = _entry("fp-two", "ruling-lone", "2026-11-05T10:00:00+00:00")
    append_sim_entry(root, lone)
    before_ids = {e["id"] for e in _sim_lines(root)}
    assert before_ids == {first, second, lone["id"]}
    before_bytes = sim_path(root).stat().st_size

    out = sim_compact(root)

    assert out == {"before_bytes": before_bytes, "after_bytes": sim_path(root).stat().st_size,
                   "folded": 1, "live": 2}
    assert out["after_bytes"] < out["before_bytes"]
    assert {e["id"] for e in _sim_lines(root)} == {second, lone["id"]}     # the live set, unchanged
    lines = _live_file(root)
    assert [ln.get("id", ln.get("kind")) for ln in lines] == [second, lone["id"], "compaction"]
    digest = lines[-1]
    assert digest["folded"] == 1 and digest["live"] == 2 and digest["archive"] == "sim-log.archive.jsonl"
    archived = _archive_file(root)
    assert [e["id"] for e in archived] == [first]


def test_digest_sha256_matches_the_archive_tail(tmp_path):
    root = tmp_path / "project"
    _chain(root, "fp-one", (3, 9))
    out = sim_compact(root)
    digest = _live_file(root)[-1]
    tail = "".join(sim_archive_path(root).read_text().splitlines(keepends=True)[-out["folded"]:])
    assert hashlib.sha256(tail.encode("utf-8")).hexdigest() == digest["folded_sha256"]


def test_compact_is_idempotent(tmp_path):
    root = tmp_path / "project"
    _chain(root, "fp-one", (3, 9))
    sim_compact(root)
    settled = sim_path(root).read_bytes()
    out = sim_compact(root)
    assert out == {"before_bytes": len(settled), "after_bytes": len(settled), "folded": 0, "live": 1}
    assert sim_path(root).read_bytes() == settled


def test_compact_without_a_log_folds_nothing_and_writes_nothing(tmp_path):
    root = tmp_path / "project"
    assert sim_compact(root) == {"before_bytes": 0, "after_bytes": 0, "folded": 0, "live": 0}
    assert not (root / ".deixon").exists()


def test_compact_twice_accumulates_the_archive(tmp_path):
    root = tmp_path / "project"
    ids = _chain(root, "fp-one", (3, 9))
    sim_compact(root)
    third = _entry("fp-one", "ruling-fp-one-2", "2026-11-12T10:00:00+00:00",
                   supersedes="ruling-fp-one-1")
    append_sim_entry(root, third)
    out = sim_compact(root)
    assert out["folded"] == 1 and out["live"] == 1
    assert [e["id"] for e in _archive_file(root)] == [ids[0], ids[1]]   # oldest compaction first
    digests = [ln for ln in _live_file(root) if ln.get("kind") == "compaction"]
    assert [d["folded"] for d in digests] == [1, 1]
    assert sum(d["folded"] for d in digests) == len(_archive_file(root))
    assert {e["id"] for e in _sim_lines(root)} == {third["id"]}


def test_sync_after_compact_neither_resurrects_nor_refuses(tmp_path):
    """The folded ruling's entry stays folded: without the archive check, ``sync_sim`` would re-append
    it and the subject rule would refuse every SIM read."""
    root = tmp_path / "project"
    (root / ".deixon" / "findings").mkdir(parents=True)
    log = DispositionLog(root / ".deixon" / "findings" / "dispositions.jsonl")
    r1 = log.append(_ruling("fp-sync", "sync-r1"))
    r2 = log.append(_ruling("fp-sync", "sync-r2", round="r2", supersedes=r1["id"]))
    id1, id2 = (sim_entry_from_ruling(r)["id"] for r in (r1, r2))
    assert sim_surface(root, PROBLEM) == f"same-problem tuning memory: {id2}"
    sim_compact(root)
    assert sim_surface(root, PROBLEM) == f"same-problem tuning memory: {id2}"
    # the folded id is gone as an entry (it stays a supersedes pointer), and rests in the archive
    assert [e["id"] for e in _sim_lines(root)] == [id2]
    assert [e["id"] for e in _archive_file(root)] == [id1]


# ------------------------------------------------------------------ the top-k surface


def _many(root: Path, n: int, start_day: int = 1) -> list[str]:
    """``n`` live entries on ``n`` subjects, written oldest first."""
    ids = []
    for i in range(n):
        entry = _entry(f"fp-many-{i}", f"many-{i}", f"2026-10-{start_day + i:02d}T10:00:00+00:00")
        append_sim_entry(root, entry)
        ids.append(entry["id"])
    return ids


def test_surface_caps_at_ten_with_a_spillover_count(tmp_path):
    assert SIM_SURFACE_K == 10
    root = tmp_path / "project"
    ids = _many(root, 13)
    assert sim_surface(root, PROBLEM) == (
        "same-problem tuning memory: " + ", ".join(ids[3:]) + ", and 3 more")


def test_surface_keeps_write_order_and_picks_by_recency(tmp_path):
    root = tmp_path / "project"
    old = _entry("fp-old", "old", "2026-09-01T10:00:00+00:00")
    new = _entry("fp-new", "new", "2026-12-01T10:00:00+00:00")
    mid = _entry("fp-mid", "mid", "2026-10-01T10:00:00+00:00")
    for entry in (old, new, mid):                       # written out of date order
        append_sim_entry(root, entry)
    assert sim_surface(root, PROBLEM, k=2) == (
        f"same-problem tuning memory: {new['id']}, {mid['id']}, and 1 more")


def test_surface_breaks_date_ties_by_later_line(tmp_path):
    root = tmp_path / "project"
    day = "2026-10-10T10:00:00+00:00"
    first = _entry("fp-tie-a", "tie-a", day)
    second = _entry("fp-tie-b", "tie-b", day)
    append_sim_entry(root, first)
    append_sim_entry(root, second)
    assert sim_surface(root, PROBLEM, k=1) == f"same-problem tuning memory: {second['id']}, and 1 more"


def test_surface_without_spill_is_unchanged_and_none_when_silent(tmp_path):
    root = tmp_path / "project"
    assert sim_surface(root, PROBLEM) == "none"
    lone = _entry("fp-lone", "lone", "2026-11-05T10:00:00+00:00")
    append_sim_entry(root, lone)
    assert sim_surface(root, PROBLEM) == f"same-problem tuning memory: {lone['id']}"
    assert sim_selector_lines(root, PROBLEM)[0] == f"same-problem tuning memory: {lone['id']}"
    assert sim_selector_lines(tmp_path / "empty", PROBLEM) == ["none"]


def test_selector_caps_its_entry_lines_with_the_surface(tmp_path):
    root = tmp_path / "project"
    ids = _many(root, 12)
    lines = sim_selector_lines(root, PROBLEM)
    assert lines[0] == "same-problem tuning memory: " + ", ".join(ids[2:]) + ", and 2 more"
    assert len(lines) == 11
    assert all(any(i in ln for i in ids[2:]) for ln in lines[1:])


# ------------------------------------------------------------------ negative tests (Rule 2)


def test_compact_and_its_helpers_refuse(tmp_path):
    """``sim_compact``, ``_sim_archive_ids`` and ``_sim_shown`` are named inside ``pytest.raises``."""
    bad = tmp_path / "badline"
    (bad / ".deixon").mkdir(parents=True)
    (bad / ".deixon" / "sim-log.jsonl").write_text("{not json}\n")
    with pytest.raises(SimLogRefused):
        sim_compact(bad)
    with pytest.raises(SimLogRefused):
        _sim_lines(bad)
    badarchive = tmp_path / "badarchive"
    (badarchive / ".deixon").mkdir(parents=True)
    (badarchive / ".deixon" / "sim-log.archive.jsonl").write_text("{not json}\n")
    with pytest.raises(SimLogRefused):
        _sim_archive_ids(badarchive)
    baddigest = tmp_path / "baddigest"
    (baddigest / ".deixon").mkdir(parents=True)
    (baddigest / ".deixon" / "sim-log.jsonl").write_text('{"kind": "compaction", "folded": 1}\n')
    with pytest.raises(SimLogRefused):
        sim_compact(baddigest)
    with pytest.raises(SimLogRefused):
        _sim_shown([], 0)


# ------------------------------------------------------------------ the tool


def test_sim_compact_tool_answers_through_the_protocol(tmp_path):
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless

    root = tmp_path / "project"
    _chain(root, "fp-tool", (3, 9))
    note_stateless(str(root), "the sim-compact tool test drives one call")
    server = build_server(prerequisite_problems=[])
    result = asyncio.run(server.call_tool("sim_compact", {"root": str(root)}))
    assert not result.is_error
    body = json.loads(result.content[0].text)
    assert body == {"before_bytes": body["before_bytes"], "after_bytes": body["after_bytes"],
                    "folded": 1, "live": 1}
    assert body["after_bytes"] < body["before_bytes"]


# ------------------------------------------------------------------ concurrency: one lock over every writer


@pytest.mark.parametrize("writer", ["append_sim_entry", "_sim_append_if_absent"])
def test_an_append_inside_the_compaction_window_survives(tmp_path, monkeypatch, writer):
    """A second session's append that arrives between compaction's read and its replace is not erased.

    The append is started from inside the window (the temp file's creation, after the read and the archive
    append, before the ``os.replace``) on another thread. Under the shared lock it waits and lands after the
    replace; without the lock it lands in the window and the rewrite erases it from the live file and the
    archive alike. ``_sim_append_if_absent`` is golden intake's and ``sync_sim``'s writer."""
    from deixon_engine.guard import jit

    root = tmp_path / "project"
    _chain(root, "fp-old", (3, 9))
    late = _entry("fp-late", "ruling-late", "2026-11-20T10:00:00+00:00")
    write = {"append_sim_entry": append_sim_entry, "_sim_append_if_absent": _sim_append_if_absent}[writer]
    real_mkstemp = jit.tempfile.mkstemp
    seen = {}

    def in_the_window(*a, **kw):
        t = threading.Thread(target=write, args=(root, late))
        t.start()
        t.join(timeout=1.0)
        seen["waited"] = t.is_alive()
        seen["thread"] = t
        return real_mkstemp(*a, **kw)

    monkeypatch.setattr(jit.tempfile, "mkstemp", in_the_window)
    out = sim_compact(root)
    seen["thread"].join(timeout=10)
    assert not seen["thread"].is_alive()
    assert out["folded"] == 1
    live_ids = [e.get("id") for e in _live_file(root)]
    archived = [e["id"] for e in _archive_file(root)]
    assert late["id"] in live_ids, (live_ids, archived)
    assert late["id"] not in archived
    assert seen["waited"], "the append ran inside the compaction window instead of waiting for the lock"


def test_two_processes_compacting_and_appending_lose_nothing(tmp_path):
    """The lock is an OS ``flock`` on ``sim-log.lock``: a writer in another process waits on it too."""
    from deixon_engine.guard.jit import _sim_locked

    root = tmp_path / "project"
    _chain(root, "fp-old", (3, 9))
    late = _entry("fp-proc", "ruling-proc", "2026-11-21T10:00:00+00:00")
    code = ("import json,sys; from deixon_engine.guard.jit import append_sim_entry; "
            "append_sim_entry(sys.argv[1], json.loads(sys.argv[2]))")
    import deixon_engine
    env = dict(os.environ, PYTHONPATH=str(Path(deixon_engine.__file__).resolve().parents[1]))  # this run's src
    with _sim_locked(root):
        proc = subprocess.Popen([sys.executable, "-B", "-c", code, str(root), json.dumps(late)], env=env)
        with pytest.raises(subprocess.TimeoutExpired):
            proc.wait(timeout=1.5)      # held out while the lock is held
        assert late["id"] not in {e.get("id") for e in _live_file(root)}
    assert proc.wait(timeout=60) == 0
    assert late["id"] in {e.get("id") for e in _live_file(root)}


# ------------------------------------------------------------------ the archive travels with the log


def test_a_missing_archive_refuses_by_name_at_every_read_point(tmp_path):
    root = tmp_path / "project"
    (root / ".deixon" / "findings").mkdir(parents=True)
    log = DispositionLog(root / ".deixon" / "findings" / "dispositions.jsonl")
    r1 = log.append(_ruling("fp-gone", "gone-r1"))
    log.append(_ruling("fp-gone", "gone-r2", round="r2", supersedes=r1["id"]))
    sim_surface(root, PROBLEM)
    assert sim_compact(root)["folded"] == 1
    sim_archive_path(root).unlink()
    with pytest.raises(SimLogRefused, match="sim-log.archive.jsonl and that file is missing"):
        _sim_archive_ids(root)
    with pytest.raises(SimLogRefused, match="sim-log.archive.jsonl"):
        sim_surface(root, PROBLEM)
    with pytest.raises(SimLogRefused, match="sim-log.archive.jsonl"):
        sim_selector_lines(root, PROBLEM)


def test_a_short_archive_refuses_and_a_whole_one_reads(tmp_path):
    root = tmp_path / "project"
    _chain(root, "fp-short", (3, 9, 12))
    assert sim_compact(root)["folded"] == 2
    assert len(_archive_file(root)) == 2
    _sim_archive_ids(root)                                   # whole: reads
    first = sim_archive_path(root).read_text().splitlines(keepends=True)[0]
    sim_archive_path(root).write_text(first)
    with pytest.raises(SimLogRefused, match="holds 1"):
        _sim_archive_ids(root)


@pytest.mark.parametrize("damage", ["missing", "short"])
def test_compaction_refuses_over_a_missing_or_short_archive(tmp_path, damage):
    """A second compaction over a lost archive would start a new one, and restoring the old archive would then
    lose the lines it folded: it refuses instead, and writes nothing."""
    root = tmp_path / "project"
    _chain(root, "fp-lost", (3, 9, 12))
    assert sim_compact(root)["folded"] == 2
    if damage == "missing":
        sim_archive_path(root).unlink()
    else:
        sim_archive_path(root).write_text(sim_archive_path(root).read_text().splitlines(keepends=True)[0])
    append_sim_entry(root, _entry("fp-lost", "ruling-fp-lost-3", "2026-11-20T10:00:00+00:00", supersedes="ruling-fp-lost-2"))
    log_before = sim_path(root).read_bytes()
    archive_before = sim_archive_path(root).read_bytes() if sim_archive_path(root).exists() else None
    with pytest.raises(SimLogRefused, match="sim-log.archive.jsonl"):
        sim_compact(root)
    assert sim_path(root).read_bytes() == log_before
    assert (sim_archive_path(root).read_bytes() if sim_archive_path(root).exists() else None) == archive_before


def test_a_log_without_digests_needs_no_archive(tmp_path):
    root = tmp_path / "project"
    _chain(root, "fp-plain", (3,))
    assert _sim_archive_ids(root) == set()


# ------------------------------------------------------------------ digest-line refusals, pinned at each reader


def _tree_with(tmp_path, name, text):
    root = tmp_path / name
    (root / ".deixon").mkdir(parents=True)
    (root / ".deixon" / "sim-log.jsonl").write_text(text)
    return root


def test_sim_lines_refuses_a_digest_missing_keys(tmp_path):
    root = _tree_with(tmp_path, "baddigest", '{"kind": "compaction", "folded": 1}\n')
    with pytest.raises(SimLogRefused, match="compaction digest without"):
        _sim_lines(root)


def test_sim_compact_refuses_a_line_that_is_not_an_entry(tmp_path):
    root = _tree_with(tmp_path, "notentry", '{"x": 1}\n')
    with pytest.raises(SimLogRefused, match="is not a sim entry"):
        sim_compact(root)


def test_a_digest_carrying_an_entry_id_refuses_at_both_readers(tmp_path):
    root = tmp_path / "project"
    _chain(root, "fp-forge", (3,))
    entry = _live_file(root)[0]
    forged = dict(entry, kind="compaction", folded=0, folded_sha256="0" * 64,
                  archive="sim-log.archive.jsonl", live=1, at="2026-11-30T00:00:00+00:00")
    sim_path(root).write_text(json.dumps(forged, sort_keys=True) + "\n")
    with pytest.raises(SimLogRefused, match="carrying an entry id"):
        _sim_lines(root)
    with pytest.raises(SimLogRefused, match="carrying an entry id"):
        sim_compact(root)


def test_the_unlocked_append_refuses_an_id_written_twice(tmp_path):
    """``_sim_append_unlocked`` (the body ``append_sim_entry`` runs under the lock) is named inside ``pytest.raises``."""
    root = tmp_path / "project"
    entry = _entry("fp-twice", "ruling-fp-twice-0", "2026-11-03T10:00:00+00:00")
    _sim_append_unlocked(root, entry)
    with pytest.raises(SimLogRefused, match="a sim entry is written once"):
        _sim_append_unlocked(root, entry)
    assert len(_live_file(root)) == 1


def test_the_digest_check_refuses_a_digest_missing_keys():
    """``_sim_check_digest``, called alone, refuses a line that only claims to be a digest."""
    with pytest.raises(SimLogRefused, match="compaction digest without"):
        _sim_check_digest(1, {"kind": "compaction", "folded": 1})


def test_the_unlocked_compaction_refuses_a_line_that_is_not_an_entry(tmp_path):
    """``_sim_compact_unlocked`` (the body ``sim_compact`` runs under the lock) is named inside ``pytest.raises``."""
    root = _tree_with(tmp_path, "notentry-unlocked", '{"x": 1}\n')
    with pytest.raises(SimLogRefused, match="is not a sim entry"):
        _sim_compact_unlocked(root)
    assert sim_path(root).read_text() == '{"x": 1}\n'


# ------------------------------------------------------------------ mutation rows: each fix, removed, reddens its test

_JIT = "src/deixon_engine/guard/jit.py"

MUTATIONS = {
    "compaction-without-the-lock": {
        "rel": _JIT,
        "old": "    with _sim_locked(root):\n        return _sim_compact_unlocked(root)\n",
        "new": "    return _sim_compact_unlocked(root)\n",
        "test": "test_an_append_inside_the_compaction_window_survives",
    },
    "append-without-the-lock": {
        "rel": _JIT,
        "old": "    with _sim_locked(root):\n        return _sim_append_unlocked(root, entry)\n",
        "new": "    return _sim_append_unlocked(root, entry)\n",
        "test": "test_two_processes_compacting_and_appending_lose_nothing",
    },
    "missing-archive-read-as-empty": {
        "rel": _JIT,
        "old": "    if not p.exists():\n        if owed:\n",
        "new": "    if not p.exists():\n        if False:\n",
        "test": "test_a_missing_archive_refuses_by_name_at_every_read_point",
    },
    "short-archive-accepted": {
        "rel": _JIT,
        "old": "    if len(lines) < owed:\n",
        "new": "    if False:\n",
        "test": "test_a_short_archive_refuses_and_a_whole_one_reads",
    },
    "digest-keys-unchecked": {
        "rel": _JIT,
        "old": "    if not _DIGEST_KEYS <= set(obj):\n        raise _sim_digest_refused(n, _DIGEST_KEYS - set(obj))\n",
        "new": "    if False:\n        raise _sim_digest_refused(n, _DIGEST_KEYS - set(obj))\n",
        "test": "test_sim_lines_refuses_a_digest_missing_keys",
    },
    "non-entry-line-unchecked": {
        "rel": _JIT,
        "old": "        elif not isinstance(obj, dict) or not obj.get(\"id\"):\n",
        "new": "        elif False:\n",
        "test": "test_sim_compact_refuses_a_line_that_is_not_an_entry",
    },
    "compaction-skips-the-archive-check": {
        "rel": _JIT,
        "old": "    # archive that a restore of the old one then overwrites, losing the lines this run folds\n    _sim_archive_ids(root)\n",
        "new": "    # archive that a restore of the old one then overwrites, losing the lines this run folds\n",
        "test": "test_compaction_refuses_over_a_missing_or_short_archive",
    },
    "digest-may-carry-an-id": {
        "rel": _JIT,
        "old": "    if \"id\" in obj:\n",
        "new": "    if False:\n",
        "test": "test_a_digest_carrying_an_entry_id_refuses_at_both_readers",
    },
    "unlocked-append-takes-a-duplicate": {
        "rel": _JIT,
        "old": "    if entry[\"id\"] in ids:\n",
        "new": "    if False:\n",
        "test": "test_the_unlocked_append_refuses_an_id_written_twice",
    },
    "digest-check-passes-missing-keys": {
        "rel": _JIT,
        "old": "        raise _sim_digest_refused(n, _DIGEST_KEYS - set(obj))\n",
        "new": "        pass\n",
        "test": "test_the_digest_check_refuses_a_digest_missing_keys",
    },
    "unlocked-compaction-takes-a-non-entry": {
        "rel": _JIT,
        "old": "        elif not isinstance(obj, dict) or not obj.get(\"id\"):\n",
        "new": "        elif False:\n",
        "test": "test_the_unlocked_compaction_refuses_a_line_that_is_not_an_entry",
    },
}

_REPO = Path(__file__).resolve().parents[1]


def test_mutation_rows_have_unique_anchors_and_named_tests():
    assert len(MUTATIONS) == 11
    for name, row in MUTATIONS.items():
        text = (_REPO / row["rel"]).read_text()
        assert text.count(row["old"]) == 1, f"{name}: anchor matches {text.count(row['old'])} times"
        assert row["new"] != row["old"], name
        assert callable(globals().get(row["test"])), (name, row["test"])


def _run_test_against(src: Path, test: str) -> subprocess.CompletedProcess:
    """Run one test of this file with ``deixon_engine`` imported from ``src`` (no ini file, so the repository's
    ``pythonpath = ["src"]`` cannot put the healthy tree back in front of the copy)."""
    env = dict(os.environ, PYTHONPATH=str(src))
    probe = "import deixon_engine,sys; print(deixon_engine.__file__)"
    where = subprocess.run([sys.executable, "-B", "-c", probe], env=env, cwd=str(src.parent),
                           capture_output=True, text=True, timeout=60).stdout.strip()
    assert where.startswith(str(src)), (where, src)
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-c", os.devnull, "-p", "no:cacheprovider",
                           "--rootdir", str(src.parent), f"{Path(__file__).resolve()}::{test}"],
                          env=env, cwd=str(src.parent), capture_output=True, text=True, timeout=600)


def test_mutation_rows_bite(tmp_path):
    """Each row, applied to a copy of ``src/``, turns its named test red; the healthy copy keeps it green."""
    for name, row in MUTATIONS.items():
        src = tmp_path / name / "src"
        shutil.copytree(_REPO / "src", src, ignore=shutil.ignore_patterns("__pycache__"))
        # the engine finds dxshim at <checkout>/shims/python (index/concurrency.SHIMS, repro._shims), so the
        # copy carries it beside its src/, as a checkout does
        shutil.copytree(_REPO / "shims", src.parent / "shims", ignore=shutil.ignore_patterns("__pycache__"))
        target = src.parent / row["rel"]
        text = target.read_text()
        target.write_text(text.replace(row["old"], row["new"], 1))
        red = _run_test_against(src, row["test"])
        assert red.returncode != 0, f"{name}: {row['test']} stayed green\n{red.stdout[-2000:]}"
        assert " failed" in red.stdout, (name, red.stdout[-2000:])
        shutil.rmtree(src.parent)
        healthy = tmp_path / name / "src"
        shutil.copytree(_REPO / "src", healthy, ignore=shutil.ignore_patterns("__pycache__"))
        # the engine finds dxshim at <checkout>/shims/python (index/concurrency.SHIMS, repro._shims), so the
        # copy carries it beside its src/, as a checkout does
        shutil.copytree(_REPO / "shims", healthy.parent / "shims", ignore=shutil.ignore_patterns("__pycache__"))
        green = _run_test_against(healthy, row["test"])
        assert green.returncode == 0, (name, green.stdout[-2000:])
        shutil.rmtree(healthy.parent)

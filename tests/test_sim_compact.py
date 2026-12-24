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
from pathlib import Path

import pytest

from deixon_engine.findings.store import DispositionLog
from deixon_engine.guard.jit import (
    SIM_SURFACE_K,
    SimLogRefused,
    _sim_archive_ids,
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

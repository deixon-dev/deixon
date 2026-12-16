"""§5's named tests whose subject is phase B's mechanisms: the one locked write, ``changed:``, the range read.

Each test names the page's own row. The ``Mutation:`` lines in the docstrings are the page's planted inversions. They
are **gates, not prose**: every one of them is a row of ``thread_mutations.PHASE_B_ROWS``, and
``test_every_row_of_the_table_bites`` applies each row's textual patch to the module it names, imports the mutant
fresh and runs the row's probe over **these** fixtures — the same objects the tests below use, handed in as
``PHASE_B_FIXTURES``. A row whose probe still passes is a failure of the harness, which is the whole point.

The table below is rendered from those rows by ``thread_mutations.render`` and checked against this docstring, so the
documentation and the gate cannot drift apart: one source, not two.

MUTATIONS — phase B, rendered from ``thread_mutations.PHASE_B_ROWS``

1. the lock moved to cover only _save
    record.py: with _locked(root):  …(5 lines) -> rec = load_record(root)  …(5 lines)
    breaks test_every_writer_loads_inside_its_lock — probe must fail it
2. the lock dropped entirely
    record.py: with _locked(root):  …(5 lines) -> rec = load_record(root)  …(4 lines)
    breaks test_every_writer_loads_inside_its_lock — probe must fail it
3. set_choice left in its unlocked shape
    record.py: return _seam(root, edit) -> rec = load_record(root)  …(4 lines)
    breaks test_every_writer_loads_inside_its_lock — probe must fail it
4. the lock file unlinked in the finally
    record.py: finally:  …(3 lines) -> finally:  …(4 lines)
    breaks test_the_four_writers_share_one_lock_file_and_leave_it_in_place — probe must fail it
    note: the probe asserts the file is still there rather than an inode number: a filesystem may reuse the inode of a file deleted and recreated at once, which would make the inode assert flaky
5. an unguarded write where fcntl is absent
    record.py: if fcntl is None:  …(3 lines) -> if fcntl is None:  …(3 lines)
    breaks test_the_lock_is_refused_where_fcntl_is_absent — probe must fail it
6. the temp file written to the final path directly
    record.py: tmp.write_text(yaml.safe_dump(rec, sort_keys=True))  …(2 lines) -> path.write_text(yaml.safe_dump(rec, sort_keys=True))
    breaks test_the_atomic_replace_never_exposes_a_half_written_record — probe must fail it
    note: the probe records the process-wide os.replace and restores it in a finally, because the module's os is the interpreter's
7. changed: read after the write rather than before
    record.py: before = rec[key].get(rel)  …(3 lines) -> rec[key][rel] = digest  …(3 lines)
    breaks test_changed_runs_null_false_false_and_the_body_holds_still — probe must fail it
8. the record keyed by hash rather than by relative path
    record.py: before = rec[key].get(rel) -> before = rel if digest in rec[key].values() else rec[key].get(rel)
    breaks test_changed_runs_null_false_false_and_the_body_holds_still — probe must fail it
9. the whole response (not the body) compared between calls 1 and 2
    no patch: the row is a test-side weakening, measured on the shipped build
    breaks test_changed_runs_null_false_false_and_the_body_holds_still — probe must fail it
10. a raw byte offset as the window's start
    thread.py: start = _lead(start, raw)                    # a window never begins inside a character ...  …(2 lines) -> end = _lead(end, raw)
    breaks test_the_range_read_pieces_the_file_on_code_point_boundaries — probe must fail it
11. both range boundaries clamped
    thread.py: if start > length:  …(2 lines) -> start = min(start, length)
    breaks test_one_range_boundary_refuses_and_the_other_clamps — probe must fail it
12. both range boundaries refused
    thread.py: clamped = end > length  …(2 lines) -> if end > length:  …(3 lines)
    breaks test_one_range_boundary_refuses_and_the_other_clamps — probe must fail it
13. the thread file decoded with errors='replace'
    thread.py: return raw.decode("utf-8") -> return raw.decode("utf-8", "replace")
    breaks test_a_non_utf8_thread_is_refused_by_name — probe must fail it
14. reading before the person's choice
    thread.py: if not chosen(root, "thread"):  …(2 lines) -> if not chosen(root, "thread") and False:  …(2 lines)
    breaks test_thread_reading_is_an_opt_in_name_with_an_offer — probe must fail it
15. thread left out of record.KNOWN
    record.py: KNOWN = ("sdd", "petra", "egm", "fresh-readers", "thread", "lean") -> KNOWN = ("sdd", "petra", "egm", "fresh-readers", "lean")
    breaks test_thread_reading_is_an_opt_in_name_with_an_offer — probe must fail it
16. quoted text scanned as own text
    thread.py: flat: list[str] = []  …(4 lines) -> flat: list[str] = []  …(4 lines)
    breaks test_repeats_and_later_same_words_are_containment_over_own_text — probe must fail it
17. the 8-token run compared as a set rather than a consecutive run
    thread.py: runs.append({tuple(flat[at:at + RUN_TOKENS]) for at in range(len(flat) - RUN_TOKENS + 1)}) -> runs.append({frozenset(flat)})
    breaks test_repeats_and_later_same_words_are_containment_over_own_text — probe must fail it
18. the ranking's true counts dropped
    thread.py: "repeats": repeats[:IDS_MAX], "repeats_count": len(repeats),  …(2 lines) -> "repeats": repeats[:IDS_MAX], "repeats_count": len(repeats[:IDS_MAX]),  …(2 lines)
    breaks test_the_ranking_is_capped_with_its_true_count — probe must fail it
19. the capped lists sorted by text rather than file position
    thread.py: return {"entries": kept, "count": len(entries), "omitted": len(entries) - len(kept)} -> return {"entries": sorted(kept, key=lambda entry: str(entry)), "count": len(entries), "omitted": len(entries) - len(kept)}
    breaks test_the_capped_lists_keep_file_order_and_omitted_keeps_offer_order — probe must fail it
20. a per-list AUX_CHARS budget instead of one shared budget
    thread.py: budget = Budget() if budget is None else budget -> budget = Budget()
    breaks test_the_capped_lists_keep_file_order_and_omitted_keeps_offer_order — probe must fail it
21. the tool registered without _needs_run
    server.py: @server.tool()  …(3 lines) -> @server.tool()  …(2 lines)
    breaks test_the_tool_is_registered_and_gated_on_a_begun_run — probe must fail it
22. the scan reads only the page, not the file
    thread.py: ranking = repeat_ranking(messages)  …(3 lines) -> rows = [row_of(message, by_message) for message in messages if not message.undecidable]  …(5 lines)
    breaks test_the_scan_reads_the_whole_file_and_the_page_only_windows_the_rows — probe must fail it
23. the page tier assumed to be the row count alone
    thread.py: if pages[-1] and (len(pages[-1]) >= ROWS_PER_PAGE or used + size > PAGE_CHARS): -> if pages[-1] and len(pages[-1]) >= ROWS_PER_PAGE:
    breaks test_the_scan_reads_the_whole_file_and_the_page_only_windows_the_rows — probe must fail it
24. the hash written before the digest is built
    thread.py: rel, _raw, text = read_thread_bytes(root, path)  …(2 lines) -> rel, _raw, text = read_thread_bytes(root, path)  …(3 lines)
    breaks test_a_refused_digest_writes_nothing_to_the_record — probe must fail it
    note: the reviewed shape exactly: the record write sat between the file read and the body build
25. each range window decoded with errors='replace', boundaries still enforced
    thread.py: "text": raw[start:window_end].decode("utf-8", "strict"), "truncated": truncated, -> "text": raw[start:window_end].decode("utf-8", "replace"), "truncated": truncated,
    breaks test_the_range_read_pieces_the_file_on_code_point_boundaries — probe does not bite by design (measured unobservable)
    note: the page's fourth revision withdrew this row's claim: with the boundaries enforced no undecodable byte reaches a window, so the decode mode cannot be observed. Measured, not asserted

The measured summary is the test run's, not a hand figure. One row is here as a **weakening** rather than a mutant
(the whole-response comparison, which cannot fail because `changed:` legitimately differs between calls 1 and 2), and
one as an **inert** mutation measured not to bite alone (a per-window `errors="replace"`, which the enforced
boundaries make unobservable — the page's fourth revision withdrew the claim, and this row records the measurement).
Both say so in the table and in the report the harness prints.
"""

from __future__ import annotations

import json
import os

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.integrations import record, thread
from deixon_engine.integrations.thread import ThreadRefused
from deixon_engine.integrations.record import (RecordLockRefused, load_record, note_egm_sources, note_sdd_sources,
                                              note_thread_sources, record_path, set_choice, sha_text)
from thread_mutations import PHASE_B_ROWS, measure_all, render

ALICE = "Alice Example <alice@example.com>"
BOB = "Bob Builder <bob@example.org>"

THREAD = """## [proposal](proposal) Proposal Example <prop@example.org> 2025-01-01

R1. The engine shall read one thread file per call and never the whole tree.

R2. The digest shall cite every row against the file's bytes, never against a re-typed copy.
"""


def _thread(*messages: str) -> str:
    return "\n\n".join(messages) + "\n"


def _write(root, rel: str, text: str):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _opt_in(root) -> None:
    set_choice(root, "thread", True)


# -------------------------------------------------------------------------------------------------------
# §5 test 3 — thread text lands in the tree, and no writer can lose another's record.
# -------------------------------------------------------------------------------------------------------

def test_a_read_records_one_hash_and_no_text(tmp_path):
    """§5 test 3, first clause. After a read, no new file under ``.deixon/`` except the lock file §2.3 names, and
    ``integrations.yaml`` holds a relative path and a 16-hex hash only — no row, no text, no digest.

    Mutation: storing the digest's rows in the record fails this clause.
    """
    _opt_in(tmp_path)
    _write(tmp_path, "docs/thread.md", THREAD)
    before = sorted(str(p.relative_to(tmp_path / ".deixon")) for p in (tmp_path / ".deixon").rglob("*"))
    out = thread.read_thread_source(tmp_path, "docs/thread.md")
    after = sorted(str(p.relative_to(tmp_path / ".deixon")) for p in (tmp_path / ".deixon").rglob("*"))
    # the one record and the lock file §2.3 names, and nothing else: no row, no text, no digest, no new state kind
    assert after == ["integrations.yaml", "integrations.yaml.lock"]
    assert after == before
    assert not (tmp_path / ".deixon" / "threads").exists()
    held = load_record(tmp_path)["thread_sources"]
    assert held == {"docs/thread.md": sha_text(THREAD)}
    assert len(held["docs/thread.md"]) == 16 and all(c in "0123456789abcdef" for c in held["docs/thread.md"])
    written = record_path(tmp_path).read_text()
    assert "proposal" not in written and "R1." not in written
    assert out["path"] == "docs/thread.md"


def test_all_four_writers_keep_each_others_entry(tmp_path):
    """§5 test 3, the concurrency clause, driven through four deterministic schedules A–D (no timing).

    The fixture: two thread reads recording their own hash, plus a ``set_integration``. Its three entries must all be
    present afterwards, and the record parses at every instant a reader can open it. Each schedule is a fixed
    interleaving of ``load_record``/``_save`` calls with a real ``fcntl.flock`` and a real ``os.replace``.

    A: ``set_choice`` loads before both thread reads and saves last. With only the thread write locked — the
    ``3e32635`` shape's scope — 1 of 3: the choice survives and both thread entries are lost. B: a thread read
    completes under the lock, then a stale ``set_choice`` save lands — the completed read's entry is reverted.
    C and D: the same two orders with every writer locked — 3 of 3 in both, the positive control, because
    ``set_choice``'s own read-modify-write is inside the lock and it re-reads before it writes.

    Mutation: moving the lock to cover only ``_save``, or dropping it, fails A and B; leaving ``set_choice`` in its
    ``3e32635`` unlocked shape fails C and D.
    """
    for scope in ("rev3", "save-only", "unlocked"):
        a, b = _entries_after(tmp_path / f"a-{scope}", _order_a, scope), \
            _entries_after(tmp_path / f"b-{scope}", _order_b, scope)
        assert "thread" in a, (scope, a)
        assert a.count("docs/") == 0, (scope, a)                  # 1 of 3: both thread entries lost
        assert "docs/one.md" not in b, (scope, b)                 # the completed read's entry reverted
        assert "docs/two.md" in b, (scope, b)
    for order, name in ((_order_a, "c"), (_order_b, "d")):
        assert _entries_after(tmp_path / name, order, "seam") == ["docs/one.md", "docs/two.md", "thread"], name


def _entries_after(root, order, scope: str) -> list[str]:
    """One schedule run on a fresh root: the record parses, and every entry a writer set is reported."""
    root.mkdir()
    order(root, scope)
    return _entries(root)


def _entries(root) -> list[str]:
    """Every entry the three writers set: the record must parse, and each one must be there."""
    rec = load_record(root)
    return sorted({*rec["thread_sources"], *rec["choices"]})


class _Flow:
    """One writer's read-modify-write, with a knob for the lock scope, so a schedule can interleave two of them.

    ``seam``: §2.3's shape — the lock is taken before the load and held to after ``os.replace``, so the load, the
    edit and the save are one step and a schedule cannot separate them.
    ``save-only``: the lock moved to cover the ``_save`` alone — two writers still compute from one stale copy.
    ``unlocked``: the ``3e32635`` shape — a load, an edit and a whole-dict save and no lock anywhere.
    ``rev3``: the two above per writer — the thread write takes the seam, ``set_choice`` is as it was.
    """

    def __init__(self, root, kind: str, scope: str):
        self.root, self.kind, self.scope, self.copy = root, kind, scope, None

    @property
    def held(self) -> str:
        if self.scope == "seam":
            return "seam"
        if self.scope == "rev3":
            return "seam" if self.kind == "thread" else "unlocked"
        return self.scope

    def load(self) -> "_Flow":
        """The writer's read. Inside the seam it is not a separate step: it happens under the lock, at ``save``."""
        if self.held != "seam":
            self.copy = load_record(self.root)
        return self

    def _edit(self, rec: dict) -> None:
        if self.kind == "thread":
            rec["thread_sources"][self.rel] = "h" * 16
        else:
            if "thread" not in rec["offered"]:
                rec["offered"].append("thread")
            rec["choices"]["thread"] = True

    def thread(self, rel: str) -> "_Flow":
        self.rel = rel
        return self

    def save(self) -> None:
        if self.held == "seam":
            record._seam(self.root, self._edit)
            return
        self._edit(self.copy)                       # the edit lands on the copy this writer loaded
        if self.held == "save-only":
            with record._locked(self.root):
                record._save(self.root, self.copy)
        else:
            record._save(self.root, self.copy)


def _order_a(root, scope: str) -> None:
    """A: ``set_choice`` loads before both thread reads and its save lands last."""
    choice = _Flow(root, "choice", scope).load()
    _Flow(root, "thread", scope).thread("docs/one.md").load().save()
    _Flow(root, "thread", scope).thread("docs/two.md").load().save()
    choice.save()


def _order_b(root, scope: str) -> None:
    """B: a thread read completes, then a stale ``set_choice`` save lands, then the second thread read runs."""
    choice = _Flow(root, "choice", scope).load()
    _Flow(root, "thread", scope).thread("docs/one.md").load().save()
    choice.save()
    _Flow(root, "thread", scope).thread("docs/two.md").load().save()


def test_every_writer_loads_inside_its_lock(tmp_path):
    """§2.3, the lock's **scope**. Each of the four writers' ``_load`` runs with the record's lock already held —
    the lock covers the whole read-modify-write and not the ``_save`` alone — probed with a real ``fcntl.flock``
    from a second file descriptor, so a lock that was free at load time is caught with no timing.

    Mutation: moving the lock to cover only the ``_save`` makes every load see a free lock and fails this; dropping
    the lock fails it for all four.
    """
    import fcntl

    lock = tmp_path / ".deixon" / "integrations.yaml.lock"
    seen: list[tuple[str, bool]] = []

    def probe(root):
        """Whether the record's lock is already held at this instant: a second flock that succeeds means it is not."""
        held = lock.exists()
        if held:
            fd = os.open(str(lock), os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
                held = False
            except BlockingIOError:
                held = True
            finally:
                os.close(fd)
        seen.append((current[0], held))
        return real_load(root)

    real_load, current = record.load_record, ["?"]
    record.load_record = probe
    try:
        for name, call in (("set_choice", lambda: set_choice(tmp_path, "thread", True)),
                           ("note_egm_sources", lambda: note_egm_sources(tmp_path, {"a.md": "1" * 16})),
                           ("note_sdd_sources", lambda: note_sdd_sources(tmp_path, {"b.md": "2" * 16})),
                           ("note_thread_sources", lambda: note_thread_sources(tmp_path, {"c.md": "3" * 16}))):
            current[0] = name
            call()
    finally:
        record.load_record = real_load
    assert seen and all(held for _name, held in seen), seen
    assert {name for name, _held in seen} == {"set_choice", "note_egm_sources", "note_sdd_sources",
                                             "note_thread_sources"}


def test_the_atomic_replace_never_exposes_a_half_written_record(tmp_path, monkeypatch):
    """§2.3's atomic replace. The temp file is in the record's own directory and is published by ``os.replace``; a
    reader opening the record at the instant the temp file exists sees the whole old file.

    Mutation: writing the record directly — ``p.write_text`` on the final path — makes the instant a reader can open
    a truncated file, and moving the temp file to the system temp directory makes ``os.replace`` a cross-device copy.
    """
    _opt_in(tmp_path)
    seen: list[dict] = []
    real_replace = os.replace

    def replace(src, dst):
        assert os.path.dirname(str(src)) == os.path.dirname(str(dst)) == str(tmp_path / ".deixon")
        assert str(src).endswith(".tmp")
        seen.append(load_record(tmp_path))            # the record as a reader finds it, mid-write
        return real_replace(src, dst)

    monkeypatch.setattr(record.os, "replace", replace)
    note_thread_sources(tmp_path, {"docs/one.md": "a" * 16})
    assert seen == [{"offered": ["thread"], "choices": {"thread": True}, "options": {},
                     "egm_sources": {}, "sdd_sources": {}, "thread_sources": {},
                     "lean_sources": {}}]
    assert not list((tmp_path / ".deixon").glob("*.tmp"))
    assert (tmp_path / ".deixon" / "integrations.yaml.lock").exists()


def test_the_lock_is_refused_where_fcntl_is_absent(tmp_path, monkeypatch):
    """§2.3. Where ``fcntl`` is unavailable the flow refuses with the reason rather than writing unguarded.

    Mutation: falling back to an unguarded write makes the refusal clause fail.
    """
    monkeypatch.setattr(record, "fcntl", None)
    with pytest.raises(RecordLockRefused, match="fcntl is not available"):
        note_thread_sources(tmp_path, {"docs/one.md": "a" * 16})
    assert not record_path(tmp_path).exists()


def test_the_four_writers_share_one_lock_file_and_leave_it_in_place(tmp_path):
    """§2.3. One lock file, one inode, left in place: a lock created and deleted per write races its own inode, so
    two flows could hold "the" lock on two different files.

    Mutation: unlinking the lock file in the ``finally`` makes the second write's inode differ.
    """
    _opt_in(tmp_path)
    inodes = []
    for _round in range(3):
        note_egm_sources(tmp_path, {"a.md": "1" * 16})
        note_sdd_sources(tmp_path, {"b.md": "2" * 16})
        note_thread_sources(tmp_path, {"c.md": "3" * 16})
        inodes.append((tmp_path / ".deixon" / "integrations.yaml.lock").stat().st_ino)
    assert len(set(inodes)) == 1
    assert load_record(tmp_path)["egm_sources"] == {"a.md": "1" * 16}
    assert load_record(tmp_path)["sdd_sources"] == {"b.md": "2" * 16}
    assert load_record(tmp_path)["thread_sources"] == {"c.md": "3" * 16}


# -------------------------------------------------------------------------------------------------------
# §5 test 10 — two calls disagree, or an edit renames a neighbour (this review's P1).
# -------------------------------------------------------------------------------------------------------

def _body(response: dict) -> str:
    return json.dumps({key: value for key, value in response.items() if key != "changed"}, sort_keys=False)


def test_changed_runs_null_false_false_and_the_body_holds_still(tmp_path):
    """§5 test 10. Two consecutive reads on an unchanged file return a **byte-identical body** — the response minus
    `changed:` — and `changed:` is the one key allowed to differ, by §2.2's sequence: on a file never read, call 1
    reports `changed: null` and call 2 reports `false`, and calls 2 and 3 are byte-identical **including**
    `changed: false`; on a file edited since it was read the next call reports `true` and writes the new hash. A moved
    file with an unchanged hash has no entry at its new path and reads `null`.

    Mutation: asserting the whole response byte-identical between calls 1 and 2 fails the first clause (F-A); reading
    `changed:` after the write makes call 1 report `false`; keying the record by hash instead of by relative path
    makes the moved file read `false` rather than `null`.
    """
    _opt_in(tmp_path)
    _write(tmp_path, "docs/thread.md", THREAD)
    first = thread.read_thread_source(tmp_path, "docs/thread.md")
    second = thread.read_thread_source(tmp_path, "docs/thread.md")
    third = thread.read_thread_source(tmp_path, "docs/thread.md")
    assert first["changed"] is None
    assert second["changed"] is False and third["changed"] is False
    assert _body(first) == _body(second) == _body(third)
    assert json.dumps(second) == json.dumps(third)

    edited = THREAD.replace("R2.", "R3.")
    _write(tmp_path, "docs/thread.md", edited)
    fourth = thread.read_thread_source(tmp_path, "docs/thread.md")
    assert fourth["changed"] is True
    assert load_record(tmp_path)["thread_sources"]["docs/thread.md"] == sha_text(edited)
    assert thread.read_thread_source(tmp_path, "docs/thread.md")["changed"] is False

    _write(tmp_path, "docs/moved.md", edited)
    assert thread.read_thread_source(tmp_path, "docs/moved.md")["changed"] is None


def test_the_record_write_changes_no_row(tmp_path):
    """§2.2. The read is the same read with or without the record: the digest of a file never read is identical to the
    digest of one already recorded, and `changed:` is the only key that differs between the two calls — an opt-out
    call would report `changed: null` beside a body otherwise identical, because the record only adds a hash.

    Mutation: reading the record to build a row makes the two digests differ; so does a `changed:` computed from the
    file rather than from the record.
    """
    _opt_in(tmp_path)
    _write(tmp_path, "docs/thread.md", THREAD)
    plain = thread.read_thread_text(THREAD, proposal="proposal")
    first = thread.read_thread_source(tmp_path, "docs/thread.md", proposal="proposal")
    second = thread.read_thread_source(tmp_path, "docs/thread.md", proposal="proposal")
    digest = thread.thread_index(THREAD, proposal="proposal")
    assert first["changed"] is None and second["changed"] is False
    assert {key: first[key] for key in digest} == digest                       # the rows, ids and counts, unchanged
    assert sorted(set(first) - set(plain)) == ["path"]        # the file form adds its path, and nothing else
    assert {k: first[k] for k in plain} == plain              # every other key is the same digest, byte for byte
    assert _body(first) == _body(second)


def test_a_thread_read_is_refused_before_the_persons_yes(tmp_path):
    """§2.3, restated as its own clause. The yes comes before any thread is read, so there is **no** opt-out call that
    returns rows: an unread thread is refused with the offer rather than read without a record.

    Mutation: reading without the choice makes this refusal clause fail (and the offer unreachable).
    """
    _write(tmp_path, "docs/thread.md", THREAD)
    for path in ("docs/thread.md", "docs/absent.md"):
        with pytest.raises(Refusal, match="set_integration"):
            thread.read_thread_source(tmp_path, path)
    assert load_record(tmp_path)["thread_sources"] == {} and load_record(tmp_path)["offered"] == []


# -------------------------------------------------------------------------------------------------------
# §2.4's range read — slice= as an id or a range, 2,048-byte pieces on code-point boundaries.
# -------------------------------------------------------------------------------------------------------

#: §2.4's range fixture, named because the range rows' probes read it too: 3,000 four-byte code points.
WIDE_THREAD = _thread(f"## [p](p) {ALICE}\n\n{'𝔞' * 3_000}")


def test_the_range_read_pieces_the_file_on_code_point_boundaries():
    """§2.4. ``slice={"start": n, "end": m}`` returns text, decoded once with `errors="strict"`, in ≤2,048-byte
    windows cut on the file's code-point boundaries, each with `next_range`; a caller concatenates the pieces.

    Mutation: decoding each window with `errors="replace"` puts U+FFFD at every boundary; cutting at a byte offset
    makes a window's text a decode error or a dropped character.
    """
    text = WIDE_THREAD                                  # 12,000 bytes, four-byte code points
    raw = text.encode("utf-8")
    pieces, request = [], {"start": 0, "end": len(raw)}
    while request is not None:
        out = thread.read_thread_slice(text, "p", request)
        assert out["bytes"] <= thread.SLICE_READ_MAX
        assert out["bytes"] == len(out["text"].encode("utf-8"))
        out["text"].encode("utf-8").decode("utf-8")     # valid UTF-8, and no U+FFFD anywhere
        assert "\ufffd" not in out["text"]
        pieces.append(out)
        request = out["next_range"]
    assert len(pieces) > 1
    assert b"".join(piece["text"].encode("utf-8") for piece in pieces) == raw
    for left, right in zip(pieces, pieces[1:]):
        assert left["end"] == right["start"]
        assert left["truncated"] is True

    # a window asked for inside a character: both edges are moved forward to a code-point boundary, so the text is
    # exactly the file's bytes on the span the response reports and no replacement character can appear; a range
    # inside one character reports an empty span at the next boundary
    head = _thread(f"## [m](m) {ALICE}\n\n## " + "𝔞" * 4 + "\n")
    head_raw = head.encode("utf-8")
    first = head_raw.index("𝔞".encode("utf-8"))
    for start, end in ((first + 1, first + 6), (first + 2, first + 3), (first, first + 3)):
        out = thread.read_thread_slice(head, None, {"start": start, "end": end})
        assert out["start"] >= start and (out["start"] - first) % 4 == 0
        assert (out["end"] - first) % 4 == 0
        span = head_raw[out["start"]:out["end"]]
        assert span.decode("utf-8") == out["text"]
        assert "\ufffd" not in out["text"]
    inside_one = thread.read_thread_slice(head, None, {"start": first + 1, "end": first + 3})
    assert inside_one["text"] == "" and inside_one["start"] == inside_one["end"] == first + 4


def test_one_range_boundary_refuses_and_the_other_clamps():
    """§2.4. The range is **refused** when it is not inside the file (`range: outside the file`) and **clamped** only
    for a range whose `end` runs past the file (`end` set to the file's length, `truncated: true`).

    Mutation: clamping both boundaries, or refusing both, fails one clause each.
    """
    raw = THREAD.encode("utf-8")
    with pytest.raises(Refusal, match="range: outside the file"):
        thread.read_thread_slice(THREAD, None, {"start": len(raw) + 10, "end": len(raw) + 20})
    with pytest.raises(Refusal, match="range: start 20 is after end 10"):
        thread.read_thread_slice(THREAD, None, {"start": 20, "end": 10})
    with pytest.raises(Refusal, match="does not carry two integer byte offsets"):
        thread.read_thread_slice(THREAD, None, {"start": "0", "end": 10})

    out = thread.read_thread_slice(THREAD, None, {"start": 0, "end": len(raw) + 500})
    assert out["truncated"] is True
    assert out["end"] == len(raw)
    assert out["text"] == THREAD
    assert out["next_range"] is None


def test_a_slice_id_reads_one_computed_slice_and_needs_its_proposal():
    """§2.4's id form. ``slice="S-…"`` returns the slice it names and no other; the same text comes back from the
    digest's own slice object's range; an id without ``proposal=`` is refused, and so is an unknown id.

    Mutation: returning the whole region for an id fails the first clause.
    """
    digest = thread.read_thread_text(THREAD, proposal="proposal")
    piece = digest["slices"][0]
    out = thread.read_thread_slice(THREAD, "proposal", piece["id"])
    assert (out["start"], out["end"]) == (piece["start"], piece["end"])
    assert out["text"] == THREAD.encode("utf-8")[piece["start"]:piece["end"]].decode("utf-8")
    assert out["heading_path"] == piece["heading_path"] and out["truncated"] is False

    with pytest.raises(Refusal, match="needs proposal="):
        thread.read_thread_slice(THREAD, None, piece["id"])
    with pytest.raises(Refusal, match="slice: no slice"):
        thread.read_thread_slice(THREAD, "proposal", "S-00000000")


def test_a_non_utf8_thread_is_refused_by_name(tmp_path):
    """§2.4. The file is decoded once with `errors="strict"`; a file that is not UTF-8 is refused by name rather than
    decoded with replacement, because no window of it could be quoted verbatim.

    Mutation: decoding with `errors="replace"` returns a body full of U+FFFD instead of the refusal.
    """
    _opt_in(tmp_path)
    bad = "## [a](a) Alice <alice@example.com>\n\n".encode("utf-8") + b"\xff\xfe not utf-8\n"
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "bad.md").write_bytes(bad)
    with pytest.raises(Refusal, match="is not valid UTF-8"):
        thread.read_thread_source(tmp_path, "docs/bad.md")
    assert load_record(tmp_path)["thread_sources"] == {}


# -------------------------------------------------------------------------------------------------------
# §2.1/§2.2 — the opt-in name and its offer, beside sdd/petra/egm/fresh-readers.
# -------------------------------------------------------------------------------------------------------

def test_thread_reading_is_an_opt_in_name_with_an_offer(tmp_path):
    """§2.3. Thread reading is an opt-in name beside ``sdd``, ``petra``, ``egm``, ``fresh-readers``, chosen through
    ``set_integration``; nothing is read before the person's yes, and the refusal carries the offer.

    Mutation: reading before the choice makes the refusal clause fail; leaving ``thread`` out of ``KNOWN`` makes
    ``set_choice`` refuse the person's yes.
    """
    assert "thread" in record.KNOWN
    _write(tmp_path, "docs/thread.md", THREAD)
    with pytest.raises(Refusal, match="the person's choice to make"):
        thread.read_thread_source(tmp_path, "docs/thread.md")
    assert load_record(tmp_path)["thread_sources"] == {}

    rec = set_choice(tmp_path, "thread", True)
    assert rec["choices"]["thread"] is True and rec["offered"] == ["thread"]
    out = thread.read_thread_source(tmp_path, "docs/thread.md")
    assert out["changed"] is None and out["messages"] == 1
    assert record.THREAD_OFFER.startswith("reading one markdown thread")
    assert "leaf" not in record.THREAD_OFFER     # the offer names no thread and quotes no text


def test_drift_reports_a_thread_edited_since_it_was_read(tmp_path):
    """§2.3. The record's hash makes ``integration_status`` report a thread that changed since it was read — the same
    drift report the two sibling readers get, not a second mechanism.

    Mutation: recording a hash that is not ``sha_text``'s makes the drift report fire on an unchanged file.
    """
    _opt_in(tmp_path)
    _write(tmp_path, "docs/thread.md", THREAD)
    thread.read_thread_source(tmp_path, "docs/thread.md")
    assert record.detect(tmp_path)["thread_drift"] == []
    _write(tmp_path, "docs/thread.md", THREAD + "\nOne more line.\n")
    assert record.detect(tmp_path)["thread_drift"] == [{"file": "docs/thread.md",
                                                        "change": "changed since it was read"}]


def test_the_tool_is_registered_and_gated_on_a_begun_run(tmp_path):
    """§2. ``read_thread_source(root, path, proposal=None, slice=None, page=None)`` is registered beside the two
    sibling readers, ``@_needs_run()`` like them, and returns the ``{refused: ...}`` shape refused before any read.

    Mutation: registering the tool without ``_needs_run`` makes the run-gate clause fail; leaving it off the server
    makes the registration clause fail.
    """
    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless

    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    assert "read_thread_source" in tools
    fn = tools["read_thread_source"].fn
    _write(tmp_path, "docs/thread.md", THREAD)
    gated = fn(root=str(tmp_path), path="docs/thread.md")
    assert gated["refused"] == "RunNotBegun" and "begin_run" in gated["reason"]

    note_stateless(str(tmp_path), "thread tool test outside a run")
    refused = fn(root=str(tmp_path), path="docs/thread.md")
    assert refused["refused"] == "ThreadRefused"            # still the person's yes first
    _opt_in(tmp_path)
    out = fn(root=str(tmp_path), path="docs/thread.md", proposal="proposal")
    assert out["messages"] == 1 and out["changed"] is None and out["path"] == "docs/thread.md"
    assert fn(root=str(tmp_path), path="docs/thread.md", proposal="proposal",
              slice=out["slices"][0]["id"])["bytes"] > 0
    assert fn(root=str(tmp_path), path="docs/thread.md", slice={"start": 0, "end": 12})["text"] == \
        THREAD.encode("utf-8")[0:12].decode("utf-8")


# -------------------------------------------------------------------------------------------------------
# §5 test 13 — a re-summary becomes a slice source, and its negative twin.
# -------------------------------------------------------------------------------------------------------

SUMMARY = ("The engine reads one thread file per call and never the whole tree, which keeps the call bounded "
           "and the answer checkable.")


#: §5 test 13's three fixtures, named because rows 16-18's probes read them too.
SUMMARY_THREAD = _thread(f"## [a](a) {ALICE}\n\n{SUMMARY}",
                         f"## [b](b) {BOB}\n\nI agree. {SUMMARY}",
                         f"## [c](c) {ALICE}\n\nOne more time: {SUMMARY}")
AGREED_TWIN = _thread(f"## [a](a) {ALICE}\n\nAgreed.", f"## [b](b) {BOB}\n\nAgreed.")
QUOTED_SUMMARY = _thread(f"## [a](a) {ALICE}\n\n{SUMMARY}",
                         f"## [b](b) {BOB}\n\n" + "".join("> " + line + "\n" for line in SUMMARY.splitlines()))

#: §2.1's 21-message fixture, named because the ranking-count row's probe reads it too.
_SHARED_FILLER = " ".join(f"w{n}" for n in range(12))
SHARED_FILLER_THREAD = _thread(f"## [head](head) {ALICE}\n\n{_SHARED_FILLER}",
                               *[f"## [m{n}](m{n}) {ALICE}\n\n{_SHARED_FILLER}" for n in range(20)])

#: §2.4's 70-section fixture, named because the list-order row's probe reads it too.
SECTIONS_SEVENTY = _thread(f"## [z](z) {ALICE}\n\n" + "".join(f"## Section {n}\n\ntext {n}\n\n" for n in range(70)),
                           f"## [y](y) {BOB}\n\nLast words.")


def test_repeats_and_later_same_words_are_containment_over_own_text():
    """§5 test 13. A message containing an 8-token run of three others' sentences is marked ``repeats``; the message
    whose words recur later is marked ``later_same_words``; the lists are in file order and capped at 16 with a true
    count beside them. The negative twin: two messages sharing a short sentence (under 8 tokens) are **not** marked.

    Mutation: scanning quoted text as own text marks the quoted message as the repeater and fails it; comparing
    tokens as a set rather than a consecutive run marks the negative twin.
    """
    digest = thread.read_thread_text(SUMMARY_THREAD)
    rows = {row["id"]: row for row in digest["rows"]}
    assert rows["a"]["later_same_words"] == ["b", "c"] and rows["a"]["repeats"] == []
    assert rows["b"]["repeats"] == ["a"] and rows["b"]["later_same_words"] == ["c"]
    assert rows["c"]["repeats"] == ["a", "b"] and rows["c"]["later_same_words"] == []
    assert rows["b"]["later_same_words_count"] == 1

    digest = thread.read_thread_text(AGREED_TWIN)
    assert all(row["repeats"] == [] and row["later_same_words"] == [] for row in digest["rows"])

    digest = thread.read_thread_text(QUOTED_SUMMARY)
    rows = {row["id"]: row for row in digest["rows"]}
    assert rows["b"]["own_text"] == 0
    assert rows["a"]["later_same_words"] == []      # a quotation is not the quoting message's words
    assert rows["b"]["repeats"] == []


def test_the_ranking_is_capped_with_its_true_count():
    """§2.1. ``repeats`` and ``later_same_words`` hold ≤16 ids each, the first 16 in file order, with the true totals
    in the ``*_count`` fields — the counts are there because a cap that hides its own arithmetic is the failure F4
    named.

    Mutation: dropping the counts makes the cap silent and fails the arithmetic clause.
    """
    digest = thread.read_thread_text(SHARED_FILLER_THREAD)
    head = digest["rows"][0]
    assert len(head["later_same_words"]) == thread.IDS_MAX
    assert head["later_same_words_count"] == 20
    assert head["later_same_words"] == [f"m{n}" for n in range(thread.IDS_MAX)]
    last = digest["rows"][-1]
    assert len(last["repeats"]) == thread.IDS_MAX and last["repeats_count"] == 20


# -------------------------------------------------------------------------------------------------------
# §2.4's list ordering — sub_headings and undecidable in file order, omitted in offer order.
# -------------------------------------------------------------------------------------------------------

def test_the_capped_lists_keep_file_order_and_omitted_keeps_offer_order():
    """§2.4. ``sub_headings`` and ``undecidable`` are appended **in file order** (the order their own numbers make
    checkable) and ``omitted`` in **the order the inputs were offered**; each list stops at its own ``*_MAX`` or at
    ``AUX_CHARS`` and carries its true count. One shared budget, so no list can starve the others unnoticed.

    Mutation: sorting the lists by text rather than by file position fails the order clause; giving each list its own
    AUX_CHARS budget lets fixture (i) of test 2 exceed the response's list bound.
    """
    offered = [("threads/b.md", "over THREAD_MAX"), ("threads/a.md", "not UTF-8")]
    omitted = thread.omitted_entries(offered)
    assert omitted["entries"] == [{"path": "threads/b.md", "reason": "over THREAD_MAX"},
                                  {"path": "threads/a.md", "reason": "not UTF-8"}]
    assert omitted["count"] == 2 and omitted["omitted"] == 0
    assert thread.omitted_entries([("p", "r")] * 30)["omitted"] == 10
    assert thread.omitted_entries([("p", "r")] * 30)["count"] == 30

    budget = thread.Budget()
    subs = thread._cap([{"text": "x" * 100}] * 80, thread.SUBS_MAX, budget)
    assert subs["count"] == 80 and subs["omitted"] == 80 - len(subs["entries"])
    left = budget.left
    refusals = thread._cap([{"id": "e" * 40}] * 200, thread.UNDEC_MAX, budget)
    assert budget.left < left
    assert len(subs["entries"]) + len(refusals["entries"]) <= thread.SUBS_MAX + thread.UNDEC_MAX
    assert budget.left >= 0

    digest = thread.read_thread_text(SECTIONS_SEVENTY)
    assert [entry["text"] for entry in digest["sub_headings"]] == [f"Section {n}" for n in range(thread.SUBS_MAX)]
    assert digest["sub_headings_count"] == 70 and digest["sub_headings_omitted"] == 70 - thread.SUBS_MAX
    assert [entry["line"] for entry in digest["sub_headings"]] == sorted(
        entry["line"] for entry in digest["sub_headings"])


# -------------------------------------------------------------------------------------------------------
# GOVERNANCE Rule 2 — every function that can refuse, from the two modules this phase changed.
# -------------------------------------------------------------------------------------------------------

def test_every_refusing_path_refuses_by_name(tmp_path, monkeypatch):
    """GOVERNANCE Rule 2: each function that raises a refusal has a test that calls it inside pytest.raises.

    One call per refusing path, so the negative tests exist by name rather than being reached incidentally: the
    record's lock, an unreadable record, the four refusals of a thread's own text, each range boundary and a window
    read, and the file flow's entry checks.

    Mutation: widening a refusal into a silent default fails the clause that names it.
    """
    import yaml

    # the record: a missing fcntl is a refusal, not an unguarded write, and an unparsable file is named
    monkeypatch.setattr(record, "fcntl", None)
    with pytest.raises(RecordLockRefused, match="fcntl is not available"):
        record._locked(tmp_path).__enter__()
    monkeypatch.undo()
    record_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    record_path(tmp_path).write_text("choices: [unclosed\n")
    with pytest.raises(Refusal, match="cannot parse"):
        load_record(tmp_path)
    record_path(tmp_path).unlink()

    # the message set's three refusals, the mixed-level one by name
    with pytest.raises(Refusal, match="no message headings"):
        thread.message_set("# a title only\n")
    with pytest.raises(Refusal, match="mixed message levels"):
        thread.message_set(_thread(f"## [a](a) {ALICE}\n\none.", f"### [b](b) {BOB}\n\ntwo."))

    # the region and its slices: an unknown id, a refused message, an id without its proposal
    messages, _subs, _mark = thread.message_set(THREAD)
    with pytest.raises(Refusal, match="proposal: no message"):
        thread.region_slices(THREAD.encode("utf-8"), messages, "nope")
    with pytest.raises(Refusal, match="is not valid UTF-8"):
        thread.decode_thread(b"## [a](a) Alice Example <alice@example.com>\n\n\xff\n", "bad.md")
    with pytest.raises(Refusal, match="no thread file"):
        thread.thread_path(tmp_path, "docs/absent.md")
    with pytest.raises(Refusal, match="no thread file at docs"):
        thread.read_thread_bytes(tmp_path, "docs")           # a directory: it is not the one file a call reads
    bad = _write(tmp_path, "docs/bad.md", "not utf-8")
    bad.write_bytes(b"\xff\xfe")
    with pytest.raises(Refusal, match="is not valid UTF-8"):
        thread.read_thread_bytes(tmp_path, "docs/bad.md")   # unreadable as text, so the read fails by name
    good = _write(tmp_path, "docs/good.md", THREAD)

    def broken(self):
        raise OSError("I/O error")

    monkeypatch.setattr(type(good), "read_bytes", broken)
    with pytest.raises(Refusal, match="cannot read thread"):
        thread.read_thread_bytes(tmp_path, "docs/good.md")   # a present file the OS will not give us
    monkeypatch.undo()

    # the range read: its two shapes of bad request, its refusing boundary, and the window itself
    for request, match in (({"start": 0}, "does not carry two integer"),
                            ("0 10", "is not"), ({"start": -1, "end": 5}, "outside the file"),
                            ({"start": 6, "end": 2}, "is after end")):
        with pytest.raises(Refusal, match=match):
            thread.range_request(request)
    with pytest.raises(Refusal, match="outside the file"):
        thread.read_range(b"0123456789", (20, 30))
    with pytest.raises(Refusal, match="no slice"):
        thread.read_thread_slice(THREAD, "proposal", "S-00000000")

    # the person's yes, before anything is read
    with pytest.raises(ThreadRefused, match="set_integration"):
        thread.require_choice(tmp_path)

    # the page and the call: a page outside the file, and a body over its slot or its cap
    with pytest.raises(Refusal, match="page: 9 outside the file"):
        thread._paginate([{"id": "a"}], 9)
    with pytest.raises(Refusal, match="response exceeds FIXED_MAX"):
        thread.guard({"next": "x" * (thread.FIXED_MAX + 1)})
    with pytest.raises(Refusal, match="response exceeds READ_CAP"):
        thread.guard({"rows": ["x" * (thread.READ_CAP + 1)]})


# -------------------------------------------------------------------------------------------------------
# §5 test 16 — the scan reads the whole file; the page windows only the rows it returns (A9).
# -------------------------------------------------------------------------------------------------------

#: §5 test 16's first fixture, and the row's own numbers: 250 short messages, so the 200-row tier binds before
#: PAGE_CHARS, and one 8-token run shared by m0 (page 1) and m240 (page 2 only).
def _paged_thread() -> str:
    """250 messages of 8 unique tokens each, except that m240 carries m0's run in a line of its own."""
    run = "alpha bravo charlie delta echo foxtrot golf hotel"
    return _thread(*[f"## [m{n}](m{n}) {ALICE}\n\n" + ("quoting " + run + " here" if n == 240 else
                                                      run if n == 0 else
                                                      " ".join(f"w{n}x{k}" for k in range(8)))
                     for n in range(250)])


def _long_page_thread() -> str:
    """§5 test 16's second fixture: 100 messages of eight `rejected` sentences each, so PAGE_CHARS binds first."""
    return _thread(*[f"## [L{n}](L{n}) {ALICE}\n\n"
                     + " ".join(f"We reject item {n}-{k} because " + "word " * 40 + "." for k in range(8))
                     for n in range(100)])


PAGED_THREAD = _paged_thread()
LONG_PAGE_THREAD = _long_page_thread()

#: The one file the refused-read test writes: a flat bare-headed file, refused by name (§2.5).
FLAT_REFUSED = "## Setup\n\nInstall it.\n\n## Install\n\nRun it.\n\n## Verify\n\nCheck it.\n"


def test_the_scan_reads_the_whole_file_and_the_page_only_windows_the_rows():
    """§5 test 16 (A9). `page` windows the rows **returned and nothing else**: the ranking behind them scans every
    message in the file. 250 short messages put 200 rows on page 1 and 50 on page 2, and a `repeats` relation spans
    the page boundary — m0's row on page 1 cites m240, which appears **only on page 2**, and m240's row on page 2
    cites m0 back.

    The direction is ``later_same_words`` from page 1 and ``repeats`` from page 2, and that is §2.1's definition
    read honestly: ``repeats`` names messages at a **lower byte offset**, and a lower offset is on an earlier page,
    so a page-1 `repeats` edge to a page-2 message is excluded by the definition and not by this build. The page's
    row said "a `repeats` row on page 1 cites a message that appears only on page 2"; the claim that page 1 can name
    a message the reader has not seen is what is asserted below, in the only direction the ranking has.

    The twin asserts the other tier: long messages split at `PAGE_CHARS` with `page_truncated: true` and fewer than
    200 rows, and the two pages' row counts still sum to `row_count`.

    Inversion: scanning the page instead of the file fails it — page 1's citation of m240 is empty.
    """
    first = thread.read_thread_text(PAGED_THREAD)
    assert first["messages"] == 250 and first["row_count"] == 250
    assert len(first["rows"]) == thread.ROWS_PER_PAGE and first["pages"] == 2
    assert first["page_truncated"] is False                    # the row tier bound, not the length tier
    page_one = {row["id"]: row for row in first["rows"]}
    assert "m240" not in page_one, "the fixture no longer splits the pair across the page boundary"
    assert page_one["m0"]["later_same_words"] == ["m240"]
    assert page_one["m0"]["later_same_words_count"] == 1

    second = thread.read_thread_text(PAGED_THREAD, page=2)
    assert [row["id"] for row in second["rows"]] == [f"m{n}" for n in range(200, 250)]
    page_two = {row["id"]: row for row in second["rows"]}
    assert page_two["m240"]["repeats"] == ["m0"]

    long_first = thread.read_thread_text(LONG_PAGE_THREAD)
    assert long_first["row_count"] == 100
    assert len(long_first["rows"]) < thread.ROWS_PER_PAGE
    assert long_first["page_truncated"] is True
    # the tier counts compact serialised JSON, the same unit `_paginate` measures as it appends
    assert len(json.dumps(long_first["rows"], separators=(",", ":"))) <= thread.PAGE_CHARS
    long_second = thread.read_thread_text(LONG_PAGE_THREAD, page=2)
    assert long_first["pages"] == 2
    assert len(long_first["rows"]) + len(long_second["rows"]) == long_first["row_count"]


# -------------------------------------------------------------------------------------------------------
# §2.2/A2 — a read that refuses writes nothing to the record.
# -------------------------------------------------------------------------------------------------------

def test_a_refused_digest_writes_nothing_to_the_record(tmp_path):
    """§2.2/A2. The record gains a hash for a file whose **content was returned**, never for one whose read was
    refused: a refused digest returns no rows, so `changed: false` on it would describe an answer nobody received,
    and `integration_status` would report drift against a read that never happened. The two sibling readers have
    always recorded only what they returned.

    Both refusals that happen after the file is read are covered: the content rule's flat bare-headed refusal, and a
    `page` outside the file. The same file reads normally afterwards, and records once.

    Mutation: writing the hash before the digest is built — the shape the review found — fails the first clause.
    """
    _opt_in(tmp_path)
    _write(tmp_path, "docs/flat.md", FLAT_REFUSED)
    with pytest.raises(Refusal, match="no message heading carries an id, address or date"):
        thread.read_thread_source(tmp_path, "docs/flat.md")
    assert load_record(tmp_path)["thread_sources"] == {}
    assert "thread_drift" not in record.detect(tmp_path)

    _write(tmp_path, "docs/thread.md", THREAD)
    with pytest.raises(Refusal, match="page: 9 outside the file"):
        thread.read_thread_source(tmp_path, "docs/thread.md", page=9)
    assert load_record(tmp_path)["thread_sources"] == {}

    out = thread.read_thread_source(tmp_path, "docs/thread.md")
    assert out["changed"] is None and out["messages"] == 1
    assert load_record(tmp_path)["thread_sources"] == {"docs/thread.md": sha_text(THREAD)}


# -------------------------------------------------------------------------------------------------------
# The break-verification table: every row is a textual patch over a module and a probe that must fail under it.
# The table in this module's docstring is ``render`` of the same rows, checked here, so the prose and the gate are
# one source.
# -------------------------------------------------------------------------------------------------------

#: The fixtures the row probes read, keyed by the name each row declares. They are the **same objects** the tests
#: above use, which is the point: a fixture that goes inert fails the row's probe as well as the test's assertion.
PHASE_B_FIXTURES = {
    "thread_text": THREAD,
    "wide_thread": WIDE_THREAD,
    "quoted_summary": QUOTED_SUMMARY,
    "agreed_twin": AGREED_TWIN,
    "shared_filler": SHARED_FILLER_THREAD,
    "sections_seventy": SECTIONS_SEVENTY,
    "paged_thread": PAGED_THREAD,
    "long_page_thread": LONG_PAGE_THREAD,
    "flat_refused": FLAT_REFUSED,
}

#: The table's rows: one source for the prose above and for the gate below.
MUTATIONS = PHASE_B_ROWS


def test_every_row_of_the_table_bites(tmp_path):
    """Fleet rule 16. Every row is applied as a textual patch, imported fresh and probed; the row must bite.

    A row "bites" when its probe **passes** on the module's own source and **fails** under the patch, with the
    exception the row claims. Anything else is a failed row, reported by name: a patch that no longer matches the
    source, a probe that does not pass on the healthy build (a fixture that has gone inert), a mutant that will not
    import, or a probe that still passes under the mutation. A row measured **inert** must pass under its patch, and
    that is the one direction in which the harness asserts a mutation bites nothing.
    """
    verdicts = measure_all(MUTATIONS, tmp_path, PHASE_B_FIXTURES)
    missed = [f"{verdict.row.name}: {verdict.detail}" for verdict in verdicts if not verdict.bit]
    assert not missed, f"{len(missed)} of {len(verdicts)} rows do not bite:\n" + "\n".join(missed)


def test_the_table_in_the_docstring_is_the_rendered_rows():
    """The documentation is not a second copy: this module's table must be exactly ``render(MUTATIONS)``."""
    table = render(MUTATIONS)
    assert table.strip() in (__doc__ or ""), "the docstring table has drifted from the rows; paste:\n" + table
    assert len(MUTATIONS) == len({row.name for row in MUTATIONS}), "two rows share a name"

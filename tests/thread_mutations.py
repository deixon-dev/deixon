"""The break-verification rows, executable: one textual patch over one module, one probe, one measured verdict each.

Fleet rule 16 (`roles/README.md:85-91`) is the standard this file exists to meet: when a change claims "mutating X
fails test Y", the claim carries the artifact **and** the mutation is replayable by a test, so the table cannot rot
back into prose. A `MUTATIONS` dict that a test drives over the same fixtures is the shape; a table maintained by
hand is the shape that was falsified twice in one day.

How a row is measured (`measure`):

* the row's ``old`` text must occur **exactly once** in the module it names — a patch that no longer matches is a
  failed row, not a skip, because the row's claim is about this build;
* the module's own source is imported fresh under a unique name (`load`) and the probe is run against it: it must
  **pass**, so a probe that fails on a healthy build cannot stand in for a mutation;
* the patched source is imported the same way and the probe must raise the row's ``expect`` exceptions. The mutant is
  a separate module object with a name no other row uses, so nothing leaks between rows and nothing reloads the real
  module.

Two rows are not "the mutant breaks the probe":

* ``kind="weakening"`` — the row's subject is a *test-side* claim (a weaker assertion the page considered). There is
  no patch; the probe is the weakened claim and it must **fail** on the shipped build, which is the evidence that the
  test's stricter form is load-bearing.
* ``kind="inert"`` — the row records a mutation measured **not** to bite alone, and the probe must pass on the mutant
  too. It is kept because the page's fourth revision withdrew the claim this row would otherwise make: an
  ``errors="replace"`` decode per range window changes no byte the boundaries let through. A row that says so is
  worth more than a row that quietly claims a gate that cannot fail.

Every row states the named test whose fixture the probe shares; the fixtures themselves live in the test module and
are handed in, so a test and its probe cannot drift onto two different fixtures.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from deixon_engine.errors import Refusal
from deixon_engine.integrations import record as record_module

#: The modules a row may patch, by the short name rows use.
MODULES = {
    "thread": "deixon_engine.integrations.thread",
    "record": "deixon_engine.integrations.record",
    "server": "deixon_engine.mcp.server",
    "manifest": "deixon_engine.security.manifest",
    "gates": "deixon_engine.security.gates",
    "admission": "deixon_engine.security.admission",
    "profile": "deixon_engine.security.profile",
    "facts": "deixon_engine.security.facts",
    "raw": "deixon_engine.facts.raw",
    "jpatterns": "deixon_engine.facts.java_patterns",
}

_SERIAL = itertools.count()


@dataclass(frozen=True)
class Mutation:
    """One row of the table: a textual patch over one module, and the probe that must fail under it."""

    name: str
    target: str
    old: str
    new: str
    test: str
    probe: Callable[[object, "Context"], None]
    needs: tuple[str, ...] = ()
    kind: str = "mutant"
    expect: tuple[type, ...] = (AssertionError,)
    note: str = ""


@dataclass
class Context:
    """One probe run's world: a fresh directory and the fixtures the test module owns."""

    root: Path
    fixtures: dict


@dataclass
class Verdict:
    """What one row measured."""

    row: Mutation
    bit: bool
    detail: str = ""


# =====================================================================================================================
# Applying a row: a fresh import of one module's source, under a name no other row uses.
# =====================================================================================================================

def source_of(target: str) -> str:
    """The live source of the module a row names."""
    spec = importlib.util.find_spec(MODULES[target])
    return Path(spec.origin).read_text(encoding="utf-8")


def load(target: str, source: str, workspace: Path):
    """Import ``source`` as a module named after the real one's package, with a unique leaf name.

    The name is inside the owning package (``deixon_engine.integrations._thread_mutant_7``), so the module's own
    relative imports resolve exactly as they do for the real one; the file is written into the workspace rather than
    beside the package, and removed once the module is executing.
    """
    module_name = MODULES[target]
    package, _dot, leaf = module_name.rpartition(".")
    unique = f"{package}._{leaf}_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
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


def unload(module) -> None:
    """Forget a loaded module, so no later row can reach it through ``sys.modules``."""
    sys.modules.pop(getattr(module, "__name__", ""), None)


def _call(probe, module, context) -> BaseException | None:
    """Run one probe: the exception it raises is the measurement, and ``None`` means it passed."""
    try:
        probe(module, context)
    except BaseException as raised:                        # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def _context(workspace: Path, label: str, fixtures: dict) -> Context:
    root = workspace / f"root-{label}-{next(_SERIAL)}"
    root.mkdir(parents=True, exist_ok=True)
    return Context(root=root, fixtures=fixtures)


def measure(row: Mutation, workspace: Path, fixtures: dict) -> Verdict:
    """Measure one row, in both directions, and say what happened."""
    missing = sorted(set(row.needs) - set(fixtures))
    if missing:
        return Verdict(row, False, f"the row needs fixtures this module does not supply: {', '.join(missing)}")
    source = source_of(row.target)
    if row.kind == "weakening":
        patched = source                                   # the row's subject is the test, not the module
    else:
        matches = source.count(row.old)
        if matches != 1:
            return Verdict(row, False, f"the patch matches {row.target}'s source {matches} times, not once")
        patched = source.replace(row.old, row.new)

    if row.kind == "weakening":
        healthy = load(row.target, source, workspace)
        try:
            raised = _call(row.probe, healthy, _context(workspace, "weak", fixtures))
        finally:
            unload(healthy)
        if raised is None:
            return Verdict(row, False, "the weakened claim holds on this build, so the test's stricter form "
                                       "is not what makes it fail")
        if not isinstance(raised, row.expect):
            return Verdict(row, False, f"the weakened claim failed with {type(raised).__name__}, not "
                                       f"{'/'.join(item.__name__ for item in row.expect)}: {raised}")
        return Verdict(row, True, f"the weakened claim fails ({type(raised).__name__})")

    healthy = load(row.target, source, workspace)
    try:
        healthy_raised = _call(row.probe, healthy, _context(workspace, "clean", fixtures))
    finally:
        unload(healthy)
    if healthy_raised is not None:
        return Verdict(row, False, f"the probe does not pass on the healthy build: "
                                   f"{type(healthy_raised).__name__}: {healthy_raised}")

    try:
        mutant = load(row.target, patched, workspace)
    except BaseException as broken:                        # noqa: BLE001 - a patch that cannot import is a finding
        return Verdict(row, False, f"the patched module does not import: {type(broken).__name__}: {broken}")
    try:
        raised = _call(row.probe, mutant, _context(workspace, "mutant", fixtures))
    finally:
        unload(mutant)

    if row.kind == "inert":
        if raised is not None:
            return Verdict(row, False, f"the row records an unobservable mutation but the probe raised "
                                       f"{type(raised).__name__}: {raised}")
        return Verdict(row, True, "measured unobservable: the probe passes under the mutation")

    if raised is None:
        return Verdict(row, False, "the probe still passes under the mutation, so the row is not a gate")
    if not isinstance(raised, row.expect):
        return Verdict(row, False, f"the probe failed with {type(raised).__name__}, which the row does not claim "
                                   f"({'/'.join(item.__name__ for item in row.expect)}): {raised}")
    return Verdict(row, True, f"{type(raised).__name__}: {raised}")


def measure_all(rows, workspace: Path, fixtures: dict) -> list[Verdict]:
    """Every row, measured in order."""
    workspace.mkdir(parents=True, exist_ok=True)
    return [measure(row, workspace, fixtures) for row in rows]


# =====================================================================================================================
# The human-readable table is *rendered* from the rows, so the prose and the gate cannot part company.
# =====================================================================================================================

def _one_line(text: str) -> str:
    """The first non-blank line of a patch side, with the count when it is longer."""
    lines = [line.strip() for line in text.strip("\n").splitlines() if line.strip()]
    if not lines:
        return "(no patch: the row's subject is the test)"
    head = lines[0]
    if len(lines) > 1:
        head = f"{head}  …({len(lines)} lines)"
    return head


def render(rows) -> str:
    """The table, one numbered block per row, as it appears in the test module's docstring."""
    out: list[str] = []
    for number, row in enumerate(rows, start=1):
        out.append(f"{number}. {row.name}")
        if row.kind == "weakening":
            out.append("    no patch: the row is a test-side weakening, measured on the shipped build")
        else:
            out.append(f"    {row.target}.py: {_one_line(row.old)} -> {_one_line(row.new)}")
        measured = "does not bite by design (measured unobservable)" if row.kind == "inert" else "must fail it"
        out.append(f"    breaks {row.test} — probe {measured}")
        if row.note:
            out.append(f"    note: {row.note}")
    return "\n".join(out)


# =====================================================================================================================
# Probes: phase A — the message set, own text, slices, ids, and the response's bounds.
# =====================================================================================================================

def probe_reply_is_not_own_text(module, context: Context) -> None:
    """§5 test 6(a)+(b): a message whose body is an earlier posting quoted line by line has own text 0."""
    digest = module.read_thread_text(context.fixtures["quoted_proposal_paste"])
    reply = digest["rows"][1]
    assert reply["own_text"] == 0, reply
    assert reply["first_own_line"] is None, reply
    assert reply["slice_ids"] == [], reply
    assert digest["rows"][0]["own_text"] > 0, digest["rows"][0]


def probe_a_quoted_child_is_reported_not_refused(module, context: Context) -> None:
    """§5 test 6(d): the content rule decides before the detector, so the all-quoted child keeps its row."""
    digest = module.read_thread_text(context.fixtures["nested_quote"])
    assert [row["id"] for row in digest["rows"]] == ["parent", "child"], digest["rows"]
    assert digest["undecidable"] == [], digest["undecidable"]


def probe_a_short_repeat_stays_own_text(module, context: Context) -> None:
    """§5 test 6's control: a base-depth line under MIN_QUOTE_CHARS that repeats an earlier line stays own text."""
    digest = module.read_thread_text(context.fixtures["repeat_control"])
    assert digest["rows"][1]["own_text"] == len("Thanks"), digest["rows"][1]


def probe_the_id_tier_wins_over_the_date_tier(module, context: Context) -> None:
    """§2.5's tier rule: pasted `## Timeline 2025-01-01` in an id-marked file is a sub-heading, not a message."""
    digest = module.read_thread_text(context.fixtures["pasted_date_out"])
    assert digest["messages"] == 2, digest["messages"]
    assert digest["heading_mark"] == "id", digest["heading_mark"]
    assert [entry["text"] for entry in digest["sub_headings"]] == ["Timeline 2025-01-01"], digest["sub_headings"]


def probe_a_bare_file_reads_nested_and_refuses_flat(module, context: Context) -> None:
    """§5 test 18: the nested bare file reads once; the flat one is refused by name."""
    digest = module.read_thread_text(context.fixtures["bare_nested"])
    assert digest["messages"] == 1 and digest["heading_mark"] is None, digest["messages"]
    assert digest["rows"][0]["synthetic"] is True and digest["rows"][0]["id"] == "#1", digest["rows"][0]
    try:
        module.read_thread_text(context.fixtures["bare_flat"])
    except Refusal as refused:
        assert "no message heading carries an id, address or date" in str(refused), str(refused)
    else:
        raise AssertionError("the flat bare-headed file was read as messages")


def probe_a_quoted_proposal_slices_as_its_twin(module, context: Context) -> None:
    """§5 test 15: marker-stripped slicing gives the quoted proposal its unquoted twin's slice count."""
    left = module.read_thread_text(context.fixtures["unquoted_twin"], proposal="proposal")
    right = module.read_thread_text(context.fixtures["quoted_twin"], proposal="proposal")
    assert len(left["slices"]) == len(right["slices"]), (len(left["slices"]), len(right["slices"]))
    assert len(left["slices"]) >= 3, left["slices"]
    assert {piece["id"] for piece in left["slices"]}.isdisjoint({piece["id"] for piece in right["slices"]})


def probe_the_row_window_holds(module, context: Context) -> None:
    """§5 test 2: 300 short messages return at most ROWS_PER_PAGE rows, and `pages` still covers them all."""
    digest = module.read_thread_text(context.fixtures["many_short"])
    assert len(digest["rows"]) <= module.ROWS_PER_PAGE, len(digest["rows"])
    assert digest["pages"] * module.ROWS_PER_PAGE >= digest["row_count"], digest["pages"]


def probe_a_long_rejected_sentence_is_truncated(module, context: Context) -> None:
    """§5 test 2: a 250,000-code-point sentence comes back as REJECT_TEXT_MAX with truncated: true."""
    digest = module.read_thread_text(context.fixtures["long_sentence"])
    entry = digest["rows"][0]["rejected"][0]
    assert len(entry["text"]) == module.REJECT_TEXT_MAX, len(entry["text"])
    assert entry["truncated"] is True, entry
    assert entry["end"] - entry["start"] >= 200_000, entry


def probe_slices_end_at_sentence_ends(module, context: Context) -> None:
    """§5 test 9: an 8 KB paragraph is cut at sentence ends, never on a fixed byte grid."""
    text = context.fixtures["sentence_paragraph"]
    digest = module.read_thread_text(text, proposal="p")
    raw = text.encode("utf-8")
    assert len(digest["slices"]) > 1, digest["slices"]
    for piece in digest["slices"][:-1]:
        span = raw[piece["start"]:piece["end"]]
        assert span.endswith(b"\n\n") or span.rstrip()[-1:] in (b".", b"!", b"?", b":"), span[-40:]
    assert digest["unsliced"] == 0, digest["unsliced"]


def probe_a_slice_id_ignores_the_file_above_it(module, context: Context) -> None:
    """§2.6: an edit above the proposal changes no slice id — no file-wide input reaches the hash."""
    base = module.read_thread_text(context.fixtures["slice_ids_base"], proposal="p")
    above = module.read_thread_text(context.fixtures["slice_ids_above"], proposal="p")
    assert [piece["id"] for piece in base["slices"]] == [piece["id"] for piece in above["slices"]], (
        [piece["id"] for piece in base["slices"]], [piece["id"] for piece in above["slices"]])


def probe_the_first_line_bound_is_code_points(module, context: Context) -> None:
    """§5 test 17: 200 four-byte code points are cut at 120 code points, not at 120 bytes."""
    digest = module.read_thread_text(context.fixtures["wide_first_line"])
    row = digest["rows"][0]
    assert row["truncated"] is True, row
    assert len(row["first_own_line"]) == module.FIRST_LINE_MAX, len(row["first_own_line"])
    assert len(row["first_own_line"].encode("utf-8")) == module.FIRST_LINE_MAX * 4, row["first_own_line"]


def probe_slices_tile_the_region(module, context: Context) -> None:
    """§5 test 14: the region's slices' byte ranges reproduce the region byte for byte, markers included."""
    text = context.fixtures["quoted_region"]
    digest = module.read_thread_text(text, proposal=module.message_set(text)[0][0].ident)
    raw = text.encode("utf-8")
    region = digest["region"]
    pieces = digest["slices"]
    assert pieces[0]["start"] == region["start"], (pieces[0], region)
    assert pieces[-1]["end"] == region["end"], (pieces[-1], region)
    joined = b"".join(raw[piece["start"]:piece["end"]] for piece in pieces)
    assert joined == raw[region["start"]:region["end"]], (len(joined), region["end"] - region["start"])


def probe_a_rejected_range_is_the_stripped_sentence(module, context: Context) -> None:
    """§5 test 4: the raw span at a rejected row's range is the sentence itself, marker offset skipped."""
    text = context.fixtures["marked_posting"]
    raw = text.encode("utf-8")
    digest = module.read_thread_text(text)
    entries = digest["rows"][0]["rejected"]
    assert len(entries) == 3, entries
    for entry in entries:
        assert raw[entry["start"]:entry["end"]].decode("utf-8") == entry["text"], (
            raw[entry["start"]:entry["end"]], entry)
    assert raw[entries[0]["start"] - 2:entries[0]["start"]] == b"> ", raw[entries[0]["start"] - 6:entries[0]["start"]]


def probe_message_id_collisions_are_counted(module, context: Context) -> None:
    """§2.9/A4: two messages with one literal id are both counted, and a file of unique ids counts none."""
    digest = module.read_thread_text(context.fixtures["duplicate_ids"])
    assert [row["id"] for row in digest["rows"]] == ["same-1", "same-2"], digest["rows"]
    assert digest["message_id_collisions"] == 2, digest["message_id_collisions"]
    stepped = module.read_thread_text(context.fixtures["stepped_ids"])
    assert [row["id"] for row in stepped["rows"]] == ["#3", "b", "#4"], stepped["rows"]
    assert stepped["message_id_collisions"] == 1, stepped["message_id_collisions"]
    plain = module.read_thread_text(context.fixtures["unique_ids"])
    assert plain["message_id_collisions"] == 0, plain["message_id_collisions"]


def probe_a_large_proposal_returns_a_bounded_index(module, context: Context) -> None:
    """§2.4/A1: a 3 MB proposal returns a digest whose slice index is capped with its true count."""
    digest = module.read_thread_text(context.fixtures["huge_proposal"], proposal="huge")
    assert digest["row_count"] == 1, digest["row_count"]
    assert digest["slices_count"] > module.SLICES_MAX, digest["slices_count"]
    assert len(digest["slices"]) <= module.SLICES_MAX, len(digest["slices"])
    assert digest["slices_omitted"] == digest["slices_count"] - len(digest["slices"]), digest
    assert len(json.dumps(digest)) <= module.READ_CAP, len(json.dumps(digest))


# =====================================================================================================================
# Probes: phase B — the one locked write, changed:, the range read, the ranking, the tool.
# =====================================================================================================================

def _record_paths(module, context: Context) -> tuple[Path, Path]:
    """The record and its lock file, from the module under test."""
    record = module.record_path(context.root)
    return record, record.parent / f"{record.name}.lock"


def probe_every_writer_loads_inside_the_lock(module, context: Context) -> None:
    """§2.3: each of the four writers' load runs with the record's lock already held, with no timing."""
    import fcntl

    _record, lock = _record_paths(module, context)
    seen: list[bool] = []
    real_load = module.load_record

    def observed(root):
        held = lock.exists()
        if held:
            handle = os.open(str(lock), os.O_RDWR)
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(handle, fcntl.LOCK_UN)
                held = False
            except BlockingIOError:
                held = True
            finally:
                os.close(handle)
        seen.append(held)
        return real_load(root)

    module.load_record = observed
    try:
        for call in (lambda: module.set_choice(context.root, "thread", True),
                     lambda: module.note_thread_sources(context.root, {"one.md": "1" * 16}),
                     lambda: module.note_egm_sources(context.root, {"two.md": "2" * 16}),
                     lambda: module.note_sdd_sources(context.root, {"three.md": "3" * 16})):
            call()
    finally:
        module.load_record = real_load
    assert len(seen) == 4, seen
    assert all(seen), seen


def probe_the_lock_file_is_left_in_place(module, context: Context) -> None:
    """§2.3: the lock file is created once and left; a per-write unlink races its own inode."""
    _record, lock = _record_paths(module, context)
    inodes: list[int] = []
    for _round in range(3):
        module.note_thread_sources(context.root, {"one.md": "1" * 16})
        assert lock.exists(), "the lock file was removed by the write that just finished"
        inodes.append(lock.stat().st_ino)
    assert len(set(inodes)) == 1, inodes
    assert module.load_record(context.root)["thread_sources"] == {"one.md": "1" * 16}


def probe_an_absent_fcntl_refuses(module, context: Context) -> None:
    """§2.3: with no fcntl the flow refuses by name instead of writing unguarded."""
    import fcntl as fcntl_module

    _record, _lock = _record_paths(module, context)
    module.fcntl = None
    try:
        try:
            module.note_thread_sources(context.root, {"one.md": "1" * 16})
        except Refusal as refused:
            assert "fcntl is not available" in str(refused), str(refused)
        else:
            raise AssertionError("a write went ahead with no lock available")
    finally:
        module.fcntl = fcntl_module
    assert not module.record_path(context.root).exists(), "the refused write still created the record"


def probe_the_record_is_published_by_a_same_directory_replace(module, context: Context) -> None:
    """§2.3: the record is published by ``os.replace`` from a temp file in its own directory."""
    _record, _lock = _record_paths(module, context)
    real_replace = os.replace
    published: list[tuple[str, str]] = []

    def watched(source, destination):
        published.append((os.path.dirname(str(source)), os.path.dirname(str(destination))))
        assert os.path.basename(str(source)).endswith(".tmp"), source
        return real_replace(source, destination)

    os.replace = watched
    try:
        module.note_thread_sources(context.root, {"one.md": "1" * 16})
    finally:
        os.replace = real_replace
    assert published, "the record was not published by os.replace"
    directory = str(module.record_path(context.root).parent)
    assert published == [(directory, directory)], published
    assert not list(Path(directory).glob("*.tmp")), list(Path(directory).glob("*.tmp"))


def probe_changed_is_read_before_the_write(module, context: Context) -> None:
    """§2.2: the first read of a path reports ``changed: null`` — the value is what the record held *before*."""
    assert module.note_thread_sources(context.root, {"docs/one.md": "a" * 16}) == {"docs/one.md": None}
    assert module.note_thread_sources(context.root, {"docs/one.md": "a" * 16}) == {"docs/one.md": False}
    assert module.note_thread_sources(context.root, {"docs/one.md": "b" * 16}) == {"docs/one.md": True}


def probe_a_moved_file_is_not_known(module, context: Context) -> None:
    """§2.2: the record is keyed by relative path, so a moved file with the same hash reads ``null``."""
    module.note_thread_sources(context.root, {"docs/one.md": "a" * 16})
    assert module.note_thread_sources(context.root, {"docs/moved.md": "a" * 16}) == {"docs/moved.md": None}


def probe_the_whole_response_differs_between_two_calls(module, context: Context) -> None:
    """§2.2/F-A, the weakened claim: the *whole* responses of calls 1 and 2 compared byte for byte."""
    root = context.root
    record_module.set_choice(root, "thread", True)
    path = root / "docs"
    path.mkdir(parents=True, exist_ok=True)
    (path / "thread.md").write_text(context.fixtures["thread_text"], encoding="utf-8")
    first = module.read_thread_source(root, "docs/thread.md")
    second = module.read_thread_source(root, "docs/thread.md")
    assert json.dumps(first) == json.dumps(second), "the two whole responses are equal"


def probe_a_window_starts_on_a_code_point(module, context: Context) -> None:
    """§2.4: a range asked for inside a character is moved forward to a code-point boundary."""
    text = context.fixtures["wide_thread"]
    raw = text.encode("utf-8")
    first = raw.index("\U0001d51e".encode("utf-8"))
    out = module.read_thread_slice(text, None, {"start": first + 1, "end": first + 9})
    assert (out["start"] - first) % 4 == 0, out["start"]
    assert raw[out["start"]:out["end"]].decode("utf-8") == out["text"], out["text"]


def probe_a_window_past_the_end_is_refused(module, context: Context) -> None:
    """§2.4: a window that does not begin inside the file is refused, never clamped to an empty span."""
    raw = context.fixtures["thread_text"].encode("utf-8")
    try:
        module.read_thread_slice(context.fixtures["thread_text"], None, {"start": len(raw) + 10, "end": len(raw) + 20})
    except Refusal as refused:
        assert "outside the file" in str(refused), str(refused)
    else:
        raise AssertionError("a range past the end of the file was not refused")


def probe_a_window_past_the_end_clamps(module, context: Context) -> None:
    """§2.4: a window whose end runs past the file is clamped to its length with truncated: true."""
    text = context.fixtures["thread_text"]
    raw = text.encode("utf-8")
    out = module.read_thread_slice(text, None, {"start": 0, "end": len(raw) + 500})
    assert out["end"] == len(raw), (out["end"], len(raw))
    assert out["truncated"] is True, out
    assert out["text"] == text, out["text"]


def probe_a_thread_that_is_not_utf8_is_refused(module, context: Context) -> None:
    """§2.4: the file is decoded once with errors="strict"; undecodable bytes are refused by name."""
    try:
        module.decode_thread(b"## [a](a) Alice <alice@example.com>\n\n\xff\n", "bad.md")
    except Refusal as refused:
        assert "is not valid UTF-8" in str(refused), str(refused)
    else:
        raise AssertionError("a file that is not UTF-8 was decoded anyway")


def probe_reading_needs_the_persons_choice(module, context: Context) -> None:
    """§2.3: no thread is read before the person's yes; the refusal carries the offer."""
    root = context.root
    path = root / "docs"
    path.mkdir(parents=True, exist_ok=True)
    (path / "thread.md").write_text(context.fixtures["thread_text"], encoding="utf-8")
    try:
        module.read_thread_source(root, "docs/thread.md")
    except Refusal as refused:
        assert "set_integration" in str(refused), str(refused)
    else:
        raise AssertionError("a thread was read before the person chose the reader")
    assert record_module.load_record(root)["thread_sources"] == {}, "the unread thread still reached the record"


def probe_the_choice_is_a_known_integration(module, context: Context) -> None:
    """§2.1: ``thread`` is one of ``record.KNOWN``, so ``set_integration`` can record the yes."""
    recorded = module.set_choice(context.root, "thread", True)
    assert recorded["choices"]["thread"] is True, recorded
    assert recorded["offered"] == ["thread"], recorded


def probe_a_quotation_is_not_the_quoters_words(module, context: Context) -> None:
    """§5 test 13: scanning quoted text as own text marks the quoting message as the repeater."""
    digest = module.read_thread_text(context.fixtures["quoted_summary"])
    rows = {row["id"]: row for row in digest["rows"]}
    assert rows["b"]["own_text"] == 0, rows["b"]
    assert rows["a"]["later_same_words"] == [], rows["a"]
    assert rows["b"]["repeats"] == [], rows["b"]


def probe_a_run_is_a_consecutive_run(module, context: Context) -> None:
    """§5 test 13's negative twin: two messages sharing a short line are not marked as repeats."""
    digest = module.read_thread_text(context.fixtures["agreed_twin"])
    for row in digest["rows"]:
        assert row["repeats"] == [] and row["later_same_words"] == [], row


def probe_the_ranking_keeps_its_true_counts(module, context: Context) -> None:
    """§2.1/F4: the id lists are capped, and the ``*_count`` fields carry the total the cap hides."""
    digest = module.read_thread_text(context.fixtures["shared_filler"])
    head = digest["rows"][0]
    assert len(head["later_same_words"]) == module.IDS_MAX, head["later_same_words"]
    assert head["later_same_words_count"] == 20, head["later_same_words_count"]
    assert digest["rows"][-1]["repeats_count"] == 20, digest["rows"][-1]["repeats_count"]


def probe_the_capped_lists_keep_file_order(module, context: Context) -> None:
    """§2.4: ``sub_headings`` is appended in file order — the order its ``line`` field makes checkable."""
    digest = module.read_thread_text(context.fixtures["sections_seventy"])
    texts = [entry["text"] for entry in digest["sub_headings"]]
    assert texts == [f"Section {number}" for number in range(module.SUBS_MAX)], texts[:5]
    lines = [entry["line"] for entry in digest["sub_headings"]]
    assert lines == sorted(lines), lines
    assert digest["sub_headings_count"] == 70, digest["sub_headings_count"]


def probe_the_budget_is_shared(module, context: Context) -> None:
    """§2.4/B4: one ``AUX_CHARS`` budget across the list keys, counted as each entry is appended."""
    budget = module.Budget()
    module._cap([{"text": "x" * 100}] * 80, module.SUBS_MAX, budget)
    left = budget.left
    assert left < module.AUX_CHARS, left
    module._cap([{"id": "e" * 40}] * 200, module.UNDEC_MAX, budget)
    assert budget.left < left, (budget.left, left)


def probe_the_scan_reads_the_whole_file(module, context: Context) -> None:
    """§5 row 16: the page windows the rows returned and nothing else; the scan behind them is whole-file."""
    text = context.fixtures["paged_thread"]
    first = module.read_thread_text(text)
    assert first["row_count"] == 250 and first["messages"] == 250, (first["row_count"], first["messages"])
    assert len(first["rows"]) == module.ROWS_PER_PAGE, len(first["rows"])
    assert first["pages"] == 2, first["pages"]
    assert first["page_truncated"] is False, first["page_truncated"]
    rows = {row["id"]: row for row in first["rows"]}
    assert "m240" not in rows, sorted(rows)[-3:]
    assert rows["m0"]["later_same_words"] == ["m240"], rows["m0"]["later_same_words"]
    second = module.read_thread_text(text, page=2)
    assert [row["id"] for row in second["rows"]] == [f"m{number}" for number in range(200, 250)], second["rows"]
    later = {row["id"]: row for row in second["rows"]}
    assert later["m240"]["repeats"] == ["m0"], later["m240"]["repeats"]


def probe_the_page_tier_is_page_chars(module, context: Context) -> None:
    """§5 row 16's twin: the other tier — long rows split at PAGE_CHARS, fewer than ROWS_PER_PAGE, count sums."""
    text = context.fixtures["long_page_thread"]
    first = module.read_thread_text(text)
    assert first["row_count"] == 100, first["row_count"]
    assert len(first["rows"]) < module.ROWS_PER_PAGE, len(first["rows"])
    assert first["page_truncated"] is True, first["page_truncated"]
    assert len(json.dumps(first["rows"], separators=(",", ":"))) <= module.PAGE_CHARS, len(json.dumps(first["rows"], separators=(",", ":")))
    second = module.read_thread_text(text, page=2)
    assert first["pages"] == 2, first["pages"]
    assert len(first["rows"]) + len(second["rows"]) == first["row_count"], (
        len(first["rows"]), len(second["rows"]), first["row_count"])


def probe_a_refused_digest_records_nothing(module, context: Context) -> None:
    """§2.2/A2: a read that refuses writes nothing to the record — no hash for a body nobody received."""
    root = context.root
    record_module.set_choice(root, "thread", True)
    path = root / "docs"
    path.mkdir(parents=True, exist_ok=True)
    (path / "flat.md").write_text(context.fixtures["flat_refused"], encoding="utf-8")
    try:
        module.read_thread_source(root, "docs/flat.md")
    except Refusal as refused:
        assert "no message heading carries an id, address or date" in str(refused), str(refused)
    else:
        raise AssertionError("the flat bare-headed file was read as messages")
    assert record_module.load_record(root)["thread_sources"] == {}, "the refused read still recorded its hash"


def probe_windows_carry_no_replacement_character(module, context: Context) -> None:
    """§2.4: every window is the file's own bytes decoded strictly — U+FFFD appears in no window."""
    text = context.fixtures["wide_thread"]
    raw = text.encode("utf-8")
    first = raw.index("\U0001d51e".encode("utf-8"))
    for start, end in ((first + 1, first + 6), (first + 2, first + 3), (first, first + 3)):
        out = module.read_thread_slice(text, None, {"start": start, "end": end})
        assert "\ufffd" not in out["text"], out
        assert raw[out["start"]:out["end"]].decode("utf-8") == out["text"], out["text"]


def probe_the_tool_is_gated_on_a_begun_run(module, context: Context) -> None:
    """§2: ``read_thread_source`` is registered behind ``@_needs_run()`` like its two sibling readers."""
    tools = module.build_server(prerequisite_problems=[])._tool_manager._tools
    assert "read_thread_source" in tools, sorted(tools)[:5]
    refused = tools["read_thread_source"].fn(root=str(context.root), path="docs/thread.md")
    assert refused.get("refused") == "RunNotBegun", refused


# =====================================================================================================================
# The rows. One source: the table in a test module is ``render`` of these, and a test compares the two.
# =====================================================================================================================

PHASE_A_ROWS: list[Mutation] = [
    Mutation(
        name="content rule removed (own text is every base-depth line)",
        target="thread",
        old="    quoted = _quotation_runs(base, corpus)\n",
        new="    quoted = set()\n",
        test="test_a_quoted_parent_is_not_the_messages_own_words",
        probe=probe_reply_is_not_own_text,
        needs=("quoted_proposal_paste",),
    ),
    Mutation(
        name="clause (c) removed (the detector runs on own_text: 0 too)",
        target="thread",
        old="    if not message.own:\n        return\n",
        new="    if not message.own and False:\n        return\n",
        test="test_a_quoted_parent_is_not_the_messages_own_words",
        probe=probe_a_quoted_child_is_reported_not_refused,
        needs=("nested_quote",),
    ),
    Mutation(
        name="MIN_QUOTE_CHARS = 0",
        target="thread",
        old="MIN_QUOTE_CHARS = 40",
        new="MIN_QUOTE_CHARS = 0",
        test="test_a_quoted_parent_is_not_the_messages_own_words",
        probe=probe_a_short_repeat_stays_own_text,
        needs=("repeat_control",),
    ),
    Mutation(
        name="the date tier checked before the id tier",
        target="thread",
        old='    tier = "strong" if strong else "weak"\n',
        new='    tier = "weak" if weak else "strong"\n',
        test="test_the_strong_tier_holds_a_pasted_date_out",
        probe=probe_the_id_tier_wins_over_the_date_tier,
        needs=("pasted_date_out",),
    ),
    Mutation(
        name="the nesting test reversed",
        target="thread",
        old="        if not _nests(bare):\n",
        new="        if _nests(bare):\n",
        test="test_a_file_with_no_header_mark_gets_two_different_answers",
        probe=probe_a_bare_file_reads_nested_and_refuses_flat,
        needs=("bare_nested", "bare_flat"),
        expect=(AssertionError, Refusal),
        note="the reversal is observable as a named refusal of the nested fixture, so a raised Refusal is the bite",
    ),
    Mutation(
        name="markers not stripped before the section rules run",
        target="thread",
        old=('        stripped = strip_markers(raw.rstrip("\\r\\n"))[1]\n'
             "        found = _ATX.match(stripped)\n"),
        new='        stripped = raw.rstrip("\\r\\n")\n        found = _ATX.match(stripped)\n',
        test="test_a_blockquoted_proposal_slices_as_its_unquoted_twin",
        probe=probe_a_quoted_proposal_slices_as_its_twin,
        needs=("unquoted_twin", "quoted_twin"),
    ),
    Mutation(
        name="the row window deleted",
        target="thread",
        old="    return pages[page - 1], len(pages), truncated\n",
        new="    return [row for page_rows in pages for row in page_rows], len(pages), truncated\n",
        test="test_bound_per_field_and_per_call",
        probe=probe_the_row_window_holds,
        needs=("many_short",),
        note="this row stood in both phase tables; it is one row here, and its test is phase A's bound test",
    ),
    Mutation(
        name="REJECT_TEXT_MAX removed (the sentence reported whole)",
        target="thread",
        old='            entries.append({"text": sentence[:REJECT_TEXT_MAX], '
            '"truncated": len(sentence) > REJECT_TEXT_MAX,\n',
        new='            entries.append({"text": sentence, "truncated": False,\n',
        test="test_bound_per_field_and_per_call",
        probe=probe_a_long_rejected_sentence_is_truncated,
        needs=("long_sentence",),
        expect=(Refusal,),
    ),
    Mutation(
        name="a fixed 2,000-byte grid instead of sentence ends",
        target="thread",
        old=("        body = rest[:_code_points_at_bytes(rest, SLICE_MAX)]\n"
             "        cut, mid_sentence, mid_word = len(body), True, True\n"
             '        paragraph = body.rfind("\\n\\n")\n'
             "        ends = list(_SENTENCE_END.finditer(body))\n"
             "        if paragraph > 0:\n"
             "            cut, mid_sentence, mid_word = paragraph + 2, False, False\n"
             "        elif ends:\n"
             "            cut, mid_sentence, mid_word = ends[-1].end(), False, False\n"
             "        else:\n"
             '            word = max(body.rfind(" "), body.rfind("\\n"), body.rfind("\\t"))\n'
             "            if word > 0:\n"
             "                cut, mid_word = word + 1, False\n"),
        new="        cut, mid_sentence, mid_word = _code_points_at_bytes(rest, SLICE_MAX), True, True\n",
        test="test_slicing_never_cuts_a_sentence",
        probe=probe_slices_end_at_sentence_ends,
        needs=("sentence_paragraph",),
    ),
    Mutation(
        name="the file above the region hashed into every slice id",
        target="thread",
        old='        piece["id"] = "S-" + _slice_hash(raw, count)\n',
        new='        piece["id"] = "S-" + _slice_hash(raw + str(region_start).encode(), count)\n',
        test="test_slice_ids_are_fixed_by_content_only",
        probe=probe_a_slice_id_ignores_the_file_above_it,
        needs=("slice_ids_base", "slice_ids_above"),
        note="the reviewed formula hashed the whole file, which this call never sees: the region's start offset "
             "is the stand-in that changes exactly when the bytes above the region do",
    ),
    Mutation(
        name="the first own line cut at 120 bytes",
        target="thread",
        old=("    text = message.own[0].stripped.strip()\n"
             "    return text[:FIRST_LINE_MAX], len(text) > FIRST_LINE_MAX\n"),
        new=("    text = message.own[0].stripped.strip()\n"
             '    cut = text.encode("utf-8")[:FIRST_LINE_MAX].decode("utf-8", "ignore")\n'
             "    return cut, len(text) > FIRST_LINE_MAX\n"),
        test="test_the_first_line_bound_is_counted_in_code_points",
        probe=probe_the_first_line_bound_is_code_points,
        needs=("wide_first_line",),
    ),
    Mutation(
        name="slices made over the marker-stripped text",
        target="thread",
        old=('    payload = region.encode("utf-8")\n'
             "    pieces: list[dict] = []\n"
             "    for start, end, heading_path in _sections(region, root_path):\n"),
        new=('    region = "\\n".join(strip_markers(line)[1] for line in region.splitlines())\n'
             '    payload = region.encode("utf-8")\n'
             "    pieces: list[dict] = []\n"
             "    for start, end, heading_path in _sections(region, root_path):\n"),
        test="test_slicing_loses_no_bytes",
        probe=probe_slices_tile_the_region,
        needs=("quoted_region",),
    ),
    Mutation(
        name="the rejected row's marker offset zeroed (raw bytes compared to stripped)",
        target="thread",
        old='        prefix = _byte_length(line.raw.rstrip("\\r\\n")) - _byte_length(stripped)\n',
        new="        prefix = 0\n",
        test="test_quoted_rows_are_verbatim_against_stripped_bytes",
        probe=probe_a_rejected_range_is_the_stripped_sentence,
        needs=("marked_posting",),
    ),
    Mutation(
        name="message_id_collisions reported as a hardcoded zero",
        target="thread",
        old='                "message_id_collisions": sum(1 for message in messages if message.disambiguated),\n',
        new='                "message_id_collisions": 0,\n',
        test="test_message_id_collisions_counts_the_ids_the_rule_disambiguated",
        probe=probe_message_id_collisions_are_counted,
        needs=("duplicate_ids", "stepped_ids", "unique_ids"),
    ),
    Mutation(
        name="the region's slice index returned uncapped",
        target="thread",
        old="    sliced = _cap(pieces, SLICES_MAX, budget)\n",
        new='    sliced = {"entries": pieces, "count": len(pieces), "omitted": 0}\n',
        test="test_the_slices_list_is_bounded_with_its_true_count",
        probe=probe_a_large_proposal_returns_a_bounded_index,
        needs=("huge_proposal",),
        expect=(Refusal,),
    ),
]

PHASE_B_ROWS: list[Mutation] = [
    Mutation(
        name="the lock moved to cover only _save",
        target="record",
        old=("    with _locked(root):\n"
             "        rec = load_record(root)\n"
             "        edit(rec)\n"
             "        _save(root, rec)\n"
             "        return rec\n"),
        new=("    rec = load_record(root)\n"
             "    edit(rec)\n"
             "    with _locked(root):\n"
             "        _save(root, rec)\n"
             "    return rec\n"),
        test="test_every_writer_loads_inside_its_lock",
        probe=probe_every_writer_loads_inside_the_lock,
    ),
    Mutation(
        name="the lock dropped entirely",
        target="record",
        old=("    with _locked(root):\n"
             "        rec = load_record(root)\n"
             "        edit(rec)\n"
             "        _save(root, rec)\n"
             "        return rec\n"),
        new=("    rec = load_record(root)\n"
             "    edit(rec)\n"
             "    _save(root, rec)\n"
             "    return rec\n"),
        test="test_every_writer_loads_inside_its_lock",
        probe=probe_every_writer_loads_inside_the_lock,
    ),
    Mutation(
        name="set_choice left in its unlocked shape",
        target="record",
        old="    return _seam(root, edit)\n",
        new="    rec = load_record(root)\n    edit(rec)\n    _save(root, rec)\n    return rec\n",
        test="test_every_writer_loads_inside_its_lock",
        probe=probe_every_writer_loads_inside_the_lock,
    ),
    Mutation(
        name="the lock file unlinked in the finally",
        target="record",
        old=("    finally:\n"
             "        fcntl.flock(fd, fcntl.LOCK_UN)\n"
             "        os.close(fd)\n"),
        new=("    finally:\n"
             "        fcntl.flock(fd, fcntl.LOCK_UN)\n"
             "        os.close(fd)\n"
             '        os.unlink(f"{path}.lock")\n'),
        test="test_the_four_writers_share_one_lock_file_and_leave_it_in_place",
        probe=probe_the_lock_file_is_left_in_place,
        note="the probe asserts the file is still there rather than an inode number: a filesystem may reuse the "
             "inode of a file deleted and recreated at once, which would make the inode assert flaky",
    ),
    Mutation(
        name="an unguarded write where fcntl is absent",
        target="record",
        old=('    if fcntl is None:\n'
             '        raise RecordLockRefused("the integrations record needs an exclusive lock and fcntl is not '
             'available: "\n'
             '                                 "refusing to write it unguarded (POSIX only)")\n'),
        new="    if fcntl is None:\n        yield\n        return\n",
        test="test_the_lock_is_refused_where_fcntl_is_absent",
        probe=probe_an_absent_fcntl_refuses,
    ),
    Mutation(
        name="the temp file written to the final path directly",
        target="record",
        old=("        tmp.write_text(yaml.safe_dump(rec, sort_keys=True))\n"
             "        os.replace(tmp, path)\n"),
        new=("        path.write_text(yaml.safe_dump(rec, sort_keys=True))\n"),
        test="test_the_atomic_replace_never_exposes_a_half_written_record",
        probe=probe_the_record_is_published_by_a_same_directory_replace,
        note="the probe records the process-wide os.replace and restores it in a finally, because the module's os "
             "is the interpreter's",
    ),
    Mutation(
        name="changed: read after the write rather than before",
        target="record",
        old=("            before = rec[key].get(rel)\n"
             "            found[rel] = None if before is None else before != digest\n"
             "            rec[key][rel] = digest\n"),
        new=("            rec[key][rel] = digest\n"
             "            before = rec[key].get(rel)\n"
             "            found[rel] = None if before is None else before != digest\n"),
        test="test_changed_runs_null_false_false_and_the_body_holds_still",
        probe=probe_changed_is_read_before_the_write,
    ),
    Mutation(
        name="the record keyed by hash rather than by relative path",
        target="record",
        old="            before = rec[key].get(rel)\n",
        new="            before = rel if digest in rec[key].values() else rec[key].get(rel)\n",
        test="test_changed_runs_null_false_false_and_the_body_holds_still",
        probe=probe_a_moved_file_is_not_known,
    ),
    Mutation(
        name="the whole response (not the body) compared between calls 1 and 2",
        target="thread",
        old="",
        new="",
        test="test_changed_runs_null_false_false_and_the_body_holds_still",
        probe=probe_the_whole_response_differs_between_two_calls,
        needs=("thread_text",),
        kind="weakening",
    ),
    Mutation(
        name="a raw byte offset as the window's start",
        target="thread",
        old=('    start = _lead(start, raw)                    '
             "# a window never begins inside a character ...\n"
             "    end = _lead(end, raw)                        "
             "# ... and the character it ends inside comes with it\n"),
        new="    end = _lead(end, raw)\n",
        test="test_the_range_read_pieces_the_file_on_code_point_boundaries",
        probe=probe_a_window_starts_on_a_code_point,
        needs=("wide_thread",),
        expect=(UnicodeDecodeError,),
    ),
    Mutation(
        name="both range boundaries clamped",
        target="thread",
        old=('    if start > length:\n'
             '        raise Refusal(f"range: outside the file ({start}..{end} of {length} bytes)")\n'),
        new="    start = min(start, length)\n",
        test="test_one_range_boundary_refuses_and_the_other_clamps",
        probe=probe_a_window_past_the_end_is_refused,
        needs=("thread_text",),
    ),
    Mutation(
        name="both range boundaries refused",
        target="thread",
        old="    clamped = end > length\n    end = min(end, length)\n",
        new=('    if end > length:\n'
             '        raise Refusal(f"range: outside the file ({start}..{end} of {length} bytes)")\n'
             "    clamped = False\n"),
        test="test_one_range_boundary_refuses_and_the_other_clamps",
        probe=probe_a_window_past_the_end_clamps,
        needs=("thread_text",),
        expect=(Refusal,),
    ),
    Mutation(
        name="the thread file decoded with errors='replace'",
        target="thread",
        old='        return raw.decode("utf-8")\n',
        new='        return raw.decode("utf-8", "replace")\n',
        test="test_a_non_utf8_thread_is_refused_by_name",
        probe=probe_a_thread_that_is_not_utf8_is_refused,
    ),
    Mutation(
        name="reading before the person's choice",
        target="thread",
        old='    if not chosen(root, "thread"):\n        raise ThreadRefused(THREAD_OFFER)\n',
        new='    if not chosen(root, "thread") and False:\n        raise ThreadRefused(THREAD_OFFER)\n',
        test="test_thread_reading_is_an_opt_in_name_with_an_offer",
        probe=probe_reading_needs_the_persons_choice,
        needs=("thread_text",),
    ),
    Mutation(
        name="thread left out of record.KNOWN",
        target="record",
        old='KNOWN = ("sdd", "petra", "egm", "fresh-readers", "thread", "lean")',
        new='KNOWN = ("sdd", "petra", "egm", "fresh-readers", "lean")',
        test="test_thread_reading_is_an_opt_in_name_with_an_offer",
        probe=probe_the_choice_is_a_known_integration,
        expect=(Refusal,),
    ),
    Mutation(
        name="quoted text scanned as own text",
        target="thread",
        old=("    flat: list[str] = []\n"
             "    for line in message.own:\n"
             "        flat.extend(tokens(line.stripped))\n"
             "    return flat\n"),
        new=("    flat: list[str] = []\n"
             "    for line in message.lines:\n"
             "        flat.extend(tokens(line.stripped))\n"
             "    return flat\n"),
        test="test_repeats_and_later_same_words_are_containment_over_own_text",
        probe=probe_a_quotation_is_not_the_quoters_words,
        needs=("quoted_summary",),
    ),
    Mutation(
        name="the 8-token run compared as a set rather than a consecutive run",
        target="thread",
        old=("        runs.append({tuple(flat[at:at + RUN_TOKENS]) for at in "
             "range(len(flat) - RUN_TOKENS + 1)})\n"),
        new="        runs.append({frozenset(flat)})\n",
        test="test_repeats_and_later_same_words_are_containment_over_own_text",
        probe=probe_a_run_is_a_consecutive_run,
        needs=("agreed_twin",),
    ),
    Mutation(
        name="the ranking's true counts dropped",
        target="thread",
        old=('           "repeats": repeats[:IDS_MAX], "repeats_count": len(repeats),\n'
             '           "later_same_words": later[:IDS_MAX], "later_same_words_count": len(later),\n'),
        new=('           "repeats": repeats[:IDS_MAX], "repeats_count": len(repeats[:IDS_MAX]),\n'
             '           "later_same_words": later[:IDS_MAX], "later_same_words_count": len(later[:IDS_MAX]),\n'),
        test="test_the_ranking_is_capped_with_its_true_count",
        probe=probe_the_ranking_keeps_its_true_counts,
        needs=("shared_filler",),
    ),
    Mutation(
        name="the capped lists sorted by text rather than file position",
        target="thread",
        old='    return {"entries": kept, "count": len(entries), "omitted": len(entries) - len(kept)}\n',
        new=('    return {"entries": sorted(kept, key=lambda entry: str(entry)), "count": len(entries), '
             '"omitted": len(entries) - len(kept)}\n'),
        test="test_the_capped_lists_keep_file_order_and_omitted_keeps_offer_order",
        probe=probe_the_capped_lists_keep_file_order,
        needs=("sections_seventy",),
    ),
    Mutation(
        name="a per-list AUX_CHARS budget instead of one shared budget",
        target="thread",
        old="    budget = Budget() if budget is None else budget\n",
        new="    budget = Budget()\n",
        test="test_the_capped_lists_keep_file_order_and_omitted_keeps_offer_order",
        probe=probe_the_budget_is_shared,
    ),
    Mutation(
        name="the tool registered without _needs_run",
        target="server",
        old=("    @server.tool()\n"
             "    @_needs_run()\n"
             "    def read_thread_source(root: str, path: str, proposal: str | None = None,\n"),
        new=("    @server.tool()\n"
             "    def read_thread_source(root: str, path: str, proposal: str | None = None,\n"),
        test="test_the_tool_is_registered_and_gated_on_a_begun_run",
        probe=probe_the_tool_is_gated_on_a_begun_run,
    ),
    Mutation(
        name="the scan reads only the page, not the file",
        target="thread",
        old=("    ranking = repeat_ranking(messages)\n"
             "    rows = [row_of(message, by_message, ranking) for message in messages "
             "if not message.undecidable]\n"
             "    page_rows, pages, page_truncated = _paginate(rows, page)\n"),
        new=("    rows = [row_of(message, by_message) for message in messages if not message.undecidable]\n"
             "    page_rows, pages, page_truncated = _paginate(rows, page)\n"
             "    on_page = {row['id'] for row in page_rows}\n"
             "    ranking = repeat_ranking([message for message in messages if message.ident in on_page])\n"
             "    rows = [row_of(message, by_message, ranking) for message in messages "
             "if not message.undecidable]\n"),
        test="test_the_scan_reads_the_whole_file_and_the_page_only_windows_the_rows",
        probe=probe_the_scan_reads_the_whole_file,
        needs=("paged_thread",),
    ),
    Mutation(
        name="the page tier assumed to be the row count alone",
        target="thread",
        old="        if pages[-1] and (len(pages[-1]) >= ROWS_PER_PAGE or used + size > PAGE_CHARS):\n",
        new="        if pages[-1] and len(pages[-1]) >= ROWS_PER_PAGE:\n",
        test="test_the_scan_reads_the_whole_file_and_the_page_only_windows_the_rows",
        probe=probe_the_page_tier_is_page_chars,
        needs=("long_page_thread",),
        expect=(Refusal,),
    ),
    Mutation(
        name="the hash written before the digest is built",
        target="thread",
        old=("    rel, _raw, text = read_thread_bytes(root, path)\n"
             "    if slice is not None:\n"),
        new=("    rel, _raw, text = read_thread_bytes(root, path)\n"
             "    note_thread_sources(root, {rel: sha_text(text)})\n"
             "    if slice is not None:\n"),
        note="the reviewed shape exactly: the record write sat between the file read and the body build",
        test="test_a_refused_digest_writes_nothing_to_the_record",
        probe=probe_a_refused_digest_records_nothing,
        needs=("flat_refused",),
    ),
    Mutation(
        name="each range window decoded with errors='replace', boundaries still enforced",
        target="thread",
        old='       "text": raw[start:window_end].decode("utf-8", "strict"), "truncated": truncated,\n',
        new='       "text": raw[start:window_end].decode("utf-8", "replace"), "truncated": truncated,\n',
        test="test_the_range_read_pieces_the_file_on_code_point_boundaries",
        probe=probe_windows_carry_no_replacement_character,
        needs=("wide_thread",),
        kind="inert",
        note="the page's fourth revision withdrew this row's claim: with the boundaries enforced no undecodable "
             "byte reaches a window, so the decode mode cannot be observed. Measured, not asserted",
    ),
]


def all_rows() -> list[Mutation]:
    """Every row, phase A then phase B."""
    return [*PHASE_A_ROWS, *PHASE_B_ROWS]

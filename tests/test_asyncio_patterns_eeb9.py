"""A thread lock or a thread-local flag held across a suspension point of a coroutine.

Every task of an event loop runs on the loop's one OS thread. A coroutine (or ``__await__`` generator) that holds a
``threading`` lock across ``await`` / ``yield from`` lets another task run, and that task blocks the thread on the
same lock: the loop deadlocks (a logger's ``complete`` awaiting its handlers under its lock, say). A
``threading.local()`` flag set across the suspension is seen set by every other task (a re-entry guard then drops a
message). The fixture is ``tests/fixtures/patterns/basic/pat/asyncwait.py``: every ``bad_*`` function
(and ``Completer.__await__``) is a positive, every ``good_*`` function a negative control.
"""
from __future__ import annotations

import shutil
import sys
import types
from pathlib import Path

import pytest

import deixon_engine.index.patterns as patterns_mod
from deixon_engine.catalogue import for_signal
from deixon_engine.index.patterns import KINDS, PROPERTY, bug_patterns
from deixon_engine.index.python import build_index

FIX = Path(__file__).resolve().parent / "fixtures" / "patterns" / "basic"
MOD = FIX / "pat" / "asyncwait.py"
SRC = Path(patterns_mod.__file__)
NEW = ("sync-lock-across-await", "thread-local-across-await")
LOCK, LOCAL = "pat.asyncwait.Sink._lock", "pat.asyncwait.Sink._busy"

EXPECTED = {
    ("sync-lock-across-await", "pat.asyncwait.Sink.bad_flush"),          # with lock: await
    ("sync-lock-across-await", "pat.asyncwait.Sink.bad_complete"),       # with <@contextmanager taking the lock>: await
    ("sync-lock-across-await", "pat.asyncwait.Sink.bad_acquire"),        # acquire(); await; release()
    ("sync-lock-across-await", "pat.asyncwait.Completer.__await__"),     # with lock: yield from
    ("sync-lock-across-await", "pat.asyncwait.bad_untyped"),             # untyped receiver, unique attribute name
    ("thread-local-across-await", "pat.asyncwait.Sink.bad_complete"),    # the helper sets/resets a threading.local
    ("thread-local-across-await", "pat.asyncwait.Sink.bad_mark"),        # set; await; reset
}


def mine(found) -> set[tuple[str, str]]:
    return {(p.kind, p.function) for p in found if p.file == "pat/asyncwait.py"}


def failures(found) -> list[str]:
    got = mine(found)
    return [f"missing {x}" for x in sorted(EXPECTED - got)] + [f"extra {x}" for x in sorted(got - EXPECTED)]


def line_of(needle: str) -> int:
    return next(i for i, l in enumerate(MOD.read_text().splitlines(), 1) if needle in l)


@pytest.fixture(scope="module")
def index():
    return build_index(FIX)


@pytest.fixture(scope="module")
def found(index):
    return bug_patterns(index)


def one(found, kind, function):
    hits = [p for p in found if p.kind == kind and p.function == function]
    assert len(hits) == 1, hits
    return hits[0]


# ----------------------------------------------------------------------------- the rules

def test_registered():
    for k in NEW:
        assert k in KINDS
    assert PROPERTY["sync-lock-across-await"] == "deadlock freedom"
    assert PROPERTY["thread-local-across-await"] == "mutual exclusion"
    assert for_signal("pattern:sync-lock-across-await") == ["deadlock"]
    assert for_signal("pattern:thread-local-across-await") == ["mutual-exclusion"]


def test_exactly_the_positives(found):
    assert failures(found) == []


def test_with_lock_across_await(found):
    p = one(found, "sync-lock-across-await", "pat.asyncwait.Sink.bad_flush")
    assert (p.line, p.state, p.property) == (line_of("    async def bad_flush") + 1, LOCK, "deadlock freedom")
    assert f"across `await` at line {p.line + 1}" in p.evidence
    assert "made by make_lock(), which returns a lock that is made by threading.Lock()" in p.evidence
    # the lock's other takers, for the proposer: the sync writer behind the helper and the __await__
    assert {"pat.asyncwait.Sink.write", "pat.asyncwait.Sink._guard", "pat.asyncwait.Completer.__await__"} \
        <= set(p.functions)
    assert "pat.asyncwait.Sink.bad_flush" not in p.functions
    # and the project code it awaits while holding the lock
    assert "pat.asyncwait.Sink._drain" in p.functions and "it waits on pat.asyncwait.Sink._drain" in p.evidence


def test_lock_across_yield_from_in_await(found):
    p = one(found, "sync-lock-across-await", "pat.asyncwait.Completer.__await__")
    assert p.state == LOCK and "is an __await__ method" in p.evidence and "across `yield from`" in p.evidence


def test_contextmanager_helper_holding_a_thread_lock(found):
    p = one(found, "sync-lock-across-await", "pat.asyncwait.Sink.bad_complete")
    assert p.state == LOCK and p.line == line_of("    async def bad_complete") + 1
    assert "pat.asyncwait.Sink._guard holds pat.asyncwait.Sink._lock across its yield" in p.evidence


def test_acquire_then_await_then_release(found):
    p = one(found, "sync-lock-across-await", "pat.asyncwait.Sink.bad_acquire")
    assert p.state == LOCK and "self._lock.acquire()" in p.evidence


def test_untyped_receiver_says_it_was_matched_by_name(found):
    p = one(found, "sync-lock-across-await", "pat.asyncwait.bad_untyped")
    assert p.state == "pat.asyncwait.Core.core_lock" and "matched by its name" in p.evidence


def test_thread_local_flag_across_await(found):
    p = one(found, "thread-local-across-await", "pat.asyncwait.Sink.bad_mark")
    assert (p.state, p.property) == (LOCAL, "mutual exclusion")
    assert "flag pat.asyncwait.Sink._busy.flag" in p.evidence and "sets it at line" in p.evidence
    q = one(found, "thread-local-across-await", "pat.asyncwait.Sink.bad_complete")
    assert q.state == LOCAL and "pat.asyncwait.Sink._guard sets it at line" in q.evidence
    assert {"pat.asyncwait.Sink._guard", "pat.asyncwait.Sink.write"} <= set(q.functions)


@pytest.mark.parametrize("fn", ["good_async_lock", "good_async_acquire", "good_released", "good_released_acquire",
                                "good_flag_before", "good_contextvar", "good_sync_generator", "good_plain",
                                "write", "_guard"])
def test_negative_controls_are_quiet(found, fn):
    """asyncio.Lock (async with, or awaited acquire); a lock released before the await; a flag reset before it;
    a ContextVar; a plain generator or function holding the lock; the @contextmanager itself."""
    assert not [p for p in found if p.kind in NEW and p.function == f"pat.asyncwait.Sink.{fn}"]


# ----------------------------------------------------------------------------- the proposer

def test_the_proposer_puts_it_in_the_pattern_track(tmp_path):
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.survey.slices import propose_slices
    (tmp_path / "pat").mkdir()
    (tmp_path / "pat" / "__init__.py").write_text("")
    shutil.copy(MOD, tmp_path / "pat" / "asyncwait.py")
    idx = build_index(tmp_path)
    res = propose_slices(idx, root=tmp_path, history_root=None, facts=concurrency_facts(idx))
    sync = [p for p in res if any(s.kind == "pattern" and "sync-lock-across-await" in s.source for s in p.signals)]
    assert sync and all(p.track == "pattern" for p in sync)
    p = next(p for p in sync if LOCK in p.state)
    assert "deadlock freedom" in p.properties and "deadlock" in p.meta_patterns
    # the pattern's other takers are in the slice, not only the function that awaits
    assert {"pat.asyncwait.Sink.bad_flush", "pat.asyncwait.Sink.write", "pat.asyncwait.Completer.__await__"} \
        <= set(p.functions)
    local = [p for p in res if any("thread-local-across-await" in s.source for s in p.signals)]
    assert local and local[0].track == "pattern" and "mutual-exclusion" in local[0].meta_patterns


# ----------------------------------------------------------------------------- mutation checks

MUTANTS = {
    "sync rule off": ("+ d.sync_locks_across_await()", "+ []"),
    "thread-local rule off": ("+ d.thread_locals_across_await()", "+ []"),
    # any library's Lock counts as a thread lock: the awaited asyncio acquire is reported
    "asyncio counted": ("if en and root in _THREAD_LIBS and", "if en and"),
    # a release before the await is ignored: good_released_acquire is reported
    "release ignored": ("min(after) if after else _end(fn.node)", "_end(fn.node)"),
    # every generator suspends on a loop: the plain generator holding the lock is reported
    "plain generator": ('if fn.is_gen and fn.node.name == "__await__":', "if fn.is_gen:"),
    # @contextmanager helpers not followed: bad_complete's lock is missed
    "helper not followed": ("                if depth < 2:\n", "                if False:\n"),
    # a flag stored twice before the await counts as set across it
    "store order ignored": ("after = [s for s in stores if s[0] > pos", "after = [s for s in stores if s[0] != pos"),
}


def load_mutant(source: str):
    name = "deixon_engine.index._patterns_r9_mutant"
    mod = types.ModuleType(name)
    mod.__package__ = "deixon_engine.index"
    sys.modules[name] = mod
    try:
        exec(compile(source, str(SRC) + " (mutant)", "exec"), mod.__dict__)
    finally:
        sys.modules.pop(name, None)
    return mod


@pytest.mark.parametrize("label", sorted(MUTANTS))
def test_mutant_is_caught(label, index):
    old, new = MUTANTS[label]
    source = SRC.read_text()
    assert source.count(old) == 1, f"mutation site for {label!r} not found exactly once"
    assert failures(load_mutant(source.replace(old, new)).bug_patterns(index)), f"mutant {label!r} survived"


def test_unmutated_copy_passes(index):
    assert failures(load_mutant(SRC.read_text()).bug_patterns(index)) == []

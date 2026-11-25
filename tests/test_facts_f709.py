"""Static-fact defects: locks taken through context managers, and ``@overload`` stubs.

1. A lock taken through a ``@contextmanager`` helper (a connection's ``send_context`` doing
``with self.protocol_mutex: ... yield``; a handler's ``_protected_lock``) is held by the caller for its
``with`` body. The facts record it as an acquisition at the caller's ``with`` line (``via`` the helper), so the
locksets, the race candidates, the proposer and the skeleton see it. A helper that yields without the lock on some
path gives nothing (the refuting control); a helper using a helper is followed; ``@asynccontextmanager`` for
``async with``; a lock passed to the helper is the caller's argument.

2. ``@overload`` stubs are not definitions. ``within`` resolution, ``function_at``, call targets and the code
index's symbols name the implementation (the last def without ``@overload``); a block of stubs with no
implementation (a ``Protocol`` class) stays as before.

Every fixture is a small synthetic package written to a temporary directory; nothing is imported or run.
"""

import textwrap

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices
from deixon_engine.trace.points import PointError, resolve_point

CM = '''
import asyncio
import contextlib
import threading
from contextlib import asynccontextmanager, contextmanager


@contextmanager
def locked(lock):
    with lock:
        yield


class Conn:
    def __init__(self):
        self.mutex = threading.Lock()
        self.rlock = threading.Lock()
        self.state = 0
        self.other = 0
        self.acq = 0
        self.nested = 0
        self.passed = 0

    def start(self):
        threading.Thread(target=self._reader).start()

    @contextlib.contextmanager
    def send_context(self):
        with self.mutex:
            yield

    @contextmanager
    def acq_context(self):
        self.rlock.acquire()
        try:
            yield
        finally:
            self.rlock.release()

    @contextmanager
    def branchy(self, fast):
        if fast:
            yield
            return
        with self.mutex:
            yield

    @contextmanager
    def outer_context(self):
        with self.send_context():
            yield

    def send(self):
        with self.send_context():
            self.state += 1  # CM-SEND

    def send_acq(self):
        with self.acq_context():
            self.acq += 1  # CM-ACQ

    def send_branchy(self, fast):
        with self.branchy(fast):
            self.other += 1  # CM-BRANCHY

    def send_nested(self):
        with self.outer_context():
            self.nested += 1  # CM-NESTED

    def send_passed(self):
        with locked(self.mutex):
            self.passed += 1  # CM-PASSED

    def _reader(self):
        while True:
            with self.mutex:
                self.state += 1
                self.other += 1
                self.nested += 1
                self.passed += 1
            with self.rlock:
                self.acq += 1


class AConn:
    def __init__(self):
        self.alock = asyncio.Lock()
        self.n = 0

    @asynccontextmanager
    async def guard(self):
        async with self.alock:
            yield

    async def bump(self):
        async with self.guard():
            self.n += 1  # CM-ASYNC
'''

OVL = '''
import threading
import typing
from typing import overload


class Asm:
    def __init__(self):
        self.mutex = threading.Lock()
        self.n = 0

    @overload
    def get(self, x: int) -> int: ...

    @typing.overload
    def get(self, x: str) -> str: ...

    def get(self, x):  # OVL-IMPL
        with self.mutex:
            self.n += 1  # OVL-BODY
        return x

    def use(self):
        return self.get(1)  # OVL-CALL


class Proto(typing.Protocol):
    @overload
    def f(self, x: int) -> int: ...

    @overload
    def f(self, x: str) -> str: ...
'''


def line_of(text: str, tag: str) -> int:
    return next(i for i, l in enumerate(textwrap.dedent(text).splitlines(), 1) if tag in l)


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("ctxlocks")
    pkg = root / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "cm.py").write_text(textwrap.dedent(CM))
    (pkg / "ovl.py").write_text(textwrap.dedent(OVL))
    return root


@pytest.fixture(scope="module")
def index(root):
    return build_index(root)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def cand(facts, state):
    return next((c for c in facts.candidates if c.state == state), None)


MUTEX, RLOCK = "pkg.cm.Conn.mutex", "pkg.cm.Conn.rlock"


# ----------------------------------------------------------------------------- @contextmanager locks

@pytest.mark.parametrize("func,tag,lock", [
    ("send", "CM-SEND", MUTEX),            # with L: yield
    ("send_acq", "CM-ACQ", RLOCK),         # L.acquire(); try: yield finally: L.release()
    ("send_nested", "CM-NESTED", MUTEX),   # a helper using a helper
    ("send_passed", "CM-PASSED", MUTEX),   # the lock is the helper's parameter
])
def test_a_contextmanager_lock_is_held_in_the_callers_with_body(facts, func, tag, lock):
    q, line = f"pkg.cm.Conn.{func}", line_of(CM, tag)
    assert lock in facts.locks_at(q, line)
    acq = [a for a in facts.functions[q]["acquires"] if a["lock"] == lock]
    assert [a["line"] for a in acq] == [line - 1] and acq[0].get("via")


def test_a_helper_that_yields_without_the_lock_on_one_branch_gives_nothing(facts):
    q, line = "pkg.cm.Conn.send_branchy", line_of(CM, "CM-BRANCHY")
    assert facts.locks_at(q, line) == frozenset()
    assert facts.functions[q]["acquires"] == []


def test_asynccontextmanager_lock_is_held_in_the_async_with_body(facts):
    q, line = "pkg.cm.AConn.bump", line_of(CM, "CM-ASYNC")
    assert "pkg.cm.AConn.alock" in facts.locks_at(q, line)


@pytest.mark.parametrize("state", ["pkg.cm.Conn.state", "pkg.cm.Conn.acq", "pkg.cm.Conn.nested",
                                   "pkg.cm.Conn.passed"])
def test_no_race_candidate_on_state_touched_only_inside_such_with_bodies(facts, state):
    assert cand(facts, state) is None


def test_the_branchy_helpers_state_stays_a_candidate_with_no_lock_in_common(facts):
    c = cand(facts, "pkg.cm.Conn.other")
    assert c is not None and c.common_lockset == []


def test_the_proposer_no_longer_proposes_the_guarded_state(index, root, facts):
    props = propose_slices(index, root=root, history_root=None, facts=facts)
    racing = {s for p in props if "no lock in common" in p.why for s in p.state}
    assert "pkg.cm.Conn.other" in racing                      # the control is still proposed
    assert not racing & {"pkg.cm.Conn.state", "pkg.cm.Conn.acq", "pkg.cm.Conn.nested", "pkg.cm.Conn.passed"}


# ----------------------------------------------------------------------------- @overload stubs

def test_within_resolves_to_the_implementation(root):
    assert resolve_point(root, "pkg/ovl.py", "self.n += 1", within="Asm.get") == line_of(OVL, "OVL-BODY")
    assert resolve_point(root, "pkg/ovl.py", "self.n += 1", within="pkg.ovl.Asm.get") == line_of(OVL, "OVL-BODY")


def test_function_at_a_line_of_the_implementation(facts):
    assert facts.function_at("pkg/ovl.py", line_of(OVL, "OVL-BODY")) == "pkg.ovl.Asm.get"
    assert facts.functions["pkg.ovl.Asm.get"]["line"] == line_of(OVL, "OVL-IMPL")
    assert "pkg.ovl.Asm.mutex" in facts.locks_at("pkg.ovl.Asm.get", line_of(OVL, "OVL-BODY"))


def test_a_call_targets_the_implementation(facts):
    calls = [c for c in facts.functions["pkg.ovl.Asm.use"]["calls"] if c["line"] == line_of(OVL, "OVL-CALL")]
    assert any("pkg.ovl.Asm.get" in c["targets"] for c in calls)
    assert not any(q.startswith("pkg.ovl.Asm.get#") for q in facts.functions)


def test_the_code_index_symbol_is_the_implementation(index):
    assert index.symbols["pkg.ovl.Asm.get"].start == line_of(OVL, "OVL-IMPL")


def test_stubs_without_an_implementation_stay_as_before(index, facts, root):
    assert "pkg.ovl.Proto.f" in index.symbols
    assert "pkg.ovl.Proto.f" in facts.functions
    with pytest.raises(PointError, match="2 definitions"):
        resolve_point(root, "pkg/ovl.py", "def f", within="Proto.f")

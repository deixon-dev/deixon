"""Happens-before at ``Thread.start`` and at ``join``. A write before a thread's every
start, or after its join, is not paired with that thread's accesses; look-alikes that are not ordered still are."""
import ast
from pathlib import Path

import pytest

from deixon_engine.index.concurrency import _precedes, _stmt_path, _strict_join, concurrency_facts
from deixon_engine.index.python import build_index

FIX = Path(__file__).parent / "fixtures" / "concurrency" / "start_join"


@pytest.fixture(scope="module")
def thread_writes():
    """state -> the functions whose writes pair with an access in a thread context."""
    out = {}
    for c in concurrency_facts(build_index(str(FIX))).candidates:
        for a, b in c.pairs:
            if "thread:" in a.context + b.context:
                out.setdefault(c.state, set()).update(x.function.rsplit(".", 1)[-1] for x in (a, b) if x.rw == "write")
    return out


@pytest.mark.parametrize("cls", ["BoundStart", "Chained", "RetryLoop", "JoinedAfter", "LocalJoin"])
def test_ordered_writes_are_not_paired_with_the_thread(thread_writes, cls):
    assert f"hb.threads.{cls}.x" not in thread_writes


@pytest.mark.parametrize("cls, writer", [("AfterStart", "open"), ("OtherBranch", "open"), ("RetryNoJoin", "connect"),
                                         ("JoinTimeout", "close"), ("JoinInStartFn", "open"), ("TwoStarters", "first"),
                                         ("CalleeWrite", "_set")])
def test_unordered_look_alikes_still_pair(thread_writes, cls, writer):
    assert writer in thread_writes.get(f"hb.threads.{cls}.x", set())


def test_the_join_write_alone_goes_when_the_join_has_no_timeout(thread_writes):
    # JoinTimeout's start-side write is ordered (rule S); only close()'s write, after join(1.0), still pairs
    assert thread_writes["hb.threads.JoinTimeout.x"] == {"close"}


def _paths(src: str, a_line: int, c_line: int):
    body = ast.parse(src).body[0].body
    find = lambda line: next(n for n in ast.walk(ast.Module(body=body, type_ignores=[]))
                             if isinstance(n, ast.Call) and n.lineno == line)
    sp = lambda n: (n.lineno, n.col_offset, n.end_lineno, n.end_col_offset)
    return _stmt_path(body, sp(find(a_line))), _stmt_path(body, sp(find(c_line)))


def test_program_order_and_common_loops():
    src = "def f():\n    a()\n    if p:\n        b()\n    else:\n        c()\n    while q:\n        d()\n        e()\n"
    assert _precedes(*_paths(src, 2, 6)) == (True, [])          # an earlier sibling
    assert _precedes(*_paths(src, 4, 6))[0] is False           # if-body against else: not ordered
    assert _precedes(*_paths(src, 6, 2))[0] is False           # later
    before, common = _precedes(*_paths(src, 8, 9))
    assert before and len(common) == 1                         # both in one loop's body


def test_strict_join_shapes():
    key = ("attr", "t", "self")
    ok = ["self.t.join()", "if self.t is not None:\n    self.t.join()", "if self.t:\n    self.t.join()"]
    bad = ["self.t.join(1.0)", "self.t.join(timeout=2)", "if self.t is not None:\n    self.t.join()\nelse:\n    pass",
           "if ready:\n    self.t.join()", "self.u.join()"]
    assert all(_strict_join(ast.parse(s).body[0], key) for s in ok)
    assert not any(_strict_join(ast.parse(s).body[0], key) for s in bad)
    assert _strict_join(ast.parse("self.t.join(timeout=None)").body[0], key)

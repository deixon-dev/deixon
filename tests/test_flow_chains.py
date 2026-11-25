"""Flows through calls nested more than one deep."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from deixon_engine.queries import JavaQueries, Site

ROOT = Path(__file__).parent / "fixtures" / "java" / "chainflow"
FILE = "src/main/java/cf/Box.java"
LINES = (ROOT / FILE).read_text().splitlines()


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _line(fn: str, frag: str) -> int:
    start = next(i for i, t in enumerate(LINES, 1) if f" {fn}(" in t and "{" in t)
    return next(i for i, t in enumerate(LINES[start:], start + 1) if frag in t)


@pytest.mark.parametrize("caller, answer", [
    ("bump", "yes"),            # bump -> outer(v + 1) -> inner(p) -> this.x = q
    ("bump3", "yes"),           # bump3 -> mid3 -> outer -> inner: three calls
    ("bump4", "unknown"),       # four calls: past the depth
    ("bumpConst", "unknown"),   # the middle passes a constant
    ("bumpTwice", "unknown"),   # the middle calls inner twice
    ("bumpRedef", "unknown"),   # the middle redefines p before the call
    ("bumpBoth", "unknown"),    # two chains, through left and right
])
def test_a_read_carried_down_a_chain_of_calls(q, caller, answer):
    got = q.flows(Site(f"cf.Box.{caller}", FILE, _line(caller, "int v = this.x;")),
                  Site("cf.Box.inner", FILE, _line("inner", "this.x = q;")))
    assert got.answer == answer, got
    if answer == "yes":
        assert got.via[-1] == "q"


@pytest.mark.parametrize("caller, answer", [
    ("rbump", "yes"),           # read(): int w = readInner(); return w;
    ("rbumpDirect", "yes"),     # readDirect(): return readInner();
    ("rbumpConst", "unknown"),  # readConstInner returns a constant
])
def test_a_read_carried_back_up_a_chain_of_returns(q, caller, answer):
    f = f"cf.Box.{caller}"
    got = q.flows(Site(f, FILE, _line(caller, "int v = ")), Site(f, FILE, _line(caller, "this.x = v + 1;")))
    assert got.answer == answer, got


def test_the_returners_of_the_chain(q):
    assert [q._returner(f"cf.Box.{f}") for f in ("readInner", "read", "readDirect", "readConstInner", "readConst")] \
        == ["x", "x", "x", None, None]


def test_the_python_twins(tmp_path):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    src = textwrap.dedent('''
        class Box:
            def __init__(self):
                self.x = 0
                self.y = 0

            def inner(self, q):
                self.y = 0
                self.x = q

            def outer(self, p):
                self.inner(p)

            def outer_const(self, p):
                self.inner(0)

            def bump(self):
                v = self.x
                self.outer(v + 1)

            def bump_const(self):
                v = self.x
                self.outer_const(v)

            def read_inner(self):
                self.y = 0
                v = self.x
                return v

            def read(self):
                w = self.read_inner()
                return w

            def rbump(self):
                v = self.read()
                self.x = v + 1
    ''')
    (tmp_path / "pkg" / "box.py").write_text(src)
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    lines = src.splitlines()
    at = lambda fn, frag: next(i for i, t in enumerate(lines, 1)   # noqa: E731
                               if frag in t and i > next(j for j, u in enumerate(lines, 1) if f"def {fn}(" in u))
    f = lambda fn: f"pkg.box.Box.{fn}"   # noqa: E731
    for caller, want in (("bump", "yes"), ("bump_const", "unknown")):
        got = q.flows(Site(f(caller), "pkg/box.py", at(caller, "v = self.x")),
                      Site(f("inner"), "pkg/box.py", at("inner", "self.x = q")))
        assert got.answer == want, (caller, got)
    got = q.flows(Site(f("rbump"), "pkg/box.py", at("rbump", "v = self.read()")),
                  Site(f("rbump"), "pkg/box.py", at("rbump", "self.x = v + 1")))
    assert got.answer == "yes", got

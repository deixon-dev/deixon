"""Flow across calls, through getters and setters."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from deixon_engine.queries import JavaQueries, Site

ROOT = Path(__file__).parent / "fixtures" / "java" / "rmw"
FILE = "src/main/java/rm/Counter.java"
LINES = (ROOT / FILE).read_text().splitlines()


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _flow(q, fn: str):
    start = next(i for i, t in enumerate(LINES, 1) if f"void {fn}()" in t)
    f = f"rm.Counter.{fn}"
    return q.flows(Site(f, FILE, start + 1), Site(f, FILE, start + 2))


@pytest.mark.parametrize("fn, answer", [
    ("viaAccessors", "yes"),          # int v = getX(); setX(v + 1);
    ("overwriteAccessors", "no"),     # int v = getX(); setX(5);
    ("viaLogged", "yes"),             # a "getter" that makes a call is not one, but with return flow it is a returner of x
])
def test_a_java_read_and_write_through_getter_and_setter(q, fn, answer):
    assert _flow(q, fn).answer == answer, _flow(q, fn)


def test_the_accessors_themselves(q):
    assert q._accessor("rm.Counter.getX", "get") == "x" and q._accessor("rm.Counter.setX", "set") == "x"
    assert q._accessor("rm.Counter.getLogged", "get") is None and q._accessor("rm.Counter.inc", "set") is None


def test_the_python_twin_through_getter_and_setter(tmp_path):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "c.py").write_text(textwrap.dedent('''
        class Counter:
            def __init__(self):
                self.x = 0

            def get_x(self):
                return self.x

            def set_x(self, v):
                self.x = v

            def bump(self):
                v = self.get_x()
                self.set_x(v + 1)

            def reset(self):
                v = self.get_x()
                self.set_x(5)
    '''))
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    lines = (tmp_path / "pkg" / "c.py").read_text().splitlines()
    for fn, want in (("bump", "yes"), ("reset", "no")):
        start = next(i for i, t in enumerate(lines, 1) if f"def {fn}" in t)
        f = f"pkg.c.Counter.{fn}"
        fl = q.flows(Site(f, "pkg/c.py", start + 1), Site(f, "pkg/c.py", start + 2))
        assert fl.answer == want, (fn, fl)

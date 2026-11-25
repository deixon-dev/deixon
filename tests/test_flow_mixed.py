"""A read through a returner, carried down an argument chain."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from deixon_engine.queries import JavaQueries, Site

ROOT = Path(__file__).parent / "fixtures" / "java" / "chainflow"
FILE = "src/main/java/cf/Mixed.java"
LINES = (ROOT / FILE).read_text().splitlines()


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _line(fn: str, frag: str) -> int:
    start = next(i for i, t in enumerate(LINES, 1) if f" {fn}(" in t and "{" in t)
    return next(i for i, t in enumerate(LINES[start:], start + 1) if frag in t)


@pytest.mark.parametrize("caller, answer", [
    ("bump", "yes"),            # int v = read(); store(v + 1);
    ("bumpChain", "yes"),       # int v = read(); outer(v);  ->  store(p)
    ("bumpConst", "unknown"),   # readConst returns a constant: not a returner
    ("bumpLiteral", "unknown"),  # no read at all
    ("bumpBoth", "yes"),        # the line reads y itself: y is followed, through w (added: mutant 2)
    ("bumpLater", "unknown"),   # readConst reads x but returns 5: no read on the line to follow (added: mutant 1)
])
def test_a_returner_s_read_carried_down_the_calls(q, caller, answer):
    got = q.flows(Site(f"cf.Mixed.{caller}", FILE, _line(caller, "int v = ")),
                  Site("cf.Mixed.store", FILE, _line("store", "this.x = p;")))
    assert got.answer == answer, got


def test_the_python_twin(tmp_path):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    src = textwrap.dedent('''
        class Mixed:
            def __init__(self):
                self.x = 0
                self.y = 0

            def read(self):
                self.y = 0
                v = self.x
                return v

            def store(self, p):
                self.y = 0
                self.x = p

            def bump(self):
                v = self.read()
                self.store(v + 1)
    ''')
    (tmp_path / "pkg" / "m.py").write_text(src)
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    lines = src.splitlines()
    at = lambda fn, frag: next(i for i, t in enumerate(lines, 1)   # noqa: E731
                               if frag in t and i > next(j for j, u in enumerate(lines, 1) if f"def {fn}(" in u))
    got = q.flows(Site("pkg.m.Mixed.bump", "pkg/m.py", at("bump", "v = self.read()")),
                  Site("pkg.m.Mixed.store", "pkg/m.py", at("store", "self.x = p")))
    assert got.answer == "yes", got

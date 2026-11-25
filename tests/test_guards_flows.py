"""Path guards and value flow within one Python function."""

from __future__ import annotations

import ast
import textwrap

import pytest

from deixon_engine.index.guards import flows_between, guards_at

SRC = textwrap.dedent('''
    def f(self, n):
        if self.closed:
            return
        while self.busy:
            if n > 0:
                self.a = 1
            elif self.ready():
                self.b = 2
            else:
                self.c = 3
        for x in self.items:
            y = (1
                 if self.flag
                 else 2)
        try:
            self.d = 4
        finally:
            self.e = 5
        self.z = 0

    def g(self):
        v = self.x
        self.x = v + 1

    def h(self):
        self.x = self.x + 1

    def k(self):
        v = self.x
        v = 0
        self.x = v

    def m(self):
        v = self.x
        w = v
        self.x = w * 2

    def c(self):
        v = self.x
        self.x = f(v)

    def b(self, ok):
        v = self.x
        if ok:
            v = 0
        self.x = v
''')
TREE = ast.parse(SRC)
FN = {n.name: n for n in TREE.body}


def _line(fragment: str) -> int:
    return next(i for i, t in enumerate(SRC.splitlines(), 1) if fragment in t)


def _g(fragment: str):
    return [(g.kind, g.polarity, g.text) for g in guards_at(FN["f"], _line(fragment), src=SRC)]


EXIT = ("exit", False, "self.closed")


@pytest.mark.parametrize("fragment, expected", [
    ("self.a = 1", [("if", True, "n > 0"), ("while", True, "self.busy"), EXIT]),
    ("self.b = 2", [("if", True, "self.ready()"), ("else", False, "n > 0"), ("while", True, "self.busy"), EXIT]),
    ("self.c = 3", [("else", False, "self.ready()"), ("else", False, "n > 0"), ("while", True, "self.busy"), EXIT]),
    ("else 2)", [("ternary", False, "self.flag"), ("for", True, "self.items"), EXIT]),
    ("self.d = 4", [EXIT]),                          # a try holds the line without guarding it
    ("self.e = 5", [EXIT]),
    ("self.z = 0", [EXIT]),
])
def test_the_guards_deciding_a_line_innermost_first(fragment, expected):
    assert _g(fragment) == expected


def test_a_guard_records_what_it_reads_and_calls():
    g = guards_at(FN["f"], _line("self.b = 2"), src=SRC)[0]
    assert g.calls == ["self.ready"] and "self" in g.reads


def test_a_line_before_any_guard_has_none():
    assert guards_at(FN["f"], _line("if self.closed:"), src=SRC) == []


@pytest.mark.parametrize("fn, read, write, answer, via", [
    ("g", "v = self.x", "self.x = v + 1", "yes", ["v"]),
    ("h", "self.x = self.x + 1", "self.x = self.x + 1", "yes", []),
    ("k", "v = self.x", "self.x = v", "no", []),
    ("m", "v = self.x", "self.x = w * 2", "yes", ["v", "w"]),
    ("c", "v = self.x", "self.x = f(v)", "unknown", []),
    ("b", "v = self.x", "self.x = v", "unknown", []),       # redefined in a branch: not decided
])
def test_a_read_of_the_state_reaching_its_write(fn, read, write, answer, via):
    lines = [i for i, t in enumerate(SRC.splitlines(), 1) if read in t or write in t]
    r = next(i for i in lines if read in SRC.splitlines()[i - 1] and i >= FN[fn].lineno)
    w = max(i for i in lines if write in SRC.splitlines()[i - 1] and FN[fn].lineno <= i <= FN[fn].end_lineno)
    fl = flows_between(FN[fn], r, w, "self.x")
    assert (fl.answer, fl.via) == (answer, via), fl


def test_python_queries_answer_guards_and_flows_through_the_index(tmp_path):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries, Site
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "c.py").write_text(textwrap.dedent('''
        class C:
            def __init__(self):
                self.x = 0
                self.closed = False

            def bump(self):
                if self.closed:
                    return
                v = self.x
                self.x = v + 1
    '''))
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    gs = q.guards("pkg.c.C.bump", 11)
    assert [(g.kind, g.polarity, g.text) for g in gs] == [("exit", False, "self.closed")]
    fl = q.flows(Site("pkg.c.C.bump", "pkg/c.py", 10), Site("pkg.c.C.bump", "pkg/c.py", 11))
    assert (fl.answer, fl.via) == ("yes", ["v"]), fl
    assert q.flows(Site("pkg.c.C.bump", "pkg/c.py", 10), Site("pkg.c.C.__init__", "pkg/c.py", 4)).answer == "unknown"

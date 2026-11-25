"""Java's guards and flows answers, from the extractor's rows."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.queries import JavaQueries, Site

ROOT = Path(__file__).parent / "fixtures" / "java" / "guards"
FILE = "src/main/java/gd/Shapes.java"
LINES = (ROOT / FILE).read_text().splitlines()


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _line(fragment: str, after: int = 0) -> int:
    return next(i for i, t in enumerate(LINES, 1) if fragment in t and i > after)


def _g(q, fragment: str):
    return [(g.kind, g.polarity, g.text) for g in q.guards("gd.Shapes.f", _line(fragment))]


EXIT = ("exit", False, "closed")


@pytest.mark.parametrize("fragment, expected", [               # the Java twins of the Python guard placements
    ("a = 1;", [("if", True, "n > 0"), ("while", True, "busy"), EXIT]),
    ("b = 2;", [("if", True, "ready()"), ("else", False, "n > 0"), ("while", True, "busy"), EXIT]),
    ("c = 3;", [("else", False, "ready()"), ("else", False, "n > 0"), ("while", True, "busy"), EXIT]),
    (": 2;", [("ternary", False, "flag"), ("for", True, "items"), EXIT]),
    ("d = 4;", [EXIT]),                                     # a try holds the line without guarding it
    ("e = 5;", [EXIT]),
    ("x = 7;", [("match", True, "[7]"), EXIT]),
    ("z = 0;", [EXIT]),
])
def test_the_guards_deciding_a_java_line_innermost_first(q, fragment, expected):
    assert _g(q, fragment) == expected


def test_a_java_guard_records_its_calls_and_a_line_before_any_guard_has_none(q):
    g = q.guards("gd.Shapes.f", _line("b = 2;"))[0]
    assert g.calls == ["ready"]
    assert q.guards("gd.Shapes.f", _line("if (closed)")) == []


def test_a_guard_row_outside_the_function_is_not_its(q):
    # the enclosing method's `if (busy)` decides whether the lambda is made, not whether its body runs
    line = _line("z = 1;")
    lam = next(f for f in q.r.fns if f.startswith("gd.Shapes.lam$lambda@"))
    assert q.guards(lam, line) == []
    assert [(g.kind, g.text) for g in q.guards("gd.Shapes.lam", line)] == [("if", "busy")]


@pytest.mark.parametrize("fn, read, write, answer, via", [    # the Java twins of the Python flows
    ("g", "int v = this.x;", "this.x = v + 1;", "yes", ["v"]),
    ("h", "x++;", "x++;", "yes", []),
    ("k", "int v = this.x;", "this.x = v;", "no", []),
    ("m", "int v = this.x;", "this.x = w * 2;", "yes", ["v", "w"]),
    ("c", "int v = this.x;", "this.x = Math.abs(v);", "unknown", []),
    ("b", "int v = this.x;", "this.x = v;", "unknown", []),      # redefined in a branch: not decided
])
def test_a_java_read_of_the_state_reaching_its_write(q, fn, read, write, answer, via):
    start = _line(f"void {fn}(")
    r, w = _line(read, start - 1), _line(write, start - 1)
    f = f"gd.Shapes.{fn}"
    fl = q.flows(Site(f, FILE, r), Site(f, FILE, w))
    assert (fl.answer, fl.via) == (answer, via), fl

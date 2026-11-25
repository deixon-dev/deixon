"""Node guard rows mirror Java's shapes (if/else/while/for/switch/ternary/exit)."""

from __future__ import annotations

from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "guards"


@pytest.fixture()
def guards():
    from deixon_engine.index.node import extract
    return extract(str(FIX)).get("guards", {})


def _rows(guards, file):
    return {(r["kind"], r["polarity"], r["line"], tuple(r["gov"])) for r in guards.get(file, [])}


def test_if_else_chain_rows(guards):
    # Gov ends mirror Java (brace-inclusive); steps never anchor on bare braces.
    rows = _rows(guards, "shapes.js")
    assert ("if", True, 3, (4, 5)) in rows
    assert ("else", False, 3, (5, 9)) in rows
    assert ("if", True, 5, (6, 7)) in rows
    assert ("else", False, 5, (7, 9)) in rows


def test_loop_rows(guards):
    rows = _rows(guards, "shapes.js")
    assert ("while", True, 10, (11, 12)) in rows
    assert ("for", True, 13, (14, 15)) in rows
    assert ("for", True, 16, (17, 18)) in rows
    assert ("for", True, 19, (20, 21)) in rows


def test_ternary_own_lines_only(guards):
    rows = _rows(guards, "shapes.js")
    assert ("ternary", True, 22, (23, 23)) in rows
    assert ("ternary", False, 22, (24, 24)) in rows
    assert not any(k == "ternary" and ln == 25 for k, _, ln, _ in rows)


def test_switch_rows(guards):
    rows = _rows(guards, "shapes.js")
    assert ("match", True, 27, (28, 29)) in rows
    assert ("match", True, 31, (32, 33)) in rows
    assert ("match", True, 34, (35, 35)) in rows
    assert not any(k == "match" and ln == 30 for k, _, ln, _ in rows)


def test_do_try_catch_unguarded(guards):
    rows = _rows(guards, "shapes.js")
    assert not any(ln in (37, 40, 42) for _, _, ln, _ in rows)


def test_exit_rows(guards):
    rows = _rows(guards, "shapes.js")
    assert ("exit", False, 45, (46, 46)) in rows
    assert ("exit", False, 49, (50, 59)) in rows
    assert ("if", True, 50, (51, 52)) in rows
    assert ("exit", False, 50, (53, 59)) in rows
    assert ("exit", False, 55, (56, 57)) in rows
    assert ("exit", False, 56, (57, 57)) in rows
    assert not any(ln == 61 for _, _, ln, _ in rows)


def test_reads_and_text(guards):
    by_line = {}
    for r in guards.get("shapes.js", []):
        by_line.setdefault(r["line"], []).append(r)
    if3 = next(r for r in by_line[3] if r["kind"] == "if")
    assert if3["reads"] == ["x"] and if3["calls"] == []
    assert if3["text"] == "x > 0"
    m27 = next(r for r in by_line[27] if r["kind"] == "match")
    assert m27["reads"] == ["total"] and m27["text"] == "1"
    assert "end" in if3 and isinstance(if3["gov"], list)


def test_typescript_parity(guards):
    rows = _rows(guards, "shapes.ts")
    assert ("if", True, 2, (3, 4)) in rows
    assert ("exit", False, 2, (5, 8)) in rows
    assert ("ternary", True, 5, (6, 6)) in rows
    assert ("ternary", False, 5, (7, 7)) in rows

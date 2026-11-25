"""Read-modify-write flow, checked against the code."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from deixon_engine.branches import flow_checks
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.queries import JavaQueries
from deixon_engine.tla.text import read_module

ROOT = Path(__file__).parent / "fixtures" / "java" / "rmw"
FILE = "src/main/java/rm/Counter.java"


def _spec(read_fn: str, read_frag: str, write_fn: str, write_frag: str, write_rhs: str = "t + 1",
          cls: str = "rm.Counter") -> str:
    return f"""---- MODULE Rmw ----
EXTENDS Integers
VARIABLES
    \\* @code {cls}.x
    x,
    \\* @ghost
    t,
    pc
vars == <<x, t, pc>>
Init == x = 0 /\\ t = 0 /\\ pc = [p \\in {{"p"}} |-> "read"]
\\* @code {cls}.{read_fn}
\\* @at {FILE}: "{read_frag}" within Counter.{read_fn}
Read == pc["p"] = "read" /\\ t' = x /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED x
\\* @code {cls}.{write_fn}
\\* @at {FILE}: "{write_frag}" within Counter.{write_fn}
Write == pc["p"] = "write" /\\ x' = {write_rhs} /\\ pc' = [pc EXCEPT !["p"] = "done"] /\\ UNCHANGED t
Done == pc["p"] = "done" /\\ UNCHANGED vars
Next == Read \\/ Write \\/ Done
TypeOK == x \\in 0..9 /\\ t \\in 0..9
Unchanged == x = 0
====
"""


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _confirm(q, tmp_path, text):
    spec, cfg = tmp_path / "Rmw.tla", tmp_path / "Rmw.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT Unchanged\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(q, run, spec, cfg)


def _flow(c):
    return [(e.status, e.detail.get("flow")) for e in c.effects if e.kind == "flow"]


@pytest.mark.parametrize("fn, write, rhs, expected", [
    ("inc", "this.x = v + 1;", "t + 1", [("pass", "yes")]),
    ("over", "this.x = 5;", "t + 1", []),                     # decided "no": a note, never a verdict (results)
    ("calc", "this.x = compute(v);", "t + 1", []),           # undecided: no check (the flow check's gate)
    ("over", "this.x = 5;", "5", []),                       # the spec does not declare the read-then-write
])
def test_the_spec_declared_read_then_write_is_checked_against_the_code(q, tmp_path, fn, write, rhs, expected):
    c = _confirm(q, tmp_path, _spec(fn, "int v = this.x;", fn, write, rhs))
    assert _flow(c) == expected
    notes = [n for n in c.branch_notes["notes"] if n["status"] == "flow-not-used"]
    if fn == "over" and rhs != "5":
        assert c.verdict != "mismatch" and notes
    if rhs == "5":
        assert notes == []                                    # the shape is not declared: nothing is checked


def test_a_read_and_a_write_in_two_functions_get_no_flow_check(q, tmp_path):
    c = _confirm(q, tmp_path, _spec("readOnly", "int v = this.x;", "writeOnly", "this.x = 7;"))
    assert _flow(c) == []


@dataclass
class _St:
    k: int
    thread: str
    step: str
    action: str


def test_the_python_twin_passes_the_rmw_and_notes_the_overwrite(tmp_path):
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

            def inc(self):
                v = self.x
                self.x = v + 1

            def over(self):
                v = self.x
                self.x = 5
    '''))
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    mod = read_module(_spec("inc", "", "inc", "").replace("rm.Counter", "pkg.c.Counter"))
    lines = (tmp_path / "pkg" / "c.py").read_text().splitlines()
    steps = [_St(1, "p", "read", "Read"), _St(2, "p", "write", "Write")]
    for fn, want in (("inc", ["pass"]), ("over", [])):
        start = next(i for i, t in enumerate(lines, 1) if f"def {fn}" in t)
        where = {"read": ("pkg/c.py", start + 1, f"pkg.c.Counter.{fn}"),
                 "write": ("pkg/c.py", start + 2, f"pkg.c.Counter.{fn}")}
        notes: list = []
        got = flow_checks(q, mod, steps, where.get, notes=notes)
        assert [c.status for c in got] == want, got
        assert [n["status"] for n in notes] == ([] if want else ["flow-not-used"])

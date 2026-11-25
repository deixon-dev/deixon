"""Flow back out of a call, through the callee's return value."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.queries import JavaQueries, Site

ROOT = Path(__file__).parent / "fixtures" / "java" / "retflow"
FILE = "src/main/java/rf/Box.java"
LINES = (ROOT / FILE).read_text().splitlines()


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _flow(q, fn: str):
    start = next(i for i, t in enumerate(LINES, 1) if f"void {fn}()" in t)
    f = f"rf.Box.{fn}"
    return q.flows(Site(f, FILE, start + 1), Site(f, FILE, start + 2))


@pytest.mark.parametrize("fn, answer", [
    ("bump", "yes"),            # int v = read(); this.x = v + 1;   read(): this.y = 0; int v = this.x; return v;
    ("bumpOver", "no"),         # int v = read(); this.x = 5;  (within the caller, as for getters)
    ("bumpTwice", "unknown"),   # two returns
    ("bumpOther", "unknown"),   # reads x, returns 5
    ("bumpCall", "unknown"),    # returns compute(v)
])
def test_a_read_carried_back_by_the_callee_s_return(q, fn, answer):
    assert _flow(q, fn).answer == answer, _flow(q, fn)


def test_the_returners_themselves(q):
    assert q._returner("rf.Box.read") == "x" and q._accessor("rf.Box.read", "get") is None
    assert [q._returner(f"rf.Box.{f}") for f in ("readTwice", "readOther", "readCall", "compute")] == [None] * 4


def test_a_getter_s_one_return_must_read_the_field(q):
    # the getter rule read the access rows only, so ``int v = this.x; return 5;`` was a getter of x (found by return flow)
    assert q._accessor("rf.Box.readOther", "get") is None and q._accessor("rf.Box.readTwice", "get") is None


SPEC = """---- MODULE Ret ----
EXTENDS Integers
VARIABLES
    \\* @code rf.Box.x
    x,
    \\* @ghost
    t,
    pc
vars == <<x, t, pc>>
Init == x = 0 /\\ t = 0 /\\ pc = [p \\in {{"p"}} |-> "read"]
\\* @code rf.Box.{fn}
\\* @at {file}: "int v = {callee}();" within Box.{fn}
Read == pc["p"] = "read" /\\ t' = x /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED x
\\* @code rf.Box.{fn}
\\* @at {file}: "this.x = v + 1;" within Box.{fn}
Write == pc["p"] = "write" /\\ x' = t + 1 /\\ pc' = [pc EXCEPT !["p"] = "done"] /\\ UNCHANGED t
Done == pc["p"] = "done" /\\ UNCHANGED vars
Next == Read \\/ Write \\/ Done
TypeOK == x \\in 0..9 /\\ t \\in 0..9
Unchanged == x = 0
====
"""


@pytest.mark.parametrize("fn, callee, expected", [
    ("bump", "read", [("pass", "yes")]),
    ("bumpOther", "readOther", []),                 # undecided: no check
])
def test_a_spec_read_then_write_through_a_returner_gets_a_flow_check(q, tmp_path, fn, callee, expected):
    spec, cfg = tmp_path / "Ret.tla", tmp_path / "Ret.cfg"
    spec.write_text(SPEC.format(fn=fn, callee=callee, file=FILE))
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT Unchanged\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.outcome
    c = confirm_counterexample(q, run, spec, cfg)
    assert [(e.status, e.detail.get("flow")) for e in c.effects if e.kind == "flow"] == expected


def test_the_python_twin(tmp_path):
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

            def read(self):
                self.y = 0
                v = self.x
                return v

            def read_twice(self, b):
                if b:
                    return self.x
                return 0

            def bump(self):
                v = self.read()
                self.x = v + 1

            def bump_twice(self):
                v = self.read_twice(True)
                self.x = v + 1
    ''')
    (tmp_path / "pkg" / "box.py").write_text(src)
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    lines = src.splitlines()
    for fn, want in (("bump", "yes"), ("bump_twice", "unknown")):
        start = next(i for i, t in enumerate(lines, 1) if f"def {fn}(" in t)
        f = f"pkg.box.Box.{fn}"
        got = q.flows(Site(f, "pkg/box.py", start + 1), Site(f, "pkg/box.py", start + 2))
        assert got.answer == want, (fn, got)

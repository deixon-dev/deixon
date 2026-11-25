"""Flow through a call's argument into the callee's write."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.queries import JavaQueries, Site

ROOT = Path(__file__).parent / "fixtures" / "java" / "argflow"
FILE = "src/main/java/af/Box.java"
LINES = (ROOT / FILE).read_text().splitlines()


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _line(fn: str, frag: str) -> int:
    start = next(i for i, t in enumerate(LINES, 1) if f"void {fn}(" in t)
    return next(i for i, t in enumerate(LINES[start:], start + 1) if frag in t)


def _flow(q, caller: str, callee: str, write: str = "this.x = "):
    return q.flows(Site(f"af.Box.{caller}", FILE, _line(caller, "int v = this.x;")),
                   Site(f"af.Box.{callee}", FILE, _line(callee, write)))


@pytest.mark.parametrize("caller, callee, answer", [
    ("bump", "store", "yes"),                       # int v = this.x; store(v + 1);  ->  this.x = p;
    ("bumpConst", "storeConst", "unknown"),         # the callee writes a constant: never "no" across a call
    ("bumpReassigned", "storeReassigned", "unknown"),   # the parameter is redefined
    ("bumpTwice", "store", "unknown"),              # two calls
    ("bumpLiteral", "store", "unknown"),            # the argument does not carry the read
    ("bumpTwo", "storeTwo", "yes"),                 # position 0 carries it, position 1 does not
    ("bumpSwap", "storeSwap", "unknown"),           # the read goes to p, the write is from q (added: mutant 2)
])
def test_a_read_carried_by_an_argument_into_the_callee_s_write(q, caller, callee, answer):
    got = _flow(q, caller, callee)
    assert got.answer == answer, got


def test_the_path_names_the_local_and_the_parameter(q):
    got = _flow(q, "bump", "store")
    assert got.via == ["v", "p"] and "argument 1" in got.why


def test_a_caller_that_does_not_call_the_callee_is_unknown(q):
    assert _flow(q, "bumpConst", "store").answer == "unknown"


SPEC = """---- MODULE Args ----
EXTENDS Integers
VARIABLES
    \\* @code af.Box.x
    x,
    \\* @ghost
    t,
    pc
vars == <<x, t, pc>>
Init == x = 0 /\\ t = 0 /\\ pc = [p \\in {{"p"}} |-> "read"]
\\* @code af.Box.{caller}
\\* @at {file}: "int v = this.x;" within Box.{caller}
Read == pc["p"] = "read" /\\ t' = x /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED x
\\* @code af.Box.{callee}
\\* @at {file}: "this.x = p;" within Box.{callee}
Write == pc["p"] = "write" /\\ x' = t + 1 /\\ pc' = [pc EXCEPT !["p"] = "done"] /\\ UNCHANGED t
Done == pc["p"] = "done" /\\ UNCHANGED vars
Next == Read \\/ Write \\/ Done
TypeOK == x \\in 0..9 /\\ t \\in 0..9
Unchanged == x = 0
====
"""


@pytest.mark.parametrize("caller, callee, expected", [
    ("bump", "store", [("pass", "yes")]),
    ("bumpTwice", "store", []),                     # undecided: no check
])
def test_a_spec_read_then_write_across_the_call_gets_a_flow_check(q, tmp_path, caller, callee, expected):
    spec, cfg = tmp_path / "Args.tla", tmp_path / "Args.cfg"
    spec.write_text(SPEC.format(caller=caller, callee=callee, file=FILE))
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

            def store(self, p):
                self.y = 0
                self.x = p

            def store_reassigned(self, p):
                p = 3
                self.x = p

            def bump(self):
                v = self.x
                self.store(v + 1)

            def bump_reassigned(self):
                v = self.x
                self.store_reassigned(v)
    ''')
    (tmp_path / "pkg" / "box.py").write_text(src)
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    lines = src.splitlines()
    at = lambda frag, after: next(i for i, t in enumerate(lines, 1) if frag in t and i > after)   # noqa: E731
    for caller, callee, want in (("bump", "store", "yes"), ("bump_reassigned", "store_reassigned", "unknown")):
        c0, s0 = at(f"def {caller}(", 0), at(f"def {callee}(", 0)
        got = q.flows(Site(f"pkg.box.Box.{caller}", "pkg/box.py", at("v = self.x", c0)),
                      Site(f"pkg.box.Box.{callee}", "pkg/box.py", at("self.x = p", s0)))
        assert got.answer == want, (caller, got)

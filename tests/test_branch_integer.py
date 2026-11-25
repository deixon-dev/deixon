"""Refuting a branch the code cannot take, integer comparisons under a domain check."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from deixon_engine.branches import branch_checks
from deixon_engine.checker.tlc import TraceState, run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.queries import JavaQueries
from deixon_engine.tla.text import read_module

ROOT = Path(__file__).parent / "fixtures" / "java" / "branchref"
FILE = "src/main/java/br/Gate.java"


def _spec(fn: str, test_frag: str | None, cnt0: int, *, extra: str = "") -> str:
    """Thread p runs Test (at ``test_frag``, or none) then Write (at ``done = 1;``) in ``fn``; the model takes the
    branch whatever ``cnt`` is. ``Init`` sets ``cnt`` from 0, so 0 is in the domain; ``extra`` adds a conjunct."""
    at = lambda frag: f'\\* @at {FILE}: "{frag}" within Gate.{fn}\n' if frag else ""   # noqa: E731
    return f"""---- MODULE Gate ----
EXTENDS Integers
VARIABLES
    \\* @code br.Gate.count
    cnt,
    \\* @code br.Gate.done
    x,
    pc
vars == <<cnt, x, pc>>
Init == cnt = 0 /\\ x = 0 /\\ pc = [t \\in {{"p"}} |-> "set"]
Set == pc["p"] = "set" /\\ cnt' = {cnt0} /\\ pc' = [pc EXCEPT !["p"] = "test"] /\\ UNCHANGED x
\\* @code br.Gate.{fn}
{at(test_frag)}Test == pc["p"] = "test" /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED <<cnt, x>>
\\* @code br.Gate.{fn}
{at("done = 1;")}Write == pc["p"] = "write" /\\ x' = 1 /\\ pc' = [pc EXCEPT !["p"] = "done"] /\\ UNCHANGED cnt
Done == pc["p"] = "done" /\\ UNCHANGED vars
Next == Set \\/ Test \\/ Write \\/ Done
TypeOK == x \\in 0..1 /\\ cnt \\in Int{extra}
NoWrite == x = 0
====
"""


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _branch(q, tmp_path, text):
    spec, cfg = tmp_path / "Gate.tla", tmp_path / "Gate.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoWrite\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.outcome
    c = confirm_counterexample(q, run, spec, cfg)
    return c, [e for e in c.effects if e.kind == "branch"]


@pytest.mark.parametrize("fn, test, cnt0, extra, refuted", [
    ("take", "if (count > 0) {", 0, "", True),
    ("take", "if (count > 0) {", 2, "", False),
    ("zero", "if (count == 0) {", 1, "", True),
    ("flipped", "if (0 < count) {", 0, "", True),
    ("flipped", "if (0 < count) {", 3, "", False),           # added for mutant 2
    ("big", "if (count >= 100) {", 0, "", False),            # 100 is not a value the spec names: an abstraction
    ("big", "if (count >= 100) {", 0, " /\\ (cnt >= 100 => x = 0)", True),
    ("take", None, 0, "", False),                            # the test ran earlier: a check-then-act race
])
def test_an_integer_comparison_refutes_only_within_the_spec_s_domain(q, tmp_path, fn, test, cnt0, extra, refuted):
    c, br = _branch(q, tmp_path, _spec(fn, test, cnt0, extra=extra))
    assert len(br) == (1 if refuted else 0)
    if refuted:
        assert c.verdict == "refuted" and f"cnt = {cnt0}" in br[0].reason


@dataclass
class _St:
    k: int
    thread: str
    step: str
    action: str
    state: int


def test_the_python_twin(tmp_path):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "gate.py").write_text(textwrap.dedent('''
        class Gate:
            def __init__(self):
                self.count = 0
                self.done = 0

            def take(self):
                if self.count > 0:
                    self.done = 1
    '''))
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    mod = read_module(_spec("take", None, 0).replace("br.Gate.", "pkg.gate.Gate."))
    lines = (tmp_path / "pkg" / "gate.py").read_text().splitlines()
    test = next(i for i, t in enumerate(lines, 1) if "if self.count > 0" in t)
    where = {"test": ("pkg/gate.py", test, "pkg.gate.Gate.take"),
             "write": ("pkg/gate.py", test + 1, "pkg.gate.Gate.take")}
    steps = [_St(1, "p", "test", "Test", 2), _St(2, "p", "write", "Write", 3)]   # TLC numbers: the state after

    def trace(cnt):
        return [TraceState(1, "Init", {"cnt": cnt}), TraceState(2, "Test", {"cnt": cnt}),
                TraceState(3, "Write", {"cnt": cnt})]
    assert len(branch_checks(q, mod, steps, where.get, trace("0"))) == 1
    assert branch_checks(q, mod, steps, where.get, trace("2")) == []

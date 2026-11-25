"""Refuting a branch the code cannot take, Boolean guards anchored at their test line."""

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
FILE = "src/main/java/br/Valve.java"


def _spec(fn: str, test_frag: str | None, write_frag: str, closed0: str, *, ghost: bool = False,
          var: str = "n", field: str = "n") -> str:
    """Thread p runs Test (at ``test_frag``, or none) then Write (at ``write_frag``) in ``fn``; the model takes the
    branch whatever ``closed`` is. The invariant fails once the write happens."""
    at = lambda frag: f'\\* @at {FILE}: "{frag}" within Valve.{fn}\n' if frag else ""   # noqa: E731
    test = (f"\\* @code br.Valve.{fn}\n{at(test_frag)}"
            'Test == pc["p"] = "test" /\\ pc\' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED <<closed, x>>\n')
    closed_tag = "\\* @ghost" if ghost else "\\* @code br.Valve.closed"
    return f"""---- MODULE Valve ----
EXTENDS Integers
VARIABLES
    {closed_tag}
    closed,
    \\* @code br.Valve.{field}
    x,
    pc
vars == <<closed, x, pc>>
Init == closed = {closed0} /\\ x = 0 /\\ pc = [t \\in {{"p"}} |-> "test"]
{test}\\* @code br.Valve.{fn}
{at(write_frag)}Write == pc["p"] = "write" /\\ x' = 1 /\\ pc' = [pc EXCEPT !["p"] = "done"] /\\ UNCHANGED closed
Done == pc["p"] = "done" /\\ UNCHANGED vars
Next == Test \\/ Write \\/ Done
TypeOK == x \\in 0..1 /\\ closed \\in BOOLEAN
NoWrite == x = 0
====
"""


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _confirm(q, tmp_path, text):
    spec, cfg = tmp_path / "Valve.tla", tmp_path / "Valve.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoWrite\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(q, run, spec, cfg)


def _branch(c):
    return [e for e in c.effects if e.kind == "branch"]


def test_a_step_at_the_test_going_into_a_branch_the_state_forbids_is_refuted(q, tmp_path):
    c = _confirm(q, tmp_path, _spec("put", "if (!closed) {", "n = n + 1;", "TRUE"))
    assert c.verdict == "refuted" and len(_branch(c)) == 1
    assert "the code cannot take this step in this state" in _branch(c)[0].reason


@pytest.mark.parametrize("fn, test, write, closed0, kw", [
    ("put", "if (!closed) {", "n = n + 1;", "FALSE", {}),                 # the branch is allowed
    ("put", None, "n = n + 1;", "TRUE", {}),                              # the test ran earlier: a check-then-act race
    ("withCall", "if (!closed && ready()) {", "n = n + 1;", "TRUE", {}),  # a call in the guard
    ("twoFields", "if (!closed && open) {", "n = n + 1;", "TRUE", {}),    # two fields
    ("count", "if (n == 0) {", "m = 1;", "TRUE", {"field": "m"}),         # an integer test
    ("put", "if (!closed) {", "n = n + 1;", "TRUE", {"ghost": True}),     # the guarded variable is a ghost
])
def test_the_lookalikes_are_not_refuted_by_a_branch_check(q, tmp_path, fn, test, write, closed0, kw):
    c = _confirm(q, tmp_path, _spec(fn, test, write, closed0, **kw))
    assert _branch(c) == []


@dataclass
class _St:
    k: int
    thread: str
    step: str
    action: str
    state: int


def test_the_python_twin_refutes_and_spares_the_same(tmp_path):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "valve.py").write_text(textwrap.dedent('''
        class Valve:
            def __init__(self):
                self.closed = False
                self.n = 0

            def put(self):
                if not self.closed:
                    self.n = self.n + 1
    '''))
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    mod = read_module(_spec("put", None, "n = n + 1;", "TRUE").replace("br.Valve.", "pkg.valve.Valve."))
    lines = (tmp_path / "pkg" / "valve.py").read_text().splitlines()
    test = next(i for i, t in enumerate(lines, 1) if "if not self.closed" in t)
    write = test + 1
    where = {"test": ("pkg/valve.py", test, "pkg.valve.Valve.put"), "write": ("pkg/valve.py", write, "pkg.valve.Valve.put")}
    steps = [_St(1, "p", "test", "Test", 2), _St(2, "p", "write", "Write", 3)]   # TLC numbers: the state after

    def trace(closed):
        return [TraceState(1, "Init", {"closed": closed}), TraceState(2, "Test", {"closed": closed}),
                TraceState(3, "Write", {"closed": closed})]
    assert len(branch_checks(q, mod, steps, where.get, trace("TRUE"))) == 1
    assert branch_checks(q, mod, steps, where.get, trace("FALSE")) == []


def test_a_check_then_act_race_is_not_refuted(q, tmp_path):
    # p tests !closed while it is FALSE; c closes it; then p writes. The test ran in p's earlier step, in its state.
    text = _spec("put", "if (!closed) {", "n = n + 1;", "FALSE")
    text = text.replace('pc = [t \\in {"p"} |-> "test"]', 'pc = [t \\in {"p", "c"} |-> "test"]')
    text = text.replace("Done == pc[\"p\"] = \"done\" /\\ UNCHANGED vars",
                        "\\* @code br.Valve.start\nClose == pc[\"c\"] = \"test\" /\\ pc[\"p\"] = \"write\" /\\ closed' = TRUE "
                        "/\\ pc' = [pc EXCEPT ![\"c\"] = \"done\"] /\\ UNCHANGED x\n"
                        "Done == pc[\"p\"] = \"done\" /\\ pc[\"c\"] = \"done\" /\\ UNCHANGED vars")
    text = text.replace("Write == pc[\"p\"] = \"write\" /\\", "Write == pc[\"p\"] = \"write\" /\\ closed /\\")
    text = text.replace("Next == Test \\/ Write \\/ Done", "Next == Test \\/ Close \\/ Write \\/ Done")
    c = _confirm(q, tmp_path, text)
    assert _branch(c) == [] and [s[1] for s in c.schedule] == ["test", "close", "write"]


def test_a_step_that_sets_the_tested_field_is_judged_in_the_state_it_is_taken_from(q, tmp_path):
    """A check-and-set modelled as one step on the test line, taken from closed = FALSE. The code takes the
    branch (the test reads FALSE); the step's own write makes the post-state TRUE, which must not refute it."""
    text = _spec("put", "if (!closed) {", "n = n + 1;", "FALSE").replace(
        """Test == pc["p"] = "test" /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED <<closed, x>>""",
        """Test == pc["p"] = "test" /\\ closed' = TRUE /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED x""")
    assert "closed' = TRUE" in text
    assert _branch(_confirm(q, tmp_path, text)) == []


def test_a_step_that_clears_the_tested_field_is_still_refuted_from_its_pre_state(q, tmp_path):
    """The mirror: taken from closed = TRUE (the code skips the branch), the step clears it; still refuted."""
    text = _spec("put", "if (!closed) {", "n = n + 1;", "TRUE").replace(
        """Test == pc["p"] = "test" /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED <<closed, x>>""",
        """Test == pc["p"] = "test" /\\ closed' = FALSE /\\ pc' = [pc EXCEPT !["p"] = "write"] /\\ UNCHANGED x""")
    assert "closed' = FALSE" in text
    c = _confirm(q, tmp_path, text)
    assert len(_branch(c)) == 1 and "closed = TRUE" in _branch(c)[0].reason


def _no_test_step(text: str) -> str:
    """The thread's only step is the write inside the guard (no Test action): the window is Init to the write."""
    out = text.replace('pc = [t \\in {"p"} |-> "test"]', 'pc = [t \\in {"p"} |-> "write"]').replace(
        "Next == Test \\/ Write \\/ Done", "Next == Write \\/ Done")
    assert out != text and "Next == Write \\/ Done" in out
    return out


def _guard(c):
    return [e for e in c.effects if e.kind == "guard"]


def test_java_a_write_inside_a_guard_closed_throughout_is_uncertain(q, tmp_path):
    """Java gets the window check; closed is TRUE from Init to the write, so `!closed` fails."""
    c = _confirm(q, tmp_path, _no_test_step(_spec("put", None, "n = n + 1;", "TRUE")))
    g = _guard(c)
    assert len(g) == 1 and g[0].status == "uncertain" and c.verdict == "uncertain", (c.verdict, c.reasons)
    assert g[0].detail["variable"] == "closed" and "throughout the window" in g[0].reason


def test_java_an_open_guard_and_an_unlocated_test_step_raise_no_window_check(q, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert _guard(_confirm(q, tmp_path / "a", _no_test_step(_spec("put", None, "n = n + 1;", "FALSE")))) == []
    # an unlocated Test step before the write: it may be the test itself, so no window is placed
    assert _guard(_confirm(q, tmp_path / "b", _spec("put", None, "n = n + 1;", "TRUE"))) == []

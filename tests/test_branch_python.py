"""Branch conditions in Python static confirmation.

A tree is written per test: ``Gate.incr`` read-then-writes ``self.val`` behind ``if not self.closed:``, run by a
worker thread and the user's threads (two contexts, a call between read and write: a confirmed lost update when the
guard is open). The spec tracks ``closed``.

Strict mode: the window check decides a null-class test only on a null-literal model value (rule 1) and truthiness
only on a Boolean (rule 2)."""

from __future__ import annotations

import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.branches import _guard_holds, _holds_lit
from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.guards import Guard
from deixon_engine.index.python import build_index

CODE = '''
import threading


def note(value):
    return value


class Gate:
    def __init__(self):
        self.val = 0
        self.closed = False
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.incr()

    def incr(self):
        if not self.closed:
            v = self.val
            note(v)
            self.val = v + 1

    def close(self):
        self.closed = True
'''

SPEC = '''---- MODULE Gate ----
EXTENDS Naturals
VARIABLES
    \\* @code Gate.val
    val,
    \\* @code Gate.incr.v
    tmp,
    \\* @code Gate.closed
    closed,
    pc
Threads == {{"a", "b"}}
vars == <<val, tmp, closed, pc>>
TypeOK == val \\in 0..2 /\\ tmp \\in [Threads -> 0..2] /\\ closed \\in BOOLEAN
Init == val = 0 /\\ tmp = [t \\in Threads |-> 0] /\\ closed = {closed} /\\ pc = [t \\in Threads |-> "{first}"]
{test}\\* @code Gate.incr
\\* @at gpkg/gate.py: v = self.val within Gate.incr
Read(t) == /\\ pc[t] = "read" /\\ tmp' = [tmp EXCEPT ![t] = val] /\\ pc' = [pc EXCEPT ![t] = "write"] /\\ UNCHANGED <<val, closed>>
\\* @code Gate.incr
\\* @at gpkg/gate.py: self.val = v + 1 within Gate.incr
Write(t) == /\\ pc[t] = "write" /\\ val' = tmp[t] + 1 /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED <<tmp, closed>>
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == \\/ \\E t \\in Threads : {next}
        \\/ Done
Spec == Init /\\ [][Next]_vars
\\* Both increments are counted.
NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") => val = 2
====
'''

TEST_STEP = '''\\* @code Gate.incr
\\* @at gpkg/gate.py: if not self.closed: within Gate.incr
Test(t) == /\\ pc[t] = "test" /\\ pc' = [pc EXCEPT ![t] = "read"] /\\ UNCHANGED <<val, tmp, closed>>
'''


CLOSE_STEP = '''\\* @code Gate.close
\\* @at gpkg/gate.py: self.closed = True within Gate.close
Close == /\\ pc["c"] = "close" /\\ pc["a"] = "write" /\\ pc["b"] = "write" /\\ closed' = TRUE
         /\\ pc' = [pc EXCEPT !["c"] = "done"] /\\ UNCHANGED <<val, tmp>>
'''


def _confirm(tmp_path: Path, *, closed: str, with_test: bool, code: str = CODE, close: bool = False,
             edit=None):
    (tmp_path / "gpkg").mkdir()
    (tmp_path / "gpkg" / "__init__.py").write_text("")
    (tmp_path / "gpkg" / "gate.py").write_text(textwrap.dedent(code))
    d = tmp_path / "gpkg" / ".deixon"
    d.mkdir()
    spec = d / "Gate.tla"
    text = SPEC.format(closed=closed, first="test" if with_test else "read",
                                test=(TEST_STEP if with_test else "") + (CLOSE_STEP if close else ""),
                                next=("Test(t) \\/ " if with_test else "") + "Read(t) \\/ Write(t)"
                                + (" \\/ Close" if close else ""))
    if close:                                 # the counterexample must run Close: the violation needs closed
        text = text.replace('NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") =>',
                            'NoLostUpdate == ((\\A t \\in Threads : pc[t] = "done") /\\ closed) =>')
        assert "/\\ closed) =>" in text
        text = text.replace('pc = [t \\in Threads |-> "read"]', 'pc = [t \\in Threads \\cup {"c"} |-> IF t = "c" THEN "close" ELSE "read"]')
        assert 'IF t = "c"' in text
    if edit is not None:
        text = edit(text)
    spec.write_text(text)
    (d / "Gate.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    index = build_index(tmp_path)
    _, run, _ = check_module_spec(index, ("gpkg",), spec, d / "Gate.cfg", None, falsify=False)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(index, run, spec, d / "Gate.cfg", runtime="cpython-gil",
                                  facts=concurrency_facts(index))


def _branch(c):
    return [e for e in c.effects if e.kind == "branch"]


def test_the_open_guard_confirms(tmp_path):
    c = _confirm(tmp_path, closed="FALSE", with_test=True)
    assert _branch(c) == [] and c.verdict == "confirmed", (c.verdict, c.reasons)


def test_a_branch_refutation_explains_the_verdict(tmp_path):
    """The branch check that refutes is named in by_runtime_reasons, as every other refuting check is."""
    c = _confirm(tmp_path, closed="TRUE", with_test=True)
    assert c.verdict == "refuted" and _branch(c)
    reasons = " ".join(r for rs in c.by_runtime_reasons.values() for r in rs)
    assert "branch refuted" in reasons and "the code cannot take this step in this state" in reasons


def _guard(c):
    return [e for e in c.effects if e.kind == "guard"]


def test_the_window_check_is_on_by_default(tmp_path):
    """Strict mode switched on: a step inside a guard closed throughout its window is uncertain."""
    from deixon_engine import branches
    assert branches.WINDOW_CHECK_ON is True
    c = _confirm(tmp_path, closed="TRUE", with_test=False)
    g = _guard(c)
    assert g and c.verdict == "uncertain", (c.verdict, c.reasons)
    assert {x.detail["variable"] for x in g} == {"closed"} and "throughout the window" in g[0].reason


def test_a_step_inside_a_guard_that_fails_throughout_its_window_is_uncertain(tmp_path):
    """No step sits on the test line; Read runs inside `if not self.closed:` while closed is TRUE throughout."""
    c = _confirm(tmp_path, closed="TRUE", with_test=False)
    g = _guard(c)
    assert g and all(x.status == "uncertain" for x in g) and c.verdict == "uncertain", (c.verdict, c.reasons)
    assert {x.detail["variable"] for x in g} == {"closed"} and "throughout the window" in g[0].reason
    assert any("guard uncertain" in r for rs in c.by_runtime_reasons.values() for r in rs)


def test_an_open_guard_raises_nothing(tmp_path):
    c = _confirm(tmp_path, closed="FALSE", with_test=False)
    assert _guard(c) == [] and c.verdict == "confirmed", (c.verdict, c.reasons)


def test_a_check_then_act_race_is_not_flagged(tmp_path):
    """The guard passed when a's first step past it ran; another step closes it before a's Write. A real race."""
    c = _confirm(tmp_path, closed="FALSE", with_test=False, close=True)
    assert ["c", "close"] in c.schedule, c.schedule                     # not vacuous: the race is in the trace
    assert _guard(c) == [], [x.reason for x in _guard(c)]


def test_a_call_between_test_and_step_may_refresh_the_field(tmp_path):
    code = CODE.replace("        if not self.closed:\n            v = self.val",
                        "        if not self.closed:\n            note(0)\n            v = self.val")
    assert code != CODE
    c = _confirm(tmp_path, closed="TRUE", with_test=False, code=code)
    assert _guard(c) == []


def _opened_after_the_reads(text: str) -> str:
    """Closed from Init; a thread c opens it once both threads have read, before either writes."""
    out = text.replace("Close == /\\ pc[\"c\"] = \"close\" /\\ pc[\"a\"] = \"write\" /\\ pc[\"b\"] = \"write\" /\\ closed' = TRUE",
                       "Close == /\\ pc[\"c\"] = \"close\" /\\ pc[\"a\"] = \"write\" /\\ pc[\"b\"] = \"write\" /\\ closed' = FALSE")
    out = out.replace("/\\ closed) =>", "/\\ ~closed) =>")
    assert out.count("closed' = FALSE") == 1 and "/\\ ~closed) =>" in out
    return out


def test_the_window_ends_before_the_first_step_past_the_test(tmp_path):
    """Closed from Init; opened after both reads. Each thread's test ran before its read, while closed: the reads
    and the writes (inside the same if, past the same test) are all flagged. A window running up to each write
    would see the opening and flag only the reads."""
    c = _confirm(tmp_path, closed="TRUE", with_test=False, close=True, edit=_opened_after_the_reads)
    assert ["c", "close"] in c.schedule, c.schedule
    flagged = sorted((c.schedule[x.detail["step"]][0], c.schedule[x.detail["step"]][1]) for x in _guard(c))
    assert flagged == [("a", "read"), ("a", "write"), ("b", "read"), ("b", "write")], flagged


def _read_closes(text: str) -> str:
    """The read step also closes the valve (a write inside the if body, modelled in the same step)."""
    out = text.replace("Read(t) == /\\ pc[t] = \"read\" /\\ tmp' = [tmp EXCEPT ![t] = val] /\\ pc' = [pc EXCEPT ![t] = \"write\"] /\\ UNCHANGED <<val, closed>>",
                       "Read(t) == /\\ pc[t] = \"read\" /\\ tmp' = [tmp EXCEPT ![t] = val] /\\ closed' = TRUE /\\ pc' = [pc EXCEPT ![t] = \"write\"] /\\ UNCHANGED val")
    assert "closed' = TRUE /\\ pc' = [pc EXCEPT ![t] = \"write\"]" in out
    return out


def test_the_window_walks_back_past_steps_already_inside_the_if(tmp_path):
    """Open at Init; the first read closes it. The second read's test may have run before that (the values change in
    its window), and each write's test ran before its own read, while open: nothing is flagged. A window starting
    after each read would see closed throughout and flag the writes."""
    c = _confirm(tmp_path, closed="FALSE", with_test=False, edit=_read_closes)
    assert _guard(c) == [], [x.reason for x in _guard(c)]


def test_node_and_go_are_left_to_their_own_g1():
    from deixon_engine.branches import g1_window_checks

    class Q:
        language = "node"

        def guards(self, f, line):
            return [Guard("f", 1, 3, "if", True, "!this.closed", ["this.closed"], [])]
    assert g1_window_checks(Q(), None, [], lambda s: None, []) == []


# -- strict null/truthiness in the window check -------------------------------------------

ABSENT_ENCODINGS = ["0", "FALSE", "-1", '<<"null">>', "1"]
NULL_LITERALS = ['"null"', '"None"', '"NULL"', '"nil"', '"undefined"', "null"]


@pytest.mark.parametrize("value", ABSENT_ENCODINGS)
def test_a_null_test_abstains_on_an_absent_encoding(value):
    """Rule 1: `x is None` on a model's encoding of absent (0, FALSE, -1, <<"null">>, 1) abstains."""
    assert _holds_lit(("==", "None"), value, "python", strict_null=True) is None
    assert _holds_lit(("!=", "None"), value, "python", strict_null=True) is None


@pytest.mark.parametrize("value", ABSENT_ENCODINGS)
def test_default_still_decides_on_an_absent_encoding(value):
    """Control: the Boolean-guard and integer checks (the default path) keep deciding, so their rows are unchanged."""
    assert _holds_lit(("==", "None"), value, "python") is False


@pytest.mark.parametrize("value", NULL_LITERALS)
def test_a_null_test_decides_on_a_null_literal(value):
    assert _holds_lit(("==", "None"), value, "python", strict_null=True) is True
    assert _holds_lit(("!=", "null"), value, "python", strict_null=True) is False


@pytest.mark.parametrize("value", ["0", "-1", '<<"null">>', '"NULL"', "1"])
def test_truthiness_abstains_on_a_non_boolean(value):
    """Rule 2: truthiness on a non-Boolean model value abstains (`self.consumer` on 0)."""
    assert _holds_lit(("truthy", None), value, "python", strict_null=True) is None
    assert _holds_lit(("falsy", None), value, "python", strict_null=True) is None


@pytest.mark.parametrize("value, expected", [("TRUE", True), ("FALSE", False), ("true", True), ("false", False)])
def test_truthiness_decides_on_a_boolean(value, expected):
    assert _holds_lit(("truthy", None), value, "python", strict_null=True) is expected


def test_default_truthiness_on_zero_is_unchanged():
    assert _holds_lit(("truthy", None), "0", "python") is False


def test_non_null_tests_are_unchanged_under_strict():
    assert _holds_lit(("==", "0"), "0", "python", strict_null=True) is True
    assert _holds_lit(("!=", "0"), "0", "python", strict_null=True) is False
    assert _holds_lit(("==", "0"), "null", "python", strict_null=True) is False


def test_guard_holds_threads_strict_through_the_parse():
    g = Guard("Gate.incr", 40, 43, "if", True, "self.val is None", ["self.val"], [])
    assert _guard_holds(g, "val", {"val": "0"}, None, "python", strict_null=True) is None
    assert _guard_holds(g, "val", {"val": "0"}, None, "python") is False
    k = Guard("Pool.get", 10, 13, "if", True, "self.keys != None", ["self.keys"], [])
    assert _guard_holds(k, "keys", {"keys": '"null"'}, None, "python", strict_null=True) is False
    assert _guard_holds(k, "keys", {"keys": '"null"'}, None, "java", strict_null=True) is False


def test_guard_holds_leaves_integer_tests_alone_under_strict():
    g = Guard("Gate.incr", 40, 43, "if", True, "self.n > 0", ["self.n"], [])
    mod = SimpleNamespace(code="Level == n > 0 /\\ n \\in 0..9")
    assert _guard_holds(g, "n", {"n": "5"}, mod, "python", strict_null=True) is True


def test_a_none_test_on_a_zero_encoding_is_silent(tmp_path):
    """Rule 1 end to end: `pool = 0` means absent; `is None` abstains."""
    code = CODE.replace("if not self.closed:", "if self.val is None:")
    assert code != CODE
    c = _confirm(tmp_path, closed="FALSE", with_test=False, code=code)
    assert [s for s in c.schedule if s[1] == "write"], c.schedule
    assert _guard(c) == [], [x.reason for x in _guard(c)]
    assert c.verdict == "confirmed", (c.verdict, c.reasons)


def test_a_failing_equality_on_zero_still_flags(tmp_path):
    """Control: rule 1 narrows null tests only; `self.val != 0` on val = 0 still flags in the same shape."""
    code = CODE.replace("if not self.closed:", "if self.val != 0:")
    assert code != CODE
    c = _confirm(tmp_path, closed="FALSE", with_test=False, code=code)
    assert _guard(c) and c.verdict == "uncertain", (c.verdict, c.reasons)


def test_truthiness_on_a_zero_encoding_is_silent(tmp_path):
    """Rule 2 end to end (`self.consumer` on 0): truthiness on a non-Boolean abstains."""
    code = CODE.replace("if not self.closed:", "if self.val:")
    assert code != CODE
    c = _confirm(tmp_path, closed="FALSE", with_test=False, code=code)
    assert [s for s in c.schedule if s[1] == "write"], c.schedule
    assert _guard(c) == [], [x.reason for x in _guard(c)]
    assert c.verdict == "confirmed", (c.verdict, c.reasons)


CODE_KEYS = '''
import threading


def note(value):
    return value


class Pool:
    def __init__(self):
        self.keys = None
        self.out = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.get("k")

    def get(self, k):
        if self.keys != None:
            v = self.out
            note(v)
            self.out = v + 1
'''

SPEC_KEYS = '''---- MODULE Pool ----
EXTENDS Naturals
VARIABLES
    \\* @code Pool.out
    out,
    \\* @code Pool.get.v
    tmp,
    \\* @code Pool.keys
    keys,
    pc
Threads == {"a", "b"}
vars == <<out, tmp, keys, pc>>
TypeOK == out \\in 0..2 /\\ tmp \\in [Threads -> 0..2] /\\ keys \\in {"null", "set"}
Init == out = 0 /\\ tmp = [t \\in Threads |-> 0] /\\ keys = "null" /\\ pc = [t \\in Threads |-> "read"]
\\* @code Pool.get
\\* @at gpkg/pool.py: v = self.out within Pool.get
Read(t) == /\\ pc[t] = "read" /\\ tmp' = [tmp EXCEPT ![t] = out] /\\ pc' = [pc EXCEPT ![t] = "write"] /\\ UNCHANGED <<out, keys>>
\\* @code Pool.get
\\* @at gpkg/pool.py: self.out = v + 1 within Pool.get
Write(t) == /\\ pc[t] = "write" /\\ out' = tmp[t] + 1 /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED <<tmp, keys>>
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == (\\E t \\in Threads : Read(t) \\/ Write(t)) \\/ Done
Spec == Init /\\ [][Next]_vars
\\* Both increments are counted.
NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") => out = 2
====
'''


def test_a_literal_null_that_fails_the_test_still_flags(tmp_path):
    """Rule 1 positive (`keys != null`): a literal null against a failing test still flags."""
    (tmp_path / "gpkg").mkdir()
    (tmp_path / "gpkg" / "__init__.py").write_text("")
    (tmp_path / "gpkg" / "pool.py").write_text(textwrap.dedent(CODE_KEYS))
    d = tmp_path / "gpkg" / ".deixon"
    d.mkdir()
    spec = d / "Pool.tla"
    spec.write_text(SPEC_KEYS)
    (d / "Pool.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    index = build_index(tmp_path)
    _, run, _ = check_module_spec(index, ("gpkg",), spec, d / "Pool.cfg", None, falsify=False)
    assert run.outcome == "invariant", run.outcome
    c = confirm_counterexample(index, run, spec, d / "Pool.cfg", runtime="cpython-gil",
                               facts=concurrency_facts(index))
    g = _guard(c)
    assert g and c.verdict == "uncertain", (c.verdict, c.reasons)
    assert {x.detail["variable"] for x in g} == {"keys"} and "null" in g[0].reason

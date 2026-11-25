"""Anchored multi-name tests (conjunctions, field comparisons).

Twins in the Boolean-guard pattern: a real TLC run whose trace takes a branch the test forbids is
refuted with the conjunct/comparison named; twins where the branch is allowed,
or the form is out of scope, produce no branch findings at all.
"""

from __future__ import annotations

from pathlib import Path
from string import Template

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CONJ_CODE = '''

class Both:
    def __init__(self):
        self.a = False
        self.b = True
        self.n = 0

    def run(self):
        if self.a and self.b:
            self.n = 1

    def either(self):
        if self.a or self.b:
            self.n = 2

    def twice(self):
        if self.a and self.a:
            self.n = 3

    def run_param(self, b):
        if b and self.b:
            self.n = 4
'''

CONJ_SPEC = """---- MODULE Both ----
EXTENDS Integers
VARIABLES
    \\* @code bpkg.both.Both.a
    a,
    \\* @code bpkg.both.Both.b
    b,
    \\* @code bpkg.both.Both.n
    n,
    pc
Threads == {"p", "q"}
vars == <<a, b, n, pc>>
TypeOK == a \\in BOOLEAN /\\ b \\in BOOLEAN /\\ n \\in 0..3
Init == a = $a0 /\\ b = $b0 /\\ n = 0 /\\ pc = [t \\in Threads |-> "test"]
\\* @code bpkg.both.Both.$fn
\\* @at bpkg/both.py: $testline within Both.$fn
Test(t) == /\\ pc[t] = "test" /\\ pc' = [pc EXCEPT ![t] = "write"] /\\ UNCHANGED <<a, b, n>>
\\* @code bpkg.both.Both.$fn
\\* @at bpkg/both.py: $writeline within Both.$fn
Write(t) == /\\ pc[t] = "write" /\\ n' = $nval /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED <<a, b>>
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == \\/ \\E t \\in Threads : Test(t) \\/ Write(t)
        \\/ Done
Spec == Init /\\ [][Next]_vars
\\* The write never happens.
NoWrite == n = 0
====
"""

CMP_CODE = '''

class Cmp:
    def __init__(self):
        self.x = 0
        self.y = 1
        self.n = 0

    def run(self):
        if self.x == self.y:
            self.n = 1

    def run_ne(self):
        if self.x != self.y:
            pass
        else:
            self.n = 2

    def run_local(self):
        other = 5
        if self.x == other:
            self.n = 3

    def run_lit(self):
        if self.x == 5:
            self.n = 4

    def run_param(self, y):
        if y != self.y:
            self.n = 5
'''

CMP_SPEC = """---- MODULE Cmp ----
EXTENDS Integers
VARIABLES
    \\* @code cpkg.cmp.Cmp.x
    x,
    \\* @code cpkg.cmp.Cmp.y
    y,
    \\* @code cpkg.cmp.Cmp.n
    n,
    pc
Threads == {"p", "q"}
vars == <<x, y, n, pc>>
TypeOK == x \\in 0..5 /\\ y \\in 0..5 /\\ n \\in 0..4
Init == x = $x0 /\\ y = $y0 /\\ n = 0 /\\ pc = [t \\in Threads |-> "test"]
\\* @code cpkg.cmp.Cmp.$fn
\\* @at cpkg/cmp.py: $testline within Cmp.$fn
Test(t) == /\\ pc[t] = "test" /\\ pc' = [pc EXCEPT ![t] = "write"] /\\ UNCHANGED <<x, y, n>>
\\* @code cpkg.cmp.Cmp.$fn
\\* @at cpkg/cmp.py: $writeline within Cmp.$fn
Write(t) == /\\ pc[t] = "write" /\\ n' = $nval /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED <<x, y>>
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == \\/ \\E t \\in Threads : Test(t) \\/ Write(t)
        \\/ Done
Spec == Init /\\ [][Next]_vars
\\* The write never happens.
NoWrite == n = 0
====
"""


def _confirm(tmp_path: Path, pkg: str, code: str, spec: str, modfile: str | None = None):
    (tmp_path / pkg).mkdir()
    (tmp_path / pkg / "__init__.py").write_text("")
    import re
    modfile = modfile or ("both" if pkg == "bpkg" else "cmp")
    (tmp_path / pkg / f"{modfile}.py").write_text(code)
    d = tmp_path / pkg / ".deixon"
    d.mkdir()
    name = re.search(r"---- MODULE (\w+)", spec).group(1)
    (d / f"{name}.tla").write_text(spec)
    (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoWrite\n")
    index = build_index(tmp_path)
    run = run_tlc(d / f"{name}.tla", d / f"{name}.cfg")
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg",
                                  runtime="cpython-gil", facts=concurrency_facts(index))


def _branch(c):
    return [e for e in c.effects if e.kind == "branch"]


def test_conjunct_failing_is_refuted_naming_it(tmp_path):
    c = _confirm(tmp_path, "bpkg", CONJ_CODE, Template(CONJ_SPEC).substitute(
        a0="FALSE", b0="TRUE", fn="run", testline="if self.a and self.b:", writeline="self.n = 1", nval="1"))
    assert c.verdict == "refuted"
    assert len(_branch(c)) == 1
    assert "conjunct `self.a` fails (a = FALSE)" in _branch(c)[0].reason


def test_conjunct_holding_is_silent(tmp_path):
    c = _confirm(tmp_path, "bpkg", CONJ_CODE, Template(CONJ_SPEC).substitute(
        a0="TRUE", b0="TRUE", fn="run", testline="if self.a and self.b:", writeline="self.n = 1", nval="1"))
    assert _branch(c) == []


def test_disjunction_abstains(tmp_path):
    c = _confirm(tmp_path, "bpkg", CONJ_CODE, Template(CONJ_SPEC).substitute(
        a0="FALSE", b0="FALSE", fn="either", testline="if self.a or self.b:",
        writeline="self.n = 2", nval="2"))
    assert _branch(c) == []


def test_repeated_single_read_stays_fgs_silence(tmp_path):
    c = _confirm(tmp_path, "bpkg", CONJ_CODE, Template(CONJ_SPEC).substitute(
        a0="FALSE", b0="TRUE", fn="twice", testline="if self.a and self.a:",
        writeline="self.n = 3", nval="3"))
    assert _branch(c) == []


def test_comparison_failing_is_refuted(tmp_path):
    c = _confirm(tmp_path, "cpkg", CMP_CODE, Template(CMP_SPEC).substitute(
        x0="0", y0="1", fn="run", testline="if self.x == self.y:", writeline="self.n = 1", nval="1"))
    assert c.verdict == "refuted"
    assert len(_branch(c)) == 1
    assert "runs the comparison `self.x == self.y`" in _branch(c)[0].reason


def test_comparison_holding_is_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", CMP_CODE, Template(CMP_SPEC).substitute(
        x0="1", y0="1", fn="run", testline="if self.x == self.y:", writeline="self.n = 1", nval="1"))
    assert _branch(c) == []


def test_not_equal_failing_in_the_else_is_refuted(tmp_path):
    c = _confirm(tmp_path, "cpkg", CMP_CODE, Template(CMP_SPEC).substitute(
        x0="0", y0="1", fn="run_ne", testline="if self.x != self.y:", writeline="self.n = 2", nval="2"))
    assert c.verdict == "refuted"
    assert len(_branch(c)) == 1


def test_unmapped_side_abstains(tmp_path):
    c = _confirm(tmp_path, "cpkg", CMP_CODE, Template(CMP_SPEC).substitute(
        x0="0", y0="1", fn="run_local", testline="if self.x == other:", writeline="self.n = 3", nval="3"))
    assert _branch(c) == []


def test_b4_names_bc2_coverage_and_remainders():
    from deixon_engine.confirm import BRANCHES
    text = " ".join(BRANCHES.split())
    for s in ("conjunction over mapped fields", "comparing two mapped fields",
              "never-entered loop yield uncertain checks, never refutes",
              "in the entry function", "disjunctions", "unmodelled calls"):
        assert s in text, s


def test_param_side_is_not_the_field(tmp_path):
    c = _confirm(tmp_path, "cpkg", CMP_CODE, Template(CMP_SPEC).substitute(
        x0="1", y0="1", fn="run_param", testline="if y != self.y:", writeline="self.n = 5",
        nval="5"))
    assert _branch(c) == []


def test_param_conjunct_abstains(tmp_path):
    c = _confirm(tmp_path, "bpkg", CONJ_CODE, Template(CONJ_SPEC).substitute(
        a0="TRUE", b0="FALSE", fn="run_param", testline="if b and self.b:",
        writeline="self.n = 4", nval="4"))
    assert _branch(c) == []


def test_param_call_arg_is_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALL_CODE, Template(CALL_SPEC).substitute(
        f0="FALSE", fn="run_param", testline="if self.ready(flag):", writeline="self.n = 5",
        nval="5"), modfile="call")
    assert not any("calling pure" in r for r in c.reasons)


def test_literal_side_stays_fg6s(tmp_path):
    c = _confirm(tmp_path, "cpkg", CMP_CODE, Template(CMP_SPEC).substitute(
        x0="0", y0="1", fn="run_lit", testline="if self.x == 5:", writeline="self.n = 4", nval="4"))
    assert _branch(c) == []


CALL_CODE = '''

class Gate:
    def __init__(self):
        self.flag = False
        self.n = 0

    def ready(self, x):
        return x

    def messy(self, x):
        print(x)
        return x

    def run(self):
        if self.ready(self.flag):
            self.n = 1

    def run_messy(self):
        if self.messy(self.flag):
            self.n = 2

    def run_unknown(self):
        if unknown_fn(self.flag):
            self.n = 3

    def run_multi(self):
        if self.ready(self.flag) and self.messy(self.flag):
            self.n = 4

    def run_param(self, flag):
        if self.ready(flag):
            self.n = 5
'''

CALL_SPEC = """---- MODULE Call ----
EXTENDS Integers
VARIABLES
    \\* @code cpkg.call.Gate.flag
    flag,
    \\* @code cpkg.call.Gate.n
    n,
    pc
Threads == {"p", "q"}
vars == <<flag, n, pc>>
TypeOK == flag \\in BOOLEAN /\\ n \\in 0..4
Init == flag = $f0 /\\ n = 0 /\\ pc = [t \\in Threads |-> "test"]
\\* @code cpkg.call.Gate.$fn
\\* @at cpkg/call.py: $testline within Gate.$fn
Test(t) == /\\ pc[t] = "test" /\\ pc' = [pc EXCEPT ![t] = "write"] /\\ UNCHANGED <<flag, n>>
\\* @code cpkg.call.Gate.$fn
\\* @at cpkg/call.py: $writeline within Gate.$fn
Write(t) == /\\ pc[t] = "write" /\\ n' = $nval /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED <<flag>>
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == \\/ \\E t \\in Threads : Test(t) \\/ Write(t)
        \\/ Done
Spec == Init /\\ [][Next]_vars
\\* The write never happens.
NoWrite == n = 0
====
"""


def _guard(c):
    return [e for e in c.effects if e.kind == "guard"]


def test_pure_call_failing_is_uncertain_never_refuted(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALL_CODE, Template(CALL_SPEC).substitute(
        f0="FALSE", fn="run", testline="if self.ready(self.flag):", writeline="self.n = 1",
        nval="1"), modfile="call")
    assert c.verdict == "uncertain"
    assert any("calling pure self.ready, which fails" in e.reason for e in _guard(c))


def test_pure_call_holding_is_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALL_CODE, Template(CALL_SPEC).substitute(
        f0="TRUE", fn="run", testline="if self.ready(self.flag):", writeline="self.n = 1",
        nval="1"), modfile="call")
    assert not any("call unmodelled" in r or "calling pure" in r for r in c.reasons)


def test_impure_call_stays_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALL_CODE, Template(CALL_SPEC).substitute(
        f0="TRUE", fn="run_messy", testline="if self.messy(self.flag):", writeline="self.n = 2",
        nval="2"), modfile="call")
    assert not any("calling pure" in r for r in c.reasons)


def test_unresolvable_call_stays_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALL_CODE, Template(CALL_SPEC).substitute(
        f0="TRUE", fn="run_unknown", testline="if unknown_fn(self.flag):", writeline="self.n = 3",
        nval="3"), modfile="call")
    assert not any("calling pure" in r for r in c.reasons)


def test_several_calls_stay_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALL_CODE, Template(CALL_SPEC).substitute(
        f0="TRUE", fn="run_multi", testline="if self.ready(self.flag) and self.messy(self.flag):",
        writeline="self.n = 4", nval="4"), modfile="call")
    assert not any("calling pure" in r for r in c.reasons)


CALLEE_CODE = '''

class Svc:
    def __init__(self):
        self.ready = False
        self.n = 0

    def entry(self):
        self.work()

    def work(self):
        if self.ready:
            self.n = 1

    def direct(self):
        if self.ready:
            self.n = 2
'''

CALLEE_SPEC = """---- MODULE Callee ----
EXTENDS Integers
VARIABLES
    \\* @code cpkg.callee.Svc.ready
    ready,
    \\* @code cpkg.callee.Svc.n
    n,
    pc
Threads == {"p", "q"}
vars == <<ready, n, pc>>
TypeOK == ready \\in BOOLEAN /\\ n \\in 0..2
Init == ready = $m0 /\\ n = 0 /\\ pc = [t \\in Threads |-> "start"]
\\* @code cpkg.callee.Svc.$entryfn
\\* @at cpkg/callee.py: $entryline within Svc.$entryfn
Enter(t) == /\\ pc[t] = "start" /\\ pc' = [pc EXCEPT ![t] = "work"] /\\ UNCHANGED <<ready, n>>
\\* @code cpkg.callee.Svc.$dofn
\\* @at cpkg/callee.py: $doline within Svc.$dofn
Do(t) == /\\ pc[t] = "work" /\\ n' = $nval /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED <<ready>>
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == \\/ \\E t \\in Threads : Enter(t) \\/ Do(t)
        \\/ Done
Spec == Init /\\ [][Next]_vars
\\* The write never happens.
NoWrite == n = 0
====
"""


def test_failing_callee_guard_is_uncertain(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALLEE_CODE, Template(CALLEE_SPEC).substitute(
        m0="FALSE", entryfn="entry", entryline="self.work()", dofn="work", doline="self.n = 1",
        nval="1"), modfile="callee")
    assert c.verdict == "uncertain"
    assert any("under callee guard" in r for r in c.reasons)


def test_holding_callee_guard_is_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALLEE_CODE, Template(CALLEE_SPEC).substitute(
        m0="TRUE", entryfn="entry", entryline="self.work()", dofn="work", doline="self.n = 1",
        nval="1"), modfile="callee")
    assert not any("callee guard" in r for r in c.reasons)


def test_entry_inside_stays_b2_territory(tmp_path):
    c = _confirm(tmp_path, "cpkg", CALLEE_CODE, Template(CALLEE_SPEC).substitute(
        m0="TRUE", entryfn="direct", entryline="if self.ready:", dofn="direct",
        doline="self.n = 2", nval="2"), modfile="callee")
    assert not any("callee guard" in r for r in c.reasons)


LOOP_CODE = '''

class Loop:
    def __init__(self):
        self.items = []
        self.go = False
        self.n = 0

    def drain(self):
        for x in self.items:
            self.n = 1

    def spin(self):
        while self.go:
            self.n = 2
'''

LOOP_SPEC = """---- MODULE Loop ----
EXTENDS Integers
VARIABLES
    \\* @code cpkg.loop.Loop.items
    items,
    \\* @code cpkg.loop.Loop.go
    go,
    \\* @code cpkg.loop.Loop.n
    n,
    pc
Threads == {"p", "q"}
vars == <<items, go, n, pc>>
TypeOK == go \\in BOOLEAN /\\ n \\in 0..2
Init == items = $i0 /\\ go = $g0 /\\ n = 0 /\\ pc = [t \\in Threads |-> "start"]
\\* @code cpkg.loop.Loop.$fn
\\* @at cpkg/loop.py: $line within Loop.$fn
Do(t) == /\\ pc[t] = "start" /\\ n' = $nval /\\ pc' = [pc EXCEPT ![t] = "done"] /\\ UNCHANGED <<items, go>>
\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars
Next == \\/ \\E t \\in Threads : Do(t)
        \\/ Done
Spec == Init /\\ [][Next]_vars
\\* The write never happens.
NoWrite == n = 0
====
"""


def test_empty_loop_is_uncertain(tmp_path):
    c = _confirm(tmp_path, "cpkg", LOOP_CODE, Template(LOOP_SPEC).substitute(
        i0="<<>>", g0="FALSE", fn="drain", line="self.n = 1", nval="1"), modfile="loop")
    assert c.verdict == "uncertain"
    assert any("loop over items, empty" in r for r in c.reasons)


def test_nonempty_loop_is_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", LOOP_CODE, Template(LOOP_SPEC).substitute(
        i0="<<1>>", g0="FALSE", fn="drain", line="self.n = 1", nval="1"), modfile="loop")
    assert not any("loop over" in r for r in c.reasons)


def test_false_while_is_uncertain(tmp_path):
    c = _confirm(tmp_path, "cpkg", LOOP_CODE, Template(LOOP_SPEC).substitute(
        i0="<<>>", g0="FALSE", fn="spin", line="self.n = 2", nval="2"), modfile="loop")
    assert c.verdict == "uncertain"
    assert any("while body whose test" in r for r in c.reasons)


def test_true_while_is_silent(tmp_path):
    c = _confirm(tmp_path, "cpkg", LOOP_CODE, Template(LOOP_SPEC).substitute(
        i0="<<>>", g0="TRUE", fn="spin", line="self.n = 2", nval="2"), modfile="loop")
    assert not any("while body" in r for r in c.reasons)

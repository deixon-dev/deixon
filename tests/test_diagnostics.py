"""Write-check mismatch / untyped-call uncertainty carries a write-site diagnostic.

When a step's region never writes the tagged state (mismatch) or only an
untyped-receiver same-name call could (uncertain), the record gains a
`diagnostics` entry naming where the tagged state IS written outside the
region. Diagnostics are post-decision and outside the id hash: verdicts,
kinds and ids are byte-identical with or without them.

Every end-to-end case runs real TLC over a small package written here and
``confirm_counterexample`` over it (the code is never imported).
"""

import hashlib
import json
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import (
    _Code, _write_sites, confirm_counterexample)
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Diagnostic shapes (tests/test_diagnostics.py). Never imported or run by the tests."""


class Janitor:
    def __init__(self):
        self.halted = False

    def stop(self):
        self.halted = True


class Sweeper:
    def __init__(self):
        self.halted = False

    def stop(self):
        self.halted = True


class GivenPool:
    """One store is a Janitor, another a value nothing types."""

    def __init__(self):
        self._given = None

    @property
    def janitor(self):
        return self._given

    @janitor.setter
    def janitor(self, value):
        self._given = value

    def ensure(self):
        self.janitor = Janitor()

    def adopt(self, other):
        self.janitor = other

    def shutdown(self):
        self.janitor.stop()

    def ping(self):
        return 1
'''


def stopping(name: str, at: str, func: str) -> str:
    """One thread halts the janitor in one step; the invariant says it never halts."""
    return rf'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code diagapp.cases.Janitor.halted
    halted,
    pc

vars == <<halted, pc>>

Init == /\ halted = FALSE
        /\ pc = [t \in {{"s"}} |-> "stop"]

\* @at diagapp/cases.py: {at} within {func}
Stop(t) == /\ pc[t] = "stop"
           /\ halted' = TRUE
           /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in {{"s"}} : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in {{"s"}} : Stop(t)) \/ Done

Spec == Init /\ [][Next]_vars

NotHalted == ~halted
=============================================================================
'''


SPECS = {
    "Untyped": stopping("Untyped", "self.janitor.stop()", "GivenPool.shutdown"),
    "Misplaced": stopping("Misplaced", "return 1", "GivenPool.ping"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("diag") / "diag"
    pkg = root / "diagapp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, spec in SPECS.items():
        (d / f"{name}.tla").write_text(spec)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT NotHalted\n")
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name):
    d = app / "diagapp" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, spec, cfg, runtime="cpython-gil", facts=facts, library=[])


def effect(c):
    got = [e for e in c.effects if e.detail.get("variable") == "halted"]
    assert len(got) == 1, [e.reason for e in c.effects]
    return got[0]


def line_of(needle: str) -> int:
    return next(i for i, l in enumerate(CODE.splitlines(), 1) if needle in l)


HALTED_WRITES = {("diagapp.cases.Janitor.__init__", line_of("self.halted = False")),
                 ("diagapp.cases.Janitor.stop", line_of("self.halted = True"))}


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Untyped")
    assert "diagapp" not in sys.modules and not any(m.startswith("diagapp.") for m in sys.modules)


def test_untyped_call_uncertainty_names_the_actual_write_sites(app, index, facts):
    c = confirm(app, index, facts, "Untyped")
    e = effect(c)
    assert e.status == "uncertain", e.reason
    assert "on a receiver whose class the static facts do not know" in e.reason
    assert c.verdict == "uncertain", c.reasons
    assert len(c.diagnostics) == 1, c.diagnostics
    d = c.diagnostics[0]
    assert (d["step"], d["variable"], d["status"]) == (e.detail["step"], "halted", "uncertain")
    assert {(s["func"], s["line"]) for s in d["sites"]} == HALTED_WRITES


def test_mismatch_names_the_actual_write_sites(app, index, facts):
    c = confirm(app, index, facts, "Misplaced")
    e = effect(c)
    assert e.status == "mismatch", e.reason
    assert e.reason.startswith("abstraction mismatch")
    assert c.verdict == "mismatch", c.reasons
    assert len(c.diagnostics) == 1, c.diagnostics
    d = c.diagnostics[0]
    assert (d["step"], d["variable"], d["status"]) == (e.detail["step"], "halted", "mismatch")
    assert {(s["func"], s["line"]) for s in d["sites"]} == HALTED_WRITES


def test_diagnostics_serialize_with_the_record(app, index, facts):
    c = confirm(app, index, facts, "Misplaced")
    assert c.to_dict()["diagnostics"] == c.diagnostics != []


def test_diagnostics_do_not_enter_the_record_id(app, index, facts):
    """The id hashes the enumerated inputs only; a diagnostics-bearing record ids
    identically with diagnostics stripped (and differently with them hashed in)."""
    c = confirm(app, index, facts, "Untyped")
    assert c.diagnostics != []
    d = app / "diagapp" / ".deixon"
    texts = []
    for f in (d / "Untyped.tla", d / "Untyped.cfg", d / "Untyped.points.json"):
        try:
            texts.append(hashlib.sha256(f.read_bytes()).hexdigest())
        except OSError:
            texts.append(None)
    base = [c.subject, c.violated or c.outcome, c.schedule, c.runtime, c.locations,
            {}, texts, c.verdict, c.by_runtime, c.reasons]
    h = lambda v: hashlib.sha256(json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()[:12]
    assert c.id == h(base)
    assert c.id != h(base + [c.diagnostics])


def _code(index, facts):
    return _Code(index, facts)


def test_write_sites_excludes_the_region(index, facts):
    code = _Code(index, facts)
    stop_ln = line_of("self.halted = True")
    got = _write_sites(code, {"diagapp.cases.Janitor.halted"},
                       [("diagapp.cases.Janitor.stop", stop_ln, stop_ln + 1)])
    assert ("diagapp.cases.Janitor.__init__", line_of("self.halted = False")) in \
        {(s["func"], s["line"]) for s in got}
    assert all(not (s["func"] == "diagapp.cases.Janitor.stop" and s["line"] == stop_ln) for s in got)


def test_write_sites_lists_same_function_first(index, facts):
    code = _Code(index, facts)
    got = _write_sites(code, {"diagapp.cases.Janitor.halted"}, [("diagapp.cases.Janitor.stop", 1, 1)])
    assert [s["func"] for s in got] == ["diagapp.cases.Janitor.stop", "diagapp.cases.Janitor.__init__"]


def test_write_sites_cap_and_empty(index, facts):
    code = _Code(index, facts)
    assert len(_write_sites(code, {"diagapp.cases.Janitor.halted"}, [], cap=1)) == 1
    assert _write_sites(code, {"diagapp.cases.Nope.missing"}, []) == []

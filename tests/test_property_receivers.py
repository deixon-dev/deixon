"""Confirm could not type a receiver read through a property.

A worker pool's ``Pool.shutdown`` runs ``janitor = self.janitor; janitor.stop()``, where ``janitor`` is a property whose
getter returns ``self._janitor`` and whose setter stores its parameter there; the only value stored through the
property is a ``Janitor`` (``self.janitor = self._make_janitor()``). The index types the getter from what
``_janitor`` is assigned, but that is the setter's parameter, which no call site types, so the call stayed
unresolved and the confirmation was ``uncertain`` ("a receiver whose class the static facts
do not know").

Now (``confirm.py``, ``_More.receiver_targets``) a property getter's returns are followed to the attribute's stores,
a setter's parameter to the values stored through the property, and a local to its assigned values:

    1  ``self.janitor.stop()`` and ``j = self.janitor; j.stop()`` resolve to ``Janitor.stop``: its write passes;
    2  a getter that returns a local bound to the attribute resolves too;
    3  controls: a property holding one of two classes, or a value stored from an untyped parameter, stays
       uncertain (never a pass, never a mismatch).

Every case runs real TLC over a small package written here and ``confirm_counterexample`` over it (the code is never
imported).
"""

import sys

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Property-receiver shapes (tests/test_property_receivers.py). Never imported or run by the tests."""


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


class Pool:
    """A worker pool's shape: a lazily made janitor stored through a property setter."""

    def __init__(self):
        self._janitor = None

    @property
    def janitor(self):
        return self._janitor

    @janitor.setter
    def janitor(self, value):
        self._janitor = value

    def _make_janitor(self):
        return Janitor()

    def ensure(self):
        if self.janitor is None:
            janitor = self._make_janitor()
            self.janitor = janitor

    def shutdown(self):
        janitor = self.janitor
        if janitor is not None:
            janitor.stop()

    def shutdown_direct(self):
        self.janitor.stop()


class LocalPool:
    """The getter returns a local bound to the attribute."""

    def __init__(self):
        self._held = None

    @property
    def janitor(self):
        held = self._held
        return held

    @janitor.setter
    def janitor(self, value):
        self._held = value

    def ensure(self):
        self.janitor = Janitor()

    def shutdown(self):
        self.janitor.stop()


class TwoPool:
    """Control: the property may hold a Janitor or a Sweeper."""

    def __init__(self):
        self._either = None

    @property
    def janitor(self):
        return self._either

    @janitor.setter
    def janitor(self, value):
        self._either = value

    def ensure(self):
        self.janitor = Janitor()

    def ensure_sweeper(self):
        self.janitor = Sweeper()

    def shutdown(self):
        self.janitor.stop()


class GivenPool:
    """Control: one store is a Janitor, another a value nothing types (a parameter of an uncalled method)."""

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
'''


def stopping(name: str, at: str, func: str) -> str:
    """One thread stops the janitor in one step; the invariant says it is never halted."""
    return rf'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code propapp.cases.Janitor.halted
    halted,
    pc

vars == <<halted, pc>>

Init == /\ halted = FALSE
        /\ pc = [t \in {{"s"}} |-> "stop"]

\* @at propapp/cases.py: {at} within {func}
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
    "ViaLocal": stopping("ViaLocal", "janitor.stop()", "Pool.shutdown"),
    "Direct": stopping("Direct", "self.janitor.stop()", "Pool.shutdown_direct"),
    "GetterLocal": stopping("GetterLocal", "self.janitor.stop()", "LocalPool.shutdown"),
    "TwoTypes": stopping("TwoTypes", "self.janitor.stop()", "TwoPool.shutdown"),
    "Untyped": stopping("Untyped", "self.janitor.stop()", "GivenPool.shutdown"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("prop") / "prop"
    pkg = root / "propapp"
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
    d = app / "propapp" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, spec, cfg, runtime="cpython-gil", facts=facts, library=[])


def effect(c):
    got = [e for e in c.effects if e.detail.get("variable") == "halted"]
    assert len(got) == 1, [e.reason for e in c.effects]
    return got[0]


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Direct")
    assert "propapp" not in sys.modules and not any(m.startswith("propapp.") for m in sys.modules)


@pytest.mark.parametrize("name", ["ViaLocal", "Direct"])
def test_a_property_receiver_is_typed_through_the_setter(app, index, facts, name):
    """``janitor.stop()`` on the value of the ``janitor`` property is ``Janitor.stop``."""
    c = confirm(app, index, facts, name)
    e = effect(c)
    assert e.status == "pass", e.reason
    assert "propapp.cases.Janitor.halted" in e.reason
    assert c.verdict == "confirmed", c.reasons


def test_a_getter_returning_a_local_is_followed(app, index, facts):
    c = confirm(app, index, facts, "GetterLocal")
    e = effect(c)
    assert e.status == "pass", e.reason
    assert c.verdict == "confirmed", c.reasons


@pytest.mark.parametrize("name", ["TwoTypes", "Untyped"])
def test_control_a_receiver_of_no_one_known_class_stays_uncertain(app, index, facts, name):
    """Two classes (Janitor or Sweeper), or one store nothing types: the call is not resolved, so whether it writes
    ``halted`` is not known: uncertain, never a pass and never a mismatch."""
    c = confirm(app, index, facts, name)
    e = effect(c)
    assert e.status == "uncertain", e.reason
    assert "on a receiver whose class the static facts do not know" in e.reason
    assert c.verdict == "uncertain", c.reasons

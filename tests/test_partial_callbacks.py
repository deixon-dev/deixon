"""Confirm did not follow ``functools.partial`` callbacks to their
functions where the facts leave the call unresolved.

A job queue's ``Journal._commit`` runs ``lines, callbacks = self._lines, self._callbacks`` and then ``for callback in
callbacks: callback(failure)``; the callbacks are stored by ``Journal.append(record, on_written)``, whose callers pass
``partial(self._done_written, session, job)``. The facts' stored-callable edges do not follow the local bound by a
tuple unpack, so the call stayed unresolved and a static confirmation of the bug
was ``uncertain`` ("it makes 1 call(s) they could not resolve, which may do so").

Now (``confirm.py``, ``_More.stored_targets``) such a call resolves to the callables stored into the slot or passed
for the parameter, through ``functools.partial(f, ...)`` (also ``partial`` imported by name) and forwarding
parameters, when every stored or passed value is a known project function (or ``None``):

    1  a callback list drained through a tuple-unpacked local: ``partial`` and ``functools.partial`` both resolve;
    2  a parameter called directly, given ``partial(...)`` by its one caller, resolves;
    3  controls: a slot also given a partial of a callable nothing resolves (``partial(print, ...)``), and a
       parameter given a partial of a callable nothing resolves, stay uncertain.

Every case runs real TLC over a small package written here and ``confirm_counterexample`` over it (the code is never
imported).
"""

import sys

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Partial-callback shapes (tests/test_partial_callbacks.py). Never imported or run by the tests."""
import functools
from functools import partial


class Store:
    def __init__(self):
        self.done = False

    def mark(self, tag, failure):
        self.done = True


class Journal:
    """A job queue's shape: callbacks drained through a tuple-unpacked local."""

    def __init__(self):
        self._lines = []
        self._callbacks = []

    def append(self, record, on_written=None):
        self._lines.append(record)
        if on_written is not None:
            self._callbacks.append(on_written)

    def commit(self):
        lines, callbacks = self._lines, self._callbacks
        self._lines, self._callbacks = [], []
        for callback in callbacks:
            callback(None)


class MixedJournal:
    """Control: one caller stores a partial of a callable nothing resolves."""

    def __init__(self):
        self._pending = []

    def append(self, on_written):
        self._pending.append(on_written)

    def commit(self):
        pending, self._pending = self._pending, []
        for callback in pending:
            callback(None)


class Runner:
    def run_with(self, cb):
        cb(None)

    def run_other(self, cb):
        cb(None)


class Server:
    def __init__(self):
        self.store = Store()
        self.journal = Journal()
        self.mixed = MixedJournal()
        self.runner = Runner()

    def put(self, record):
        self.journal.append(record, partial(self.store.mark, "put"))

    def defer(self, record):
        self.journal.append(record, functools.partial(self.store.mark, "defer"))

    def bury(self, record):
        self.journal.append(record)

    def mixed_put(self):
        self.mixed.append(partial(self.store.mark, "mixed"))
        self.mixed.append(partial(print, "mixed"))

    def go(self):
        self.runner.run_with(partial(self.store.mark, "go"))

    def go_other(self):
        self.runner.run_other(partial(print, "other"))
'''


def committing(name: str, at: str, func: str) -> str:
    """One thread runs the commit in one step; the invariant says the store is never marked done."""
    return rf'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code partialapp.cases.Store.done
    done,
    pc

vars == <<done, pc>>

Init == /\ done = FALSE
        /\ pc = [t \in {{"c"}} |-> "commit"]

\* @at partialapp/cases.py: {at} within {func}
Commit(t) == /\ pc[t] = "commit"
             /\ done' = TRUE
             /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in {{"c"}} : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in {{"c"}} : Commit(t)) \/ Done

Spec == Init /\ [][Next]_vars

NotDone == ~done
=============================================================================
'''


SPECS = {
    "Slot": committing("Slot", "for callback in callbacks:", "Journal.commit"),
    "Param": committing("Param", "cb(None)", "Runner.run_with"),
    "MixedSlot": committing("MixedSlot", "for callback in pending:", "MixedJournal.commit"),
    "OtherParam": committing("OtherParam", "cb(None)", "Runner.run_other"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("partial") / "partial"
    pkg = root / "partialapp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, spec in SPECS.items():
        (d / f"{name}.tla").write_text(spec)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT NotDone\n")
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name):
    d = app / "partialapp" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, spec, cfg, runtime="cpython-gil", facts=facts, library=[])


def effect(c):
    got = [e for e in c.effects if e.detail.get("variable") == "done"]
    assert len(got) == 1, [e.reason for e in c.effects]
    return got[0]


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Slot")
    assert "partialapp" not in sys.modules and not any(m.startswith("partialapp.") for m in sys.modules)


def test_partial_callbacks_drained_through_an_unpacked_local_resolve(app, index, facts):
    """``callback(None)`` runs the partials ``put`` and ``defer`` stored (``partial`` and
    ``functools.partial``), so the step writes ``Store.done``; ``bury`` stores no callback (the default ``None``)."""
    c = confirm(app, index, facts, "Slot")
    e = effect(c)
    assert e.status == "pass", e.reason
    assert "partialapp.cases.Store.done" in e.reason
    assert c.verdict == "confirmed", c.reasons


def test_a_called_parameter_given_a_partial_resolves(app, index, facts):
    c = confirm(app, index, facts, "Param")
    e = effect(c)
    assert e.status == "pass", e.reason
    assert c.verdict == "confirmed", c.reasons


@pytest.mark.parametrize("name", ["MixedSlot", "OtherParam"])
def test_control_a_partial_of_an_unresolvable_callable_stays_uncertain(app, index, facts, name):
    """``partial(print, ...)``: what the call runs is not all known, so it stays unresolved: uncertain, never a pass
    and never a mismatch."""
    c = confirm(app, index, facts, name)
    e = effect(c)
    assert e.status == "uncertain", e.reason
    assert "could not resolve" in e.reason
    assert c.verdict == "uncertain", c.reasons

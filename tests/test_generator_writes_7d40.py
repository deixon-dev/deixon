"""A task-queue consumer's ``_ConsumerThread.close()`` calls
``self.requeue_messages(m for _, m in iter_queue(self.delay_queue))``. ``iter_queue`` takes items off the queue with
``get_nowait()``, but only when the generator is iterated, and that happens inside the broker consumer's
``requeue()``. confirm gave ``mismatch`` ("never writes ... delay_queue") on two real bugs.

Now (``confirm.py``, ``_generator_writes``): a write made by the body of a generator created in a step's region and
iterated by a call there is a write of the region, followed into the consumer only as far as the facts resolve:

    1  a generator passed to a resolved call that iterates it (through another project function) writes the queue;
    2  a generator iterated by a ``for`` in the region writes it too;
    3  a generator whose consumer the facts cannot resolve is uncertain, never confirmed and never a mismatch;
    4  controls: a generator stored and never iterated, or passed to a resolved call that never iterates it,
       is still a mismatch.

Every case runs real TLC over a small package written here and ``confirm_counterexample`` over it (the code is never
imported).
"""

import sys

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Generator-write shapes (tests/test_generator_writes_7d40.py). Never imported or run by the tests."""
from queue import Empty, Queue


def iter_queue(queue):
    """dramatiq.common.iter_queue: takes items off the queue, lazily."""
    while True:
        try:
            yield queue.get_nowait()
        except Empty:
            break


class Sink:
    """The broker consumer: requeue() iterates what it is given, ignore() never does."""

    def requeue(self, messages):
        ids = [m for m in messages]
        return ids

    def ignore(self, messages):
        return None


class Forwarder:
    """Hands the messages on to a target whose class nothing tells."""

    def __init__(self, target):
        self.target = target

    def forward(self, messages):
        self.target.requeue(messages)


class Consumer:
    def __init__(self, target):
        self.delay = Queue()
        self.work = Queue()
        self.sink = Sink()
        self.fwd = Forwarder(target)
        self.pending = None

    def requeue_messages(self, messages):
        self.sink.requeue(messages)

    # dramatiq's shape: a generator expression over iter_queue, iterated by a resolved consumer two calls down
    def close(self):
        self.requeue_messages(m for m in iter_queue(self.delay))

    # a for loop over the generator function's call
    def drain(self):
        for m in iter_queue(self.delay):
            print(m)

    # the consumer is a call the facts cannot resolve (an untyped receiver)
    def close_forward(self):
        self.fwd.forward(m for m in iter_queue(self.delay))

    # controls: never iterated in the region
    def close_store(self):
        self.pending = (m for m in iter_queue(self.delay))

    def close_ignore(self):
        self.sink.ignore(m for m in iter_queue(self.delay))

    # a second queue through iter_queue, as dramatiq's work_queue: its parameter is no one attribute's alias
    def flush_work(self):
        for m in iter_queue(self.work):
            print(m)
'''


def drained(name: str, at: str, func: str) -> str:
    """One thread takes every item off the delay queue in one step; the invariant says the queue is never empty."""
    return rf'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code taskapp.cases.Consumer.delay
    queued,
    pc

vars == <<queued, pc>>

Init == /\ queued = 2
        /\ pc = [t \in {{"c"}} |-> "close"]

\* @at taskapp/cases.py: {at} within {func}
Close(t) == /\ pc[t] = "close"
            /\ queued' = 0
            /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in {{"c"}} : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in {{"c"}} : Close(t)) \/ Done

Spec == Init /\ [][Next]_vars

NotEmpty == queued > 0
=============================================================================
'''


SPECS = {
    "Resolved": drained("Resolved", "self.requeue_messages(m for m in iter_queue(self.delay))", "Consumer.close"),
    "ForLoop": drained("ForLoop", "for m in iter_queue(self.delay):", "Consumer.drain"),
    "Unresolved": drained("Unresolved", "self.fwd.forward(m for m in iter_queue(self.delay))",
                          "Consumer.close_forward"),
    "Stored": drained("Stored", "self.pending = (m for m in iter_queue(self.delay))", "Consumer.close_store"),
    "Ignored": drained("Ignored", "self.sink.ignore(m for m in iter_queue(self.delay))", "Consumer.close_ignore"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("genwrites") / "task"
    pkg = root / "taskapp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, spec in SPECS.items():
        (d / f"{name}.tla").write_text(spec)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT NotEmpty\n")
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name):
    d = app / "taskapp" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, spec, cfg, runtime="cpython-gil", facts=facts, library=[])


def effect(c):
    got = [e for e in c.effects if e.detail.get("variable") == "queued"]
    assert len(got) == 1, [e.reason for e in c.effects]
    return got[0]


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Resolved")
    assert "taskapp" not in sys.modules and not any(m.startswith("taskapp.") for m in sys.modules)


def test_generator_iterated_by_a_resolved_consumer_writes_the_queue(app, index, facts):
    """The generator expression's source ``iter_queue(self.delay)`` takes items
    with ``get_nowait()`` when ``Sink.requeue`` iterates it, two calls down from the step's line."""
    c = confirm(app, index, facts, "Resolved")
    e = effect(c)
    assert e.status == "pass", e.reason
    assert "taskapp.cases.Consumer.delay" in e.reason
    assert "taskapp.cases.Sink.requeue iterates it" in e.reason
    assert e.detail.get("generator") == "taskapp.cases.Consumer.close:48"
    assert any("generator" in a and "Sink.requeue" in a for a in c.assumptions), c.assumptions
    assert c.verdict == "confirmed", c.reasons


def test_generator_iterated_by_a_for_loop_writes_the_queue(app, index, facts):
    c = confirm(app, index, facts, "ForLoop")
    e = effect(c)
    assert e.status == "pass", e.reason
    assert "for loop at line 52 iterates it" in e.reason


def test_generator_with_an_unresolved_consumer_is_uncertain(app, index, facts):
    """``Forwarder.forward`` passes the generator to ``self.target.requeue``, whose receiver's class nothing tells:
    whether it is iterated is not known. Neither a pass nor a mismatch."""
    c = confirm(app, index, facts, "Unresolved")
    e = effect(c)
    assert e.status == "uncertain", e.reason
    assert "whether it runs there is not known" in e.reason
    assert "self.target.requeue" in e.reason and "could not resolve" in e.reason
    assert c.verdict == "uncertain", c.reasons


@pytest.mark.parametrize("name", ["Stored", "Ignored"])
def test_control_generator_never_iterated_is_still_a_mismatch(app, index, facts, name):
    """Stored in an attribute, or passed to ``Sink.ignore`` (resolved, never iterates it): the body never runs in
    the region, so nothing there takes items off the queue."""
    c = confirm(app, index, facts, name)
    e = effect(c)
    assert e.status == "mismatch", e.reason
    assert "never writes taskapp.cases.Consumer.delay" in e.reason
    assert c.verdict == "mismatch", c.reasons

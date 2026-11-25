"""A wrong-direction verdict and its cause. A control-socket thread reads ``num_workers`` through a property getter
(``worker_add``, the read step's ``@at``) and stores through the setter (``_set_num_workers``; the write step's
``@at`` on ``self._num_workers = value``). confirm refuted the GIL runtime: the check-to-use span came from the
facts' accesses, and the only ``_num_workers`` read before the pause was the setter's own ``old_value =
self._num_workers``, one line above the store. The real window runs from the getter's read across the setter's
entry (a Python call: a switch point). The lost update happens unforced under the GIL.

Now (``confirm.py``, ``_step_path``): a refutation must also hold for the model's own window, the paused thread's
whole path from its step's location to its next step's, calls between them included:

    1  a switch (or suspension) point anywhere on that path keeps the GIL (or loop) schedule possible: uncertain;
    2  a path that cannot be established statically (different functions with no resolved call between them, a
       property among them) is uncertain, never refuted;
    3  adjacent plain attribute operations with no call between them are still refuted (free-threaded only).

Every case runs real TLC over a small package written here and ``confirm_counterexample`` over it (the code is never
imported).
"""

import sys

import pytest

import deixon_engine.confirm as confirm_mod
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Step-path shapes (tests/test_confirm_5c0c.py). Never imported or run by the tests."""
import asyncio


def note(value):
    return value


class Arbiter:
    """A server's num_workers: a property whose setter re-reads the attribute before it stores."""

    def __init__(self):
        self._num = 1
        self.count = 0
        self.total = 0

    def _get_num(self):
        return self._num

    def _set_num(self, value):
        old = self._num
        self._num = value
        note(old)
    num = property(_get_num, _set_num)

    # the control: the read and the store are adjacent plain attribute operations, no call between them
    def bump(self):
        v = self.count
        self.count = v + 1

    # the same function: the stored value comes from the first read; a re-read after a call is not what is stored
    def reread(self):
        v = self.total
        note(v)
        before = self.total
        self.total = v + 1
        note(before)

    # a call the facts cannot follow (getattr): no resolved path from the read to the store
    def dynamic(self):
        cur = self.total
        handler = getattr(self, "_finish")
        handler(cur)

    def _finish(self, cur):
        before = self.total
        self.total = cur + 1
        note(before)

    # a resolved call on the read's own line: the callee's entry lies on the path
    def direct(self):
        self._finish2(self.total)

    def _finish2(self, cur):
        before = self.total
        self.total = cur + 1
        note(before)

    # the read step's location is a call; the thread's first read of the item is inside the callee, after its entry
    def outer(self):
        self._inner()

    def _inner(self):
        v = self.count
        self.count = v + 1


class Handlers:
    def __init__(self, arbiter: Arbiter):
        self.arbiter = arbiter

    def add(self):
        old = self.arbiter.num
        self.arbiter.num += 1
        return old


class Holder:
    """A lock recipe's orphan: a torn pair of writes after a call. The window that matters starts at
    the write the interrupting thread reads, not at the step's location."""

    def __init__(self):
        self.held = True
        self.node = "a"

    def release(self):
        note(self)
        self.held = False
        self.node = None

    def acquire(self):
        if not self.held:
            self.node = "b"
            self.held = True


class Box:
    """The one-loop analogue of ``reread``: the stored value comes from the read before the await."""

    def __init__(self):
        self.total = 0

    async def areread(self):
        v = self.total
        await asyncio.sleep(0)
        before = self.total
        self.total = v + 1
        note(before)
'''


def lost_update(name: str, tag: str, read: str, read_fn: str, write: str, write_fn: str, loop: bool = False) -> str:
    """Two threads (or tasks) each read the item (R) and store what they read plus one (W): a lost update needs one
    paused between its R and its W while the other runs both."""
    loop_tag = "\\* @loop L: Threads\n" if loop else ""
    return rf'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code {tag}
    val,
    \* @ghost
    tmp,
    pc

{loop_tag}Threads == {{"a", "b"}}

vars == <<val, tmp, pc>>

Init == /\ val = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> "r"]

\* @at sockapp/cases.py: {read} within {read_fn}
R(t) == /\ pc[t] = "r"
        /\ tmp' = [tmp EXCEPT ![t] = val]
        /\ pc' = [pc EXCEPT ![t] = "w"]
        /\ UNCHANGED val

\* @at sockapp/cases.py: {write} within {write_fn}
W(t) == /\ pc[t] = "w"
        /\ val' = tmp[t] + 1
        /\ pc' = [pc EXCEPT ![t] = "done"]
        /\ UNCHANGED tmp

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in Threads : R(t) \/ W(t)) \/ Done

Spec == Init /\ [][Next]_vars

NoLostUpdate == (\A t \in Threads : pc[t] = "done") => val = 2
=============================================================================
'''


TORN = r'''---------------------------- MODULE Torn ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code sockapp.cases.Holder.held
    held,
    \* @code sockapp.cases.Holder.node
    node,
    pc

vars == <<held, node, pc>>

Init == /\ held = TRUE
        /\ node = "a"
        /\ pc = [t \in {1, 2} |-> IF t = 1 THEN "rel" ELSE "acq"]

\* @at sockapp/cases.py: note(self) within Holder.release
Rel(t) == /\ t = 1 /\ pc[t] = "rel"
          /\ held' = FALSE
          /\ pc' = [pc EXCEPT ![t] = "relnode"]
          /\ UNCHANGED node

\* @at sockapp/cases.py: self.node = None within Holder.release
RelNode(t) == /\ t = 1 /\ pc[t] = "relnode"
              /\ node' = "none"
              /\ pc' = [pc EXCEPT ![t] = "done"]
              /\ UNCHANGED held

\* @at sockapp/cases.py: if not self.held: within Holder.acquire
Acq(t) == /\ t = 2 /\ pc[t] = "acq" /\ pc[1] # "rel"
          /\ IF ~held THEN held' = TRUE /\ node' = "b" ELSE UNCHANGED <<held, node>>
          /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in {1, 2} : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in {1, 2} : Rel(t) \/ RelNode(t) \/ Acq(t)) \/ Done

Spec == Init /\ [][Next]_vars

NoOrphan == (\A t \in {1, 2} : pc[t] = "done") => (held => node # "none")
=============================================================================
'''


SPECS = {
    # read through the getter, the store's @at inside the setter
    "PropertySetter": lost_update("PropertySetter", "sockapp.cases.Arbiter._num", "old = self.arbiter.num",
                                  "Handlers.add", "self._num = value", "Arbiter._set_num"),
    # the control: v = self.count / self.count = v + 1
    "Adjacent": lost_update("Adjacent", "sockapp.cases.Arbiter.count", "v = self.count", "Arbiter.bump",
                            "self.count = v + 1", "Arbiter.bump"),
    "CallFirst": lost_update("CallFirst", "sockapp.cases.Arbiter.count", "self._inner()", "Arbiter.outer",
                             "self.count = v + 1", "Arbiter._inner"),
    "Reread": lost_update("Reread", "sockapp.cases.Arbiter.total", "v = self.total", "Arbiter.reread",
                          "self.total = v + 1", "Arbiter.reread"),
    "Dynamic": lost_update("Dynamic", "sockapp.cases.Arbiter.total", "cur = self.total", "Arbiter.dynamic",
                           "self.total = cur + 1", "Arbiter._finish"),
    "Direct": lost_update("Direct", "sockapp.cases.Arbiter.total", "self._finish2(self.total)", "Arbiter.direct",
                          "self.total = cur + 1", "Arbiter._finish2"),
    "LoopReread": lost_update("LoopReread", "sockapp.cases.Box.total", "v = self.total", "Box.areread",
                              "self.total = v + 1", "Box.areread", loop=True),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("steppath") / "sock"
    pkg = root / "sockapp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, spec in SPECS.items():
        (d / f"{name}.tla").write_text(spec)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoLostUpdate\n")
    (d / "Torn.tla").write_text(TORN)
    (d / "Torn.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoOrphan\n")
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


_RUNS: dict = {}


def confirm(app, index, facts, name, runtime="cpython-gil"):
    d = app / "sockapp" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    if name not in _RUNS:
        run = run_tlc(spec, cfg)
        assert run.outcome == "invariant", (name, run.outcome, run.message)
        _RUNS[name] = run
    return confirm_counterexample(index, _RUNS[name], spec, cfg, runtime=runtime, facts=facts, library=[])


def switches(c) -> list:
    return [ch for p in c.preemptions for ch in p.checks if ch.kind == "switch"]


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "Adjacent")
    assert "sockapp" not in sys.modules and not any(m.startswith("sockapp.") for m in sys.modules)


def test_property_setter_store_is_not_refuted(app, index, facts):
    """The read through the getter in Handlers.add, the store's @at inside the setter. The
    setter's own re-read (``old = self._num``) is one line above the store with no switch point between, but the
    path from the read to the store crosses the property call: never refuted on the GIL."""
    c = confirm(app, index, facts, "PropertySetter")
    assert c.verdict != "refuted", c.reasons
    sw = [x for x in switches(c) if x.detail.get("trace_gil") == "unreachable"]
    assert sw, [x.reason for x in switches(c)]
    assert all(x.status != "refuted" for x in switches(c)), [x.reason for x in switches(c)]
    assert any(x.detail.get("step_path") == "unknown" for x in sw), [x.detail for x in sw]
    why = next(x.reason for x in sw if x.detail.get("step_path") == "unknown")
    assert "uncertain (GIL)" in why
    assert "cannot be established" in why and "Handlers.add" in why and "Arbiter._set_num" in why
    unk = confirm(app, index, facts, "PropertySetter", runtime="unknown")
    assert unk.by_runtime.get("cpython-gil") != "refuted", unk.by_runtime


def test_control_adjacent_plain_attribute_ops_still_refuted(app, index, facts):
    """`v = self.count` then `self.count = v + 1`: no call between the read and the store, on the check-to-use span
    and on the whole path: free-threaded only."""
    c = confirm(app, index, facts, "Adjacent")
    assert c.verdict == "refuted", c.reasons
    ref = [x for x in switches(c) if x.status == "refuted"]
    assert ref and ref[0].detail.get("finding_gil") == "refuted"
    assert "real only on free-threaded Python" in ref[0].reason
    assert "the whole path from the step's location to the next one's" in ref[0].reason
    free = confirm(app, index, facts, "Adjacent", runtime="cpython-free-threaded")
    assert free.verdict != "refuted"


def test_cross_function_window_with_no_resolved_path_is_uncertain(app, index, facts):
    """The read in dynamic(), the store in _finish(), reached through getattr: the facts resolve no call between
    them, so the path is not known. The callee's re-read before its store is no refutation."""
    c = confirm(app, index, facts, "Dynamic")
    assert c.verdict != "refuted", c.reasons
    sw = [x for x in switches(c) if x.detail.get("step_path") == "unknown"]
    assert sw and all(x.status == "uncertain" for x in sw), [(x.status, x.reason) for x in switches(c)]
    assert "cannot be established" in sw[0].reason and "Arbiter.dynamic" in sw[0].reason


def test_a_resolved_call_on_the_path_is_a_switch_point(app, index, facts):
    """``self._finish2(self.total)``: the read, then the call into _finish2 (its entry is a switch point), then the
    callee's re-read and store. The path holds the call: uncertain (GIL), naming the switch point."""
    c = confirm(app, index, facts, "Direct")
    assert c.verdict != "refuted", c.reasons
    sw = [x for x in switches(c) if x.detail.get("step_path") == "switch"]
    assert sw and all(x.status == "uncertain" for x in sw), [(x.status, x.reason, x.detail) for x in switches(c)]
    assert "switch point lies on the path" in sw[0].reason


def test_same_function_reread_after_a_call_is_not_refuted(app, index, facts):
    """The stored value comes from the first read; the re-read just before the store is not what is stored. The
    path from the read step's line to the store crosses ``note(v)``, a call into Python code."""
    c = confirm(app, index, facts, "Reread")
    assert c.verdict != "refuted", c.reasons
    sw = [x for x in switches(c) if x.detail.get("step_path") == "switch"]
    assert sw, [(x.status, x.reason, x.detail) for x in switches(c)]
    assert "note" in sw[0].reason


def test_one_loop_reread_after_an_await_is_not_refuted(app, index, facts):
    """The asyncio analogue: tasks of one loop, the read, ``await asyncio.sleep(0)``, a re-read and the store of the
    first read's value. The task's path suspends between its read and its store."""
    c = confirm(app, index, facts, "LoopReread", runtime="cpython-free-threaded")
    assert c.verdict != "refuted", c.reasons
    sw = [x for x in switches(c) if x.detail.get("step_path") == "suspends"]
    assert sw and all(x.status == "uncertain" for x in sw), [(x.status, x.reason, x.detail) for x in switches(c)]
    assert "suspension point lies on the path" in sw[0].reason


def test_control_a_call_before_the_first_read_does_not_count(app, index, facts):
    """The read step's @at is ``self._inner()`` in outer(); the thread first reads ``count`` inside _inner, after
    the call's entry, and stores right after. A switch at the entry shows the thread the interrupting write before it
    reads, so the path that matters starts at that first read: no switch point, still refuted."""
    c = confirm(app, index, facts, "CallFirst")
    assert c.verdict == "refuted", c.reasons
    ref = [x for x in switches(c) if x.status == "refuted"]
    assert ref and "its first read of an item the interrupting steps write" in ref[0].reason, [x.reason for x in ref]


def test_control_a_torn_pair_of_writes_after_a_call_still_refuted(app, index, facts):
    """The lock-recipe shape (expected refuted): the step's location is a call, then ``self.held = False`` and
    ``self.node = None``. The interrupting thread reads ``held``; the state it must see lies between the two writes,
    a window with no switch point. The call before the first write is not on that window: still refuted."""
    c = confirm(app, index, facts, "Torn")
    assert c.verdict == "refuted", c.reasons
    ref = [x for x in switches(c) if x.status == "refuted"]
    assert ref and "no schedule under the GIL exposes the state between its two effects" in ref[0].reason
    assert "path from the step's location" not in ref[0].reason


def test_rule_off_refutes_the_property_case(app, index, facts, monkeypatch):
    """The rule carries the fix: with ``_step_path`` answering "no switch point" the shape is refuted
    again, as on the engine before the step-path rule."""
    monkeypatch.setattr(confirm_mod, "_step_path", lambda *a, **k: (False, "rule off"))
    c = confirm(app, index, facts, "PropertySetter")
    assert c.verdict == "refuted", c.reasons

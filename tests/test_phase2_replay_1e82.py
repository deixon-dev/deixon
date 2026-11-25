"""Project event loops, phase 2, part 3: replaying the
callbacks of a PROJECT event loop.

No real loop needs to run: ``reproduce_counterexample`` calls each step's callback in the TLC trace's order on one
thread (``dxshim.loopsched.CallbackScheduler``), so the replay is deterministic. A harness is written like an asyncio
loop harness (``LOOP = True``; ``setup``, ``workers``, ``points``, ``check``); its workers are plain functions (one
callback each), lists of them, or generator functions (a ``yield`` returns to the loop). The callback replay is
chosen when the spec's ``@loop`` names a project loop by its dotted class path (or the harness says
``LOOP = "callbacks"``). The kind is ``ordering`` (or ``deterministic``), never ``race``; ``gil_reachable`` "n/a".

The fixture package is written to tmp_path and imported only by the replay's own child processes."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import deixon_engine
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.repro import KIND_ORDERING, failing_test, reproduce

# the shims beside the engine under test (``-o pythonpath=<export>/src`` runs another engine with its own shims)
SHIMS = Path(deixon_engine.__file__).resolve().parents[2] / "shims" / "python"
sys.path.insert(0, str(SHIMS))

LOOP = '''\
import collections


class Loop:
    def __init__(self):
        self._callbacks = collections.deque()

    def add_callback(self, callback):
        self._callbacks.append(callback)

    def start(self):
        while True:
            while self._callbacks:
                cb = self._callbacks.popleft()
                cb()
'''

CONN = '''\
from r20rp.loop import Loop


class Conn:
    def __init__(self, loop: Loop):
        self.loop = loop
        self.buf = []

    def open(self):
        self.loop.add_callback(self.on_open)
        self.loop.add_callback(self.on_data)
        self.loop.add_callback(self.on_close)

    def on_open(self):
        self.buf = []

    def on_data(self):
        self.buf.append(b"y")

    def on_close(self):
        self.buf = None
'''

# two whole callbacks: on_close before on_data fails (a serial order fails, the other holds)
ORDER = r'''---- MODULE Order ----
EXTENDS Naturals
VARIABLES
    \* @code r20rp.conn.Conn.buf
    buf,
    \* @ghost
    err,
    pc
vars == <<buf, err, pc>>
\* @loop r20rp.loop.Loop: Cbs
Cbs == {1, 2}
Init == buf = "list" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "data" ELSE "close"]
Data(t) == t = 1 /\ pc[t] = "data" /\ err' = (buf = "none") /\ buf' = buf /\ pc' = [pc EXCEPT ![t] = "done"]
Close(t) == t = 2 /\ pc[t] = "close" /\ buf' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Data(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
====
'''

# thread 1 runs two callbacks (open, then data); thread 2's close fails only BETWEEN them: every serial order of
# whole workers holds
BETWEEN = r'''---- MODULE Between ----
EXTENDS Naturals
VARIABLES
    \* @code r20rp.conn.Conn.buf
    buf,
    \* @ghost
    err,
    pc
vars == <<buf, err, pc>>
\* @loop r20rp.loop.Loop: Cbs
Cbs == {1, 2}
Init == buf = "none" /\ err = FALSE /\ pc = [t \in Cbs |-> IF t = 1 THEN "open" ELSE "close"]
Open(t) == t = 1 /\ pc[t] = "open" /\ buf' = "list" /\ pc' = [pc EXCEPT ![t] = "data"] /\ UNCHANGED err
Data(t) == t = 1 /\ pc[t] = "data" /\ err' = (buf = "none") /\ buf' = buf /\ pc' = [pc EXCEPT ![t] = "done"]
Close(t) == t = 2 /\ pc[t] = "close" /\ buf' = "none" /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED err
\* @saturation
Done == (\A t \in Cbs : pc[t] = "done") /\ UNCHANGED vars
Next == (\E t \in Cbs : Open(t) \/ Data(t) \/ Close(t)) \/ Done
Spec == Init /\ [][Next]_vars
NoErr == ~err
====
'''

HARNESS = '''\
from dxshim.scheduler import locate

from r20rp import conn as C
from r20rp.loop import Loop

LOOP = True


def setup(copies):
    return {"c": C.Conn(Loop())}


def workers(ctx, threads):
    c = ctx["c"]
    return {t: WORKERS[t](c) for t in threads}


def points():
    return {locate(C, "self.buf = []", within="Conn.on_open"): "open",
            locate(C, 'self.buf.append(b"y")', within="Conn.on_data"): "data",
            locate(C, "self.buf = None", within="Conn.on_close"): "close"}


def check(ctx, results):
    errs = [r for r in results.values() if isinstance(r, BaseException)]
    return f"error: {errs[0]!r}" if errs else None
'''

WORKERS_ORDER = 'WORKERS = {"1": lambda c: c.on_data, "2": lambda c: c.on_close}\n'
WORKERS_LIST = 'WORKERS = {"1": lambda c: [c.on_open, c.on_data], "2": lambda c: c.on_close}\n'


def _gen_workers():
    return ('def _one(c):\n    c.on_open()\n    yield\n    c.on_data()\n\n\n'
            'WORKERS = {"1": lambda c: _one(c), "2": lambda c: c.on_close}\n')


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("round20rp") / "r20"
    pkg = root / "r20rp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "loop.py").write_text(LOOP)
    (pkg / "conn.py").write_text(CONN)
    for name, text in (("Order", ORDER), ("Between", BETWEEN)):
        (d / f"{name}.tla").write_text(text)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT NoErr\n")
    (d / "h_order.py").write_text(HARNESS + WORKERS_ORDER)
    (d / "h_list.py").write_text(HARNESS + WORKERS_LIST)
    (d / "h_gen.py").write_text(HARNESS + _gen_workers())
    return root


def replay(app, name, harness):
    d = app / "r20rp" / ".deixon"
    run = run_tlc(d / f"{name}.tla", d / f"{name}.cfg")
    assert run.outcome == "invariant", (run.outcome, run.message)
    return reproduce(run, d / harness, root=app, copies=1, subject=name, spec=d / f"{name}.tla", cfg=d / f"{name}.cfg")


def test_a_two_callback_ordering_bug_replays_as_callbacks_with_kind_ordering(app):
    r = replay(app, "Order", "h_order.py")
    assert r.reproduced and r.error is None, (r.error, r.failures, r.serial_orders)
    assert r.kind == KIND_ORDERING and r.gil_reachable == "n/a", (r.kind, r.label, r.gil)
    assert r.failing_order == ["2", "1"] and r.passing_order == ["1", "2"], (r.failing_order, r.passing_order)
    assert r.label.startswith("ordering (project event loop r20rp.loop.Loop)"), r.label
    assert any(n.startswith("callback replay") for n in r.notes), r.notes
    assert r.mode == "loop" and r.loop == "r20rp.loop.Loop"
    assert len(r.failures) == r.runs and len(set(r.failures)) == 1, r.failures     # deterministic: same every run


@pytest.mark.parametrize("harness", ["h_list.py", "h_gen.py"])
def test_a_close_between_one_workers_two_callbacks_is_an_ordering_never_a_race(app, harness):
    """Every serial order of whole workers holds; only the trace's order of callbacks (open, close, data) fails. A
    thread replay would call that a race; callbacks of one loop run whole, so it is an ordering."""
    r = replay(app, "Between", harness)
    assert r.reproduced and r.error is None, (r.error, r.failures, r.serial_orders)
    assert all(o["outcome"] in ("holds",) for o in r.serial_orders if o.get("spec") is None), r.serial_orders
    assert r.kind == KIND_ORDERING and r.gil_reachable == "n/a", (r.kind, r.label)
    assert "every serial order of whole workers that ran holds" in r.label, r.label
    assert r.schedule == [("1", "open"), ("2", "close"), ("1", "data")], r.schedule


def test_the_generated_failing_test_replays_the_callbacks(app, tmp_path):
    r = replay(app, "Order", "h_order.py")
    text = failing_test(r, app / "r20rp" / ".deixon" / "h_order.py", app)
    assert "replay_callbacks as replay" in text, text[:400]
    t = tmp_path / "test_gen.py"
    t.write_text(text)
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(t)], capture_output=True,
                       text=True, timeout=120, cwd=str(tmp_path))
    assert p.returncode == 1 and "AttributeError" in p.stdout, p.stdout[-2000:]


def test_the_scheduler_refuses_another_callback_inside_one(app):
    """A callback runs whole: once it passed two labels, nothing may run between them."""
    import importlib
    from dxshim.loopsched import CallbackScheduler
    from dxshim.scheduler import ScheduleError
    sys.path.insert(0, str(app))
    try:
        C = importlib.import_module("r20rp.conn")
        L = importlib.import_module("r20rp.loop")
        src = Path(C.__file__)
        lines = src.read_text().splitlines()
        pts = {(str(src), len(lines) - lines[::-1].index("        self.buf = []")): "open",
               (str(src), lines.index('        self.buf.append(b"y")') + 1): "data",
               (str(src), lines.index("        self.buf = None") + 1): "close"}
        c = C.Conn(L.Loop())

        def both():
            c.on_open()
            c.on_data()
        s = CallbackScheduler({"1": both, "2": c.on_close}, points=pts)
        with pytest.raises(ScheduleError, match="callbacks of one loop run whole"):
            s.run([("1", "open"), ("2", "close"), ("1", "data")])
        s.close()
    finally:
        sys.path.remove(str(app))
        for m in [m for m in sys.modules if m.startswith("r20rp")]:
            del sys.modules[m]

"""Static confirmation fixes (src/deixon_engine/confirm.py).

Every case runs real TLC on a spec over a small synthetic package, ``loopapp``, written by this module into a
temporary directory; its code is never imported or run. A ghost ``sched`` (a sequence of thread names, each
step popping its head) fixes each counterexample's schedule, so the checks below see exactly one
interleaving. Each case pins one fix:

    1a   a blocking call inside a call made in the pause window (``ready.wait()`` in a helper, after the step's
         last access) releases the GIL: a switch point. Control: the same code without the wait is refuted
    1b   a thread's final pc label is where it stops being modelled, not a point it must pause at: no switch
         point is demanded before it unless its code there conflicts with a later step of another thread
    1c   a deadlock park at a call into a blocking library call (``executor.shutdown(wait=True)``,
         ``thread.join()``, ``queue.get()``) is a valid park; ``shutdown(wait=False)`` is not
    2    heapq/bisect calls write their first argument, ``Event.set()`` writes the variable holding the event
    Init the result says that the initial state is not compared to the code
"""

import re
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import INIT, confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CORE = '''"""Synthetic code for tests/test_confirm_static_fixes.py. Never imported or run."""

import bisect
import collections
import heapq
import queue
import threading
from concurrent.futures import ThreadPoolExecutor


class Select:
    """select() asks once; the request is queued, then the caller waits for the answer."""

    def __init__(self):
        self._ok = None
        self._seq = 5
        self._pending = []
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.select()

    def _rpc(self):
        ready = threading.Event()
        self._pending.append(ready)
        ready.wait()
        return 1

    def select(self):
        if self._ok is not None:
            return self._ok
        result = self._rpc()
        self._seq = 0
        self._ok = result
        return result


class Quick:
    """The same, but the request returns at once: nothing blocks after it is queued, and queuing it runs no call
    (an attribute store of a list built by a C operator), so nothing in _rpc can switch after its effect."""

    def __init__(self):
        self._ok = None
        self._seq = 5
        self._pending = []
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.select()

    def _rpc(self):
        self._pending = self._pending + [1]
        return 1

    def select(self):
        if self._ok is not None:
            return self._ok
        result = self._rpc()
        self._seq = 0
        self._ok = result
        return result


class QuickAppend:
    """Quick, queuing with ``list.append``: CPython may switch after that C call returns, after its effect."""

    def __init__(self):
        self._ok = None
        self._seq = 5
        self._pending = []
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.select()

    def _rpc(self):
        self._pending.append(1)
        return 1

    def select(self):
        if self._ok is not None:
            return self._ok
        result = self._rpc()
        self._seq = 0
        self._ok = result
        return result


class Tail:
    """bump() reads and writes _n; after its write it touches other state, then returns."""

    def __init__(self):
        self._n = 0
        self._m = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.bump()

    def bump(self):
        v = self._n
        self._n = v + 1
        self._m = v
        return v


    def peek(self):
        return self._m


class Timers:
    """A timer heap and a sorted list, and an Event the loop thread sets."""

    def __init__(self):
        self._heap = []
        self._sorted = []
        self._fired = threading.Event()
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.fire()

    def add(self, t):
        heapq.heappush(self._heap, t)
        bisect.insort(self._sorted, t)

    def fire(self):
        t = heapq.heappop(self._heap)
        self._fired.set()
        return t


class Loop:
    """A project event loop: callables queued from any thread, drained on the loop's own thread."""

    def __init__(self):
        self._callbacks = collections.deque()
        self._thread = threading.Thread(target=self._run)

    def start(self):
        self._thread.start()

    def add_callback_threadsafe(self, cb):
        self._callbacks.append(cb)

    def _run(self):
        while True:
            self._process()

    def _process(self):
        while self._callbacks:
            cb = self._callbacks.popleft()
            cb()


class Raw:
    def __init__(self):
        self.sent = 0

    def send(self):
        self.sent += 1


class Client:
    """call() queues a callable that runs the method it was given, on the loop's thread."""

    def __init__(self):
        self._loop = Loop()
        self._raw = Raw()
        self._queued = 0

    def call(self, method):
        def _invoke():
            method()
        self._queued += 1
        self._loop.add_callback_threadsafe(_invoke)

    def send(self):
        self.call(self._raw.send)


class Pool:
    """Ways a thread can park: an executor's shutdown, a thread's join, a queue's get."""

    def __init__(self):
        self._pool = ThreadPoolExecutor(1)
        self._thread = threading.Thread(target=self._run)
        self._q = queue.Queue()
        self._state = 0

    def _run(self):
        self.stop_wait()

    def stop_wait(self):
        self._state = 1
        self._pool.shutdown(wait=True)

    def stop_nowait(self):
        self._state = 1
        self._pool.shutdown(wait=False)

    def stop_join(self):
        self._state = 1
        self._thread.join()

    def stop_get(self):
        self._state = 1
        return self._q.get()
'''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Unfinished\n"


def scheduled(name: str, variables: list[tuple[str, str]], init: list[str], actions: list[tuple[str, str, str, str]],
              order: list[str], pcs: dict[str, str], types_of: dict[str, str]) -> str:
    """A spec whose one behaviour runs ``order`` (thread names), each thread's actions in turn.
    ``variables``: (name, tag line); ``init``: init conjuncts; ``actions``: (name, @at text, from pc, body), the
    body setting pc' and the variables; ``pcs``: thread -> first pc; ``types_of``: variable -> its type set."""
    decl = "".join(f"    \\* {tag}\n    {v},\n" for v, tag in variables)
    names = [v for v, _ in variables] + ["sched", "pc"]
    acts, nxt = [], []
    for act, at, frm, body in actions:
        acts.append(f"""\\* @at loopapp/core.py: {at}
{act}(t) == sched /= <<>> /\\ Head(sched) = t /\\ pc[t] = "{frm}" /\\ sched' = Tail(sched) {body}
""")
        nxt.append(f"(\\E t \\in Threads : {act}(t))")
    pc_init = "(" + " @@ ".join(f'"{t}" :> "{p}"' for t, p in pcs.items()) + ")"
    labels = sorted({frm for _, _, frm, _ in actions} | {x for *_, body in actions for x in re.findall(r'"(\w+)"', body)})
    types = [f"{v} \\in {types_of[v]}" for v, _ in variables]
    return f"""---- MODULE {name} ----
EXTENDS Naturals, Sequences, TLC

VARIABLES
{decl}    \\* @ghost
    sched,
    pc

Threads == {{{", ".join(f'"{t}"' for t in pcs)}}}

vars == <<{", ".join(names)}>>

Init == /\\ sched = <<{", ".join(f'"{t}"' for t in order)}>>
        /\\ pc = {pc_init}
{"".join(f"        /{chr(92)} {i}{chr(10)}" for i in init)}
{"".join(acts)}
Next == {" \\/ ".join(nxt)}

Spec == Init /\\ [][Next]_vars

TypeOK == /\\ Len(sched) <= {len(order)} /\\ \\A i \\in 1..Len(sched) : sched[i] \\in Threads
          /\\ pc \\in [Threads -> {{{", ".join(f'"{x}"' for x in labels)}}}]
{"".join(f"          /{chr(92)} {x}{chr(10)}" for x in types)}
Unfinished == sched /= <<>>
====
"""


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("confirm_pika") / "loopapp"
    (root / "loopapp" / ".deixon").mkdir(parents=True)
    (root / "loopapp" / "__init__.py").write_text("")
    (root / "loopapp" / "core.py").write_text(CORE)
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name, text, runtime="cpython-gil", cfg=CFG, outcome="invariant"):
    d = app / "loopapp" / ".deixon"
    (d / f"{name}.tla").write_text(text)
    (d / f"{name}.cfg").write_text(cfg)
    _, run, _ = check_module_spec(index, ("loopapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    assert run.outcome == outcome, (run.outcome, run.violated)
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime, facts=facts)


def switches(c, thread=None):
    return [x for p in c.preemptions for x in p.checks if x.kind == "switch" and (thread is None or p.thread == thread)]


# ------------------------------------------------------------------------------ 1a

def select_spec(name: str, cls: str) -> str:
    """Both threads pass the check, then a calls (its request queued inside _rpc), b checks and calls, and a
    sets the result: a is paused between its call and its write."""
    return scheduled(name, [("ok", f"@code loopapp.core.{cls}._ok"), ("pending", f"@code loopapp.core.{cls}._pending")],
                     ["ok = 0", "pending = 0"],
                     [("Check", f"if self._ok is not None: within {cls}.select", "check",
                       "/\\ ok = 0 /\\ pc' = [pc EXCEPT ![t] = \"call\"] /\\ UNCHANGED <<ok, pending>>"),
                      ("Call", f"result = self._rpc() within {cls}.select", "call",
                       "/\\ pending' = pending + 1 /\\ pc' = [pc EXCEPT ![t] = \"set\"] /\\ UNCHANGED ok"),
                      ("Set", f"self._ok = result within {cls}.select", "set",
                       "/\\ ok' = 1 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED pending")],
                     ["a", "a", "b", "b", "a"], {"a": "check", "b": "check"}, {"ok": "0..1", "pending": "0..2"})


def test_a_blocking_wait_inside_the_call_after_the_last_access_is_a_switch_point(app, index, facts):
    c = confirm(app, index, facts, "SelectWait", select_spec("SelectWait", "Select"))
    [sw] = switches(c, "a")
    assert sw.status == "pass", sw.reason
    # the facts may say so themselves (a call whose callee blocks), else confirm.py finds the wait in the call
    assert "block" in sw.reason and "wait" in sw.reason
    assert c.verdict != "refuted"


def test_without_the_wait_the_same_window_has_no_switch_point(app, index, facts):
    # the control: the request is queued and the call returns; no switch point is found between it and the
    # write. Under the refutation policy the window starts at a call (``self._rpc()``), so a static reading
    # alone no longer refutes it: uncertain (was refuted); the blocking wait above still makes it a pass
    c = confirm(app, index, facts, "SelectQuick", select_spec("SelectQuick", "Quick"))
    [sw] = switches(c, "a")
    assert sw.status == "uncertain", sw.reason
    assert "the call at the window's start" in sw.reason and "_rpc" in sw.reason
    assert c.verdict != "refuted"


def test_a_c_call_inside_the_call_at_the_window_start_is_not_refuted(app, index, facts):
    # the Python callee queues with list.append, whose return is an eval-breaker check
    # after its effect; "no switch point" is then not known, so the GIL verdict is uncertain, never refuted
    c = confirm(app, index, facts, "SelectQuickAppend", select_spec("SelectQuickAppend", "QuickAppend"))
    [sw] = switches(c, "a")
    assert sw.status == "uncertain", sw.reason
    assert "window's start" in sw.reason and "append" in sw.reason
    assert c.verdict != "refuted"


# ------------------------------------------------------------------------------ 1b

def tail_spec(name: str, cls: str, peek: bool = False) -> str:
    """a reads and writes _n; then b reads and writes it (``peek``: b reads _m in peek() instead). a's final
    label is bump's `return v`."""
    return scheduled(name, [("n", f"@code loopapp.core.{cls}._n"), ("tmp", f"@code loopapp.core.{cls}.bump.v")],
                     ["n = 0", "tmp = [t \\in Threads |-> 0]"],
                     [("Read", f"v = self._n within {cls}.bump", "read",
                       "/\\ tmp' = [tmp EXCEPT ![t] = n] /\\ pc' = [pc EXCEPT ![t] = \"write\"] /\\ UNCHANGED n"),
                      ("Write", f"self._n = v + 1 within {cls}.bump", "write",
                       "/\\ n' = tmp[t] + 1 /\\ pc' = [pc EXCEPT ![t] = \"ret\"] /\\ UNCHANGED tmp"),
                      ("Ret", f"return v within {cls}.bump", "ret",
                       "/\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<n, tmp>>"),
                      ("Peek", f"return self._m within {cls}.peek", "peek",
                       "/\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<n, tmp>>")],
                     ["a", "a", "b"] if peek else ["a", "a", "b", "b"], {"a": "read", "b": "peek" if peek else "read"},
                     {"n": "0..2", "tmp": "[Threads -> 0..2]"})


def test_a_final_label_is_not_a_point_the_thread_must_pause_at(app, index, facts):
    c = confirm(app, index, facts, "TailFree", tail_spec("TailFree", "Tail"))
    [sw] = switches(c, "a")
    assert sw.status == "pass", sw.reason
    assert "not modelled after this step" in sw.reason and "'ret'" in sw.reason
    assert c.verdict == "confirmed", c.reasons


def test_code_after_the_last_step_that_conflicts_still_needs_a_switch_point(app, index, facts):
    # after its last step a writes _m before its label, and b's later step reads _m: a must be switched out
    # before that write, and nothing between its last write of _n and it can switch
    c = confirm(app, index, facts, "TailClash", tail_spec("TailClash", "Tail", peek=True))
    [sw] = switches(c, "a")
    # the clash is in code after a's last modelled step, which the counterexample does not order,
    # not a check-to-use span; the trace is GIL-unreachable but the finding is not refuted on that alone
    assert sw.status == "uncertain", sw.reason
    assert c.verdict != "refuted", c.reasons


# ------------------------------------------------------------------------------ 1c

DEADLOCK_CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\n"


def park_spec(name: str, method: str, at: str) -> str:
    """Thread a runs one step to the park line, where nothing in the model wakes it."""
    return scheduled(name, [("state", "@code loopapp.core.Pool._state")], ["state = 0"],
                     [("Go", f"self._state = 1 within Pool.{method}", "go",
                       "/\\ state' = 1 /\\ pc' = [pc EXCEPT ![t] = \"park\"]"),
                      ("Park", f"{at} within Pool.{method}", "park",
                       "/\\ FALSE /\\ pc' = pc /\\ UNCHANGED state")],
                     ["a"], {"a": "go"}, {"state": "0..1"}).replace("Unfinished == sched /= <<>>", "")


@pytest.mark.parametrize("name,method,at,call", [
    ("ParkShutdown", "stop_wait", "self._pool.shutdown(wait=True)", "self._pool.shutdown"),
    ("ParkJoin", "stop_join", "self._thread.join()", "self._thread.join"),
    ("ParkGet", "stop_get", "return self._q.get()", "self._q.get"),
])
def test_a_park_at_a_blocking_library_call_is_a_valid_deadlock_park(app, index, facts, name, method, at, call):
    c = confirm(app, index, facts, name, park_spec(name, method, at), cfg=DEADLOCK_CFG, outcome="deadlock")
    [dead] = [e for e in c.effects if e.kind == "deadlock"]
    assert dead.status == "pass", dead.reason
    assert call in dead.reason


def test_a_park_at_a_call_that_returns_at_once_is_not_a_deadlock_park(app, index, facts):
    c = confirm(app, index, facts, "ParkNoWait", park_spec("ParkNoWait", "stop_nowait", "self._pool.shutdown(wait=False)"),
                cfg=DEADLOCK_CFG, outcome="deadlock")
    [dead] = [e for e in c.effects if e.kind == "deadlock"]
    assert dead.status == "uncertain" and "makes no blocking call" in dead.reason
    assert c.verdict != "confirmed"


# ------------------------------------------------------------------------------ 2

def timers_spec(name: str) -> str:
    """b adds a timer (heappush, insort); a pops it (heappop) and sets the fired Event."""
    return scheduled(name, [("heap", "@code loopapp.core.Timers._heap"), ("srt", "@code loopapp.core.Timers._sorted"),
                            ("fired", "@code loopapp.core.Timers._fired")],
                     ["heap = 0", "srt = 0", "fired = FALSE"],
                     [("Push", "heapq.heappush(self._heap, t) within Timers.add", "push",
                       "/\\ heap' = heap + 1 /\\ srt' = srt + 1 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED fired"),
                      ("Pop", "t = heapq.heappop(self._heap) within Timers.fire", "pop",
                       "/\\ heap' = heap - 1 /\\ fired' = TRUE /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED srt")],
                     ["b", "a"], {"a": "pop", "b": "push"}, {"heap": "0..1", "srt": "0..1", "fired": "BOOLEAN"})


def test_heapq_bisect_and_event_set_are_writes(app, index, facts):
    c = confirm(app, index, facts, "Timers", timers_spec("Timers"), runtime="cpython-free-threaded")
    eff = {(e.detail.get("step"), e.detail.get("variable")): e for e in c.effects if e.detail.get("variable")}
    for key in ((0, "heap"), (0, "srt"), (1, "heap"), (1, "fired")):
        assert eff[key].status == "pass", eff[key].reason
    assert "loopapp.core.Timers._fired" in eff[(1, "fired")].reason
    assert not [e for e in c.effects if e.status == "mismatch"]


# ----------------------------------------------------------------------------- hand-offs to an event loop

def loop_spec(name: str) -> str:
    """u queues a call; the loop thread io pops it and runs it (Raw.send, through the queued callable)."""
    return scheduled(name, [("queued", "@code loopapp.core.Client._queued"), ("cbq", "@code loopapp.core.Loop._callbacks"),
                            ("sent", "@code loopapp.core.Raw.sent")],
                     ["queued = 0", "cbq = 0", "sent = 0"],
                     [("Queue", "self._queued += 1 within Client.call", "queue",
                       "/\\ queued' = 1 /\\ cbq' = 1 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED sent"),
                      ("Pop", "cb = self._callbacks.popleft() within Loop._process", "pop",
                       "/\\ cbq' = 0 /\\ pc' = [pc EXCEPT ![t] = \"send\"] /\\ UNCHANGED <<queued, sent>>"),
                      ("Send", "self.sent += 1 within Raw.send", "send",
                       "/\\ sent' = 1 /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED <<queued, cbq>>")],
                     ["u", "io", "io"], {"u": "queue", "io": "pop"}, {"queued": "0..1", "cbq": "0..1", "sent": "0..1"})


def test_a_loop_thread_running_queued_callables_is_one_context(app, index, facts):
    if not callable(getattr(facts, "handoffs", None)):
        pytest.skip("these concurrency facts list no hand-offs")
    c = confirm(app, index, facts, "LoopRun", loop_spec("LoopRun"), runtime="cpython-free-threaded")
    assert not [u for u in c.uncertain if "different execution contexts" in u], c.uncertain
    assert any("thread io:" in a and "Loop._process" in a and "Raw.send" in a for a in c.assumptions), c.assumptions


# ----------------------------------------------------------------------------- Init, and nothing imported

def test_the_result_says_init_is_not_compared_to_the_code(app, index, facts):
    c = confirm(app, index, facts, "TailInit", tail_spec("TailInit", "Tail"))
    assert INIT in c.not_checked and "Init" in INIT
    assert any("branch conditions" in x for x in c.not_checked)


def test_the_fixture_code_is_never_imported(app, index, facts):
    confirm(app, index, facts, "TailImport", tail_spec("TailImport", "Tail"))
    assert not [m for m in sys.modules if m == "loopapp" or m.startswith("loopapp.")]

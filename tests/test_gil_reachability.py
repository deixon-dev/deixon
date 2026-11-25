"""GIL reachability of a replay's forced pauses (shims/python/dxshim/gil.py).

The deterministic scheduler parks a thread at a line boundary; CPython with the GIL switches
threads only at RESUME, JUMP_BACKWARD, after a non-Python call returns (and inside a blocking C
call). Each test replays a small shape of a real-world race (tests/fixtures/gil/shapes.py) with the
real scheduler and asks the analysis whether GIL CPython could produce the forced pause.
"""

import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GIL = ROOT / "tests" / "fixtures" / "gil"
SPIKE = ROOT / "tests" / "fixtures" / "spike"
sys.path[:0] = [str(ROOT / "shims" / "python"), str(GIL)]

import shapes  # noqa: E402
from dxshim import gil as G  # noqa: E402
from dxshim.scheduler import DeterministicScheduler  # noqa: E402

GIL_ON = getattr(sys, "_is_gil_enabled", lambda: True)()
OPCODE_EVENTS = sys.implementation.name == "cpython" and (3, 12) <= sys.version_info[:2] <= (3, 14)
needs_gil_cpython = pytest.mark.skipif(not (GIL_ON and OPCODE_EVENTS),
                                       reason="the analysis is for GIL CPython 3.12-3.14 (opcode events)")


def replay(workers, schedule):
    s = DeterministicScheduler(workers, record=True)
    s.run(schedule)
    return G.analyse(s.recorder)


def pause(analysis, thread, step, nth=-1):
    hits = [p for p in analysis["pauses"] if p["thread"] == thread and p["step"] == step]
    assert hits, f"no forced pause of {thread} at {step}: {analysis['pauses']}"
    return hits[nth]


# -- the shapes ----------------------------------------------------------------------------

def lock_release():
    lock = shapes.Lock()
    a = replay({"A": lock.release, "B": lock.acquire}, [("A", "release"), ("B", "check"), ("A", "store_node")])
    return a, shapes.orphaned(lock)


def callbacks_vs_stop():
    handler = shapes.Handler()
    handler.start()
    result, calls = shapes.Result(handler), []
    result.rawlink(lambda r: calls.append(r.value))
    a = replay({"A": lambda: result.set(42), "B": handler.stop},
               [("A", "set"), ("B", "stopcheck"), ("B", "stopjoin"), ("A", "setput"), ("B", "stopclear")])
    handler.start()                       # the callback sits on the discarded queue: it never runs
    time.sleep(0.2)
    handler.stop()
    return a, not calls


def double_completion():
    c = shapes.Client()
    a = replay({"A": lambda: c.call("r1"), "B": c.close}, [("A", "append"), ("B", "close"), ("A", "wake")])
    return a, len(c.completions) == 2


def call_vs_close():
    c = shapes.CallClient()
    a = replay({"A": lambda: c._call("r1"), "B": c.close}, [("A", "callcheck"), ("B", "closestate"), ("A", "enqueue")])
    return a, c._state == shapes.CLOSED and list(c._queue) == ["r1"]


def loop_backedge():
    b = shapes.Box()
    a = replay({"A": b.consume, "B": b.produce}, [("A", "top"), ("B", "put"), ("A", "top")])
    return a, b.got == 1


def resume_entry():
    f = shapes.Flag()
    a = replay({"A": f.run, "B": f.watch}, [("B", "watch"), ("A", "inner")])
    return a, f.seen == (1, 0) and f.x == 1


# -- 1. a lock's _inner_release ---------------------------------------------------------------------------

def _stress(cls, n=22000):
    """Plain threads, no scheduler: for each of n locks, A releases it while B is already spinning
    to acquire it (A waits until B has reached that lock), so the two always overlap."""
    locks = [cls() for _ in range(n)]
    at = [-1]

    def a():
        for i, lock in enumerate(locks):
            while at[0] != i:
                pass
            lock.release()

    def b():
        for i, lock in enumerate(locks):
            at[0] = i
            while not lock.acquire():
                pass

    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        ts = [threading.Thread(target=a), threading.Thread(target=b)]
        [t.start() for t in ts]
        [t.join() for t in ts]
    finally:
        sys.setswitchinterval(old)
    return sum(shapes.orphaned(lock) for lock in locks)


@needs_gil_cpython
def test_1_adjacent_attribute_stores_are_unreachable():
    a, orphan = lock_release()
    assert orphan                                     # the forced pause shows the orphan
    p = pause(a, "A", "store_node")
    assert p["verdict"] == "unreachable", p
    assert "'is_acquired'" in p["reason"] and "'node'" in p["reason"]
    assert a["gil_reachable"] is False


@needs_gil_cpython
def test_1_unforced_stress_never_orphans_but_its_control_does():
    # 22000 releases, each raced by an acquirer already spinning on that lock, at a 1 µs switch
    # interval: 0 orphans, because nothing between the two stores lets the GIL go. The control
    # drops the GIL between the stores (time.sleep(1e-6)): the same stress then finds orphans.
    assert _stress(shapes.Lock) == 0
    assert _stress(shapes.SwitchyLock) > 22000 // 2        # measured: ~21900 of 22000


# -- 2. _do_callbacks vs stop -----------------------------------------------------------------------------

@needs_gil_cpython
def test_2_callback_put_racing_stop_is_reachable_after_partial_returns():
    a, lost = callbacks_vs_stop()
    assert lost
    p = pause(a, "A", "setput")
    assert p["verdict"] == "reachable", p
    assert "after the call to partial" in p["reason"] and "after the pause" in p["reason"]
    assert a["gil_reachable"] is True


# -- 3. double completion -----------------------------------------------------------------

@needs_gil_cpython
def test_3_pause_after_deque_append_is_reachable():
    a, twice = double_completion()
    assert twice
    p = pause(a, "A", "wake")
    assert p["verdict"] == "reachable", p
    assert "after the call to deque.append returns" in p["reason"]


# -- 4. _call ---------------------------------------------------------------------------------------------

@needs_gil_cpython
def test_4_state_checks_then_append_is_unreachable():
    """Before the pause the nearest switch point is _call's RESUME, and A then reads _state, which
    close() writes; after it, the next switch point is append's return, and A reads _queue first,
    which close() replaces. GIL CPython cannot run close() between the checks and the append."""
    a, queued_after_close = call_vs_close()
    assert queued_after_close
    p = pause(a, "A", "enqueue")
    assert p["verdict"] == "unreachable", p
    assert "'_state'" in p["reason"] and "'_queue'" in p["reason"]


# -- 5. loop back-edge ---------------------------------------------------------------------

@needs_gil_cpython
def test_5_pause_at_the_top_of_a_loop_body_is_reachable_via_jump_backward():
    a, got = loop_backedge()
    assert got
    p = pause(a, "A", "top")                          # the second arrival, after B wrote box
    assert p["verdict"] == "reachable", p
    assert "JUMP_BACKWARD" in p["reason"]


# -- RESUME --------------------------------------------------------------------------------

@needs_gil_cpython
def test_6_pause_at_a_function_entry_is_reachable_via_resume():
    a, shown = resume_entry()
    assert shown
    p = pause(a, "A", "inner")
    assert p["verdict"] == "reachable", p
    assert "RESUME at entry to Flag.step" in p["reason"]


# -- 7. a loop over a deque, then clear(): the switch points before the pause lie in the loop ----

def deque_loop_then_clear(items, iterate):
    box = shapes.Outbox(items, iterate)
    a = replay({"L": box.drain, "P": lambda: box.put("p")}, [("L", "close"), ("P", "put"), ("L", "clear")])
    return a, shapes.dropped(box, "p")


@needs_gil_cpython
@pytest.mark.parametrize("items", [("q",), ()], ids=["loop-ran", "loop-empty"])
def test_7_a_switch_point_before_a_conflicting_loop_does_not_reach_the_pause(items):
    """The nearest switch point before the pause at clear() is the loop's back-edge (or, when the
    deque was empty, drain's RESUME): both lie before the loop's last FOR_ITER, which reads the deque
    P appends to. After the pause, clear() itself writes it. Free-threaded only."""
    a, lost = deque_loop_then_clear(items, "queue")
    assert lost                                        # the forced pause drops P's item silently
    p = pause(a, "L", "clear")
    assert p["verdict"] == "unreachable", p
    assert "FOR_ITER" in p["reason"] and "deque.clear" in p["reason"]
    assert a["gil_reachable"] is False


@needs_gil_cpython
@pytest.mark.parametrize("items", [("q",), ()], ids=["loop-ran", "loop-empty"])
def test_7_control_a_loop_over_a_container_the_other_thread_does_not_touch_stays_reachable(items):
    a, lost = deque_loop_then_clear(items, "other")
    assert lost
    p = pause(a, "L", "clear")
    assert p["verdict"] == "reachable", p
    assert "before the pause" in p["reason"]
    assert a["gil_reachable"] is True


def test_7_iteration_is_recorded_as_a_read_of_the_iterated_container():
    if not OPCODE_EVENTS:
        pytest.skip("needs opcode events (CPython 3.12-3.14)")
    box = shapes.Outbox(("q",), "queue")
    s = DeterministicScheduler({"L": box.drain, "P": lambda: box.put("p")}, record=True)
    s.run([("L", "close"), ("P", "put"), ("L", "clear")])
    owners = {acc[3] for i in s.recorder.logs["L"].instrs if i.opname in ("GET_ITER", "FOR_ITER") for acc in i.acc}
    assert owners == {id(box.queue)}


# -- the interpreter facts the rule relies on ---------------------------------------------

def _observe(body, seen, secs=0.4):
    o, stop, hits = shapes.Flag(), [False], [0]

    def a():
        while not stop[0]:
            body(o)

    def b():
        h = 0
        while not stop[0]:
            f = o.flag
            x = o.x
            if seen(f, x):
                h += 1
        hits[0] = h

    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        ts = [threading.Thread(target=a), threading.Thread(target=b)]
        [t.start() for t in ts]
        time.sleep(secs)
        stop[0] = True
        [t.join() for t in ts]
    finally:
        sys.setswitchinterval(old)
    return hits[0]


def _set_x(o):
    o.x = 1


def _adjacent(o):
    o.flag = 1
    o.x = 1
    o.x = 0
    o.flag = 0


def _after_c_call(o):
    o.flag = 1
    setattr(o, "x", 1)
    o.x = 0
    o.flag = 0


def _after_py_return(o):
    o.flag = 1
    _set_x(o)
    o.x = 0
    o.flag = 0


@needs_gil_cpython
def test_the_running_interpreter_switches_where_the_rule_says():
    both = lambda f, x: f == 1 and x == 1          # noqa: E731
    assert _observe(_adjacent, lambda f, x: f == 1) == 0      # no switch between adjacent stores
    assert _observe(_after_c_call, both) > 0                   # a switch after a C call returns
    assert _observe(_after_py_return, both) == 0               # none after a Python function returns
    assert not G.PY_RETURN_IS_SWITCH


def test_a_free_threaded_build_reaches_every_pause(monkeypatch):
    lock = shapes.Lock()
    s = DeterministicScheduler({"A": lock.release, "B": lock.acquire}, record=True)
    s.run([("A", "release"), ("B", "check"), ("A", "store_node")])
    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: False, raising=False)
    a = G.analyse(s.recorder)
    assert a["pauses"] and all(p["verdict"] == "reachable" for p in a["pauses"])
    assert "free-threaded" in pause(a, "A", "store_node")["reason"]


def test_recording_is_off_by_default():
    lock = shapes.Lock()
    s = DeterministicScheduler({"A": lock.release, "B": lock.acquire})
    s.run([("A", "release"), ("B", "check"), ("A", "store_node")])
    assert s.recorder is None and shapes.orphaned(lock)


# -- end to end: real TLC, reproduce, the finding and the report ------------------------------

@needs_gil_cpython
def test_reproduction_finding_and_report_carry_the_flag(tmp_path):
    from deixon_engine.gates import check_tla
    from deixon_engine.mcp.server import _reproduction
    from deixon_engine.repro import GIL_UNREACHABLE, FindingLog, failing_test, reproduce
    from deixon_engine.survey.report import bug_entry

    spec, cfg = tmp_path / "InventoryRace.tla", tmp_path / "InventoryRace.cfg"
    shutil.copyfile(SPIKE / "InventoryRace.tla", spec)
    shutil.copyfile(SPIKE / "InventoryRace.cfg", cfg)
    v, run = check_tla(spec, cfg, profile="none", neighbours={}, falsify=False)
    assert (run.outcome, run.violated) == ("invariant", "NoOversell")
    harness = GIL / "harness_inventory.py"
    # the spec and cfg let the replay re-check that the failure needs the pause; without them the
    # negative cannot be checked and is None
    rep = reproduce(run, harness, root=tmp_path, copies=1, subject="InventoryRace", runs=3, spec=spec, cfg=cfg)
    assert rep.reproduced
    assert rep.gil_reachable is False
    assert rep.gil["pause_needed"]["needed"] is True
    unreachable = [p for p in rep.gil["pauses"] if p["verdict"] == "unreachable"]
    assert unreachable and all(p["step"] == "write" for p in unreachable)
    assert "'qty'" in unreachable[0]["reason"]

    out = _reproduction(rep, v, str(harness), str(tmp_path))
    assert out["gil_reachable"] is False and out["gil_note"] == GIL_UNREACHABLE
    assert out["failing_test"] == failing_test(rep, harness, tmp_path)
    assert "record" not in out["failing_test"]           # the generated test replays without recording

    log = FindingLog(tmp_path)
    log.record_reproduction(rep)
    f = log.report(title="oversell", status="bug", subject="InventoryRace", property="NoOversell",
                   catalogue="lost update", reproduction_id=rep.id)
    assert f["gil_reachable"] is False
    assert bug_entry(f)["label"].startswith("free-threaded only: ")
    old = {k: v for k, v in f.items() if k != "gil_reachable"}       # a finding recorded before the flag
    assert "label" not in bug_entry(old)


def test_cffi_calls_are_blocking_in_the_replay_classifier():
    # cffi releases the GIL around every C call, so any call through it may park the thread
    # before its effect.
    cffi = pytest.importorskip("cffi")
    ffi = cffi.FFI()
    ffi.cdef("int abs(int x);")
    try:
        lib = ffi.dlopen(None)
    except OSError:
        pytest.skip("cffi cannot dlopen the current process here")
    info, _acc = G.Recorder()._classify(lib.abs, None)
    assert info["block"] is True

"""A known race in a small real program is reproduced on every run when replayed in
the counterexample's order, and does not occur in the order the model marks safe."""

import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "shims" / "python"), str(ROOT / "tests" / "fixtures" / "spike")]

from inventory import Inventory  # noqa: E402
from dxshim.scheduler import DeterministicScheduler, ScheduleError, schedule_from_trace  # noqa: E402
from deixon_engine.checker.tlc import run_tlc  # noqa: E402

SPIKE = ROOT / "tests" / "fixtures" / "spike"
RUNS = 50


def trial(schedule):
    inv = Inventory(1)
    DeterministicScheduler({"A": inv.reserve, "B": inv.reserve}).run(schedule)
    return inv.reservations


@pytest.fixture(scope="module")
def counterexample_schedule():
    run = run_tlc(SPIKE / "InventoryRace.tla", SPIKE / "InventoryRace.cfg", timeout=120)
    assert (run.outcome, run.violated) == ("invariant", "NoOversell")
    return schedule_from_trace(run.trace)


def test_schedule_is_read_from_the_counterexample(counterexample_schedule):
    assert counterexample_schedule == [("A", "read"), ("B", "read"), ("A", "write"), ("B", "write")]


def test_counterexample_order_reproduces_the_race_every_run(counterexample_schedule):
    assert [trial(counterexample_schedule) for _ in range(RUNS)] == [2] * RUNS


def test_safe_order_never_shows_the_race():
    assert [trial([("A", "read"), ("A", "write"), ("B", "read")]) for _ in range(RUNS)] == [1] * RUNS


def test_uncontrolled_threads_rarely_show_the_race():
    """Control: why a scheduler is needed. Recorded, not asserted to a number."""
    hits = 0
    for _ in range(RUNS):
        inv = Inventory(1)
        ts = [threading.Thread(target=inv.reserve) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        hits += inv.reservations > 1
    assert 0 <= hits <= RUNS  # typically 0: the race is real but the OS almost never interleaves it


def test_schedule_naming_a_step_the_thread_is_not_at_is_refused():
    inv = Inventory(1)
    with pytest.raises(ScheduleError, match="wants A at step 'write'"):
        DeterministicScheduler({"A": inv.reserve, "B": inv.reserve}).run([("A", "write")])


def test_schedule_naming_an_unknown_worker_is_refused():
    inv = Inventory(1)
    with pytest.raises(ScheduleError, match="unknown worker"):
        DeterministicScheduler({"A": inv.reserve}).run([("C", "read")])


def test_thread_blocked_on_a_real_lock_is_reported_not_guessed():
    lock = threading.Lock()

    def holder():
        lock.acquire()      # @step take
        return "held"       # @step hold

    def waiter():
        with lock:          # @step wait
            return "got"

    lock_free = DeterministicScheduler({"H": holder, "W": waiter}, timeout=1.0)
    with pytest.raises(ScheduleError):
        lock_free.run([("H", "take"), ("W", "wait")])


def test_trace_steps_that_cannot_be_attributed_are_refused():
    from deixon_engine.checker.tlc import TraceState
    trace = [TraceState(1, "Init", {"pc": '[A |-> "a", B |-> "a"]'}),
             TraceState(2, "Both", {"pc": '[A |-> "b", B |-> "b"]'})]
    with pytest.raises(ScheduleError, match="cannot attribute"):
        schedule_from_trace(trace)


def test_a_multi_line_statement_is_one_arrival():
    """Python reports the first line of a call spread over lines more than once; the scheduler
    must park there once, or a schedule naming the next step cannot be followed."""
    import inspect
    import sys
    from pathlib import Path
    fix = Path(__file__).resolve().parent / "fixtures" / "hang"
    sys.path.insert(0, str(fix))
    import multiline
    path = inspect.getsourcefile(multiline)
    lines = open(path).read().splitlines()
    call = next(i for i, l in enumerate(lines) if "value = make(1," in l) + 1
    after = next(i for i, l in enumerate(lines) if "log.append(value)" in l) + 1
    log = []
    sched = DeterministicScheduler({"a": lambda: multiline.work(log)},
                                   points={(path, call): "call", (path, after): "append"}, timeout=2)
    sched.run([("a", "call"), ("a", "append")])
    assert log == [3] and sched.log == [("a", "call"), ("a", "append")]

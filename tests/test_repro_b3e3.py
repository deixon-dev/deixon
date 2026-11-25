"""Reproduction: harness errors in serial orders, threads that wait mid-schedule, a deadlock's serial control
(src/deixon_engine/repro.py, shims/python/dxshim/scheduler.py).

- a serial order raised ``AttributeError`` from a harness stub, and the reproduction was
  labelled kind ``ordering``, as if the property failed there;
- a thread that blocks inside ``Condition.wait()`` mid-schedule was refused ("did not reach its
  next step after 'wait' (blocked on a real lock?)") unless the violation was a deadlock;
- a deadlock reproduction refused a serial order as its control.

Every fixture is synthetic: a tiny package in a src layout under tmp_path and a counterexample built by hand.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.repro import INCONCLUSIVE, reproduce, scheduling_label

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.scheduler import DeterministicScheduler, ScheduleError  # noqa: E402

_N = iter(range(10_000))

POINTS = '''
def points():
    path = inspect.getsourcefile(mod)
    lines = open(path).read().splitlines()
    return {{(path, i): l.split("@step ")[1].strip() for i, l in enumerate(lines, start=1) if "@step" in l}}
'''


def _forget(pkg):
    for m in [m for m in sys.modules if m.split(".")[0] == pkg]:
        del sys.modules[m]


@pytest.fixture
def project(tmp_path):
    made = []

    def make(source: str, harness: str):
        pkg = f"schedapp{next(_N)}"
        root = tmp_path / f"proj{next(_N)}"
        (root / "src" / pkg).mkdir(parents=True)
        (root / "src" / pkg / "__init__.py").write_text("")
        (root / "src" / pkg / "mod.py").write_text(source)
        (root / ".deixon").mkdir()
        h = root / ".deixon" / "harness.py"
        h.write_text(f"import inspect\n\nfrom {pkg} import mod\n" + POINTS.format() + harness)
        made.append(pkg)
        return root, h
    yield make
    for pkg in made:
        _forget(pkg)


def _trace(steps, threads, outcome="invariant") -> TLCRun:
    pcs = {t: "start" for t in threads}
    fmt = lambda: "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"   # noqa: E731
    trace = [TraceState(1, "Init", {"pc": fmt()})]
    for i, (t, action) in enumerate(steps, start=2):
        pcs[t] = f"after_{action}"
        trace.append(TraceState(i, action.capitalize(), {"pc": fmt()}, (t,)))
    return TLCRun(outcome, "P" if outcome != "deadlock" else None, 12, 5, 5, len(trace) - 1, tuple(trace), None, {},
                  False, "", None)


# ---------------------------------------------------------------- a harness error is not the property failing

COUNTER = '''
class Counter:
    def __init__(self, client):
        self.n = 0
        self.client = client

    def incr(self):
        v = self.n                 # @step read
        self.n = v + 1             # @step write

    def incr_and_ping(self):
        v = self.n                 # @step read
        self.n = v + 1             # @step write
        if self.n == 2:
            self.client.ping()
'''

COUNTER_HARNESS = '''

class StubClient:
    """Stands in for the network client; it lacks ping(), a harness slip."""


def setup(copies):
    return {"c": mod.Counter(StubClient())}


def workers(ctx, threads):
    c = ctx["c"]
    return {t: (c.incr if t == "a" else c.incr_and_ping) for t in threads}


def check(ctx, results):
''' + "    {extra}\n" + '''    n = ctx["c"].n
    return None if n == 2 else f"lost update: n={n}"
'''

LOST_UPDATE = [("a", "read"), ("b", "read"), ("a", "write"), ("b", "write")]


def test_a_worker_exception_the_check_does_not_examine_is_a_harness_error_not_an_ordering(project):
    root, h = project(COUNTER, COUNTER_HARNESS.replace("{extra}", "pass"))
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2)
    assert rep.failures == ["lost update: n=1"] * 2
    # serial a, b: b's ping() hits the stub; the check never reads b's result and no counterexample run raised it
    assert rep.serial_orders[0]["order"] == ["a", "b"] and rep.serial_orders[0]["outcome"] == "harness error"
    assert "AttributeError" in rep.serial_orders[0]["message"] and "in incr_and_ping" in rep.serial_orders[0]["message"]
    assert not rep.reproduced and rep.kind is None and not rep.order_dependent and rep.failing_order is None
    assert rep.error.startswith("harness error in serial order a, b, not the property failing: worker b raised "
                                "AttributeError")
    assert "traceback ends: mod.py:" in rep.error


def test_a_check_that_tests_for_the_exception_still_counts_it_as_the_property_failing(project):
    extra = ('if isinstance(results.get("b"), AttributeError):\n'
             '        return "ping failed after the second increment"')
    root, h = project(COUNTER, COUNTER_HARNESS.replace("{extra}", extra))
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2)
    assert rep.serial_orders[0] == {"order": ["a", "b"], "outcome": "fails",
                                    "message": "error: AttributeError: 'StubClient' object has no attribute 'ping'; "
                                               "check: ping failed after the second increment"}
    assert rep.reproduced and rep.kind == "race" and rep.failing_order == ["a", "b"]
    assert rep.label == scheduling_label(["a", "b"], rep.passing_order, rep.control_ran)


# ---------------------------------------------------------------- a thread that waits mid-schedule

BOX = '''
import threading


class Box:
    def __init__(self):
        self.cond = threading.Condition()
        self.ready = False
        self.item = None
        self.got = "nothing"

    def take(self):
        self.waiting = True             # @step wait
        with self.cond:
            while not self.ready:
                self.cond.wait()
        self.got = self.item            # @step take

    def put(self):
        self.item = 1                   # @step put
        with self.cond:
            self.ready = True
            self.cond.notify()
        self.item = None                # @step clear
'''


def _box(tmp_path):
    f = tmp_path / f"box{next(_N)}.py"
    f.write_text(BOX)
    spec = importlib.util.spec_from_file_location(f.stem, f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.Box()


def test_a_thread_waiting_in_condition_wait_is_woken_by_the_other_threads_step(tmp_path):
    box = _box(tmp_path)
    s = DeterministicScheduler({"t": box.take, "p": box.put}, timeout=1.0)
    schedule = [("t", "wait"), ("p", "put"), ("t", "take"), ("p", "clear")]
    s.run(schedule)
    assert s.log == schedule and box.got == 1


def test_a_wait_that_nothing_in_the_schedule_can_wake_is_refused_with_what_to_model(tmp_path):
    box = _box(tmp_path)
    s = DeterministicScheduler({"t": box.take, "p": box.put}, timeout=0.5)
    with pytest.raises(ScheduleError, match=r"t did not reach its next step after 'wait': it waits inside "
                                            r"Condition\.wait in Box\.take \(box\d+\.py:\d+\), and the schedule "
                                            r"names t again \(at 'take'\).*Model the wake-up"):
        s.run([("t", "wait"), ("t", "take"), ("p", "put")])


def test_a_lock_that_is_not_a_wait_is_still_refused(tmp_path):
    import threading
    lock = threading.Lock()
    lock.acquire()
    f = tmp_path / f"lk{next(_N)}.py"
    f.write_text("def grab(lock):\n    x = 1  # @step grab\n    lock.acquire()\n    y = 2  # @step after\n"
                 "def other():\n    z = 1  # @step other\n")
    spec = importlib.util.spec_from_file_location(f.stem, f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    s = DeterministicScheduler({"g": lambda: m.grab(lock), "o": m.other}, timeout=0.3)
    with pytest.raises(ScheduleError, match=r"blocked on a real lock\?"):
        s.run([("g", "grab"), ("o", "other"), ("g", "after")])
    lock.release()


BOX_HARNESS = '''

def setup(copies):
    return {"b": mod.Box()}


def workers(ctx, threads):
    b = ctx["b"]
    return {t: (b.take if t == "t" else b.put) for t in threads}


def check(ctx, results):
    got = ctx["b"].got
    return None if got == 1 else f"took {got!r}"
'''


def test_an_invariant_replay_follows_a_thread_through_its_wait(project):
    root, h = project(BOX, BOX_HARNESS)
    rep = reproduce(_trace([("t", "wait"), ("p", "put"), ("p", "clear"), ("t", "take")], ["p", "t"]), h,
                    root=root, copies=1, subject="Box", runs=2, timeout=1.0)
    assert rep.failures == ["took None"] * 2
    assert "could not be followed" not in (rep.error or "")


# ---------------------------------------------------------------- a deadlock's serial control

PAIR = '''
import threading


class Pair:
    def __init__(self):
        self.l1, self.l2 = threading.Lock(), threading.Lock()
        self.n = 0

    def ab(self):
        self.n += 1                     # @step ab0
        with self.l1:
            self.n += 1                 # @step ab1
            with self.l2:
                self.n += 1

    def ba(self):
        self.n += 1                     # @step ba0
        with self.l2:
            self.n += 1                 # @step ba1
            with self.l1:
                self.n += 1
'''

PAIR_HARNESS = '''

def setup(copies):
    return {"p": mod.Pair()}


def workers(ctx, threads):
    p = ctx["p"]
    return {t: (p.ab if t == "a" else p.ba) for t in threads}


def check(ctx, results):
    return None
'''

LOCK_ORDER = [("a", "ab0"), ("b", "ba0"), ("a", "ab1"), ("b", "ba1")]


def test_a_deadlocks_serial_control_that_completes_on_the_real_code_holds(project):
    root, h = project(PAIR, PAIR_HARNESS)
    rep = reproduce(_trace(LOCK_ORDER, ["a", "b"], outcome="deadlock"), h, root=root, copies=1, subject="Pair",
                    runs=2, timeout=0.5, control=["a", "b"])
    assert all(f.startswith("hang") for f in rep.failures) and len(rep.failures) == 2
    assert rep.control_ran == "serial, given order: a, b"
    assert rep.serial_orders[0] == {"order": ["a", "b"], "outcome": "holds", "message": None}
    assert rep.reproduced and rep.control is None and rep.kind == "race"


LOST_WAKEUP = '''
import threading


class Result:
    def __init__(self):
        self.cond = threading.Condition()

    def wait(self):
        self.w = 1                      # @step wait
        with self.cond:
            self.cond.wait()

    def set(self):
        self.s = 1                      # @step set
        with self.cond:
            self.cond.notify()
'''

LOST_HARNESS = '''

def setup(copies):
    return {"r": mod.Result()}


def workers(ctx, threads):
    r = ctx["r"]
    return {t: (r.wait if t == "waiter" else r.set) for t in threads}


def check(ctx, results):
    return None
'''


def test_a_deadlocks_serial_control_that_does_not_complete_is_inconclusive(project):
    root, h = project(LOST_WAKEUP, LOST_HARNESS)
    rep = reproduce(_trace([("setter", "set"), ("waiter", "wait")], ["setter", "waiter"], outcome="deadlock"), h,
                    root=root, copies=1, subject="Result", runs=2, timeout=0.5, control=["waiter", "setter"])
    assert rep.failures == ["hang: waiter never finished"] * 2
    assert rep.serial_orders[0]["order"] == ["waiter", "setter"]
    assert rep.serial_orders[0]["outcome"] == "did not complete"
    assert not rep.reproduced and not rep.deterministic and rep.kind is None
    assert rep.control_inconclusive.startswith(INCONCLUSIVE) and rep.error.startswith(INCONCLUSIVE)

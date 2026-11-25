"""The replay scheduler controlled only the threads it created for the harness's workers. A server's
``handle_accepted`` starts the session thread itself
(``t = self._start_task(target=self._loop); t.start(); with self._lock: self._active_tasks.append(t)``), so harnesses
returned stand-ins through ``_start_task``, and a "serial" order still ran the real session thread alongside its
starter: a GIL-reachable race (start before record) was labelled "ordering".

Now a thread the code starts during a replay is adopted (``dxshim.scheduler``, "Threads the code starts"): the harness
names it in ``ADOPT``, it parks before its first line, the schedule releases it step by step, and a serial order runs
it as a whole call in its slot. A code-started thread the schedule does not name runs free as before, and is reported;
a failing serial order it ran alongside is not counted as a failure of whole calls. A process is never adopted, and
the replay says so.
"""

import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.repro import reproduce

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.scheduler import DeterministicScheduler, ScheduleError  # noqa: E402

MOD = '''
import multiprocessing
import threading
import time


def _child():
    pass


class Server:
    def __init__(self, pause=0.0):
        self.tasks = []
        self.lock = threading.Lock()
        self.entered = []
        self.seen_at_append = None
        self.pause = pause
        self.gone = threading.Event()
        self.started = []

    def _loop(self):
        self.entered.append(threading.current_thread())
        n = len(self.entered)
        with self.lock:
            try:
                self.tasks.remove(threading.current_thread())
            except ValueError:
                pass
        return n

    def accept(self):
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()
        time.sleep(self.pause)
        with self.lock:
            self.seen_at_append = len(self.entered)
            self.tasks.append(t)

    def _serve(self):
        self.gone.wait(5)
        with self.lock:
            try:
                self.tasks.remove(threading.current_thread())
            except ValueError:
                pass

    def accept_serving(self):
        t = threading.Thread(target=self._serve, daemon=True)
        self.started.append(t)
        t.start()
        time.sleep(self.pause)
        with self.lock:
            self.tasks.append(t)

    def spawn(self):
        p = multiprocessing.get_context("spawn").Process(target=_child)
        p.start()
        p.join(30)
'''

POINTS = '''
def points():
    return {locate(M, "t.start()", within="Server.accept"): "start",
            locate(M, "with self.lock:", within="Server.accept"): "append",
            locate(M, "n = len(self.entered)", within="Server._loop"): "loop",
            locate(M, "with self.lock:", within="Server._loop"): "remove"}


def check(ctx, results):
    s = ctx["s"]
    for t in list(s.tasks):
        t.join(2)
    stale = [t for t in s.tasks if not t.is_alive()]
    return f"{len(stale)} finished session thread(s) left in tasks" if stale else None
'''

# the harness names the thread accept() starts: the schedule's "ses"
ADOPTING = '''
from dxshim.scheduler import locate
import {pkg}.mod as M

ADOPT = {{"ses": "Server._loop"}}


def setup(copies):
    return {{"s": M.Server()}}


def workers(ctx, threads):
    fns = {{"acc": ctx["s"].accept}}
    return {{t: fns[t] for t in threads}}
''' + POINTS

# the old workaround: no ADOPT; the code's thread runs free, and accept() is slow to record it
FREE = '''
from dxshim.scheduler import locate
import {pkg}.mod as M


def setup(copies):
    return {{"s": M.Server(pause=0.2)}}


def workers(ctx, threads):
    return {{"acc": ctx["s"].accept}}
''' + POINTS

# the stand-in workaround: no ADOPT; worker "ses" stands for the thread the code starts (it makes the client leave
# and waits for the real thread), which runs free
STANDIN = '''
from dxshim.scheduler import locate
import {pkg}.mod as M


def setup(copies):
    return {{"s": M.Server(pause=0.2)}}


def workers(ctx, threads):
    s = ctx["s"]

    def ses():
        s.gone.set()                    # @step loop
        for t in list(s.started):       # @step remove
            if t.ident is not None:     # only a thread acc has started, as a harness that finds it by name sees it
                t.join(5)
    fns = {{"acc": s.accept_serving, "ses": ses}}
    return {{t: fns[t] for t in threads}}


def points():
    return {{locate(M, "t.start()", within="Server.accept_serving"): "start",
            locate(M, "with self.lock:", within="Server.accept_serving"): "append"}}


def check(ctx, results):
    s = ctx["s"]
    for t in list(s.tasks):
        t.join(2)
    stale = [t for t in s.tasks if not t.is_alive()]
    return f"{len(stale)} finished session thread(s) left in tasks" if stale else None
'''

# a harness worker that starts a thread itself, from the harness file: the harness's own thread, never adopted
OWN = '''
import threading
from dxshim.scheduler import locate
import {pkg}.mod as M


def setup(copies):
    return {{"s": M.Server(), "helper": []}}


def workers(ctx, threads):
    def acc():
        h = threading.Thread(target=lambda: ctx["helper"].append(1))
        h.start()
        h.join(5)
        x = len(ctx["helper"])          # @step start
        return x                        # @step append
    return {{"acc": acc}}


def points():
    return {{}}


def check(ctx, results):
    return None if ctx["helper"] == [1] else "the harness's helper thread did not run"
'''

PROCESS = '''
from dxshim.scheduler import locate
import {pkg}.mod as M


def setup(copies):
    return {{"s": M.Server()}}


def workers(ctx, threads):
    def acc():
        ctx["s"].spawn()                # @step start
        ctx["done"] = True              # @step append
    return {{"acc": acc}}


def points():
    return {{}}


def check(ctx, results):
    return "spawned" if ctx.get("done") else None
'''


def _project(tmp_path, harness: str, pkg: str):
    root = tmp_path / "proj"
    (root / pkg).mkdir(parents=True)
    (root / pkg / "__init__.py").write_text("")
    (root / pkg / "mod.py").write_text(MOD)
    (root / ".deixon").mkdir()
    h = root / ".deixon" / "harness_tasks.py"
    h.write_text(harness.replace("{{", "{").replace("}}", "}").replace("{pkg}", pkg))
    return root, h


def _st(i, action, acc, ses, args=()):
    return TraceState(i, action, {"pc": f'[acc |-> "{acc}", ses |-> "{ses}"]'}, args)


def _start_before_record() -> TLCRun:
    """acc starts ses; ses ends and removes itself; only then does acc record it: a finished thread left listed."""
    trace = (_st(1, "Init", "start", "loop"), _st(2, "Start", "append", "loop", ("acc",)),
             _st(3, "Loop", "append", "remove", ("ses",)), _st(4, "Remove", "append", "done", ("ses",)),
             _st(5, "Append", "done", "done", ("acc",)))
    return TLCRun("invariant", "NoStaleTask", 12, 5, 5, 2, trace, None, {}, False, "", None)


def _one_thread() -> TLCRun:
    def st(i, action, acc, args=()):
        return TraceState(i, action, {"pc": f'[acc |-> "{acc}"]'}, args)
    trace = (st(1, "Init", "start"), st(2, "Start", "append", ("acc",)), st(3, "Append", "done", ("acc",)))
    return TLCRun("invariant", "NoStaleTask", 3, 3, 3, 2, trace, None, {}, False, "", None)


def _load(tmp_path, pkg):
    """The code module, imported for a scheduler-level test."""
    import importlib
    root = tmp_path / "proj"
    (root / pkg).mkdir(parents=True)
    (root / pkg / "__init__.py").write_text("")
    (root / pkg / "mod.py").write_text(MOD)
    sys.path.insert(0, str(root))
    return importlib.import_module(f"{pkg}.mod")


def _points(M):
    from dxshim.scheduler import locate
    return {locate(M, "t.start()", within="Server.accept"): "start",
            locate(M, "with self.lock:", within="Server.accept"): "append",
            locate(M, "n = len(self.entered)", within="Server._loop"): "loop",
            locate(M, "with self.lock:", within="Server._loop"): "remove"}


# -- the race once mislabelled -------------------------------------------------------------------------------------------------

def test_a_code_started_thread_that_removes_itself_before_its_starter_records_it_is_a_race(tmp_path):
    root, h = _project(tmp_path, ADOPTING, "r74race")
    rep = reproduce(_start_before_record(), h, root=root, copies=1, subject="Tasks", runs=2)
    assert rep.error is None, rep.error
    assert rep.schedule == [("acc", "start"), ("ses", "loop"), ("ses", "remove"), ("acc", "append")]
    assert rep.failures == ["1 finished session thread(s) left in tasks"] * 2
    assert rep.reproduced and rep.kind == "race", (rep.kind, rep.label)
    # the serial order of whole calls holds; ses cannot run before the call that starts it
    outcomes = {tuple(o["order"]): o["outcome"] for o in rep.serial_orders}
    assert outcomes[("acc", "ses")] == "holds"
    assert outcomes.get(("ses", "acc"), "did not complete") == "did not complete"
    assert not any(o["outcome"] == "fails" for o in rep.serial_orders)
    assert any("ses is the thread the code starts that matches 'Server._loop'" in n for n in rep.notes)
    assert any(n.startswith("code-started thread: ses (Server._loop, started by acc at mod.py:")
               and n.endswith("adopted and scheduled") for n in rep.notes)


def test_a_serial_order_that_a_code_started_thread_ran_free_in_does_not_make_it_an_ordering_defect(tmp_path):
    # the stand-in shape: "ses, acc" fails only because acc's own thread ran alongside acc
    root, h = _project(tmp_path, STANDIN, "r74standin")
    rep = reproduce(_start_before_record(), h, root=root, copies=1, subject="Tasks", runs=2)
    assert rep.failures == ["1 finished session thread(s) left in tasks"] * 2
    assert rep.reproduced and rep.kind == "race" and rep.failing_order is None, (rep.kind, rep.label)
    outcomes = {tuple(o["order"]): o for o in rep.serial_orders}
    assert outcomes[("acc", "ses")]["outcome"] == "holds"
    bad = outcomes[("ses", "acc")]
    assert bad["outcome"] == "fails"
    assert bad["ran_free"][0].startswith("acc_1 (Server._serve, started by acc at mod.py:")
    assert "failed, but a thread the code started ran free alongside the calls" in rep.label
    assert "ADOPT" in rep.label
    assert any("acc_1 (Server._serve" in n and "not named by the schedule, so it ran free" in n for n in rep.notes)


def test_a_failure_in_every_serial_order_with_a_code_started_thread_running_free_says_so(tmp_path):
    root, h = _project(tmp_path, FREE, "r74free")
    rep = reproduce(_one_thread(), h, root=root, copies=1, subject="Tasks", runs=2, isolate=False)
    # every run fails, the one serial order too: a deterministic defect, but it may be a race with its own thread
    assert rep.failures == ["1 finished session thread(s) left in tasks"] * 2
    assert rep.kind == "deterministic" and rep.deterministic
    assert rep.serial_orders[0]["ran_free"][0].startswith("acc_1 (Server._loop, started by acc at mod.py:")
    assert "a thread the code started ran free alongside the calls" in rep.label
    assert "may still need their interleaving" in rep.error


# -- the scheduler ---------------------------------------------------------------------------------------------------

def test_a_code_started_thread_parks_before_its_first_line_and_is_scheduled_by_name(tmp_path):
    M = _load(tmp_path, "r74park")
    s = M.Server()
    d = DeterministicScheduler({"acc": s.accept}, points=_points(M), adopt={"ses": "Server._loop"}, timeout=3)
    results = d.run([("acc", "start"), ("acc", "append"), ("ses", "loop"), ("ses", "remove")])
    # ses had run none of its code when acc recorded it: it waited at its start until the schedule named it
    assert s.seen_at_append == 0
    assert s.tasks == [] and len(s.entered) == 1
    assert d.log == [("acc", "start"), ("acc", "append"), ("ses", "loop"), ("ses", "remove")]
    assert results == {"acc": None, "ses": None}        # Thread.run returns nothing; an exception would be here
    assert [(x["name"], x["target"], x["starter"], x["scheduled"]) for x in d.started] == \
        [("ses", "Server._loop", "acc", True)]

    # the other order: ses removes itself before acc records it; the default name acc_1 names it as well
    s = M.Server()
    d = DeterministicScheduler({"acc": s.accept}, points=_points(M), adopt={"ses": "acc_1"}, timeout=3)
    d.run([("acc", "start"), ("ses", "loop"), ("ses", "remove"), ("acc", "append")])
    assert s.seen_at_append == 1 and len(s.tasks) == 1 and not s.tasks[0].is_alive()


def test_a_serial_order_runs_a_code_started_thread_as_a_whole_call_in_its_slot(tmp_path):
    M = _load(tmp_path, "r74serial")
    s = M.Server()
    d = DeterministicScheduler({"acc": s.accept}, points=_points(M), adopt={"ses": "_loop"}, timeout=3)
    d.run_serial(["acc", "ses"])
    assert s.seen_at_append == 0 and s.tasks == []
    assert d.log == [("acc", "start"), ("acc", "append"), ("ses", "loop"), ("ses", "remove")]
    s = M.Server()
    d = DeterministicScheduler({"acc": s.accept}, points=_points(M), adopt={"ses": "_loop"}, timeout=3)
    with pytest.raises(ScheduleError, match="no call before it started such a thread"):
        d.run_serial(["ses", "acc"])


def test_a_thread_the_harness_starts_itself_is_unchanged(tmp_path):
    root, h = _project(tmp_path, OWN, "r74own")
    import importlib.util
    spec = importlib.util.spec_from_file_location("r74own_harness", h)
    hm = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(root))
    spec.loader.exec_module(hm)
    ctx = hm.setup(1)
    d = DeterministicScheduler(hm.workers(ctx, ["acc"]), points={}, timeout=3, exempt={str(h)})
    d.run([("acc", "start"), ("acc", "append")])
    assert ctx["helper"] == [1] and d.started == []
    rep = reproduce(_one_thread(), h, root=root, copies=1, subject="Own", runs=1, isolate=False)
    assert not any("code-started" in n for n in rep.notes)
    assert all("ran_free" not in o for o in rep.serial_orders)


def test_a_process_the_code_starts_is_not_adopted_and_the_replay_says_so(tmp_path):
    root, h = _project(tmp_path, PROCESS, "r74proc")
    rep = reproduce(_one_thread(), h, root=root, copies=1, subject="Proc", runs=1, isolate=False)
    assert any(n.startswith("code-started process: acc_1 (_child, started by acc at mod.py:")
               and "a process: the scheduler cannot run its steps, so it was not adopted and ran free" in n
               for n in rep.notes), rep.notes

    # named by ADOPT, it is still a process: a schedule that names it says why it cannot run it
    M = sys.modules.get("r74proc.mod")
    if M is None:
        sys.path.insert(0, str(root))
        import importlib
        M = importlib.import_module("r74proc.mod")
    s = M.Server()

    def acc():
        s.spawn()                       # @step start
        return 1                        # @step append
    d = DeterministicScheduler({"acc": acc}, points={}, adopt={"kid": "_child"}, timeout=10)
    with pytest.raises(ScheduleError, match="which the code started as a process"):
        d.run([("acc", "start"), ("acc", "append"), ("kid", "run")])

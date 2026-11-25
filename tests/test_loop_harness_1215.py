"""Loop-harness ergonomics.

Four problems of the one-event-loop replay (``dxshim.loopsched``, ``repro``), each fixed here:

1. **Step points inside asyncio.** A task awaiting ``asyncio.wait_for`` is suspended in asyncio's own
   ``return await fut``, and that innermost frame was the task's point. Now its suspension point is the innermost
   frame of the code under test (under the root; not stdlib, site-packages, dxshim, or a stand-in beside the
   harness), else of the harness; messages name it and a label there names resuming from it.
2. **A task's first step in harness code** (``async def d(): await srv.disconnect()``) was unspecified. Now the
   first step starts the task and is named by a label its run passes before it first suspends (a ``# @step``
   marker on the harness line, or a point above the first await); a schedule naming it by its first await's label
   is refused with a message that says so.
3. **CANCEL sharing an await with another step.** A serial order delivered the own-cancel ``stop`` at the task's
   first suspension, so a synchronizer whose ``iter`` shares that await never iterated. Now the cancel is
   delivered at the same arrival at that await as in the counterexample.
4. **A harness import failure reported as thread mode.** The mode is read from the harness's source before the
   import, and the error names the missing module (or the removed stdlib name and the boundary note).

Every fixture is synthetic: a tiny package under tmp_path, counterexamples built by hand.
"""

import asyncio
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.repro import _load_harness, harness_source_mode, reproduce

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.loopsched import LoopScheduler  # noqa: E402
from dxshim.scheduler import ScheduleError  # noqa: E402

_N = iter(range(10_000))


def _trace(steps, threads) -> TLCRun:
    pcs = {t: "start" for t in threads}
    fmt = lambda: "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"   # noqa: E731
    trace = [TraceState(1, "Init", {"pc": fmt()})]
    for i, (t, action) in enumerate(steps, start=2):
        pcs[t] = f"after_{action}"
        trace.append(TraceState(i, action.capitalize(), {"pc": fmt()}, (t,)))
    return TLCRun("invariant", "P", 12, 5, 5, len(trace) - 1, tuple(trace), None, {}, False, "", None)


@pytest.fixture
def project(tmp_path):
    made = []

    def make(source: str):
        pkg = f"r12loop{next(_N)}"
        root = tmp_path / f"proj{pkg}"
        (root / "src" / pkg).mkdir(parents=True)
        (root / "src" / pkg / "__init__.py").write_text("")
        (root / "src" / pkg / "mod.py").write_text(source)
        (root / ".deixon").mkdir()
        made.append(pkg)
        return root, pkg

    yield make
    for m in [m for m in sys.modules if m.split(".")[0] in made]:
        del sys.modules[m]


def _harness(root: Path, pkg: str, text: str, name: str = "harness.py") -> Path:
    p = root / ".deixon" / f"{next(_N)}_{name}"
    p.write_text(text.replace("@PKG@", pkg))
    return p


def _sched(root: Path, hpath: Path, threads, **kw):
    h = _load_harness(hpath, root)
    s = LoopScheduler(timeout=2.0, points=h.points(), cancels=getattr(h, "CANCEL", None),
                      code_root=root, harness=hpath, **kw)
    ctx = s.call(h.setup, 1)
    s.bind(s.call(h.workers, ctx, list(threads)))
    return s, h, ctx


# ---------------------------------------------------------------- 1. the suspension point is the code's own await

WAITER = '''
import asyncio


class Conn:
    def __init__(self):
        self.fut = asyncio.get_running_loop().create_future()
        self.log = []

    async def request(self):
        self.log.append("sent")
        resp = await asyncio.wait_for(self.fut, 5)
        self.log.append(resp)
        return resp

    async def request_multiline(self):
        self.log.append("sent")
        resp = await asyncio.wait_for(
            self.fut,
            5)
        self.log.append(resp)
        return resp

    def answer(self):
        self.fut.set_result("ok")
'''

WAITER_HARNESS = '''
import asyncio

from dxshim.scheduler import locate
from @PKG@ import mod

LOOP = True


def setup(copies):
    return {"conn": mod.Conn()}


def workers(ctx, threads):
    conn = ctx["conn"]

    async def r():
        return await conn.@METHOD@()

    def a():
        conn.answer()

    return {t: {"R": r, "A": a}[t] for t in threads}


def points():
    return {
        locate(mod, 'self.log.append("sent")', within="Conn.@METHOD@"): "send",
        @RESUME@: "resp",
        locate(mod, "self.fut.set_result", within="Conn.answer"): "answer",
    }


def check(ctx, results):
    return None
'''

PROJECT_RESUME = 'locate(mod, "resp = await asyncio.wait_for(", within="Conn.@METHOD@")'
# the old workaround: the point on asyncio's own line inside wait_for
STDLIB_RESUME = 'locate(asyncio.tasks, "return await fut", within=asyncio.wait_for)'
CX = [("R", "send"), ("A", "answer"), ("R", "resp")]


def _waiter(project, resume: str, method: str = "request"):
    root, pkg = project(WAITER)
    text = WAITER_HARNESS.replace("@RESUME@", resume).replace("@METHOD@", method)
    return root, _harness(root, pkg, text)


def test_a_task_awaiting_wait_for_is_suspended_at_the_codes_own_await(project):
    root, hp = _waiter(project, PROJECT_RESUME)
    s, _, ctx = _sched(root, hp, ["R", "A"])
    try:
        s.run(CX)
        assert s.log == CX and ctx["conn"].log == ["sent", "ok"]
    finally:
        s.close()


def test_the_message_names_the_codes_line_not_asyncios(project):
    root, hp = _waiter(project, PROJECT_RESUME)
    s, _, _ = _sched(root, hp, ["R", "A"])
    try:
        with pytest.raises(ScheduleError) as exc:
            s.run([("R", "send"), ("R", "resp")])       # nothing answered: R is not ready
        assert "mod.py" in str(exc.value) and "await asyncio.wait_for(" in str(exc.value)
        assert "tasks.py" not in str(exc.value)
    finally:
        s.close()


def test_a_multiline_await_is_one_arrival(project):
    root, hp = _waiter(project, PROJECT_RESUME, method="request_multiline")
    s, _, ctx = _sched(root, hp, ["R", "A"])
    try:
        s.run(CX)
        assert ctx["conn"].log == ["sent", "ok"]
    finally:
        s.close()


def test_control_a_point_inside_asyncio_still_counts(project):
    # older harnesses named asyncio's line; a label on a frame inside the suspension point still counts
    root, hp = _waiter(project, STDLIB_RESUME)
    s, _, ctx = _sched(root, hp, ["R", "A"])
    try:
        s.run(CX)
        assert ctx["conn"].log == ["sent", "ok"]
    finally:
        s.close()


def test_control_without_a_code_frame_the_harness_line_is_the_point(project):
    # a worker that awaits asyncio itself: no code-under-test frame, so the harness line is where it waits
    root, pkg = project(WAITER)
    hp = _harness(root, pkg, '''
import asyncio

LOOP = True


def setup(copies):
    return {"n": []}


def workers(ctx, threads):
    async def w():
        ctx["n"].append(1)                  # @step first
        await asyncio.sleep(0)              # @step again
        ctx["n"].append(2)
    return {t: w for t in threads}


def points():
    return {}


def check(ctx, results):
    return None
''')
    s, _, ctx = _sched(root, hp, ["W"])
    try:
        w = s.workers["W"]
        s.run([("W", "first"), ("W", "again")])
        assert ctx["n"] == [1, 2]
        assert s._role(str(hp)) == 1 and s._role(asyncio.tasks.__file__) == 0
    finally:
        s.close()


def test_a_stand_in_beside_the_harness_is_not_code_under_test(project):
    root, pkg = project(WAITER)
    hp = _harness(root, pkg, "LOOP = True\n")
    shim = root / ".deixon" / "compat.py"
    shim.write_text("")
    s = LoopScheduler(timeout=1.0, code_root=root, harness=hp)
    try:
        assert s._role(str(shim)) == 0 and s._role(str(hp)) == 1
        assert s._role(str(root / "src" / pkg / "mod.py")) == 2
        assert s._role(str(Path(pytest.__file__))) == 0      # site-packages
    finally:
        s.close()


# ---------------------------------------------------------------- 2. a task's first step

FIRST = '''
import asyncio


class Server:
    def __init__(self):
        self.ev = asyncio.Event()
        self.log = []

    async def disconnect(self):
        await self.ev.wait()
        self.log.append("disconnected")

    def release(self):
        self.ev.set()
'''

FIRST_HARNESS = '''
from dxshim.scheduler import locate
from @PKG@ import mod

LOOP = True


def setup(copies):
    return {"srv": mod.Server()}


def workers(ctx, threads):
    srv = ctx["srv"]

    async def d():
        await srv.disconnect()  @MARK@

    def r():
        srv.release()

    return {t: {"D": d, "R": r}[t] for t in threads}


def points():
    return {locate(mod, "await self.ev.wait()", within="Server.disconnect"): "woken",
            locate(mod, "self.ev.set()", within="Server.release"): "release"}


def check(ctx, results):
    return None
'''


def _first(project, mark: str):
    root, pkg = project(FIRST)
    return root, _harness(root, pkg, FIRST_HARNESS.replace("@MARK@", mark))


def test_the_first_step_is_a_marker_on_the_harness_line(project):
    root, hp = _first(project, "# @step disc")
    s, _, ctx = _sched(root, hp, ["D", "R"])
    try:
        s.run([("D", "disc"), ("R", "release"), ("D", "woken")])
        assert ctx["srv"].log == ["disconnected"]
    finally:
        s.close()


def test_a_label_at_the_first_await_does_not_name_the_start(project):
    root, hp = _first(project, "")
    s, _, _ = _sched(root, hp, ["D", "R"])
    try:
        with pytest.raises(ScheduleError) as exc:
            s.run([("D", "woken"), ("R", "release"), ("D", "woken")])
        msg = str(exc.value)
        assert "not started" in msg and "first step starts it" in msg and "# @step" in msg
        assert "mod.py" in msg and "await self.ev.wait()" in msg
    finally:
        s.close()


def test_control_the_first_await_label_names_the_resumption(project):
    # the same label is accepted once the task has started: resuming from that await
    root, hp = _first(project, "# @step disc")
    s, _, _ = _sched(root, hp, ["D", "R"])
    try:
        s.run([("D", "disc"), ("R", "release"), ("D", "woken")])
        assert s.log[-1] == ("D", "woken")
    finally:
        s.close()


# ---------------------------------------------------------------- 3. a cancel step that shares its await

SYNC = '''
import asyncio


class Sync:
    def __init__(self):
        self.n = 0

    async def run(self):
        while True:
            await asyncio.sleep(0)
            self.n += 1
'''

SYNC_HARNESS = '''
from dxshim.scheduler import locate
from @PKG@ import mod

LOOP = True
CANCEL = {"stop"}


def setup(copies):
    return {"s": mod.Sync()}


def workers(ctx, threads):
    s = ctx["s"]

    async def sy():
        await s.run()  # @step start

    return {t: sy for t in threads}


def points():
    return {locate(mod, "await asyncio.sleep(0)", within="Sync.run"): ("iter", "stop")}


def check(ctx, results):
    return None
'''


def _serial(project, schedule):
    root, pkg = project(SYNC)
    hp = _harness(root, pkg, SYNC_HARNESS)
    s, _, ctx = _sched(root, hp, ["S"])
    try:
        out = s.run_serial(["S"], schedule)
        return ctx["s"].n, out["S"], s
    finally:
        s.close()


def test_serial_cancel_comes_after_the_iterations_the_counterexample_takes(project):
    n, result, s = _serial(project, [("S", "start"), ("S", "iter"), ("S", "stop")])
    assert isinstance(result, asyncio.CancelledError) and n == 1
    n, _, _ = _serial(project, [("S", "start"), ("S", "iter"), ("S", "iter"), ("S", "stop")])
    assert n == 2


def test_control_a_cancel_with_no_iteration_before_it_cancels_at_the_first_arrival(project):
    n, result, _ = _serial(project, [("S", "start"), ("S", "stop")])
    assert isinstance(result, asyncio.CancelledError) and n == 0


def test_own_cancels_counts_only_steps_sharing_the_cancels_point(project):
    root, pkg = project(SYNC)
    hp = _harness(root, pkg, SYNC_HARNESS)
    s, _, _ = _sched(root, hp, ["S"])
    try:
        plan = s.own_cancels([("S", "start"), ("S", "iter"), ("T", "iter"), ("S", "other"), ("S", "stop")])
        assert plan == {"S": [["stop", 2]]}
    finally:
        s.close()


def test_the_counterexample_order_still_cancels_where_the_schedule_says(project):
    root, pkg = project(SYNC)
    hp = _harness(root, pkg, SYNC_HARNESS)
    s, _, ctx = _sched(root, hp, ["S"])
    try:
        out = s.run([("S", "start"), ("S", "iter"), ("S", "iter"), ("S", "stop")])
        assert isinstance(out["S"], asyncio.CancelledError) and ctx["s"].n == 2
    finally:
        s.close()


# ---------------------------------------------------------------- 4. a harness whose import fails

MISSING_LOOP = '''
import asyncio
import r12_no_such_module_xyz          # a dependency the replay's interpreter does not have

LOOP = True


def setup(copies):
    return {}


def workers(ctx, threads):
    async def w():
        await asyncio.sleep(0)
    return {t: w for t in threads}


def points():
    return {}


def check(ctx, results):
    return None
'''


def _rep(root, hp, steps=(("A", "go"),), threads=("A",)):
    return reproduce(_trace(list(steps), list(threads)), hp, root=root, copies=1, subject="S", runs=1,
                     isolate=False)


def test_a_loop_harness_whose_import_fails_is_reported_in_loop_mode_naming_the_module(project):
    root, pkg = project("")
    rep = _rep(root, _harness(root, pkg, MISSING_LOOP))
    assert rep.mode == "loop" and rep.loop == "harness" and not rep.reproduced
    assert rep.error.startswith("harness import failed: ModuleNotFoundError")
    assert "'r12_no_such_module_xyz' is not importable by the replay's interpreter" in rep.error
    assert "import r12_no_such_module_xyz" in rep.error        # where it was imported


def test_async_workers_alone_make_the_failed_import_loop_mode(project):
    root, pkg = project("")
    rep = _rep(root, _harness(root, pkg, MISSING_LOOP.replace("LOOP = True\n", "")))
    assert rep.mode == "loop"


def test_control_a_thread_harness_whose_import_fails_stays_thread_mode(project):
    root, pkg = project("")
    text = MISSING_LOOP.replace("LOOP = True\n", "").replace("    async def w():\n        await asyncio.sleep(0)\n",
                                                             "    def w():\n        pass\n")
    rep = _rep(root, _harness(root, pkg, text))
    assert rep.mode == "threads" and rep.loop is None
    rep = _rep(root, _harness(root, pkg, MISSING_LOOP.replace("LOOP = True", "LOOP = False")))
    assert rep.mode == "threads"


def test_harness_source_mode_reads_the_flag_without_importing(project):
    root, pkg = project("")
    assert harness_source_mode(_harness(root, pkg, MISSING_LOOP)) == "loop"
    assert harness_source_mode(_harness(root, pkg, "LOOP: bool = True\n")) == "loop"
    assert harness_source_mode(_harness(root, pkg, "LOOP = False\nasync def workers(): pass\n")) == "threads"
    assert harness_source_mode(_harness(root, pkg, "def workers(ctx, t):\n    def w(): pass\n")) == "threads"


OLD_ASYNCIO = '''
import asyncio


class Client:
    @asyncio.coroutine
    def run(self):
        yield from asyncio.sleep(0)
        return "ran"
'''

OLD_HARNESS = '''
import asyncio
@STANDIN@
from @PKG@ import mod

LOOP = True


def setup(copies):
    return {"c": mod.Client()}


def workers(ctx, threads):
    async def a():
        return await ctx["c"].run()  # @step go
    return {t: a for t in threads}


def points():
    return {}


def check(ctx, results):
    return None if results["A"] == "ran" else f"got {results['A']!r}"
'''


@pytest.fixture
def no_coroutine():
    had = hasattr(asyncio, "coroutine")
    saved = getattr(asyncio, "coroutine", None)
    if had:
        delattr(asyncio, "coroutine")
    yield
    if had:
        asyncio.coroutine = saved
    elif hasattr(asyncio, "coroutine"):
        delattr(asyncio, "coroutine")


def test_code_that_needs_a_removed_asyncio_name_points_at_the_boundary_note(project, no_coroutine):
    root, pkg = project(OLD_ASYNCIO)
    rep = _rep(root, _harness(root, pkg, OLD_HARNESS.replace("@STANDIN@", "")))
    assert rep.mode == "loop" and not rep.reproduced
    assert "asyncio.coroutine, which CPython 3.11 removed" in rep.error
    assert "python_target" in rep.error and "cannot run on CPython ≥ 3.11" in rep.error
    assert "mod.py" in rep.error and "@asyncio.coroutine" in rep.error   # the code's line, not asyncio's raise


def test_control_with_a_documented_stand_in_the_loop_replay_runs(project, no_coroutine):
    root, pkg = project(OLD_ASYNCIO)
    standin = "import types\nasyncio.coroutine = types.coroutine     # stand-in: removed in 3.11\n"
    rep = _rep(root, _harness(root, pkg, OLD_HARNESS.replace("@STANDIN@", standin)))
    assert rep.mode == "loop" and not (rep.error or "").startswith("harness import failed")
    assert not rep.control_ran.startswith("none: the harness failed")     # the replay ran on the code

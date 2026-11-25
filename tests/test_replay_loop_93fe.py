"""Replays of tasks of ONE asyncio event loop.

``reproduce`` drove OS threads only, so a user (an asyncio ``Assembler.get`` cancellation) emulated
asyncio tasks with threads, and the replay labelled a one-loop bug ``race``, ``gil_reachable: true``; another
user could not write a harness at all. Now:

- a loop harness (``LOOP = True``, or ``async def`` workers) runs its workers as tasks of one event loop in one OS
  thread (``dxshim.loopsched``): the schedule decides which task resumes at each await, ``CANCEL`` steps cancel a
  task at its await, and a task blocking the loop's thread is a ``loop-blocked`` hang naming it;
- a loop replay's kind is confirm's one-loop kind (``ordering``) or ``deterministic``, with ``gil_reachable`` "n/a",
  never ``race``;
- a spec that declares ``@loop`` threads replayed by a thread harness gets ``undetermined``, not ``race``.

Every fixture is synthetic: a tiny package under tmp_path, counterexamples built by hand, and specs carrying only
the ``@loop`` tag the replay reads.
"""

import shutil
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState
from deixon_engine.loopdecl import loop_declarations
from deixon_engine.repro import (KIND_ORDERING, KIND_UNDETERMINED, LOOP_GIL_NOTE, LOOP_KIND_REASON, RACE_LABEL,
                                    FindingLog, failing_test, harness_mode, reproduce)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "shims" / "python"))

from dxshim.loopsched import LoopScheduler  # noqa: E402
from dxshim.scheduler import ScheduleError  # noqa: E402

_N = iter(range(10_000))


def _trace(steps, threads, outcome="invariant", violated="P", final_pc=None) -> TLCRun:
    pcs = {t: "start" for t in threads}
    fmt = lambda: "[" + ", ".join(f'{k} |-> "{v}"' for k, v in pcs.items()) + "]"   # noqa: E731
    trace = [TraceState(1, "Init", {"pc": fmt()})]
    for i, (t, action) in enumerate(steps, start=2):
        pcs[t] = f"after_{action}"
        trace.append(TraceState(i, action.capitalize(), {"pc": fmt()}, (t,)))
    if final_pc:
        pcs.update(final_pc)
        trace[-1] = TraceState(trace[-1].index, trace[-1].action, {"pc": fmt()}, trace[-1].args)
    return TLCRun(outcome, violated if outcome != "deadlock" else None, 12, 5, 5, len(trace) - 1, tuple(trace),
                  None, {}, False, "", None)


def _project(tmp_path, source: str = ""):
    pkg = f"loopapp{next(_N)}"
    root = tmp_path / "proj"
    (root / "src" / pkg).mkdir(parents=True)
    (root / "src" / pkg / "__init__.py").write_text("")
    (root / "src" / pkg / "mod.py").write_text(source)
    (root / ".deixon").mkdir()
    return root, pkg


def _file(root: Path, name: str, text: str) -> Path:
    p = root / ".deixon" / name
    p.write_text(text)
    return p


def _loop_spec(root: Path, tasks: str = '{"G", "F"}', name: str = "Spec") -> Path:
    return _file(root, f"{name}{next(_N)}.tla", f"---- MODULE {name} ----\n\\* @loop L: Tasks\nTasks == {tasks}\n====\n")


# ---------------------------------------------------------------- the cancellation bug, in miniature (an Assembler)

ASM = '''
import asyncio
import collections


class SimpleQueue:
    def __init__(self):
        self.loop = asyncio.get_running_loop()      # needs a running loop, like websockets' SimpleQueue
        self.get_waiter = None
        self.queue = collections.deque()

    def put(self, item):
        self.queue.append(item)
        if self.get_waiter is not None and not self.get_waiter.done():
            self.get_waiter.set_result(None)

    async def get(self):
        if not self.queue:
            self.get_waiter = self.loop.create_future()
            try:
                await self.get_waiter
            finally:
                self.get_waiter.cancel()
                self.get_waiter = None
        return self.queue.popleft()

    def reset(self, items):
        assert not self.queue, "cannot reset() while queue isn't empty"
        self.queue.extend(items)


class Assembler:
    def __init__(self):
        self.frames = SimpleQueue()

    def put(self, frame):
        self.frames.put(frame)

    async def get(self):
        frames = []
        try:
            frames.append(await self.frames.get())
            frames.append(await self.frames.get())
        except asyncio.CancelledError:
            self.frames.reset(frames)
            raise
        return "".join(frames)
'''

ASM_LOOP_HARNESS = '''
import asyncio

from dxshim.scheduler import locate
from @PKG@ import mod

CANCEL = {"resumecancelled"}


def setup(copies):
    asm = mod.Assembler()
    asm.put("ca")
    return {"asm": asm}


def workers(ctx, threads):
    asm = ctx["asm"]

    async def g():
        return await asm.get()

    def f():
        asm.put("fe")

    return {t: {"G": g, "F": f}[t] for t in threads}


def points():
    return {
        locate(mod, "if not self.queue:", within="SimpleQueue.get"): "getfirst",
        locate(mod, "await self.get_waiter", within="SimpleQueue.get"): ("resume", "resumecancelled"),
        locate(mod, "self.frames.put(frame)", within="Assembler.put"): "put",
    }


def check(ctx, results):
    queued = list(ctx["asm"].frames.queue)
    g = results.get("G")
    if isinstance(g, asyncio.CancelledError):
        return None if queued == ["ca", "fe"] else f"canceled get() left the queue as {queued}"
    if isinstance(g, BaseException):
        return f"canceled get() raised {type(g).__name__}: {g}; queue now {queued}: a frame is lost"
    return None if g == "cafe" else f"get() returned {g!r}"
'''

# the thread-emulation harness shape: the coroutine stepped by hand on OS threads (send / throw)
ASM_THREAD_HARNESS = '''
import asyncio

from @PKG@ import mod


def setup(copies):
    loop = asyncio.new_event_loop()
    asyncio.events._set_running_loop(loop)
    try:
        asm = mod.Assembler()
    finally:
        asyncio.events._set_running_loop(None)
    asm.put("ca")
    return {"asm": asm}


def workers(ctx, threads):
    asm = ctx["asm"]

    def g():
        coro = asm.get()
        try:
            coro.send(None)  # @step getfirst
        except StopIteration as stop:
            return ("returned", stop.value)
        try:
            coro.throw(asyncio.CancelledError())  # @step resumecancelled
        except asyncio.CancelledError:
            return ("cancelled", None)
        except StopIteration as stop:
            return ("returned", stop.value)

    def f():
        asm.put("fe")  # @step put

    return {t: {"G": g, "F": f}[t] for t in threads}


def points():
    return {}


def check(ctx, results):
    queued = list(ctx["asm"].frames.queue)
    g = results.get("G")
    if isinstance(g, BaseException):
        return f"canceled get() raised {type(g).__name__}: {g}; queue now {queued}: a frame is lost"
    if g[0] == "returned":
        return None if g[1] == "cafe" else f"get() returned {g[1]!r}"
    return None if queued == ["ca", "fe"] else f"canceled get() left the queue as {queued}"
'''

CANCEL_CX = [("G", "getfirst"), ("F", "put"), ("G", "resumecancelled")]


@pytest.fixture
def asm(tmp_path):
    root, pkg = _project(tmp_path, ASM)
    spec = _loop_spec(root)
    yield root, pkg, spec
    for m in [m for m in sys.modules if m.split(".")[0] == pkg]:
        del sys.modules[m]


def test_loop_harness_replays_the_cancellation_bug_as_one_loop_ordering_with_no_gil_question(asm):
    root, pkg, spec = asm
    h = _file(root, "harness_loop.py", ASM_LOOP_HARNESS.replace("@PKG@", pkg))
    rep = reproduce(_trace(CANCEL_CX, ["G", "F"]), h, root=root, copies=1, subject="AsmCancel", runs=3, spec=spec)
    assert rep.mode == "loop" and rep.loop == "L"
    assert rep.reproduced and rep.error is None
    assert len(rep.failures) == 3 and all("AssertionError: cannot reset()" in f for f in rep.failures)
    # whole tasks hold in both orders: G alone is cancelled at its await with the queue empty, and puts its frame back
    assert [(o["order"], o["outcome"]) for o in rep.serial_orders] == [(["F", "G"], "holds"), (["G", "F"], "holds")]
    assert rep.kind == KIND_ORDERING and rep.kind != "race"
    assert rep.label.startswith("ordering (one event loop L)") and LOOP_KIND_REASON in rep.label
    assert LOOP_KIND_REASON in rep.kind_reason
    assert rep.gil_reachable == "n/a" and rep.gil["note"] == LOOP_GIL_NOTE
    log = FindingLog(root)
    log.record_reproduction(rep)
    f = log.report(title="t", status="bug", subject="AsmCancel", property="NoFrameLost", catalogue="data-consistency",
                   reproduction_id=rep.id)
    assert f["kind"] == "ordering" and f["gil_reachable"] == "n/a" and f["kind_label"] == rep.label
    assert LOOP_KIND_REASON in f["kind_reason"]


def test_the_cancel_step_is_what_reproduces_it(asm):
    root, pkg, spec = asm
    h = _file(root, "harness_nocancel.py", ASM_LOOP_HARNESS.replace("@PKG@", pkg).replace(
        'CANCEL = {"resumecancelled"}', "CANCEL = set()"))
    rep = reproduce(_trace(CANCEL_CX, ["G", "F"]), h, root=root, copies=1, subject="AsmCancel", runs=1, spec=spec)
    assert not rep.reproduced and rep.failures == []      # resumed normally: get() returns the whole message


def test_scheduler_cancels_at_the_await_and_honours_who_resumes(asm):
    root, pkg, _ = asm
    sys.path.insert(0, str(root / "src"))
    try:
        from dxshim.loopsched import replay
        import importlib.util
        p = _file(root, "harness_direct.py", ASM_LOOP_HARNESS.replace("@PKG@", pkg))
        spec = importlib.util.spec_from_file_location(f"hd{next(_N)}", p)
        h = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(h)
        assert "cannot reset()" in replay(h, CANCEL_CX, 1, timeout=2)
        assert replay(h, [("G", "getfirst"), ("G", "resumecancelled"), ("F", "put")], 1, timeout=2) is None
        assert replay(h, [("F", "put"), ("G", "getfirst")], 1, timeout=2) is None
        # G cannot resume before anything completes what it awaits: the wake-up must be modelled
        with pytest.raises(ScheduleError, match="not ready"):
            sched = LoopScheduler(timeout=0.5, points=h.points())
            try:
                ctx = sched.call(h.setup, 1)
                sched.bind(sched.call(h.workers, ctx, ["G", "F"]))
                sched.run([("G", "getfirst"), ("G", "resume"), ("F", "put")])
            finally:
                sched.close()
    finally:
        sys.path.remove(str(root / "src"))


def test_a_thread_emulated_loop_is_undetermined_not_a_race(asm):
    root, pkg, spec = asm
    h = _file(root, "harness_threads.py", ASM_THREAD_HARNESS.replace("@PKG@", pkg))
    assert harness_mode(object(), h) == "threads"
    rep = reproduce(_trace(CANCEL_CX, ["G", "F"]), h, root=root, copies=1, subject="AsmCancel", runs=2, spec=spec)
    assert rep.mode == "threads" and rep.reproduced
    assert rep.kind == KIND_UNDETERMINED and rep.kind != "race"
    assert "tasks of one event loop (@loop L)" in rep.kind_reason and "loop harness" in rep.kind_reason
    assert rep.gil_reachable is None and rep.gil.get("pauses") == []
    log = FindingLog(root)
    log.record_reproduction(rep)
    f = log.report(title="t", status="bug", subject="AsmCancel", property="NoFrameLost", catalogue="data-consistency",
                   reproduction_id=rep.id)
    assert f["kind"] == KIND_UNDETERMINED and f["kind_label"].startswith("undetermined:") and f["gil_reachable"] is None
    # the same harness without the spec's @loop tag is the old label: a race the GIL can reach
    rep2 = reproduce(_trace(CANCEL_CX, ["G", "F"]), h, root=root, copies=1, subject="AsmCancel", runs=2)
    assert rep2.kind == "race" and rep2.label == RACE_LABEL


def test_the_loop_failing_test_fails_while_the_bug_exists(asm):
    root, pkg, spec = asm
    h = _file(root, "harness_ft.py", ASM_LOOP_HARNESS.replace("@PKG@", pkg))
    rep = reproduce(_trace(CANCEL_CX, ["G", "F"]), h, root=root, copies=1, subject="AsmCancel", runs=1, spec=spec)
    text = failing_test(rep, h, root)
    assert "dxshim.loopsched import replay" in text
    ns: dict = {}
    exec(compile(text, "generated_test.py", "exec"), ns)
    test = next(v for k, v in ns.items() if k.startswith("test_"))
    with pytest.raises(AssertionError, match="cannot reset"):
        test()


# ---------------------------------------------------------------- controls

COUNTER_LOOP = '''
import asyncio

LOOP = @LOOP@


def setup(copies):
    return {"v": [0]}


def workers(ctx, threads):
    async def incr():
        seen = ctx["v"][0]                     # @step read
        await asyncio.sleep(0)
        ctx["v"][0] = @WRITE@                  # @step write
    return {t: incr for t in threads}


def points():
    return {}


def check(ctx, results):
    return None if ctx["v"][0] == @WANT@ else f"counter is {ctx['v'][0]}"
'''

LOST_UPDATE = [("G", "read"), ("F", "read"), ("G", "write"), ("F", "write")]


def _counter(root, write, want=2, loop="True"):
    return _file(root, f"harness_counter{next(_N)}.py",
                 COUNTER_LOOP.replace("@WRITE@", write).replace("@WANT@", str(want)).replace("@LOOP@", loop))


def test_a_lost_update_across_an_await_is_one_loop_ordering(tmp_path):
    root, _ = _project(tmp_path)
    h = _counter(root, "seen + 1")
    rep = reproduce(_trace(LOST_UPDATE, ["G", "F"]), h, root=root, copies=1, subject="C", runs=2,
                    spec=_loop_spec(root))
    assert rep.reproduced and rep.failures == ["counter is 1"] * 2
    assert rep.kind == KIND_ORDERING and rep.gil_reachable == "n/a" and rep.loop == "L"


def test_a_loop_failure_that_needs_no_interleaving_is_deterministic(tmp_path):
    root, _ = _project(tmp_path)
    h = _counter(root, "ctx['v'][0] + 1", want=3)          # two increments never make 3: fails in every order
    rep = reproduce(_trace(LOST_UPDATE, ["G", "F"]), h, root=root, copies=1, subject="C", runs=2,
                    spec=_loop_spec(root))
    assert not rep.reproduced and rep.deterministic and rep.kind == "deterministic"
    assert [o["outcome"] for o in rep.serial_orders] == ["fails", "fails"]
    assert rep.gil_reachable == "n/a" and rep.mode == "loop"


def test_a_loop_counterexample_that_the_code_rules_out_holds(tmp_path):
    root, _ = _project(tmp_path)
    h = _counter(root, "ctx['v'][0] + 1")                   # re-reads after the await: no lost update
    rep = reproduce(_trace(LOST_UPDATE, ["G", "F"]), h, root=root, copies=1, subject="C", runs=2,
                    spec=_loop_spec(root))
    assert not rep.reproduced and rep.failures == [] and rep.kind is None and rep.error is None


def test_async_workers_alone_make_a_loop_harness(tmp_path):
    root, _ = _project(tmp_path)
    h = _counter(root, "seen + 1").read_text().replace("LOOP = True\n", "")
    h = _file(root, "harness_noflag.py", h)
    rep = reproduce(_trace(LOST_UPDATE, ["G", "F"]), h, root=root, copies=1, subject="C", runs=1, isolate=False)
    assert rep.mode == "loop" and rep.loop == "harness" and rep.kind == KIND_ORDERING
    assert any("declares no @loop" in n for n in rep.notes)


def test_tasks_of_one_loop_cannot_interleave_where_a_task_does_not_suspend(tmp_path):
    root, _ = _project(tmp_path)
    h = _file(root, "harness_nosuspend.py", COUNTER_LOOP.replace("        await asyncio.sleep(0)\n", "")
              .replace("@WRITE@", "seen + 1").replace("@WANT@", "2").replace("@LOOP@", "True"))
    rep = reproduce(_trace(LOST_UPDATE, ["G", "F"]), h, root=root, copies=1, subject="C", runs=1, isolate=False)
    assert not rep.reproduced and "without suspending between them" in rep.error


THREAD_COUNTER = '''
def setup(copies):
    return {"v": [0]}


def workers(ctx, threads):
    def incr():
        x = ctx["v"][0]                 # @step read
        len(ctx["v"])                   # a C call returning: a GIL switch point before the write
        ctx["v"][0] = x + 1             # @step write
    return {t: incr for t in threads}


def points():
    return {}


def check(ctx, results):
    return None if ctx["v"][0] == 2 else f"lost update: {ctx['v'][0]}"
'''


def test_a_thread_race_is_unchanged(tmp_path):
    root, _ = _project(tmp_path)
    h = _file(root, "harness_threads.py", THREAD_COUNTER)
    spec = _file(root, "Plain.tla", "---- MODULE Plain ----\nThreads == {\"G\", \"F\"}\n====\n")
    rep = reproduce(_trace(LOST_UPDATE, ["G", "F"]), h, root=root, copies=1, subject="C", runs=2, spec=spec)
    assert rep.mode == "threads" and rep.loop is None
    assert rep.reproduced and rep.kind == "race" and rep.label == RACE_LABEL
    # 3.12 too: the scheduler primes opcode events at import, so the tracer sees the instructions on every run
    # (unprimed, about half the 3.12 runs got none and every pause fell back to uncertain)
    assert rep.gil_reachable is True and rep.gil.get("pauses") and rep.kind_reason is None, rep.gil


LOCK_BLOCK = '''
import asyncio
import threading

LOOP = True


def setup(copies):
    return {"lock": threading.Lock(), "done": []}


def workers(ctx, threads):
    async def work(name):
        ctx["lock"].acquire()                  # @step take
        await asyncio.sleep(0)
        ctx["lock"].release()                  # @step release
        ctx["done"].append(name)
    return {t: (lambda t=t: work(t)) for t in threads}


def points():
    return {}


def check(ctx, results):
    return None
'''


def test_a_task_blocking_the_loop_thread_is_a_loop_blocked_hang_naming_it(tmp_path):
    root, _ = _project(tmp_path)
    h = _file(root, "harness_lock.py", LOCK_BLOCK)
    cx = _trace([("A", "take"), ("B", "take")], ["A", "B"], outcome="deadlock",
                final_pc={"A": "release", "B": "take"})
    control = [("A", "take"), ("A", "release"), ("B", "take"), ("B", "release")]
    rep = reproduce(cx, h, root=root, copies=1, subject="L", runs=2, timeout=1.0, control=control,
                    spec=_loop_spec(root, '{"A", "B"}'))
    assert rep.mode == "loop" and len(rep.failures) == 2
    assert all(f.startswith("loop-blocked: task B blocks the event loop's thread") and "acquire()" in f
               for f in rep.failures)
    assert rep.reproduced and rep.kind == KIND_ORDERING and rep.gil_reachable == "n/a"
    assert rep.serial_orders == [] and "the control schedule completes" in rep.label   # no serial claim


# ---------------------------------------------------------------- the @loop reader

def test_loop_declarations_read_confirms_tag_forms(tmp_path):
    spec = tmp_path / "S.tla"
    spec.write_text('---- MODULE S ----\n\\* @loop L: Tasks\nTasks == {"G", "F"}\n\\* @loop M: 1..2\n====\n')
    decl, problems = loop_declarations(spec, None, {"G", "F", "1", "2"})
    assert decl == {"G": "L", "F": "L", "1": "M", "2": "M"} and problems == []
    cfg = tmp_path / "S.cfg"
    spec.write_text("---- MODULE S ----\nCONSTANT Coros\n\\* @loop L: Coros\n====\n")
    cfg.write_text("CONSTANT Coros = {a, b}\n")
    assert loop_declarations(spec, cfg, {"a", "b"})[0] == {"a": "L", "b": "L"}
    assert loop_declarations(None) == ({}, [])


def test_the_replay_reads_a_loop_set_over_cfg_constants_like_confirm(tmp_path):
    # loopdecl delegates to confirm's evaluator: a union over cfg constants, which the replay's former
    # copy of the grammar could not read, resolves the same way in both
    spec = tmp_path / "U.tla"
    spec.write_text("---- MODULE U ----\nCONSTANTS Closers, Readers\n\\* @loop L: Tasks\n"
                    "Tasks == Closers \\cup Readers\n====\n")
    cfg = tmp_path / "U.cfg"
    cfg.write_text("CONSTANTS\n  Closers = {1, 2}\n  Readers = {3}\n")
    decl, problems = loop_declarations(spec, cfg, {"1", "2", "3"})
    assert problems == [] and decl == {"1": "L", "2": "L", "3": "L"}

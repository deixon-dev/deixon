"""Loop-harness polish.

Four problems of the one-event-loop replay (``dxshim.loopsched``, ``repro``), each fixed here:

1. **First-step marker placement.** A ``# @step`` marker on a worker's ``async def`` line was "not started ... passed
   <await label>". Now a label on the worker's header names its first step, and later labels its first segment
   passes, in order, are its next consecutive steps. The strict rule stays: a label at the await where the task first
   suspends never names its start.
2. **Serial orders ignored the spec's ordering guards** (a peer's CLOSE before its DATA "failed" by the code's own
   DisconnectError and became the ``failing_order``). Now, with the spec, a serial order of whole tasks runs only when
   TLC finds it a behaviour of the spec; one it forbids is listed in ``serial_skipped``; one it cannot decide runs
   marked "not checked against the spec" and its failure is not counted.
3. **``setup`` could not await on the running loop** (undocumented). ``async def setup`` / ``check`` are awaited on
   the replay's loop; a thread harness with one is a harness failure that says so.
4. **The harness was imported in the calling (MCP server) process**, so a stand-in patching ``asyncio`` leaked into
   later tool calls. Its points and mode are now read in a child process.

Every fixture is synthetic: a tiny package under tmp_path; item 2's spec is checked by the real TLC.
"""

import asyncio
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import TLCRun, TraceState, run_tlc
from deixon_engine.repro import (HARNESS_FAILED, UNCHECKED, UNCHECKED_FAILS, _load_harness, reproduce)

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
        pkg = f"r13loop{next(_N)}"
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
    p = root / ".deixon" / f"h{next(_N)}_{name}"
    p.write_text(text.replace("@PKG@", pkg))
    return p


def _sched(root: Path, hpath: Path, threads):
    h = _load_harness(hpath, root)
    s = LoopScheduler(timeout=2.0, points=h.points(), cancels=getattr(h, "CANCEL", None),
                      code_root=root, harness=hpath)
    ctx = s.call(h.setup, 1)
    s.bind(s.call(h.workers, ctx, list(threads)))
    return s, h, ctx


# ---------------------------------------------------------------- 1. first steps: the worker's header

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
        self.log.append("released")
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

    async def d():  @DMARK@
        await srv.disconnect()

    def r():  @RMARK@
        srv.release()

    return {t: {"D": d, "R": r}[t] for t in threads}


def points():
    return {locate(mod, "await self.ev.wait()", within="Server.disconnect"): "woken"}


def check(ctx, results):
    return None
'''


def _first(project, dmark="# @step disc", rmark="# @step release"):
    root, pkg = project(FIRST)
    return root, _harness(root, pkg, FIRST_HARNESS.replace("@DMARK@", dmark).replace("@RMARK@", rmark))


def test_a_marker_on_the_async_def_line_names_the_first_step(project):
    root, hp = _first(project)
    s, _, ctx = _sched(root, hp, ["D", "R"])
    try:
        s.run([("D", "disc"), ("R", "release"), ("D", "woken")])
        assert ctx["srv"].log == ["released", "disconnected"]
        assert s.log == [("D", "disc"), ("R", "release"), ("D", "woken")]
    finally:
        s.close()


def test_a_marker_on_a_plain_function_workers_def_line_names_its_step(project):
    # R is a callback (a task that never suspends); its def-line marker names its one step
    root, hp = _first(project)
    s, _, ctx = _sched(root, hp, ["D", "R"])
    try:
        s.run([("R", "release"), ("D", "disc")])
        assert ctx["srv"].log == ["released", "disconnected"]
    finally:
        s.close()


def test_control_the_first_await_label_still_never_names_the_start(project):
    # the strict rule's safety: with or without a header marker, the label at the first await names the resume;
    # naming an unstarted task by it would shift every step of that task by one
    for dmark in ("", "# @step disc"):
        root, hp = _first(project, dmark=dmark)
        s, _, _ = _sched(root, hp, ["D", "R"])
        try:
            with pytest.raises(ScheduleError) as exc:
                s.run([("D", "woken"), ("R", "release"), ("D", "woken")])
            msg = str(exc.value)
            assert "not started" in msg and "first step starts it" in msg
            assert "`async def` line" in msg                     # the message names the header option
        finally:
            s.close()


SEGMENT_HARNESS = '''
import asyncio

LOOP = True


def setup(copies):
    return {"log": []}


def workers(ctx, threads):
    log = ctx["log"]

    async def t():  # @step start
        log.append("checked")             # @step skip
        log.append("validated")           # @step validate
        await asyncio.sleep(0)            # @step resume
        log.append("resumed")

    return {x: t for x in threads}


def points():
    return {}


def check(ctx, results):
    return None
'''


def test_three_consecutive_steps_of_one_segment_are_accepted_in_order(project):
    # a Skip action gives the task three steps it takes without suspending (start, skip, validate)
    root, pkg = project("")
    hp = _harness(root, pkg, SEGMENT_HARNESS)
    s, _, ctx = _sched(root, hp, ["T"])
    try:
        s.run([("T", "start"), ("T", "skip"), ("T", "validate"), ("T", "resume")])
        assert s.log == [("T", "start"), ("T", "skip"), ("T", "validate"), ("T", "resume")]
        assert ctx["log"] == ["checked", "validated", "resumed"]
    finally:
        s.close()


def test_control_consecutive_steps_out_of_the_order_the_run_passes_them_are_refused(project):
    root, pkg = project("")
    hp = _harness(root, pkg, SEGMENT_HARNESS)
    s, _, _ = _sched(root, hp, ["T"])
    try:
        with pytest.raises(ScheduleError) as exc:
            s.run([("T", "start"), ("T", "validate")])          # skips 'skip', which its run passed first
        assert "passed 'skip' before 'validate'" in str(exc.value)
    finally:
        s.close()


# ---------------------------------------------------------------- 2. serial orders the spec can run

SPEC = r'''---- MODULE R13Order ----
\* A opens (Open), waits, finishes (Finish); B is the peer's reply, which the spec allows only after A opened.
\* @loop L: {"A", "B"}
EXTENDS Naturals
VARIABLES pc, replied_waiting
vars == <<pc, replied_waiting>>
Init == pc = [t \in {"A", "B"} |-> "idle"] /\ replied_waiting = FALSE
Open == pc["A"] = "idle" /\ pc' = [pc EXCEPT !["A"] = "wait"] /\ UNCHANGED replied_waiting
Finish == pc["A"] = "wait" /\ pc' = [pc EXCEPT !["A"] = "done"] /\ UNCHANGED replied_waiting
Reply == pc["B"] = "idle" /\ @GUARD@
         /\ replied_waiting' = (pc["A"] = "wait") /\ pc' = [pc EXCEPT !["B"] = "done"]
Next == Open \/ Finish \/ Reply
Spec == Init /\ [][Next]_vars
NoReplyWhileWaiting == ~replied_waiting
====
'''

CFG = "SPECIFICATION Spec\nINVARIANT NoReplyWhileWaiting\n"

ORDER_CODE = '''
import asyncio


class DisconnectError(Exception):
    pass


class Chan:
    def __init__(self):
        self.state = "closed"
        self.replied_waiting = False

    async def open(self):
        self.state = "waiting"
        await asyncio.sleep(0)
        self.state = "open"

    def reply(self):
        if self.state == "closed":
            raise DisconnectError("Channel not being opened")
        self.replied_waiting = self.state == "waiting"
'''

ORDER_HARNESS = '''
from @PKG@ import mod

LOOP = True


def setup(copies):
    return {"chan": mod.Chan()}


def workers(ctx, threads):
    chan = ctx["chan"]

    async def a():  # @step open
        await chan.open()

    def b():  # @step reply
        chan.reply()

    return {t: {"A": a, "B": b}[t] for t in threads}


def points():
    return {}


def check(ctx, results):
    if isinstance(results["B"], BaseException):
        return f"reply raised {type(results['B']).__name__}: {results['B']}"
    return "reply while waiting" if ctx["chan"].replied_waiting else None
'''


def _order_case(project, guard='pc["A"] # "idle"', cfg=CFG, spec=SPEC):
    root, pkg = project(ORDER_CODE)
    hp = _harness(root, pkg, ORDER_HARNESS)
    sp = root / ".deixon" / "R13Order.tla"
    sp.write_text(spec.replace("@GUARD@", guard))
    cp = root / ".deixon" / "R13Order.cfg"
    cp.write_text(cfg)
    run = run_tlc(sp, cp)
    assert run.outcome == "invariant" and run.violated == "NoReplyWhileWaiting"
    return root, hp, sp, cp, run


def _rep(run, hp, root, **kw):
    return reproduce(run, hp, root=root, copies=1, subject="R13Order", runs=2, isolate=False, **kw)


def test_a_serial_order_the_spec_forbids_is_not_run(project):
    root, hp, sp, cp, run = _order_case(project)
    rep = _rep(run, hp, root, spec=sp, cfg=cp)
    assert rep.mode == "loop" and rep.reproduced and rep.kind == "ordering"
    assert [o["order"] for o in rep.serial_orders] == [["A", "B"]]
    assert [x["order"] for x in rep.serial_skipped] == [["B", "A"]]
    assert "TLC finds no behaviour of R13Order.tla" in rep.serial_skipped[0]["why"]
    assert rep.failing_order is None                  # B before A is no order a peer can produce
    assert any("1 serial order(s) of whole tasks not run: the spec forbids them (B, A)" in n for n in rep.notes)


def test_control_without_a_spec_every_serial_order_runs(project):
    # the earlier behaviour, kept when no spec is given: the forbidden order "fails" by the code's own error
    root, hp, _, _, run = _order_case(project)
    rep = _rep(run, hp, root)
    assert rep.serial_skipped == [] and rep.failing_order == ["B", "A"]


def test_control_an_order_the_spec_allows_runs(project):
    # with Reply unguarded, B before A is a behaviour of the spec: it runs and its failure counts
    root, hp, sp, cp, run = _order_case(project, guard="TRUE")
    rep = _rep(run, hp, root, spec=sp, cfg=cp)
    assert rep.serial_skipped == [] and rep.failing_order == ["B", "A"]
    assert all("spec" not in o for o in rep.serial_orders)


def test_the_default_control_is_the_first_order_the_spec_allows(project):
    # thread names sorted put B first: B before A is forbidden, so the control is A, B
    root, hp, sp, cp, run = _order_case(project)
    text = sp.read_text().replace('"A"', '"Z"').replace('"B"', '"A"').replace('"Z"', '"B"')
    sp.write_text(text)
    hp.write_text(hp.read_text().replace('{"A": a, "B": b}', '{"B": a, "A": b}')
                  .replace('results["B"]', 'results["A"]').replace("results['B']", "results['A']"))
    run = run_tlc(sp, cp)
    rep = _rep(run, hp, root, spec=sp, cfg=cp)
    assert rep.control_ran == "serial, the first order the spec allows: B, A"
    assert [x["order"] for x in rep.serial_skipped] == [["A", "B"]]
    assert rep.reproduced and rep.failing_order is None


MODEL_VALUE_SPEC = SPEC.replace('{"A", "B"}', "Tasks").replace('pc["A"]', "pc[A]").replace('!["A"]', "![A]") \
    .replace('pc["B"]', "pc[B]").replace('!["B"]', "![B]").replace("VARIABLES", "CONSTANTS A, B\nTasks == {A, B}\nVARIABLES")


def test_an_order_tlc_cannot_decide_runs_marked_and_its_failure_is_not_counted(project):
    # thread ids that are model values cannot be written in the module: the order is not checked against the spec
    root, hp, sp, cp, run = _order_case(project, guard='pc[A] # "idle"', spec=MODEL_VALUE_SPEC,
                                        cfg=CFG + "CONSTANT A = A\nCONSTANT B = B\n")
    rep = _rep(run, hp, root, spec=sp, cfg=cp)
    assert rep.serial_skipped == []
    by = {tuple(o["order"]): o for o in rep.serial_orders}
    assert by[("B", "A")]["outcome"] == UNCHECKED_FAILS
    assert by[("B", "A")]["spec"].startswith(UNCHECKED)
    assert rep.failing_order is None                  # its failure is not counted
    assert any(UNCHECKED in n for n in rep.notes)


# ---------------------------------------------------------------- 3. async setup and check

ASYNC_CODE = '''
import asyncio


class Options:
    def __init__(self, n):
        self.n = n

    @classmethod
    async def construct(cls, n):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, cls, n)       # an executor await, as asyncssh's construct


class Counter:
    def __init__(self, opts):
        self.n = opts.n

    async def bump(self):
        v = self.n
        await asyncio.sleep(0)
        self.n = v + 1
'''

ASYNC_HARNESS = '''
import asyncio

from dxshim.scheduler import locate
from @PKG@ import mod

LOOP = True


async def setup(copies):
    opts = await mod.Options.construct(10)          # awaited on the replay's loop
    return {"c": mod.Counter(opts), "loop": asyncio.get_running_loop()}


def workers(ctx, threads):
    c = ctx["c"]

    async def w():  # @step bump
        await c.bump()

    return {t: w for t in threads}


def points():
    return {locate(mod, "await asyncio.sleep(0)", within="Counter.bump"): "write"}


@CHECKDEF@ check(ctx, results):
    @AWAIT@
    assert asyncio.get_running_loop() is ctx["loop"]
    return None if ctx["c"].n == 10 + len(results) else f"lost update: n = {ctx['c'].n}"
'''


def _async_harness(project, check_async=True):
    root, pkg = project(ASYNC_CODE)
    text = ASYNC_HARNESS.replace("@CHECKDEF@", "async def" if check_async else "def") \
        .replace("@AWAIT@", "await asyncio.sleep(0)" if check_async else "pass")
    return root, _harness(root, pkg, text)


def test_an_async_setup_and_check_are_awaited_on_the_replays_loop(project):
    root, hp = _async_harness(project)
    rep = reproduce(_trace([("A", "bump"), ("B", "bump"), ("A", "write"), ("B", "write")], ["A", "B"]), hp,
                    root=root, copies=1, subject="Counter", runs=2, isolate=False)
    assert rep.mode == "loop" and rep.reproduced, rep.error
    assert rep.failures == ["lost update: n = 11"] * 2
    assert all(o["outcome"] == "holds" for o in rep.serial_orders)


def test_an_async_setup_works_in_the_isolated_replay_too(project):
    root, hp = _async_harness(project, check_async=False)
    rep = reproduce(_trace([("A", "bump"), ("B", "bump"), ("A", "write"), ("B", "write")], ["A", "B"]), hp,
                    root=root, copies=1, subject="Counter", runs=1)
    assert rep.mode == "loop" and rep.reproduced, rep.error


def test_control_a_thread_harness_with_an_async_setup_is_a_harness_failure(project):
    root, pkg = project(ASYNC_CODE)
    text = ASYNC_HARNESS.replace("LOOP = True", "LOOP = False").replace("@CHECKDEF@", "def").replace("@AWAIT@", "pass")
    rep = reproduce(_trace([("A", "bump")], ["A"]), _harness(root, pkg, text), root=root, copies=1, subject="C",
                    runs=1, isolate=False)
    assert rep.mode == "threads" and not rep.reproduced
    assert rep.error.startswith(HARNESS_FAILED) and "setup is `async def`" in rep.error


# ---------------------------------------------------------------- 4. the harness is not imported in this process

LEAKY_HARNESS = '''
import asyncio
import types

asyncio.r13_leaked_standin = types.coroutine          # a stand-in installed at import time
_Event = asyncio.Event


class _NoLoopEvent(_Event):
    def __init__(self, *, loop=None):
        super().__init__()


asyncio.Event = _NoLoopEvent                          # patches asyncio globally, as a channel stub may

LOOP = True


def setup(copies):
    return {"n": []}


def workers(ctx, threads):
    async def w():  # @step go
        ctx["n"].append(1)
        await asyncio.sleep(0)
    return {t: w for t in threads}


def points():
    return {}


def check(ctx, results):
    return None if len(ctx["n"]) == len(results) else "lost"
'''


@pytest.fixture
def clean_asyncio():
    event = asyncio.Event
    yield event
    asyncio.Event = event
    if hasattr(asyncio, "r13_leaked_standin"):
        del asyncio.r13_leaked_standin


def _leaky(project):
    root, pkg = project("")
    return root, _harness(root, pkg, LEAKY_HARNESS)


def test_a_harness_patching_asyncio_at_import_leaves_this_process_untouched(project, clean_asyncio):
    root, hp = _leaky(project)
    before = set(sys.modules)
    rep = reproduce(_trace([("A", "go")], ["A"]), hp, root=root, copies=1, subject="Leak", runs=1)
    assert rep.mode == "loop" and rep.error is None, rep.error
    assert rep.control_ran.startswith("serial")        # it ran, in child processes
    assert not hasattr(asyncio, "r13_leaked_standin")
    assert asyncio.Event is clean_asyncio
    assert not [m for m in set(sys.modules) - before if m.startswith("_sfe_harness_")]


def test_control_an_in_process_replay_does_import_it_here(project, clean_asyncio):
    # isolate=False keeps the in-process import (and shows the check above can see a leak)
    root, hp = _leaky(project)
    reproduce(_trace([("A", "go")], ["A"]), hp, root=root, copies=1, subject="Leak", runs=1, isolate=False)
    assert hasattr(asyncio, "r13_leaked_standin") and asyncio.Event is not clean_asyncio


def test_an_isolated_harness_whose_import_fails_still_names_the_module(project):
    root, pkg = project("")
    hp = _harness(root, pkg, "import r13_no_such_module_xyz\nLOOP = True\n")
    rep = reproduce(_trace([("A", "go")], ["A"]), hp, root=root, copies=1, subject="S", runs=1)
    assert rep.mode == "loop" and not rep.reproduced
    assert rep.error.startswith("harness import failed: ModuleNotFoundError")
    assert "'r13_no_such_module_xyz' is not importable" in rep.error


def test_an_isolated_harness_whose_points_fail_is_recorded(project):
    root, pkg = project("")
    hp = _harness(root, pkg, "LOOP = True\n\ndef points():\n    raise RuntimeError('no points here')\n")
    rep = reproduce(_trace([("A", "go")], ["A"]), hp, root=root, copies=1, subject="S", runs=1)
    assert rep.error == "harness points() failed: RuntimeError: no points here" and rep.mode == "loop"

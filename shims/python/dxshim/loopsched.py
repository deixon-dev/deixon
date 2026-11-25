"""Deterministic scheduler for tasks of ONE asyncio event loop.

``dxshim.scheduler`` forces a schedule on OS threads by parking each at a line. Tasks of one event loop share one
OS thread, so none can be parked mid-line without stopping the others: a task runs until it suspends (an ``await``
that yields, an ``async with``/``async for`` that waits, a bare yield) and another task runs only then. This
scheduler forces a counterexample's order on such tasks:

- Every worker runs as an ``asyncio.Task`` on one event loop (``_ScheduledLoop``) in one OS thread (``sched-loop``).
  The loop's ``call_soon`` holds back every callback that would resume a worker task (its step, or its wake-up
  when the future it awaits completes), so a worker never resumes unless the schedule names it. Other callbacks
  (timers, I/O, tasks the code under test creates itself) run in the loop's own order.
- A schedule step ``(task, step)`` resumes that task (or starts it) and runs the loop until the task suspends
  again or finishes: one *segment*, everything the task runs between two suspension points.
- **Where a step is.** A label (a point from ``points``, or a ``# @step`` marker) names the line where a step
  starts. A label on an ``await`` line names resuming from that await; reaching an await is part of the step that
  runs up to it. The step ``(task, S)`` is accepted when the task is suspended at a line labelled ``S`` or when
  its segment passes a line labelled ``S``. Later labels its segment passed are that task's next steps, and the
  schedule may name them only next, with no other task's step between: a task does not suspend between them, so
  no other task of the loop can run there (``ScheduleError``, "tasks of one loop cannot interleave there").
  ``points`` values may be one step name or a tuple of names (two spec actions that resume from one await, such
  as a resume and a cancelled resume).
- **Where a task is suspended**. A suspended task is a chain of awaiting frames, and the
  innermost is often not code under test: ``await asyncio.wait_for(...)`` suspends inside asyncio's own
  ``return await fut``. The task's *suspension point* is the innermost frame of the code under test: a file under
  ``code_root`` (any file, without one) that is not in the standard library, site-packages, ``dxshim`` or the
  harness's own helper directory (``.deixon``: a stand-in there, such as a compatibility shim, is not code
  under test). With no such frame (a worker that awaits
  ``asyncio.sleep`` itself) it is the innermost frame in the harness file, else the innermost frame. Messages name
  that line, and a label there names resuming from it. Labels on frames inside it (asyncio's own lines, which
  harnesses written before this named) still count; frames outside it are calls in progress, already passed.
- **A task's first step** starts it: it runs from the worker's first line to its first suspension, and is named
  by a label on the worker's header (a ``# @step`` marker on its ``async def`` line, or on a decorator line), or a label its run passes before it suspends: a marker on its first statement or any harness line it
  runs before its first suspension (``await srv.disconnect()  # @step disc``, when the task suspends inside
  ``disconnect``), or a point above the first await. The header is never a suspension point, so its label is never
  read as a resume. A label at the await where it first suspends names resuming from there, never the start (the
  strict rule: no silent shift by one step); a schedule that names an unstarted task only by that label is
  refused, and the message says so. Later labels its first segment passes, in order, are its next steps
  (``async def w():  # @step start``, then ``x = f()  # @step skip``, then ``await g()  # @step validate``: three
  consecutive steps of one segment). A step of the counterexample with no label anywhere is not scheduled (it
  happens inside a neighbouring step); a schedule that names a task's consecutive steps out of the order its run
  passes their labels is refused.
- **Cancellation.** ``cancels`` names the steps that cancel a task before it resumes: a set of step names (the
  step's own task is cancelled, then resumed, so ``CancelledError`` is thrown at its await, as ``Task.cancel()``
  delivers it), or a dict step -> task name (that task is cancelled before the named step runs). A cancel step
  usually shares its await with an ordinary resume (``("iter", "stop")``); in the counterexample order the schedule
  says which one happens. In a serial order (``run_serial``) a task's own cancel step is delivered at the same
  arrival at that await as in the counterexample: arrival k+1, where k counts the task's steps before the cancel
  step that share a point with it (a ``stop`` that shares its await with ``iter`` no longer cancels the task
  at its first suspension when the counterexample iterates first).
- A task named by the schedule that is not ready (it awaits a future nothing has completed) is given ``timeout``
  seconds of the loop's own work (timers, I/O) to become ready; then ``ScheduleError``: model the wake-up as
  another task's step before it.
- **Loop-blocked.** A task that blocks the loop's thread in a synchronous call (a ``threading.Lock``, ``Event.wait``,
  ``time.sleep``, a queue) stops every task of the loop. A segment that does not return to the loop within
  ``timeout`` raises ``LoopBlocked`` (a ``Hang``), naming the blocking task and the line of its call. The loop's
  thread stays blocked (a daemon thread): run such a replay in its own process.
- After the schedule every task runs freely to completion; tasks still unfinished after ``timeout`` are a ``Hang``.
  ``run_serial`` runs each task's whole coroutine to completion before the next starts.
- A task that ends cancelled has a ``CancelledError`` instance as its result and is not an error (``errors``).

Workers are coroutine functions (``async def`` with no arguments), coroutine objects, or plain functions (run as a
task that never suspends: a protocol callback such as ``data_received``).

A harness's ``setup`` and ``check`` run on the loop through ``call``, which awaits what they return: either may be
``async def``. ``setup`` is awaited before any worker starts, so it can await the code's own
coroutines (``opts = await Options.construct(...)``) on the replay's loop; never start or nest another loop there.
"""

from __future__ import annotations

import asyncio
import inspect
import linecache
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from .scheduler import Hang, ScheduleError, _marker

_POLL = 0.005
_TASK_TYPES = tuple({asyncio.Task, getattr(asyncio.tasks, "_PyTask", asyncio.Task)})


class LoopBlocked(Hang):
    """A task blocked the event loop's thread in a synchronous call: every task of the loop is stuck.
    ``blocker``: the task; ``call``: where it blocks (``file:line in fn: <source line>``)."""

    def __init__(self, threads: list[str], log, where, blocker: str | None, call: str):
        super().__init__(threads, log, where)
        self.blocker, self.call = blocker, call
        self.args = (f"loop-blocked: task {blocker or '(unknown)'} blocks the event loop's thread in a synchronous "
                     f"call at {call}; no task of the loop can run (tasks {', '.join(threads)} never finished)",)

    def __str__(self) -> str:
        return self.args[0]


@dataclass
class _LoopTask:
    name: str
    fn: object
    task: asyncio.Task | None = None
    held: list = field(default_factory=list)       # (callback, args, context) held back from the loop
    hits: list = field(default_factory=list)       # (step, file, line, event no.) passed in the current segment
    passed: list = field(default_factory=list)     # steps passed in its last segment, not yet scheduled
    at: str | None = None                          # for the watchdog's view (dxshim.scheduler's _Worker)
    last: str | None = None
    finished: bool = False
    result: object = None
    error: BaseException | None = None


class _ScheduledLoop(asyncio.SelectorEventLoop):
    def __init__(self, sched: "LoopScheduler"):
        super().__init__()
        self._sched = sched

    def call_soon(self, callback, *args, context=None):
        s = self._sched
        t = getattr(callback, "__self__", None)
        if isinstance(t, _TASK_TYPES):
            w = s._by_task.get(t)
            if w is None and s._creating is not None:
                w = s._tasks[s._creating]
                s._by_task[t] = w
            if w is not None and w.name not in s._free:
                w.held.append((callback, args, context))
                return asyncio.Handle(callback, args, self, context)
        return super().call_soon(callback, *args, context=context)

    def _dx_release(self, w: _LoopTask) -> None:
        held, w.held = w.held, []
        for cb, args, ctx in held:
            super().call_soon(cb, *args, context=ctx)


def _as_coro(fn):
    if inspect.iscoroutine(fn):
        return fn
    if inspect.iscoroutinefunction(fn):
        return fn()

    async def run_sync():
        r = fn()
        return (await r) if inspect.isawaitable(r) else r
    return run_sync()


class LoopScheduler:
    """Run workers as tasks of one event loop under a schedule (module docstring)."""

    def __init__(self, workers: dict[str, object] | None = None, *, timeout: float = 5.0,
                 points: dict | None = None, cancels=None, code_root=None, harness=None):
        self.timeout = timeout
        # a task's suspension point: the innermost frame of the code under test (module docstring)
        self.code_root = os.path.realpath(str(code_root)) if code_root else None
        self.harness = os.path.realpath(str(harness)) if harness else None
        self._roles: dict[str, int] = {}
        self._seq = 0                              # line events at labelled lines, numbered (``_arrivals_dropped``)
        self.points: dict[tuple[str, int], tuple[str, ...]] = {}
        for (f, n), s in (points or {}).items():
            self.points[(str(f), int(n))] = tuple(s) if isinstance(s, (tuple, list, set, frozenset)) else (s,)
        self._files = {f for f, _ in self.points}
        if isinstance(cancels, dict):
            self.cancels = {str(k): str(v) for k, v in cancels.items()}
        else:
            self.cancels = {str(k): None for k in (cancels or ())}
        self.log: list[tuple[str, str]] = []
        self._tasks: dict[str, _LoopTask] = {}
        self._by_task: dict = {}
        self._creating: str | None = None
        self._free: set[str] = set()
        self._running: str | None = None          # the task whose segment runs (or "*": the free run)
        self._seg_t0 = 0.0
        self.blocked: LoopBlocked | None = None
        self.loop = _ScheduledLoop(self)
        ready = threading.Event()
        self.thread = threading.Thread(target=self._main, args=(ready,), daemon=True, name="sched-loop")
        self.thread.start()
        ready.wait(self.timeout)
        if workers is not None:
            self.bind(workers)

    # ------------------------------------------------------------------ the loop's thread

    def _main(self, ready: threading.Event) -> None:
        asyncio.set_event_loop(self.loop)
        sys.settrace(self._global)
        ready.set()
        try:
            self.loop.run_forever()
        finally:
            sys.settrace(None)

    def _global(self, frame, event, arg):
        if self._files and frame.f_code.co_filename not in self._files and not _has_markers(frame.f_code.co_filename):
            return None
        return self._local

    def _local(self, frame, event, arg):
        if event == "line":
            f, n = frame.f_code.co_filename, frame.f_lineno
            names = self.points.get((f, n))
            if names is None:
                m = _marker(f, n)
                names = (m,) if m else None
            if names:
                cur = asyncio.current_task(self.loop)
                w = self._by_task.get(cur) if cur is not None else None
                if w is not None:
                    self._seq += 1
                    for s in names:
                        w.hits.append((s, f, n, self._seq))
                        if w.name in self._free:
                            self.log.append((w.name, s))
                            w.last = s
        return self._local

    # ------------------------------------------------------------------ calls from the caller's thread

    def call(self, fn: Callable, *args):
        """Run ``fn(*args)`` on the loop's thread, with the loop running (awaited when it returns an awaitable)."""
        async def go():
            r = fn(*args)
            if inspect.isawaitable(r):
                r = await r
            return r
        return self._wait(asyncio.run_coroutine_threadsafe(go(), self.loop))

    def _wait(self, fut, limit: float | None = None):
        end = time.monotonic() + (limit if limit is not None else self.timeout * 4 + 10)
        while True:
            try:
                return fut.result(_POLL * 10)
            except TimeoutError:
                pass
            except asyncio.CancelledError:
                raise ScheduleError("the scheduler's driver was cancelled") from None
            if self._running is not None and time.monotonic() - self._seg_t0 > self.timeout:
                self.blocked = self._loop_blocked()
                raise self.blocked
            if time.monotonic() > end:
                self.blocked = self._loop_blocked()
                raise self.blocked

    def _loop_blocked(self) -> LoopBlocked:
        frame = sys._current_frames().get(self.thread.ident)
        stack = []
        f = frame
        while f is not None:
            stack.append(f)
            f = f.f_back
        lib = {os.path.dirname(asyncio.__file__), os.path.dirname(threading.__file__)}
        call, blocker = "an unknown place", None
        for f in stack:                          # innermost first
            fn = f.f_code.co_filename
            if os.path.dirname(fn) in lib or fn == __file__ or fn == threading.__file__:
                continue
            src = linecache.getline(fn, f.f_lineno).strip()
            call = f"{os.path.basename(fn)}:{f.f_lineno} in {f.f_code.co_name}: {src}"
            break
        frames = {id(f) for f in stack}
        for w in self._tasks.values():
            coro = w.task.get_coro() if w.task is not None else None
            if coro is not None and getattr(coro, "cr_frame", None) is not None and id(coro.cr_frame) in frames:
                blocker = w.name
        if blocker is None and self._running not in (None, "*"):
            blocker = self._running
        pending = sorted(w.name for w in self._tasks.values() if not w.finished)
        return LoopBlocked(pending, self.log, {w: self._tasks[w].last for w in pending}, blocker, call)

    def bind(self, workers: dict[str, object]) -> None:
        self._tasks = {str(n): _LoopTask(str(n), fn) for n, fn in workers.items()}

    @property
    def workers(self) -> dict[str, _LoopTask]:
        return self._tasks

    @property
    def errors(self) -> dict[str, BaseException]:
        return {n: w.error for n, w in self._tasks.items() if w.error is not None}

    def run(self, schedule: list[tuple[str, str]]) -> dict[str, object]:
        """Run the tasks in ``schedule`` order (a list of (task, step) pairs), then every task to completion."""
        self._wait(asyncio.run_coroutine_threadsafe(self._drive(list(schedule)), self.loop),
                   self.timeout * (len(schedule) + len(self._tasks) + 4))
        return self._results()

    def run_serial(self, order: list[str], schedule: list[tuple[str, str]] | None = None) -> dict[str, object]:
        """Run each task's whole coroutine to completion before the next starts. The cancel steps of ``schedule``
        (the counterexample's) are part of the whole tasks: a task's own cancel step is delivered when it arrives
        at an await labelled with that step for the same time as in the counterexample (``own_cancels``); a step
        that cancels another task cancels it when the cancelling task's turn starts."""
        schedule = [(str(t), str(s)) for t, s in (schedule or [])]
        cancel_plan = [(t, s) for t, s in schedule if s in self.cancels]
        self._wait(asyncio.run_coroutine_threadsafe(
            self._drive_serial(list(order), cancel_plan, self.own_cancels(schedule)), self.loop),
            self.timeout * (len(order) + 4))
        return self._results()

    def close(self) -> None:
        """Stop the loop (not when a task blocks its thread: that thread stays, a daemon)."""
        if self.blocked is not None or not self.thread.is_alive():
            return
        async def cancel_rest():
            for w in self._tasks.values():
                self._free.add(w.name)
                self.loop._dx_release(w)
                if w.task is not None and not w.task.done():
                    w.task.cancel()
        try:
            asyncio.run_coroutine_threadsafe(cancel_rest(), self.loop).result(self.timeout)
        except Exception:  # noqa: BLE001
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(self.timeout)

    # ------------------------------------------------------------------ the driver (on the loop)

    def _start(self) -> None:
        for name, w in self._tasks.items():
            self._creating = name
            try:
                w.task = self.loop.create_task(_as_coro(w.fn), name=f"sched-{name}")
            finally:
                self._creating = None
            self._by_task[w.task] = w
            w.task.add_done_callback(lambda t, w=w: self._done(w, t))

    @staticmethod
    def _done(w: _LoopTask, t: asyncio.Task) -> None:
        w.finished, w.at = True, None
        if t.cancelled():
            w.result = asyncio.CancelledError()
        elif t.exception() is not None:
            w.error = t.exception()
            w.result = w.error
        else:
            w.result = t.result()

    def _role(self, filename: str) -> int:
        """2: code under test; 1: the harness file; 0: anything else (``_role_of``). Cached per file name."""
        got = self._roles.get(filename)
        if got is None:
            got = self._roles[filename] = _role_of(filename, self.code_root, self.harness)
        return got

    def _chain(self, w: _LoopTask) -> list | None:
        """The frames a started, unfinished task is suspended in, outermost first (its coroutine, then what that
        awaits, down to the innermost); None when it is not started or is finished."""
        if w.task is None or w.task.done():
            return None
        coro, frames = w.task.get_coro(), []
        while coro is not None and len(frames) < 64:
            f = getattr(coro, "cr_frame", None) or getattr(coro, "gi_frame", None) or getattr(coro, "ag_frame", None)
            if f is None:
                break
            frames.append(f)
            coro = getattr(coro, "cr_await", None) or getattr(coro, "gi_yieldfrom", None) \
                or getattr(coro, "ag_await", None)
        if not frames or inspect.getcoroutinestate(w.task.get_coro()) == inspect.CORO_CREATED:
            return None                               # created, never started
        return frames

    def _where(self, w: _LoopTask) -> list[tuple[str, int]]:
        """Where a task is suspended: its suspension point (the innermost frame of the code under test, else of the
        harness file, else the innermost frame), then each frame inside it, innermost last. Empty when it is not
        suspended (module docstring)."""
        frames = self._chain(w)
        if not frames:
            return []
        at = None
        for want in (2, 1):
            at = next((i for i in range(len(frames) - 1, -1, -1)
                       if self._role(frames[i].f_code.co_filename) == want), None)
            if at is not None:
                break
        if at is None:
            at = len(frames) - 1
        return [(f.f_code.co_filename, f.f_lineno) for f in frames[at:]]

    def _site(self, w: _LoopTask) -> tuple[str, int] | None:
        """(file, line) of a started, unfinished task's suspension point (``_where``)."""
        where = self._where(w)
        return where[0] if where else None

    def _names_at(self, where) -> tuple[str, ...]:
        """The labels where a task is suspended: its suspension point's, then each inner frame's. ``where`` is a
        ``_where`` list or one (file, line)."""
        if not where:
            return ()
        out: list[str] = []
        for loc in ([where] if isinstance(where, tuple) else where):
            names = self.points.get(loc)
            if names is None:
                m = _marker(*loc)
                names = (m,) if m else ()
            out += [n for n in names if n not in out]
        return tuple(out)

    def _describe(self, site) -> str:
        if site is None:
            return "not started"
        return f"{os.path.basename(site[0])}:{site[1]}: {linecache.getline(site[0], site[1]).strip()}"

    async def _segment(self, w: _LoopTask) -> None:
        w.hits = []
        if w.task is not None and not w.task.done() and self._chain(w) is None:
            # its first segment: a label on the worker's own ``def`` line names its first step
            for f, n, names in _header_labels(w.fn, self.points):
                self._seq += 1
                w.hits += [(s, f, n, self._seq) for s in names]
        self._running, self._seg_t0 = w.name, time.monotonic()
        self.loop._dx_release(w)
        await asyncio.sleep(0)
        self._running = None

    async def _until_ready(self, w: _LoopTask, step: str) -> None:
        end = time.monotonic() + self.timeout
        while not w.held and not w.finished and time.monotonic() < end:
            await asyncio.sleep(_POLL)
        if not w.held:
            if w.finished:
                raise ScheduleError(f"schedule wants {w.name} at step {step!r}, but it is finished")
            raise ScheduleError(
                f"schedule wants {w.name} at step {step!r}, but it is not ready: it waits at "
                f"{self._describe(self._site(w))} for an await nothing has resumed. Model the wake-up: the step of "
                f"another task that completes what it awaits must come before {w.name}'s step {step!r}")

    async def _drive(self, schedule: list[tuple[str, str]]) -> None:
        self._start()
        prev = None
        for name, step in schedule:
            w = self._tasks.get(name)
            if w is None:
                raise ScheduleError(f"schedule names unknown task {name!r}")
            if w.passed and prev == name and w.passed[0] == step:
                w.passed.pop(0)                       # passed in the same segment as its previous step
                self.log.append((name, step))
                w.last = step
                continue
            if w.passed and prev == name and step in w.passed:
                skipped = w.passed[:w.passed.index(step)]
                raise ScheduleError(
                    f"schedule wants {name} at step {step!r} next, but {name}'s run passed "
                    f"{', '.join(map(repr, skipped))} before {step!r} without suspending: consecutive steps of one "
                    "task that run without suspending are accepted only in the order its run passes their labels; "
                    "the schedule names none of the steps it skips here. A label the counterexample never steps "
                    "through on this run is a harness line the model does not have: move or remove it")
            if step in w.passed:
                raise ScheduleError(
                    f"schedule wants {name} at step {step!r} after another task's step, but {name} passed {step!r} "
                    f"in the same run as its step {w.last!r}, without suspending between them: tasks of one event "
                    "loop interleave only where a task suspends, so no other task can run there")
            if w.finished:
                raise ScheduleError(f"schedule wants {name} at step {step!r}, but it is finished")
            w.passed = []
            if step in self.cancels:
                target = self._tasks.get(self.cancels[step] or name)
                if target is None or target.task is None:
                    raise ScheduleError(f"step {step!r} cancels task {self.cancels[step]!r}, which is not a task")
                target.task.cancel()
            where = self._where(w)
            await self._until_ready(w, step)
            where = self._where(w) or where
            site = where[0] if where else None
            here = self._names_at(where)
            await self._segment(w)
            end_where = self._where(w)
            end = end_where[0] if end_where else None
            # arriving at the await it now waits at (its suspension point, and each frame inside it) is the next
            # step's; frames outside it are calls in progress, passed (module docstring)
            steps = [s for s, _, _, _ in _arrivals_dropped(w.hits, end_where)]
            if step in here:
                w.passed = steps
            elif step in steps:
                w.passed = steps[steps.index(step) + 1:]
            else:
                first = (site is None and step in self._names_at(end_where)
                         and not w.task.done())       # a not-started task named by its first await's label
                raise ScheduleError(
                    f"schedule wants {name} at step {step!r}, but {name} was "
                    + (f"suspended at {self._describe(site)}" if site else "not started")
                    + (f" (labelled {', '.join(here)})" if here else "")
                    + f" and its run passed {', '.join(steps) or 'no labelled line'}"
                    + (f", then suspended at {self._describe(end)}"
                       + (f" (labelled {', '.join(self._names_at(end_where))})" if self._names_at(end_where) else "")
                       if end else ", then finished")
                    + (f". A task's first step starts it and is named by a label its run passes before it first "
                       f"suspends; a label on the await where it first suspends ({step!r} here) names resuming "
                       f"from that await, not the start. Name the first step with a `# @step <name>` marker on the "
                       f"worker's `async def` line, or on a harness line its run passes before that await (the line "
                       f"that makes the first call), or a point above the first await"
                       if first else ""))
            self.log.append((name, step))
            w.last, w.at = step, None
            prev = name
        await self._finish()

    async def _finish(self) -> None:
        self._running, self._seg_t0 = "*", time.monotonic()
        for w in self._tasks.values():
            self._free.add(w.name)
            self.loop._dx_release(w)
        self._running = None
        end = time.monotonic() + self.timeout
        while time.monotonic() < end and any(w.task is not None and not w.task.done() for w in self._tasks.values()):
            # the free run: a task blocking the loop's thread here never lets this poll run again; the caller's
            # watchdog (``_wait``) names it
            self._running, self._seg_t0 = "*", time.monotonic()
            await asyncio.sleep(_POLL)
            self._running = None
        hung = sorted(w.name for w in self._tasks.values() if w.task is not None and not w.task.done())
        if hung:
            raise Hang(hung, self.log, {n: self._tasks[n].last for n in hung})

    def own_cancels(self, schedule: list[tuple[str, str]]) -> dict[str, list[list]]:
        """task -> [[cancel step, n], ...]: each of its own cancel steps in ``schedule``, delivered in a serial
        run at the task's n-th arrival at an await labelled with the step. n is one more than the task's steps
        before it in ``schedule`` that share a point with it: each of those resumed from such an await, after
        arriving there (module docstring)."""
        out: dict[str, list[list]] = {}
        before: dict[str, list[str]] = {}
        for t, s in schedule:
            if s in self.cancels and (self.cancels[s] or t) == t:
                peers = self._sharing(s)
                out.setdefault(t, []).append([s, 1 + sum(1 for x in before.get(t, ()) if x in peers)])
            before.setdefault(t, []).append(s)
        return out

    def _sharing(self, step: str) -> set[str]:
        """The step names that share a point (one labelled line) with ``step``, and ``step``."""
        out = {step}
        for names in self.points.values():
            if step in names:
                out.update(names)
        return out

    async def _serial_until_cancelled(self, w: _LoopTask, pending: list[list], end: float) -> None:
        """Run ``w`` one segment at a time, counting its arrivals at awaits labelled with its own cancel steps, and
        cancel it at the arrival ``pending`` names for each (``own_cancels``)."""
        arrivals: dict[str, int] = {}
        while pending and not w.task.done() and time.monotonic() < end:
            while not w.held and not w.task.done() and time.monotonic() < end:
                await asyncio.sleep(_POLL)            # the loop's own work (timers, I/O) makes it ready
            if w.task.done() or not w.held:
                return
            self._running, self._seg_t0 = w.name, time.monotonic()
            self.loop._dx_release(w)
            await asyncio.sleep(0)
            self._running = None
            if w.task.done():
                return
            names = self._names_at(self._where(w))
            for s in {s for s, _ in pending}:
                if s in names:
                    arrivals[s] = arrivals.get(s, 0) + 1
            step, n = pending[0]
            if arrivals.get(step, 0) >= n:
                w.task.cancel()                       # its own cancel step, at the counterexample's arrival
                self.log.append((w.name, step))
                pending.pop(0)

    async def _drive_serial(self, order: list[str], cancel_plan: list[tuple[str, str]] = (),
                            own: dict[str, list[list]] | None = None) -> None:
        self._start()
        own = {t: [list(c) for c in cs] for t, cs in (own or {}).items()}   # task -> own cancels still to deliver
        for name in order:
            w = self._tasks[name]
            for t, s in cancel_plan:
                target = self.cancels.get(s)
                if t == name and target and target != name and self._tasks.get(target) and self._tasks[target].task:
                    self._tasks[target].task.cancel()
                    self.log.append((name, s))
            end = time.monotonic() + self.timeout
            if own.get(name):
                await self._serial_until_cancelled(w, own[name], end)
            self._free.add(name)
            self._running, self._seg_t0 = name, time.monotonic()
            self.loop._dx_release(w)
            await asyncio.sleep(0)
            self._running = None
            while not w.task.done() and time.monotonic() < end:
                # a segment that blocks the loop's thread never lets this loop run again (``_wait`` names it)
                self._running, self._seg_t0 = name, time.monotonic()
                await asyncio.sleep(_POLL)
                self._running = None
            if not w.task.done():
                raise Hang([name], self.log, {name: w.last})

    def _results(self) -> dict[str, object]:
        return {n: (w.error if w.error is not None else w.result) for n, w in self._tasks.items()}


def _worker_code(fn):
    """The code object a worker runs first: a coroutine function's, a coroutine object's, a plain function's (or a
    bound method's); None for anything else (a ``functools.partial``, a callable object)."""
    if inspect.iscoroutine(fn):
        return getattr(fn, "cr_code", None)
    return getattr(fn, "__code__", None)


def _header_labels(fn, points: dict) -> list[tuple[str, int, tuple[str, ...]]]:
    """The labels on a worker's header lines, in line order: ``(file, line, names)`` for each line from its first
    decorator (or ``def``) up to the line before its first body statement that carries a point or a ``# @step``
    marker. The header never runs as a statement, so the tracer never reports it; a label there
    names the task's first step, which starts at the worker's first line. A one-line worker
    (``async def w(): await f()``) has no header line apart from its body, whose line the tracer reports."""
    code = _worker_code(fn)
    if code is None:
        return []
    first = code.co_firstlineno
    body = [ln for _, _, ln in code.co_lines() if ln is not None and ln > first]
    if not body:
        return []
    out = []
    for n in range(first, min(body)):
        names = points.get((code.co_filename, n))
        if names is None:
            m = _marker(code.co_filename, n)
            names = (m,) if m else None
        if names:
            out.append((code.co_filename, n, tuple(names)))
    return out


def _arrivals_dropped(hits: list, where: list) -> list:
    """``hits`` without the arrival at each frame of ``where`` (a ``_where`` list: the suspension point and the
    frames inside it): the last line events at each such frame's line, every name they carried. A statement over
    several lines (``yield from asyncio.wait(\n...)``) reports its first line again when the call is made, so the
    arrival is the run of events at that line with no other labelled line between them."""
    drop: set[int] = set()
    for loc in where or ():
        idx = [i for i, (_, f, n, _) in enumerate(hits) if (f, n) == loc]
        if not idx:
            continue
        i = idx[-1]
        while i >= 0 and (hits[i][1], hits[i][2]) == loc:
            drop.add(i)
            i -= 1
    return [h for i, h in enumerate(hits) if i not in drop]


_STDLIB_DIRS: tuple[str, ...] | None = None


def _library_dirs() -> tuple[str, ...]:
    """The standard library's and site-packages' directories, and dxshim's own: never code under test."""
    global _STDLIB_DIRS
    if _STDLIB_DIRS is None:
        import site
        import sysconfig
        dirs = {os.path.dirname(os.path.realpath(__file__)), os.path.dirname(os.path.realpath(os.__file__)),
                os.path.dirname(os.path.realpath(asyncio.__file__))}
        for k in ("stdlib", "platstdlib", "purelib", "platlib"):
            try:
                dirs.add(os.path.realpath(sysconfig.get_paths()[k]))
            except (KeyError, OSError):
                pass
        try:
            dirs.update(os.path.realpath(d) for d in site.getsitepackages())
        except AttributeError:
            pass
        _STDLIB_DIRS = tuple(sorted(d.rstrip(os.sep) + os.sep for d in dirs if d))
    return _STDLIB_DIRS


def _helper_dir(harness: str, code_root: str | None) -> bool:
    """Whether the harness's directory holds harness helpers rather than code under test: it is not the code root
    and not a package (no ``__init__.py``), as ``.deixon`` is."""
    d = os.path.dirname(harness)
    return d != (code_root or "").rstrip(os.sep) and not os.path.exists(os.path.join(d, "__init__.py"))


def _role_of(filename: str, code_root: str | None, harness: str | None) -> int:
    """A frame's file: 2 code under test, 1 the harness file, 0 anything else. Anything else is the standard
    library, site-packages, dxshim, a file beside the harness in its own helper directory (``_helper_dir``: a
    stand-in such as a compatibility shim), code outside ``code_root`` when one is given, or a file with no path
    (``"<string>"``)."""
    if not filename or filename.startswith("<"):
        return 0
    real = os.path.realpath(filename)
    if harness is not None and real == harness:
        return 1
    if harness is not None and os.path.dirname(real) == os.path.dirname(harness) and _helper_dir(harness, code_root):
        return 0
    if any(real.startswith(d) for d in _library_dirs()) or f"{os.sep}site-packages{os.sep}" in real \
            or f"{os.sep}dist-packages{os.sep}" in real:
        return 0
    if code_root is not None and not (real == code_root or real.startswith(code_root.rstrip(os.sep) + os.sep)):
        return 0
    return 2


_MARKED: dict[str, bool] = {}


def _has_markers(filename: str) -> bool:
    """Whether a file has ``# @step`` markers (cached): the tracer looks only at files with points or markers."""
    got = _MARKED.get(filename)
    if got is None:
        try:
            with open(filename, encoding="utf-8", errors="replace") as fh:
                got = "@step" in fh.read()
        except OSError:
            got = False
        _MARKED[filename] = got
    return got


def replay(h, schedule, copies: int, *, timeout: float = 5.0, root=None) -> str | None:
    """Replay ``schedule`` on a loop harness module ``h`` (setup/workers/points/check, optional ``CANCEL``): the
    check's message, ``error: ...`` when a task raised, or ``hang``/``loop-blocked`` text. For a generated test.
    ``root``: the code under test's root (where a task is suspended, module docstring). ``setup`` and ``check`` may
    be ``async def``: they are awaited on the replay's loop."""
    threads = sorted({t for t, _ in schedule})
    sched = LoopScheduler(timeout=timeout, points=h.points(), cancels=getattr(h, "CANCEL", None),
                          code_root=root, harness=getattr(h, "__file__", None))
    try:
        ctx = sched.call(h.setup, copies)
        sched.bind(sched.call(h.workers, ctx, threads))
        results = sched.run([tuple(s) for s in schedule])
    except LoopBlocked as exc:
        return str(exc)
    except Hang as exc:
        return f"hang: {', '.join(exc.threads)} never finished"
    try:
        errs = "; ".join(f"error: {type(e).__name__}: {e}" for e in sched.errors.values())
        return errs or sched.call(h.check, ctx, results)
    finally:
        sched.close()


# ---------------------------------------------------------------------------------------------------------------------
# Callbacks of a PROJECT event loop
#
# A project loop (a messaging library's ``Hub``, tornado's ``IOLoop``) runs the callables handed to it one at a time, each to its
# end, on its one thread. No such loop needs to run to replay its callbacks in a given order: ``CallbackScheduler``
# calls each worker's callback in the schedule's order on ONE thread (``sched-callbacks``), so a replay is
# deterministic. A harness is written like an asyncio loop harness (``LOOP = True``; ``setup``, ``workers``,
# ``points``, ``check``), with these differences:
#
# - a worker is a plain function (one callback), a list or tuple of plain functions (its callbacks, in order), or a
#   generator function (each ``next`` runs one callback: the code between two ``yield``\ s, a yield standing for the
#   return to the loop). Coroutines are not callbacks: an ``async def`` worker is an asyncio task (``LoopScheduler``);
# - a schedule step ``(thread, step)`` runs that thread's next callback, which must pass a line labelled ``step``
#   first (a point, or a ``# @step`` marker); later labels it passed are that thread's next steps, which the schedule
#   may name only next: no other callback can run inside a callback (``ScheduleError``, "callbacks of one loop run
#   whole"). A step with no label anywhere is not scheduled;
# - ``setup``, ``workers`` and ``check`` run on the same thread as the callbacks (the loop's thread), so code that
#   checks it runs on its loop's thread (``thread.get_ident() == self._thread_ident``) sees one thread;
# - a callback that does not return within ``timeout`` stops every other: ``LoopBlocked`` names it and its line;
# - after the schedule every worker's remaining callbacks run, in thread-name order; ``run_serial`` runs each
#   worker's callbacks whole, one worker after another.


@dataclass
class _Callbacks:
    name: str
    segments: object                     # iterator of zero-argument callables, or a generator
    passed: list = field(default_factory=list)     # labels its last callback passed, not yet scheduled
    at: str | None = None
    last: str | None = None
    finished: bool = False
    result: object = None
    error: BaseException | None = None


def _segments(fn):
    """A worker as an iterator of callbacks: (callable, None) pairs, or the generator to advance."""
    if inspect.iscoroutinefunction(fn) or inspect.iscoroutine(fn):
        raise ScheduleError("a callback replay runs plain functions: an async def worker is an asyncio task, not a "
                            "callback of a project loop (use an asyncio loop harness for it)")
    if isinstance(fn, (list, tuple)):
        return iter([(f, None) for f in fn])
    if inspect.isgenerator(fn):
        gen = fn
    elif inspect.isgeneratorfunction(fn):
        gen = None
    else:
        return iter([(fn, None)])

    def steps():
        g = gen if gen is not None else fn()
        while True:
            yield None, g
    return steps()


class CallbackScheduler:
    """Run workers as callbacks of one project event loop, on one thread, in a schedule's order (see above)."""

    def __init__(self, workers: dict[str, object] | None = None, *, timeout: float = 5.0, points: dict | None = None,
                 code_root=None, harness=None):
        self.timeout = timeout
        self.points: dict[tuple[str, int], tuple[str, ...]] = {}
        for (f, n), s in (points or {}).items():
            self.points[(str(f), int(n))] = tuple(s) if isinstance(s, (tuple, list, set, frozenset)) else (s,)
        self._files = {f for f, _ in self.points}
        self.log: list[tuple[str, str]] = []
        self._workers: dict[str, _Callbacks] = {}
        self._jobs: list = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._running: str | None = None
        self.blocked: LoopBlocked | None = None
        self.thread = threading.Thread(target=self._main, daemon=True, name="sched-callbacks")
        self.thread.start()
        if workers is not None:
            self.bind(workers)

    # ------------------------------------------------------------------ the loop's one thread

    def _main(self) -> None:
        while True:
            self._wake.wait()
            with self._lock:
                job = self._jobs.pop(0) if self._jobs else None
                if not self._jobs:
                    self._wake.clear()
            if job is None:
                continue
            fn, args, box, done = job
            if fn is None:
                done.set()
                return
            try:
                box["value"] = fn(*args)
            except BaseException as exc:  # noqa: BLE001 — handed back to the caller
                box["error"] = exc
            done.set()

    def _on_thread(self, fn, *args, who: str | None = None):
        """Run ``fn(*args)`` on the loop's thread and return its result (its exception raised here). A call that
        does not return within ``timeout`` blocks the loop: ``LoopBlocked``."""
        if self.blocked is not None:
            raise self.blocked
        box: dict = {}
        done = threading.Event()
        with self._lock:
            self._jobs.append((fn, args, box, done))
            self._wake.set()
        if not done.wait(self.timeout):
            frame = sys._current_frames().get(self.thread.ident)
            call = "(unknown)"
            if frame is not None:
                call = (f"{frame.f_code.co_filename}:{frame.f_lineno} in {frame.f_code.co_name}: "
                        f"{linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()}")
            pending = sorted(n for n, w in self._workers.items() if not w.finished)
            self.blocked = LoopBlocked(pending or [who or "?"], self.log,
                                       {n: w.last for n, w in self._workers.items() if not w.finished}, who, call)
            raise self.blocked
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def call(self, fn: Callable, *args):
        """Run ``fn(*args)`` on the loop's thread (a harness's ``setup``, ``workers`` and ``check``)."""
        if inspect.iscoroutinefunction(fn):
            raise ScheduleError(f"{getattr(fn, '__name__', fn)} is async def: a callback replay has no event loop to "
                                "await it on (write it as a plain function)")
        return self._on_thread(fn, *args)

    def bind(self, workers: dict[str, object]) -> None:
        self._workers = {str(n): _Callbacks(str(n), _segments(fn)) for n, fn in workers.items()}

    @property
    def workers(self) -> dict[str, _Callbacks]:
        return self._workers

    @property
    def errors(self) -> dict[str, BaseException]:
        return {n: w.error for n, w in self._workers.items() if w.error is not None}

    # ------------------------------------------------------------------ one callback

    def _labels(self, filename: str, lineno: int) -> tuple[str, ...] | None:
        got = self.points.get((filename, lineno))
        if got is not None:
            return got
        m = _marker(filename, lineno)
        return (m,) if m else None

    def _one(self, w: _Callbacks) -> list[tuple[str, ...]] | None:
        """Run ``w``'s next callback to its end on the loop's thread: the labels it passed, in order; None when the
        worker has no callback left (it is finished)."""
        try:
            fn, gen = next(w.segments)
        except StopIteration:
            w.finished = True
            return None
        hits: list[tuple[str, ...]] = []
        last: dict[int, int] = {}

        def local(frame, event, arg):
            if event == "line":
                ln = frame.f_lineno
                if last.get(id(frame)) != ln:
                    last[id(frame)] = ln
                    names = self._labels(frame.f_code.co_filename, ln)
                    if names:
                        hits.append(names)
            return local

        def global_(frame, event, arg):
            f = frame.f_code.co_filename
            if self._files and f not in self._files and not _has_markers(f):
                return None
            if not self._files and not _has_markers(f):
                return None
            last.pop(id(frame), None)
            return local

        def run():
            sys.settrace(global_)
            try:
                if gen is not None:
                    try:
                        return ("value", next(gen))
                    except StopIteration as stop:
                        return ("end", stop.value)
                return ("value", fn())
            finally:
                sys.settrace(None)

        self._running = w.name
        try:
            how, value = self._on_thread(run, who=w.name)
        except LoopBlocked:
            raise
        except BaseException as exc:  # noqa: BLE001 — the code under test raised: the worker's error
            w.error, w.result, w.finished = exc, exc, True
            return hits
        finally:
            self._running = None
        if how == "end":
            w.finished = True
            if value is not None:
                w.result = value
        else:
            w.result = value
        return hits

    # ------------------------------------------------------------------ schedules

    def run(self, schedule: list[tuple[str, str]]) -> dict[str, object]:
        """Run the callbacks in ``schedule`` order (module text above), then every worker's remaining callbacks."""
        owed: str | None = None                  # a thread whose callback passed labels still to be scheduled
        for name, step in schedule:
            w = self._workers.get(str(name))
            if w is None:
                raise ScheduleError(f"schedule names unknown worker {name!r}")
            if owed is not None and owed != w.name:
                ow = self._workers[owed]
                raise ScheduleError(f"callbacks of one loop run whole: thread {owed}'s callback passed "
                                    f"{', '.join('/'.join(x) for x in ow.passed)} after its last scheduled step, so "
                                    f"those are its next steps, and no other callback ({w.name} {step!r}) can run "
                                    "before them")
            if w.passed:
                if step not in w.passed[0]:
                    raise ScheduleError(f"schedule wants {w.name} at step {step!r}, but its callback passed "
                                        f"{'/'.join(w.passed[0])} next")
                w.passed.pop(0)
            else:
                if w.finished:
                    raise ScheduleError(f"schedule wants {w.name} at step {step!r}, but "
                                        + (f"its callback raised {type(w.error).__name__}: {w.error} before it"
                                           if w.error is not None else "it has no callback left"))
                hits = self._one(w)
                if hits is None:
                    raise ScheduleError(f"schedule wants {w.name} at step {step!r}, but it has no callback left")
                if not hits:
                    raise ScheduleError(f"schedule wants {w.name} at step {step!r}, but its next callback passed no "
                                        "labelled line" + (f" (it raised {type(w.error).__name__}: {w.error})"
                                                           if w.error is not None else ""))
                if step not in hits[0]:
                    raise ScheduleError(f"schedule wants {w.name} at step {step!r}, but its next callback passed "
                                        f"{'/'.join(hits[0])} first")
                w.passed = hits[1:]
            w.last = step
            self.log.append((w.name, step))
            owed = w.name if w.passed else None
        for w in self._workers.values():
            w.passed = []
        for n in sorted(self._workers):
            self._drain(self._workers[n])
        return self._results()

    def run_serial(self, order: list[str], schedule: list[tuple[str, str]] | None = None) -> dict[str, object]:
        """Run each worker's callbacks whole, one worker after another, in ``order``; then any left."""
        for n in list(order) + sorted(set(self._workers) - set(order)):
            self._drain(self._workers[str(n)])
        return self._results()

    def _drain(self, w: _Callbacks) -> None:
        while not w.finished:
            hits = self._one(w)
            if hits is None:
                break
            for names in hits:
                self.log.append((w.name, names[0]))

    def _results(self) -> dict[str, object]:
        return {n: w.result for n, w in self._workers.items()}

    def close(self) -> None:
        if self.blocked is None:
            with self._lock:
                self._jobs.append((None, (), {}, threading.Event()))
                self._wake.set()


def replay_callbacks(h, schedule, copies: int, *, timeout: float = 5.0, root=None) -> str | None:
    """``replay`` for a callback harness (a project loop's callbacks, ``CallbackScheduler``): the check's message,
    ``error: ...`` when a callback raised, or the ``loop-blocked`` text. For a generated test."""
    threads = sorted({t for t, _ in schedule})
    sched = CallbackScheduler(timeout=timeout, points=h.points(), code_root=root, harness=getattr(h, "__file__", None))
    try:
        ctx = sched.call(h.setup, copies)
        sched.bind(sched.call(h.workers, ctx, threads))
        results = sched.run([tuple(s) for s in schedule])
    except LoopBlocked as exc:
        return str(exc)
    try:
        errs = "; ".join(f"error: {type(e).__name__}: {e}" for e in sched.errors.values())
        return errs or sched.call(h.check, ctx, results)
    finally:
        sched.close()

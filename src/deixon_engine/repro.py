"""Reproduction: a counterexample becomes a bug only when it fails on the real code.

A TLC trace is turned into a schedule (``dxshim.scheduler.schedule_from_trace``) and run
against the real code under the deterministic scheduler, through a harness the agent
writes next to the module spec. The harness module provides:

    setup(copies) -> ctx            build the real system with ``copies`` in-process copies
    workers(ctx, threads) -> {name: fn}   one callable per thread the trace names
    points() -> {(file, line): step}      where each step of the spec happens in the code
    check(ctx, results) -> str | None     the property, evaluated on real state

The counterexample order must violate the property on **every** run, and a **control**
— the same threads run one after another — must not. A control that also fails means the
harness's check fails regardless of interleaving, so nothing about the race is shown.

The control is, by default, the threads run serially in sorted name order. The caller may
give its own: a list of thread names (a serial order) or of (thread, step) pairs (a
schedule). The reproduction records which control ran (``control_ran``).

When a serial control fails, one order is not enough to say the failure needs one thread: the
order chosen (sorted names, say) may itself be the failing order. The other serial orders run too
(every permutation up to ``MAX_PERMUTED`` threads; beyond, each rotation and the reverse), and each
is recorded (``serial_orders``):
- some serial order **holds**: the failure depends on the order of the threads. It is reproduced —
  a schedule-dependent race — with ``order_dependent`` and ``passing_order``, and the passing order
  is the control that held;
- every serial order **fails**: still a race when two threads take part (the lost
  stop fails in every serial order and is still a race); a **deterministic defect** only when the
  trace has one thread, a self-deadlock, or tasks of one event loop (which keep every-order-fails
  as deterministic). Shown on the real code either way;
- otherwise some order could not complete (it hung: a worker that never finishes on its own, or
  a point parked inside a lock another thread needs) and none held: the control is
  **inconclusive** (``control_inconclusive``), and the result is neither reproduced nor
  deterministic.
A control that hangs is never taken as a control that fails.

A given control **schedule** (``[thread, step]`` pairs) that fails — or does not complete — when every
counterexample-order run fails decides nothing alone either: every serial order is run as well (the
sorted order first, then the others, as above), and the same outcomes follow. A serial order
that holds makes it a reproduction (``order_dependent`` when some serial order also fails); every
serial order failing still makes it a reproduction when two threads take part; an order that cannot
complete with none holding leaves the control inconclusive. Not for a deadlock: its control is the
model's completing schedule, and a serial order that hangs there is the property failing, not a
control that cannot complete. The error message says the failure "does not depend on the interleaving"
only when ``deterministic`` is set.

**A deadlock's serial control**. A deadlock reproduction may be given a serial order as
its control. The control's job is to show that the threads finish when the counterexample's interleaving is not
forced; a serial order that **completes on the real code** shows exactly that, with nothing taken from the model,
so it holds as the control. A serial order that does not complete decides nothing (a thread may wait on one that
has not started, and the model may complete only by interleaving, as a lost wake-up's does): the control is
inconclusive, and the model's completing schedule is the control to give.

Each replay runs in a **child process** with a hard wall-clock limit (``hard_timeout``), so code that
deadlocks among its own non-daemon threads (an executor worker and the code's loop thread, say) never
hangs the caller, and never keeps it from exiting: the child writes its result and leaves with
``os._exit``. When the limit passes, the child's watchdog writes the run's outcome as ``hang (timeout
Ns): <the stack of every thread>`` before the child is killed. Such a hang is classified as any hang:
in counterexample order it counts as the run failing (for a deadlock, only a hang does), and in a
control it means the control did not complete. Non-daemon threads still alive after a counterexample
run are listed (``threads_left``); for such a reproduction, or one whose runs hang, the generated
failing test (``failing_test``) also replays in a child process with a timeout.

A worker that raises does not abort the replay: the run's outcome is ``error: <type>: <msg>`` (a
failure), and the harness's ``check`` sees the exception object as that worker's result.

**A harness error is not the property failing**. In a control or a serial order, a worker
exception counts as the property failing only when the harness's ``check`` examined that worker's result (read
it from ``results``: a check that tests for the exception), or a counterexample-order run failed with the same
exception (``error: <type>: <msg>``: the exception is the failure being reproduced). Any other worker exception
there (a harness stub missing a method, say) is a **harness error**: the serial order is recorded with outcome
``harness error`` and the traceback's last frames, nothing more runs, and the reproduction is neither reproduced
nor of any kind, with an ``error`` that starts ``harness error``. Counterexample-order runs are unchanged.

**Kinds.** A reproduction's ``kind`` (and ``label``) is decided from the serial-order runs, and says what
the failure needs: one thread, or two:
- ``deterministic``: the trace has one thread (``deterministic``; a finding of status "deterministic
  defect"), a self-deadlock (one thread hangs where the model says after every other thread finished), or —
  for tasks of one event loop only — every whole-task order fails.
  ``gil_reachable`` is ``"n/a"``;
- ``race``: two threads take part. Either every serial order that completed holds and only the interleaved
  schedule fails (it needs a thread switch inside a call, and gets a ``gil_reachable`` verdict), or some
  serial order of *whole calls* fails (``failing_order``) while the control, or another serial order
  (``passing_order``), holds — a schedule-dependent race, no thread switch inside a call needed, so GIL
  CPython reaches it (``gil_reachable`` True) — or every serial order fails. ``order_dependent`` is True
  when one serial order fails while another schedule holds.
  When the control was the agent's given schedule and no serial order completed, the label is
  ``race (control given; no serial order completed)``: the race then rests on that control alone.
``ordering`` survives only for tasks and callbacks of one event loop, whose order is the loop's, never a race.

**Serial orders that cannot complete.** A serial-order replay has its own, shorter hard timeout (a few seconds
plus the step count, ``_serial_hard_timeout``); counterexample-order replays keep the longer one. When the
first two serial orders both hang, each with one call hung while the same other thread had not yet run
(``_blocked_on``: from the scheduler's ``Hang``, or, at a hard timeout, from the scheduler's state the
watchdog reads), no further permutation is tried, and the reproduction records "serial orders cannot
complete: callers wait on <thread>" (``serial_blocked_on``, a note, and the inconclusive reason or label).
The second order tried runs the first order's hung thread last, which tells the awaited thread apart. It
is an inference from which threads had run, not a reading of the code's waits.

**Withdrawn findings.** ``FindingLog.withdraw`` and ``report(..., supersedes=...)`` append a withdrawal
record; ``findings()`` leaves withdrawn findings out unless ``include_withdrawn`` (``FindingLog``).
When the control held at once, the other serial orders run until one fails (for a deadlock, only the
orders with the blocked thread last, since a serial run cannot release a thread blocked on one that has
not started; none when more than one thread blocks, which a serial run cannot produce).

**Self-deadlock.** A deadlock whose every counterexample-order run leaves exactly one thread blocked, at
the point the model's deadlock leaves it (its final pc label, or after its last scheduled step), while every
other thread finishes, is a self-deadlock. The serial orders decide it with no control (the model may have
no completing behaviour at all): an order with that thread last that hangs there fails; one that completes
holds. None holding is a deterministic defect; one holding is a reproduction (a race, when some order
fails). Without a completing schedule this is allowed for a one-thread trace, or when the model marks a
completion it never reaches (``complete_schedule``'s ``CompletingSchedule.missing == "unreachable"``); a
model that marks no completion is refused with what to tag (``NO_SATURATION``), since it may have a
completing behaviour (a lost wake-up's) that would make the defect a race.

**The harness.** A harness file's own ``# @step <name>`` markers are points, as if ``points()`` returned
them (``dxshim.scheduler.markers``). A harness that cannot be imported, or whose ``points()`` raises, gives
a recorded reproduction with ``error: harness import failed: <type>: <msg>`` (or ``harness points()
failed``), never a traceback.

A composition spec's counterexample replays the same way — the replay needs only the trace
and the harness — provided every step is a thread's step with a ``pc`` label
(``require_thread_steps``).

A reproduction that reproduced also says whether **CPython with the GIL** can produce the
interleaving (``gil``, ``gil_reachable``): the scheduler parks threads at line boundaries, and
GIL CPython switches threads only at certain bytecodes. One extra replay in counterexample order
records the instructions each thread ran, and ``dxshim.gil.analyse`` judges every forced pause
reachable, unreachable or uncertain (the rule and what it relies on are in that module). Only a
race that needs a switch inside a call is analysed; a schedule-dependent race is GIL reachable without
one, and an ordering or deterministic defect needs no switch inside a call (``"n/a"``).
The pauses fall at whole-line boundaries TLC's trace chose, so an unreachable pause says only that
this counterexample's interleaving needs a switch the GIL cannot make (``trace_gil_reachable``
False, kept as information). ``gil_reachable`` is about the finding: False ("free-threaded only")
only when, at instruction level, no switch point lies anywhere in the paused thread's check-to-use
span (its last read before the pause of what another thread writes during it, to its next access
of it, the lines on both ends included), or the other threads observe a torn state between two of
the counterexample's own steps that no GIL schedule exposes; otherwise None, uncertain (GIL), with
the switch point that makes another schedule possible in ``gil["note"]`` (otherwise
GIL-reachable races would be labelled free-threaded only; ``dxshim.gil``, "The finding"). A finding
copies both, and the note, from its reproduction.

**The negative needs its pause**. Like ``confirm``, a False stands only when TLC, re-checking
the spec (``spec``/``cfg``, bound by ``deployment`` and ``library`` as it was checked) with every pause it rests on
ruled out, finds no violation (``_gate_gil_on_need``, ``confirm._pause_needed``); still violated, or not re-checkable
(no spec given, labels that cannot be read, TLC unavailable), it is None with a note, and ``gil["pause_needed"]``
says which. The same re-check turns a torn state after a thread's last scheduled step into a False when the failure
needs it.

**Threads the code starts**. The scheduler used to control only the harness's workers, so a
thread the code started (``t.start()`` in the call under test) ran free: harnesses stood in for it, and a "serial"
order still ran it alongside its starter, which labelled a switch-needing race a scheduling one. A thread harness may now name such a
thread with ``ADOPT`` (spec thread -> the target's module-qualified name (``mod.Class.method``), its plain
qualified name, a dotted suffix of it, ``"<starter>:<target>"``, or the default name ``<starter>_<k>``;
``harness_adopt``): ``workers`` is asked only for the other threads, and the
scheduler adopts the thread when the code starts it (``dxshim.scheduler``, "Threads the code starts"), parks it before
its first line, and releases it at its scheduled steps; a serial order runs it whole in its slot, and an order that
puts it before the call that starts it cannot run ("did not complete", with why). Every start a scheduled thread makes
is listed in the notes (``code-started thread: <name> (<target>, started by <starter> at <file:line>)``), with whether
it was adopted, ran free (not named), or could not be adopted (a process, a ``_thread`` start). A serial order in which
such a thread ran free records it (``ran_free``): its failure is not a failure of whole calls, so it never makes the
kind a schedule-dependent race (the kind is then a switch-needing ``race`` when some order held, and the label says
why); it still counts towards every serial order failing, whose label then says the thread ran free and may need the
interleaving. Threads a harness file starts itself are never adopted. ``ADOPT`` in a loop harness is a harness failure.

``FindingLog.report`` is the gate, with three statuses:
- **bug**: cites a reproduction that reproduced (fails in counterexample order with two threads taking part, or
  in every serial order with two threads taking part), or a static confirmation whose verdict is *confirmed*
  (``confirm.py``: each step checked against the code without running it; evidence "statically confirmed"),
  and reaches the evidence the policy requires;
- **deterministic defect**: cites a one-thread reproduction that failed on every run, a self-deadlock, or a
  *confirmed* static confirmation shown single-threaded (its counterexample schedule has exactly one thread,
  or one thread alone reaches the violation: evidence "statically confirmed"). Either way it must reach the
  evidence the policy requires;
- **structural defect**: cites a *confirmed* structural confirmation (``confirm_alloy.py``: an Alloy
  instance checked against the code without running it; evidence "statically confirmed"). No dynamic replay
  exists for Alloy instances (static scope), so no evidence bar beyond the confirmation itself;
- **model-level finding**: anything else.
A finding records the reproduction's ``kind`` (a bug is a race; ``ordering`` only for tasks of one event
loop), the kind in words (``kind_label``), and its ``catalogue`` as a meta-pattern id of the property
catalogue: an id or alias of ``catalogue/meta_patterns.yaml`` (``catalogue_id``), else refused with the list.

**The kind of a static confirmation**. A confirmed static confirmation has no
serial control, and every one of them used to be recorded as a race, including findings that fail in every
order (a dead writer, a self-join, a child process's ``complete()``). Its kind now comes from the
confirmation (``kind``, ``kind_reason``, ``kind_order``), decided in the model by TLC with each thread running
whole calls and then with one thread alone (``confirm._whole_calls_kind``): ``race`` (``failing_order`` the
order its calls start in when no switch inside a call is needed), ``deterministic`` (reported only as a
deterministic defect; a ``bug`` is refused) or ``undetermined`` (the re-check could not decide; the finding
says why). ``ordering`` only for tasks of one event loop (``gil_reachable`` "n/a"). A confirmation recorded
before kinds were decided is ``undetermined``, never a default race.

**Blocked behind**. A deadlock that leaves several threads blocked is still a
self-deadlock when only one of them takes steps of the counterexample: the others are blocked behind it (a
``remove()`` waiting for the lock a hung ``complete()`` holds), and the model's deadlock leaves them where they
started. They run after the stuck thread in the serial orders, and an order fails when the stuck thread hangs with
every thread before it finished and only those after it. Before, no serial order ran, and the label said none
could reproduce it although the dead writer's hang needs no interleaving.

**One event loop**. A *loop harness* (``LOOP = True``, or, with no
``LOOP``, a ``workers`` that defines ``async def`` workers: ``harness_mode``) runs its workers as tasks of ONE asyncio
event loop in one OS thread (``dxshim.loopsched``); ``setup``, ``workers`` and ``check`` run on that loop, so code
that needs a running loop can be built in ``setup``. The schedule decides which task resumes at each await: a step
is everything a task runs between two suspension points, its label the line it starts on (a label on an await line
names resuming from it), and ``CANCEL`` (a set of step names, or step -> task) cancels a task before the step, so a
cancellation is a schedule step. In a serial order a task's own cancel steps are delivered when it suspends at their
label. A task that blocks the loop's thread in a synchronous call is a hang whose message starts ``loop-blocked`` and
names the task and the call. The spec's ``\\* @loop L: <threads>`` tags (``loopdecl``, confirm's grammar) name the
loop (``loop``; ``"harness"`` when no tag covers the threads). The kind of a loop replay is confirm's one-loop kind:
``ordering`` ("tasks of one event loop interleave only at their awaits", ``loop_ordering_label``), whether a serial
order of whole tasks fails or only the counterexample's order of resumptions does, or ``deterministic``; never
``race``, and ``gil_reachable`` is "n/a" ("tasks of one event loop: no OS-thread switch"). **A thread-emulated
loop:** when the spec declares two threads of the schedule tasks of one loop and the harness runs them as OS threads,
a replay that would be a switch-needing race is ``undetermined`` (``kind_reason`` says why), with no GIL verdict; a
schedule-dependent race stands, its serial orders being loop behaviours.

**Loop-harness ergonomics**. A task's suspension point is the
innermost frame of the code under test (``root``), not asyncio's own await inside ``wait_for``; a task's first step
is named by a label its run passes before it first suspends; a serial order delivers a task's own cancel step at the
counterexample's arrival at its await (``dxshim.loopsched``). The harness's mode is read from its source before it is
imported (``harness_source_mode``), so a harness whose import fails is recorded in loop mode, and the error names the
missing module (``_import_failure``) or the removed standard-library name and the clone boundary's ``python_target``
note (``_removed_api``, from the census's ``REMOVED_NAMES``).

**Callbacks of a project event loop**. When the spec's ``@loop`` names a project loop (a
dotted class path, confirm's ``_is_project_loop_name``) and the loop harness's workers are plain functions, or the
harness says ``LOOP = "callbacks"``, no event loop runs: ``dxshim.loopsched.CallbackScheduler`` calls each step's
callback in the trace's order on one thread (workers: a function, a list of functions, or a generator whose yields
return to the loop), so the replay is deterministic. A note says "callback replay"; the kind is ``ordering``
(``callback_ordering_label``, "callbacks of one project event loop run whole, one at a time") or ``deterministic``,
never ``race``, with ``gil_reachable`` "n/a"; the generated failing test replays through ``replay_callbacks``.

**Loop-harness polish**.
- *First steps.* A ``# @step`` marker on a worker's ``async def`` line (its header) names the task's first step;
  later labels its first segment passes, in order, are its next consecutive steps (``dxshim.loopsched``). A label
  at the await where the task first suspends still names resuming from it, never the start.
- *Serial orders the spec can run.* With ``spec`` and ``cfg`` given, a loop replay's serial orders of whole tasks
  are only those TLC finds to be behaviours of the spec (``_SpecOrders``: the tasks move in turn, each until it can
  no longer move, and the last one's first step is reached). An order the spec forbids (a peer's CLOSE before its
  DATA, a confirmation before any OPEN) is never run: it is listed in ``serial_skipped`` with why, a note counts it,
  and the default control is the first order the spec allows. An order TLC cannot decide (thread ids that are
  model values, a spec not of the form Init /\\ [][Next]_vars, TLC unavailable) runs, marked ``spec: "not checked
  against the spec: ..."``, and its failure is ``fails (not checked against the spec)``, never counted as the
  property failing. Without a spec, serial orders are every permutation, as before.
- *Async setup and check.* A loop harness's ``setup`` and ``check`` may be ``async def``: they are awaited on the
  replay's loop (``LoopScheduler.call``), ``setup`` before any worker starts, so it can await the code's own
  coroutines (``await Options.construct(...)``). A thread harness with an async ``setup`` or ``check`` is a harness
  failure that says so.
- *The harness is not imported here.* With ``isolate`` (the default) the calling process (the MCP server) never
  imports the harness: its points and mode are read in a child process (``_harness_meta``), as every replay runs in
  one, so a stand-in that patches ``asyncio`` at import time (``asyncio.coroutine = types.coroutine``) changes only
  the child's. ``isolate=False`` imports it here, as before.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .checker.tlc import TLCRun
from .errors import Refusal
from .layout import state_dir
from .outline import outline_test
from . import reproducer as RP
from .rundir import child_env


def _shims() -> Path:
    """The directory holding ``dxshim``. In a source checkout, ``<repo>/shims/python`` (so a
    source run never picks up another installed copy); from an installed wheel, which carries
    ``dxshim`` as a top-level package, the directory it was installed into."""
    source = Path(__file__).resolve().parents[2] / "shims" / "python"
    if (source / "dxshim" / "__init__.py").is_file():
        return source
    spec = importlib.util.find_spec("dxshim")
    if spec is not None and spec.submodule_search_locations:
        return Path(next(iter(spec.submodule_search_locations))).resolve().parent
    return source


SHIMS = _shims()
MAX_PERMUTED = 4     # serial orders tried when a serial control fails: every permutation up to this many threads


class FindingRefused(Refusal):
    pass


@dataclass
class Reproduction:
    id: str
    subject: str
    violated: str | None
    schedule: list[tuple[str, str]]
    copies: int
    runs: int
    failures: list[str]                 # the check's message, per counterexample-order run that failed
    control: str | None                 # the control's check result (None = held)
    reproduced: bool
    error: str | None = None
    at: float = field(default_factory=time.time)
    control_ran: str = ""               # which control ran: serial (sorted or given order) or a schedule
    deterministic: bool = False         # every replay and a serial control failed: no interleaving needed
    gil: dict = field(default_factory=dict)   # per forced pause: reachable/unreachable/uncertain under the GIL
    gil_reachable: bool | None = None   # the finding: False only when no switch point lies in a check-to-use span
    gil_trace_reachable: bool | None = None   # this trace: False when some pause GIL CPython cannot produce
    order_dependent: bool = False       # one serial order fails while another schedule holds
    passing_order: list[str] | None = None   # the serial order that held, when order_dependent
    serial_orders: list[dict] = field(default_factory=list)   # each serial order run: order, outcome, message
    control_inconclusive: str | None = None   # why the control decides nothing (a serial order hung, none held)
    hard_timeout: float | None = None   # each replay's wall-clock limit in its own process (None: not isolated)
    threads_left: list[str] = field(default_factory=list)   # threads exit would wait for, alive after a counted run
    kind: str | None = None             # deterministic | ordering | race (KINDS); None: neither reproduced nor deterministic
    failing_order: list[str] | None = None   # the serial order of whole calls that fails (a scheduling race)
    label: str | None = None            # the kind in words
    notes: list[str] = field(default_factory=list)   # what the tool inferred or assumed on the way (saturation, ...)
    harness: str | None = None          # the harness file that ran, resolved (resolve_harness)
    serial_hard_timeout: float | None = None   # each serial-order replay's own, shorter, wall-clock limit
    serial_blocked_on: str | None = None   # the thread callers wait on when no serial order can complete
    mode: str = "threads"               # "threads" (OS threads, dxshim.scheduler) or "loop" (tasks of one event loop)
    loop: str | None = None             # the @loop name the replay ran the tasks on ("harness": declared by the harness)
    kind_reason: str | None = None      # why the kind is what it is, when the mode decides it (loop, emulated loop)
    serial_skipped: list[dict] = field(default_factory=list)   # serial orders not run: the spec forbids them

# the three kinds of reproduced failure (module docstring)
KIND_DETERMINISTIC, KIND_ORDERING, KIND_RACE = "deterministic", "ordering", "race"
KIND_UNDETERMINED = "undetermined"     # a static confirmation whose kind the model re-check could not decide
KINDS = (KIND_DETERMINISTIC, KIND_ORDERING, KIND_RACE, KIND_UNDETERMINED)
NOT_APPLICABLE = "n/a"
RACE_LABEL = ("race: fails only when a thread switch happens inside a call; every serial order of whole calls "
              "that completed holds")
RACE_GIVEN_CONTROL = "race (control given; no serial order completed)"


def ordering_label(order: list[str]) -> str:
    return (f"ordering: fails when the calls run in order {', '.join(order)}; no thread switch inside a call "
            "is needed")


def scheduling_label(failing: list[str], passing: list[str] | None, control_ran: str) -> str:
    """A schedule-dependent race: whole calls in one order fail while another schedule holds."""
    held = f"order {', '.join(passing)} holds" if passing else f"the control ({control_ran}) holds"
    return (f"race: whole calls in order {', '.join(failing)} fail while {held}; no thread switch inside a "
            "call is needed")


def every_order_fails_label(threads: list[str], n: int, control_ran: str, control_result: str | None) -> str:
    """A race every whole-call order fails: two threads still take part."""
    return (f"race: fails in every serial order of whole calls ({n} run) and in the counterexample's "
            f"interleaving (the control, {control_ran}, did not hold: {control_result}); it still needs "
            f"threads {', '.join(threads)}")


DETERMINISTIC = "deterministic defect: fails without any interleaving"
# one event loop: the same word confirm uses for a failure among tasks of one loop
LOOP_KIND_REASON = "tasks of one event loop interleave only at their awaits"
LOOP_GIL_NOTE = "n/a: tasks of one event loop: no OS-thread switch"


def loop_ordering_label(loop: str, order: list[str] | None = None, serial_held: bool = True) -> str:
    """The label of an ``ordering`` replay among tasks of one event loop: whole tasks in ``order`` fail, or (no
    order) every serial order of whole tasks that ran holds and only the counterexample's resumptions at awaits fail;
    ``serial_held`` False: no serial order ran (a deadlock several tasks share), and the control schedule held."""
    if order:
        return (f"ordering (one event loop {loop}): fails when the tasks run whole in order {', '.join(order)}; "
                f"{LOOP_KIND_REASON}, and no OS-thread switch is involved")
    if not serial_held:
        return (f"ordering (one event loop {loop}): {LOOP_KIND_REASON}; the counterexample's order of resumptions at "
                "awaits fails and the control schedule completes (no serial order of whole tasks was run); no "
                "OS-thread switch is involved")
    return (f"ordering (one event loop {loop}): {LOOP_KIND_REASON}; every serial order of whole tasks that ran holds "
            "and the counterexample's order of resumptions at awaits fails; no OS-thread switch is involved")


# callbacks of a project event loop: confirm's word for them, and the replay's
CALLBACK_KIND_REASON = "callbacks of one project event loop run whole, one at a time, on the loop's thread"
CALLBACK_GIL_NOTE = "n/a: callbacks of one project event loop, replayed on one thread: no OS-thread switch"
CALLBACK_NOTE = "callback replay"


def callback_ordering_label(loop: str, order: list[str] | None = None) -> str:
    """The label of an ``ordering`` replay of a project loop's callbacks (``dxshim.loopsched.CallbackScheduler``)."""
    if order:
        return (f"ordering (project event loop {loop}): fails when the callbacks run in order {', '.join(order)}; "
                f"{CALLBACK_KIND_REASON}, and no OS-thread switch is involved")
    return (f"ordering (project event loop {loop}): {CALLBACK_KIND_REASON}; every serial order of whole workers that "
            "ran holds and the counterexample's order of callbacks fails; no OS-thread switch is involved")


def harness_loop_value(path: Path):
    """The literal a harness assigns to ``LOOP`` at module level (``True``, ``"callbacks"`` ...), read from its source
    without importing it; None when it assigns none or a computed value."""
    import ast
    tree = _harness_tree(path)
    for node in (tree.body if tree is not None else ()):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) \
            else []
        if any(isinstance(t, ast.Name) and t.id == "LOOP" for t in targets) \
                and getattr(node, "value", None) is not None:
            try:
                return ast.literal_eval(node.value)
            except ValueError:
                return None
    return None


DETERMINISTIC_STATUS = "deterministic defect"
STRUCTURAL_STATUS = "structural defect"          # a confirmed structural (Alloy) confirmation
STRUCTURAL_KIND = "structural"                   # its kind: a field configuration, not a schedule
STRUCTURAL_LABEL = "structural defect: a field configuration confirmed against the code"
GIL_UNREACHABLE = ("this interleaving needs a thread switch where CPython with the GIL cannot switch; it is real "
                   "only on free-threaded Python (or another runtime that switches there)")
STATUSES = ("bug", DETERMINISTIC_STATUS, STRUCTURAL_STATUS, "model-level finding")
INCONCLUSIVE = "control inconclusive (hang)"
HARNESS_FAILED = "harness import failed"
HARNESS_ERROR = "harness error"
SATURATION_TAG = "\\* @saturation"
NO_SATURATION = (
    "the model marks no completion, so no control schedule exists: no action is tagged " + SATURATION_TAG
    + ", and no action named Done is guarded on every thread being finished. A deadlock's control is a behaviour "
    "the model says completes: put the line " + SATURATION_TAG + " directly above the definition of the action "
    "that marks completion, e.g.\n    " + SATURATION_TAG + "\n    Done == /\\ \\A t \\in Threads : pc[t] = \"done\"\n"
    "            /\\ UNCHANGED vars\nand make it a disjunct of Next")


class CompletingSchedule(list):
    """``complete_schedule``'s result: a list of (thread, step) pairs, the model's shortest completing
    behaviour. When there is none it is empty and ``missing`` says why: ``"no-saturation"`` (nothing marks
    completion) or ``"unreachable"`` (completion is marked, and no behaviour reaches it: every behaviour
    deadlocks); ``reason`` is the refusal a reproduction gives when it needs a control. ``note`` says what
    was inferred (an untagged Done taken as the saturation step)."""

    def __init__(self, steps=(), *, missing: str | None = None, reason: str | None = None, note: str | None = None):
        super().__init__(steps)
        self.missing, self.reason, self.note = missing, reason, note


def resolve_harness(harness: str | Path, root: str | Path, spec_dir: str | Path | None = None) -> Path:
    """The harness file a path names. An absolute path is taken as it is. A relative one resolves against
    the spec's directory (``spec_dir``, where the skill puts the harness) and then the repository root,
    never against the process's working directory; when it exists under both, the spec's directory wins.
    Refused, naming the places looked in, when a relative path exists under neither."""
    p = Path(harness).expanduser()
    if p.is_absolute():
        return p.resolve()
    bases = []
    for b in (spec_dir, root):
        if b is not None and Path(b).resolve() not in bases:
            bases.append(Path(b).resolve())
    for b in bases:
        if (b / p).is_file():
            return (b / p).resolve()
    raise Refusal(f"harness {str(harness)!r} is a relative path and no such file is in "
                  + " or ".join(str(b) for b in bases)
                  + "; a relative harness path resolves against the spec's directory, then the root (never "
                  "the working directory). Give a path relative to one of them, or an absolute path")


def _load_harness(path: Path, root: Path):
    # the root, and its src/ when the project uses the src layout
    paths = [str(SHIMS), str(root)] + ([str(root / "src")] if (root / "src").is_dir() else [])
    for p in paths:
        if p not in sys.path:
            sys.path.insert(0, p)
    name = f"_sfe_harness_{hashlib.sha256(str(path).encode()).hexdigest()[:8]}"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    # registered before it runs, as an import would: a harness may name itself (sys.modules[__name__]);
    # a reload of the same file replaces the entry, and a load that fails removes it
    sys.modules[name] = mod
    try:
        # compiled from freshly-read source, never the bytecode cache: a rewrite within the same
        # mtime second and size would otherwise re-execute the stale .pyc (test_21)
        exec(compile(Path(path).read_bytes(), str(path), "exec"), mod.__dict__)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def harness_mode(h, path: Path | None = None) -> str:
    """``"loop"`` when the harness runs its workers as tasks of one event loop: ``LOOP = True``, or (no ``LOOP``)
    its ``workers`` function defines an ``async def`` worker; else ``"threads"``. ``LOOP = False`` forces threads."""
    flag = getattr(h, "LOOP", None)
    if flag is not None:
        return "loop" if flag else "threads"
    return "loop" if _async_workers(_harness_tree(Path(path or h.__file__))) else "threads"


def _harness_tree(path: Path):
    import ast
    try:
        return ast.parse(Path(path).read_text())
    except (OSError, SyntaxError, TypeError, ValueError):
        return None


def _async_workers(tree) -> bool:
    import ast
    for node in (tree.body if tree is not None else ()):
        if isinstance(node, ast.FunctionDef) and node.name == "workers":
            if any(isinstance(n, ast.AsyncFunctionDef) for n in ast.walk(node)):
                return True
    return False


def harness_source_mode(path: Path) -> str:
    """``harness_mode`` read from the harness's source alone, without importing it: a module-level
    ``LOOP = <constant>``, else ``async def`` workers. A harness whose import fails (a missing dependency) is
    still reported in the mode it declares. ``"threads"`` when the source cannot be read either."""
    import ast
    tree = _harness_tree(path)
    if tree is None:
        return "threads"
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) \
            else []
        if any(isinstance(t, ast.Name) and t.id == "LOOP" for t in targets) \
                and getattr(node, "value", None) is not None:
            try:
                return "loop" if ast.literal_eval(node.value) else "threads"
            except ValueError:
                break                           # computed: decide from the workers, as an import would not
    return "loop" if _async_workers(tree) else "threads"


def _import_failure(exc: BaseException) -> str:
    """The error of a harness whose import failed: the exception, then what it means. A missing
    module is named, with where it was imported and the interpreter that could not find it; a name the standard
    library removed (``asyncio.coroutine``) points at the clone boundary's ``python_target`` note."""
    import traceback
    head = f"{HARNESS_FAILED}: {type(exc).__name__}: {exc}"
    where = ""
    import sysconfig
    lib = tuple(str(Path(sysconfig.get_paths()[k]).resolve()) for k in ("stdlib", "platstdlib"))
    tb = [f for f in traceback.extract_tb(exc.__traceback__) if not f.filename.startswith("<")
          and not str(Path(f.filename).resolve()).startswith(lib)]      # the code's import, not the stdlib's raise
    if tb:
        f = tb[-1]
        where = f" (imported at {f.filename}:{f.lineno}: {(f.line or '').strip()})"
    py = f"Python {sys.version_info[0]}.{sys.version_info[1]} ({sys.executable})"
    if isinstance(exc, ModuleNotFoundError) and exc.name:
        return (f"{head}. The module {exc.name!r} is not importable by the replay's interpreter, {py}{where}; "
                "the replay imports the harness and the code under test there. Make it importable (or, where the "
                "evidence policy allows, give the harness a stand-in for it and say so in the report); nothing ran")
    removed = _removed_api(exc)
    if removed:
        return f"{head}{where}. {removed}"
    return head + where


def _removed_api(exc: BaseException) -> str | None:
    """When ``exc`` is the code using a standard-library name this interpreter no longer has (the census's
    ``REMOVED_NAMES``, or an asyncio ``loop=`` argument): what it is, and the boundary note that says so."""
    from .survey.census import REMOVED_NAMES
    msg = str(exc)
    m = re.match(r"module '([\w.]+)' has no attribute '(\w+)'", msg)
    py = f"{sys.version_info[0]}.{sys.version_info[1]}"
    if isinstance(exc, AttributeError) and m and (m.group(1), m.group(2)) in REMOVED_NAMES:
        (major, minor), source = REMOVED_NAMES[(m.group(1), m.group(2))]
        return (f"The code uses {m.group(1)}.{m.group(2)}, which CPython {major}.{minor} removed ({source}); the "
                f"replay runs on CPython {py}. This is the clone boundary's python_target note "
                f"\"cannot run on CPython ≥ {major}.{minor}\" (census_report / clone_boundary_report): the code "
                "cannot run on this interpreter unmodified. A harness may install a stand-in before importing the "
                "code (asyncio.coroutine -> types.coroutine, as in the skill's \"A loop harness\"); a reproduction "
                "that rests on one must say so")
    if isinstance(exc, TypeError) and "unexpected keyword argument 'loop'" in msg:
        return (f"The code passes loop= to an asyncio API; CPython 3.10 removed that argument, and the replay runs "
                f"on CPython {py}. This is the clone boundary's python_target note (cannot run on this interpreter "
                "unmodified); a harness may install a stand-in that drops loop= before importing the code, and a "
                "reproduction that rests on one must say so")
    return None


def _flat_steps(values) -> set[str]:
    """Every step name of a points mapping's values (a loop harness may give one line several names)."""
    out: set[str] = set()
    for v in values:
        out.update(v if isinstance(v, (tuple, list, set, frozenset)) else (v,))
    return out


def _dxshim_path() -> None:
    if str(SHIMS) not in sys.path:
        sys.path.insert(0, str(SHIMS))


# TLC labels a step taken through an instantiated module's operator ``<C!CRead("a") line ...>``,
# which checker.tlc does not split into an action and its arguments; the step is the operator's
def _pcs(values: dict, pc_var: str) -> dict[str, str]:
    """Thread -> pc label (``dxshim.scheduler.pc_map``): a function ``k :> v @@ ...``, a record
    ``[t |-> v]``, or a tuple ``<<v1, v2>>`` (a function over ``1..N``; threads ``"1"`` .. ``"N"``)."""
    _dxshim_path()
    from dxshim.scheduler import pc_map
    return pc_map(values.get(pc_var, ""))


def require_thread_steps(run: TLCRun, *, pc_var: str = "pc") -> None:
    """Refuse a trace a harness cannot bind: every step must be one thread's step, the thread a key
    of the per-thread program counter ``pc_var``. A module spec's replay assumes this; a composition
    spec's must show it, since its actions may be parameterised by anything (an order id, a key)."""
    for state in run.trace[1:]:
        if state.action in ("Init", "Stuttering"):
            continue
        pcs = _pcs(state.values, pc_var)
        if not pcs:
            raise Refusal(f"step {state.index} ({state.action}) has no per-thread program counter {pc_var!r}; "
                          "only a trace whose steps are thread-parameterised actions with pc labels can be "
                          "replayed on the code")
        if len(state.args) == 1 and str(state.args[0]) not in pcs:
            raise Refusal(f"step {state.index} ({state.action}({state.args[0]})) is parameterised by "
                          f"{state.args[0]!r}, which is not a thread of {pc_var!r} ({', '.join(sorted(pcs))}); "
                          "a harness cannot bind it to a thread")


_ALL_THREADS = re.compile(r"^\\A\s*(\w+)\s*\\in\s*[^:]+:\s*.*\w\s*\[\s*\1\s*\]", re.S)


def inferred_saturation(mod) -> str | None:
    """The action taken as the model's completion when none is tagged ``@saturation``: one named ``Done``,
    with no parameters, one of whose top-level conjuncts is ``\\A t \\in S : ... f[t] ...`` (a guard on every
    thread, such as ``pc[t] = "done"``). None when there is no such action."""
    from .tla.text import top_level_conjuncts
    d = mod.definitions.get("Done")
    if d is None or d.params.strip():
        return None
    return "Done" if any(_ALL_THREADS.match(c.strip()) for c in top_level_conjuncts(d.body)) else None


def complete_schedule(module: str | Path, cfg: str | Path, *, library: list | None = None) -> CompletingSchedule:
    """The shortest behaviour the model says completes (reaches a state where its @saturation
    Done step is enabled), as a (thread, step) schedule. A deadlock reproduction's control.

    With no action tagged ``@saturation``, an action named ``Done`` guarded on every thread being finished
    is taken as it (``inferred_saturation``), and the result's ``note`` says so. With no completion marked,
    or none reachable, the result is empty and says why (``CompletingSchedule``): ``reproduce`` refuses a
    deadlock that needs a control with that reason, and reproduces a one-thread self-deadlock without one."""
    from .checker.graph import state_graph
    from .refine.scenarios import parse_label
    from .tla.text import load_module
    mod = load_module(module)
    done = {n for n, d in mod.definitions.items() if d.tags.saturation}
    note = None
    if not done and (inferred := inferred_saturation(mod)):
        done = {inferred}
        note = (f"no action is tagged {SATURATION_TAG}; {inferred} is guarded on every thread being finished, so "
                f"it was taken as the model's completion (tag it {SATURATION_TAG} to say so)")
    if not done:
        return CompletingSchedule(missing="no-saturation", reason=NO_SATURATION)
    g = state_graph(module, cfg, library=library)
    tree = g.bfs_tree()
    ends = sorted((n for n in tree if any(l.split("(")[0] in done for l, _ in g.edges.get(n, []))),
                  key=lambda n: (len(g.path_to(n, tree)), g.key(n)))
    if not ends:
        return CompletingSchedule(missing="unreachable", note=note, reason=(
            f"the model has no behaviour that completes: no reachable state enables its completion step "
            f"({', '.join(sorted(done))}), so no control schedule exists. Every behaviour of the model "
            "deadlocks; only a self-deadlock (one thread blocks, every other finishes) reproduces without a control"))
    out = CompletingSchedule(note=note)
    for _, label, _ in g.path_to(ends[0], tree):
        action, args = parse_label(label)
        action = action.split("!")[-1]           # a step through an instantiated module: C!CRead -> CRead
        if action in done:
            continue
        if len(args) != 1:
            raise Refusal(f"step {label} does not name exactly one thread; cannot schedule it")
        out.append((str(args[0]), action.lower()))
    return out


def _default_hard_timeout(timeout: float, steps: int, threads: int) -> float:
    """One replay's wall-clock limit: every wait the scheduler may make (``timeout`` each), and a margin."""
    return max(30.0, timeout * (2 * steps + threads + 4))


SERIAL_HARD_BASE = 5.0     # seconds: a serial-order replay's limit is this, plus one second per step


def _serial_hard_timeout(timeout: float, steps: int) -> float:
    """A serial-order replay's wall-clock limit: a few seconds plus the step count, and at least the
    scheduler's own wait (``timeout``) and a margin, so the scheduler can name a hang itself. Shorter than a
    counterexample-order replay's: a serial run that cannot finish is one whose running call waits on a
    thread that has not run (or has finished), and waiting longer decides nothing."""
    return max(SERIAL_HARD_BASE + steps, timeout + 2.0)


def _blocked_on(serial_orders: list[dict], hung_at: dict) -> tuple[str, str] | None:
    """When the first two serial orders both did not complete, each with one thread hung, and one thread
    (and only one) had not yet run in both while neither hung itself: (that thread, why). Callers wait on a
    thread only the counterexample's other thread drives, so no serial order can complete."""
    first = serial_orders[:2]
    if len(first) < 2 or any(o["outcome"] != "did not complete" or hung_at.get(tuple(o["order"])) not in o["order"]
                             for o in first):
        return None
    hung, waiting = [], []
    for o in first:
        h = hung_at[tuple(o["order"])]
        hung.append(h)
        waiting.append(set(o["order"][o["order"].index(h) + 1:]))
    cands = (waiting[0] & waiting[1]) - set(hung)
    if len(cands) != 1:
        return None
    t = cands.pop()
    return t, ("in each of the first two serial orders the running call hung ("
               + "; ".join(f"{h} in order {', '.join(o['order'])}" for h, o in zip(hung, first))
               + f") while {t} had not yet run")


def reproduce(run: TLCRun, harness: str | Path, *, root: str | Path, copies: int, subject: str,
              runs: int = 5, pc_var: str = "pc", step_of: dict[str, str] | None = None,
              timeout: float = 5.0, control: list | None = None, control_source: str = "given",
              grace: float = 0.3, hard_timeout: float | None = None, isolate: bool = True,
              spec_dir: str | Path | None = None, serial_hard_timeout: float | None = None,
              spec: str | Path | None = None, cfg: str | Path | None = None, deployment=None,
              library: list | None = None, switch_model: str = "cpython3") -> Reproduction:
    """Replay the counterexample on the real code ``runs`` times, then a control.

    Invariant or property violation: every replay must fail the harness's check, and the
    control (by default, each thread run to completion before the next starts, in sorted name
    order) must pass it. Deadlock: every replay must leave a thread blocked for good
    (``Hang``), and the control — a behaviour the model says completes (``complete_schedule``)
    — must finish.

    ``control``: a list of thread names (a serial order) or of (thread, step) pairs (a
    schedule); ``control_source`` says where a schedule came from, for the record. A
    ``CompletingSchedule`` that is empty (the model marks or reaches no completion) is no control.

    A control that fails, with every replay failing too, is not taken alone (the module
    docstring): the serial orders decide between an order-dependent reproduction, a
    deterministic defect and an inconclusive control — after a failing serial control, the
    other serial orders; after a failing (or unfinished) control schedule, every serial order.
    A control that hangs is inconclusive, never a failure. A reproduction's ``kind`` is then
    decided from the serial orders (the module docstring): deterministic, race, or (for loops) ordering.

    A deadlock in which one thread blocks while every other finishes, where the model says it
    does, is a self-deadlock: the serial orders decide it with no control (module docstring).

    ``isolate`` (the default): each replay runs in a child process with a hard wall-clock limit
    (``hard_timeout`` seconds, by default from ``timeout`` and the schedule's length), so code that
    deadlocks among its own threads never hangs the caller (the module docstring). A serial-order replay
    has its own, shorter limit (``serial_hard_timeout``, by default ``_serial_hard_timeout``): a whole call
    run alone either finishes quickly or waits on a thread that has not run, so waiting long decides nothing.

    ``harness``: an absolute path, or one relative to ``spec_dir`` (the spec's directory) or ``root``
    (``resolve_harness``), never to the working directory.

    ``switch_model``: the GIL switch rules judging the recorded replay's pauses:
    ``"cpython3"`` (CPython 3.12-3.14, the default) or ``"py2"`` (Python 2 switches between any two
    bytecodes). The recording still runs on this interpreter; only the rules change. The record names
    the model (``gil["switch_model"]``).
    """
    if run.outcome not in ("invariant", "property", "deadlock") or not run.trace:
        raise Refusal(f"there is no counterexample to reproduce (TLC outcome: {run.outcome})")
    for p in (str(SHIMS),):
        if p not in sys.path:
            sys.path.insert(0, p)
    from dxshim.scheduler import ScheduleError, markers, schedule_from_trace

    deadlock = run.outcome == "deadlock"
    notes: list[str] = []
    completion = None          # the model's account of why it has no completing schedule
    if isinstance(control, CompletingSchedule):
        if control.note:
            notes.append(control.note)
        if control.missing:
            completion, control = control, None
    order = (list(control) if control is not None and not isinstance(control, CompletingSchedule)
             and all(isinstance(c, str) for c in control) else None)
    try:
        full = schedule_from_trace(run.trace, pc_var=pc_var, step_of=step_of)
    except ScheduleError as exc:
        raise Refusal(f"the counterexample cannot be replayed as one thread's step at a time: {exc}") from exc
    trace_threads = sorted({t for t, _ in full})
    if deadlock and control is None and len(trace_threads) > 1:
        # without a completing schedule only a self-deadlock reproduces, and only when the model says
        # no behaviour completes: a model that marks no completion may well have one (a lost wake-up's)
        if completion is None:
            raise Refusal("a deadlock reproduction needs a control schedule that the model says completes "
                          "(complete_schedule); only a one-thread self-deadlock reproduces without one")
        if completion.missing != "unreachable":
            raise Refusal(completion.reason)
    harness, root = resolve_harness(harness, root, spec_dir), Path(root).resolve()
    source_mode = harness_source_mode(harness)       # before the import, which may fail
    # the harness's points and mode, read in a child process when the replays are isolated: this process never
    # imports the harness, so what its import does (a stand-in patching asyncio) never leaks here
    meta = _harness_meta(harness, root, isolate, hard_timeout)
    h = meta.get("module")             # the imported harness: only when not isolated
    if "import_error" in meta:
        return _harness_failed(run, harness, subject, full, copies, runs, meta["import_error"],
                               mode=source_mode, loop=_failed_loop(source_mode, spec, cfg, full))
    mode = meta["mode"]
    adopt = meta.get("adopt") or {}
    if "points_error" in meta:
        return _harness_failed(run, harness, subject, full, copies, runs, meta["points_error"],
                               mode=mode, loop=_failed_loop(mode, spec, cfg, full))
    if meta.get("child_output"):
        notes.append(f"the harness's import printed or logged: {meta['child_output']}")
    # steps with no point in the code (being woken inside Condition.wait) happen within other
    # steps; the replay schedules only the steps the harness can stop at: its points(), and the
    # harness file's own ``# @step`` markers (which the scheduler honours wherever they are)
    points = {**markers(harness), **meta["points"]}
    if mode == "threads" and any(isinstance(v, (tuple, list, set, frozenset)) for v in points.values()):
        return _harness_failed(run, harness, subject, full, copies, runs,
                               f"{HARNESS_FAILED}: a point names several steps, which only a loop harness "
                               "(LOOP = True) may do", mode=mode)
    stops = _flat_steps(points.values())
    schedule = [(t, s) for t, s in full if s in stops]
    if not schedule:
        raise Refusal(f"no step of the counterexample ({', '.join(sorted({s for _, s in full}))}) has a point in "
                      f"the harness or a # @step marker in its file ({', '.join(sorted(stops)) or 'none'}); there is "
                      "nothing to replay")
    if order is not None:
        if sorted(order) != sorted({t for t, _ in schedule}):
            raise Refusal(f"a serial control order must name every thread of the counterexample exactly once "
                          f"({', '.join(sorted({t for t, _ in schedule}))}), got {order}")
        control, control_ran = None, f"serial, given order: {', '.join(order)}"
    elif control is not None:
        control = [(str(t), s) for t, s in control if s in stops]
        control_ran = f"schedule, {control_source}: {control}"
    elif deadlock:
        control_ran = ("none: the model has no completing behaviour (" + (completion.reason if completion else
                       "no control given") + "); a self-deadlock is decided by the serial orders")
    else:
        control_ran = None
    threads = sorted({t for t, _ in schedule} | {t for t, _ in (control or [])})
    if adopt:
        # threads the code starts, named by the harness: scheduled like its workers when the schedule names them
        notes.append("ADOPT: " + "; ".join(f"{n} is the thread the code starts that matches {p!r}"
                                           + ("" if n in threads else " (the schedule does not name it: it runs free)")
                                           for n, p in sorted(adopt.items())))
    default_order = control_ran is None
    if control_ran is None:
        order, control_ran = threads, f"serial, sorted thread names: {', '.join(threads)}"
    # one event loop: the spec's @loop tags, and how the harness runs the threads
    from .loopdecl import loop_declarations
    decl, decl_problems = loop_declarations(spec, cfg, set(threads) | set(trace_threads))
    notes += [f"@loop: {p}" for p in decl_problems]
    on_loops = {decl.get(t) for t in threads}
    loop_name = None
    if mode == "loop":
        loop_name = next(iter(on_loops)) if len(on_loops) == 1 and None not in on_loops else "harness"
        if loop_name == "harness" and decl:
            notes.append(f"the spec declares {', '.join(sorted(decl))} on @loop {', '.join(sorted(set(decl.values())))}, "
                         f"but the loop harness runs every thread ({', '.join(threads)}) as a task of one event loop")
        elif loop_name == "harness":
            notes.append("the harness runs the threads as tasks of one event loop (LOOP or async workers); the spec "
                         "declares no @loop")
    # callbacks of a project event loop: no loop needs to run; each step's callback is called
    # in the trace's order on one thread (``dxshim.loopsched.CallbackScheduler``). Chosen for a loop harness whose
    # workers are plain functions when the spec's @loop names a project loop (a dotted class path), or by
    # ``LOOP = "callbacks"``; ``async def`` workers stay asyncio tasks
    callbacks = False
    if mode == "loop":
        from .confirm import _is_project_loop_name
        lv = harness_loop_value(harness)
        asynced = _async_workers(_harness_tree(harness))
        if not asynced and (lv == "callbacks" or (loop_name and _is_project_loop_name(loop_name))):
            callbacks = True
            notes.append(f"{CALLBACK_NOTE}: the workers are run as callbacks of one project event loop "
                         f"({loop_name}), each whole, one at a time, on one thread, in the counterexample's order; no "
                         "event loop runs")
        elif lv == "callbacks" and asynced:
            notes.append("LOOP = \"callbacks\", but the harness has async def workers: they are run as asyncio "
                         "tasks of one event loop")
    emulated = None            # threads the spec declares tasks of one loop that the harness runs as OS threads
    if mode == "threads":
        shared = {}
        for t in threads:
            if decl.get(t):
                shared.setdefault(decl[t], []).append(t)
        emulated = next(((n, ts) for n, ts in sorted(shared.items()) if len(ts) > 1), None)
    rid_parts = [subject, run.violated or run.outcome, schedule, copies, harness.read_text(), control_ran]
    if mode == "loop":
        rid_parts.append("loop")
    if callbacks:
        rid_parts.append("callbacks")
    rid = hashlib.sha256(json.dumps(rid_parts).encode()).hexdigest()[:12]
    explicit = control is not None          # a control schedule, given or the model's completing one
    hard = (hard_timeout if hard_timeout is not None else
            _default_hard_timeout(timeout, max(len(schedule), len(control or [])), len(threads)))
    serial_hard = (serial_hard_timeout if serial_hard_timeout is not None else
                   min(hard, _serial_hard_timeout(timeout, len(full))))
    # where the counterexample leaves each thread: a replay whose thread runs through that step's line without
    # stopping has left the counterexample's path, and says so
    expect = _model_next(run.trace, pc_var, step_of, stops) if mode == "threads" else {}
    expect = {t: s for t, s in expect.items() if t in threads}
    job = {"harness": str(harness), "root": str(root), "copies": copies, "threads": threads, "timeout": timeout,
           "deadlock": deadlock, "grace": grace, "loop": mode == "loop", "schedule": schedule,
           **({"callbacks": True} if callbacks else {}), **({"expect": expect} if expect else {})}
    failures, error, left, hangs = [], None, set(), []
    last_started: list[dict] = []       # the threads the code started in the last run
    seen_started: dict[tuple, dict] = {}
    seen_output: dict[str, None] = {}   # distinct child outputs (prints/logs) over the runs

    def once(plan, serial=False, counted=False) -> tuple[str, str | None, dict | None]:
        """(kind, message, hang) of one run: 'ok' (message None), 'fail', or 'hang' (with the hung threads
        and where each was last released, when the scheduler saw it)."""
        last_started[:] = []
        if not isolate:
            r = _once(h, copies, threads, plan, serial, timeout, deadlock, grace, loop=mode == "loop",
                      schedule=schedule, root=root, callbacks=callbacks, expect=expect)
        else:
            r = _in_child({**job, "mode": "serial" if serial else "schedule", "plan": plan},
                          serial_hard if serial else hard)
        last_started[:] = r.get("started") or []
        for x in last_started:
            seen_started.setdefault((x["name"], x["target"], x["starter"], x["where"], x["kind"], x["scheduled"]), x)
        if r.get("child_output"):
            seen_output.setdefault(r["child_output"])
        if counted:
            left.update(r.get("threads_left") or [])
        else:
            # a worker exception the check did not examine, and no counterexample-order run failed with: the
            # harness broke, not the property (module docstring, "A harness error")
            bad = [u for u in r.get("unexamined") or [] if not any(f"error: {u['error']}" in f for f in failures)]
            if bad:
                what = "; ".join(f"worker {u['worker']} raised {u['error']}"
                                 + (f" (traceback ends: {u['where']})" if u.get("where") else "") for u in bad)
                where = f"serial order {', '.join(plan)}" if serial else "the control schedule"
                if serial:
                    serial_orders.append({"order": list(plan), "outcome": HARNESS_ERROR, "message": f"{HARNESS_ERROR}: {what}"})
                raise _HarnessError(
                    f"{HARNESS_ERROR} in {where}, not the property failing: {what}. The harness's check does not "
                    "examine that worker's result, and no counterexample-order run failed with that exception, so "
                    "the run decides nothing; fix the harness (or have check() test for the exception, if it is "
                    "the failure) and reproduce again")
        return r["kind"], r["msg"], r.get("hang")

    def serial_run(o, stuck: str | None = None, given: bool = False) -> str:
        """Run one serial order and record it. For a self-deadlock of ``stuck``, the order fails when that
        thread hangs after every other has finished (it is last); a hang earlier decides nothing (it may be
        waiting for a thread the serial run has not started). An order the spec forbids is not run ("skipped"),
        unless the caller gave it (``given``: it runs, marked)."""
        if not given and not allowed(o):
            return "skipped"              # the spec forbids it: not run
        try:
            k, m, hg = once(o, serial=True)
        except ScheduleError as exc:
            k, m, hg = "hang", f"could not run: {exc}", None
        outcome = _ORDER_OUTCOME[k]
        if k == "hang" and hg and len(hg.get("threads") or []) == 1:
            hung_at[tuple(o)] = hg["threads"][0]
        if stuck is not None:
            # it fails when the stuck thread hangs with every thread before it finished, and none after it but
            # those the model's deadlock leaves blocked behind it without a step (``behind``): they have not
            # started in the serial run either, so nothing it could wait on is still to run
            o = list(o)
            after = set(o[o.index(stuck) + 1:]) if stuck in o else set(o)
            outcome = ("holds" if k == "ok" else
                       "fails" if k == "hang" and hg and hg.get("threads") == [stuck] and after <= set(behind)
                       else "did not complete")
        return record(o, outcome, m)

    def ran(o) -> bool:
        return any(x["order"] == list(o) for x in serial_orders)

    def allowed(o) -> bool:
        """False when the spec forbids the serial order (``_SpecOrders``): it is recorded in ``serial_skipped``
        and never run, since its failure would be one no behaviour of the model has."""
        if oracle is None:
            return True
        ok, why = oracle.check(o)
        if ok is False and not any(x["order"] == list(o) for x in serial_skipped):
            serial_skipped.append({"order": list(o), "why": why})
        return ok is not False

    def record(o, outcome: str, m) -> str:
        """Record a serial order that ran. One the spec could not be asked about is marked, and its failure is
        not counted as the property failing."""
        rec = {"order": list(o), "outcome": outcome, "message": m}
        free = [x for x in last_started if not x["scheduled"]]
        if free:
            # a thread the code started ran free alongside the calls: not a run of whole calls
            rec["ran_free"] = [_started_words(x) for x in free]
        if oracle is not None:
            ok, why = oracle.check(o)
            if ok is None:
                rec["spec"] = f"{UNCHECKED}: {why}"
                if outcome == "fails":
                    rec["outcome"] = UNCHECKED_FAILS
            elif ok is False:
                rec["spec"] = f"{SPEC_FORBIDS}: {why}"       # a given control order the spec forbids
                if outcome == "fails":
                    rec["outcome"] = f"fails ({SPEC_FORBIDS})"
        serial_orders.append(rec)
        return rec["outcome"]

    def tries(cands):
        """The serial orders of ``cands`` not yet run, stopping when the first two that ran show that no
        serial order can complete (``_blocked_on``). After a first order that hung, the next one tried runs
        the hung thread last, which tells apart the thread it waits on."""
        nonlocal blocked
        pending = [list(c) for c in cands]
        while pending:
            if not deadlock and blocked is None and (blocked := _blocked_on(serial_orders, hung_at)):
                notes.append(f"serial orders cannot complete: callers wait on {blocked[0]} ({blocked[1]}); "
                             "no further serial order was tried")
            if blocked is not None:
                return
            nxt = pending[0]
            if not deadlock and len(serial_orders) == 1 and tuple(serial_orders[0]["order"]) in hung_at:
                o1 = serial_orders[0]["order"]
                pref = [t for t in o1 if t != hung_at[tuple(o1)]] + [hung_at[tuple(o1)]]
                nxt = pref if pref in pending else nxt
            pending.remove(nxt)
            if not ran(nxt) and allowed(nxt):
                yield nxt

    serial_orders, passing_order, inconclusive = [], None, None
    serial_skipped: list[dict] = []
    # a loop replay's serial orders are the orders of whole tasks the spec can run
    oracle = (_SpecOrders(spec, cfg, run, pc_var, deployment, library, root)
              if mode == "loop" and spec is not None and cfg is not None else None)
    hung_at: dict[tuple, str] = {}       # serial order -> the one thread that hung in it
    blocked: tuple[str, str] | None = None   # (the thread callers wait on, why): no serial order completes
    control_result, every_run_failed, orders_decide, deterministic, stuck = None, False, False, False, None
    schedule_all_fail = False   # every whole-call order fails, yet two threads are needed
    behind: list[str] = []          # threads blocked only behind the stuck one: no step in the counterexample
    why_not = ""
    kind = "ok"
    try:
        for _ in range(runs):
            k, msg, hg = once(schedule, counted=True)
            if msg and (k == "hang" if deadlock else True):
                failures.append(msg)
            if deadlock:
                hangs.append(hg if k == "hang" else None)
        every_run_failed = len(failures) == runs
        if deadlock and every_run_failed:
            stuck, why_not, behind = _self_deadlocked(hangs, run, schedule, pc_var, full)
            if stuck is not None:
                notes.append(f"one thread blocks: {stuck} blocks at {hangs[0]['where'].get(stuck)!r}, where the model's "
                             "deadlock leaves it, while every other thread finishes"
                             + (f" or, like {', '.join(behind)}, blocks behind it without taking a step of the "
                                "counterexample (the model's deadlock leaves it where it started)" if behind else ""))
        if deadlock and order is not None:
            # a given serial order as a deadlock's control: it holds only if it completes on the real code; one
            # that does not complete decides nothing (a thread may wait on one not yet started), even for a
            # self-deadlock: the model may have a completing behaviour that interleaves (a lost wake-up's)
            kind = "ok" if serial_run(order, given=True) == "holds" else "hang"
            control_result = None if kind == "ok" else (serial_orders[-1]["message"] or "did not complete")
        elif deadlock and control is None:
            # no completing schedule: only a self-deadlock is decided, by the serial orders alone
            if not every_run_failed:
                raise _Undecided(f"only {len(failures)} of {runs} counterexample-order runs hung")
            if stuck is None:
                raise _Undecided(f"{completion.reason if completion else 'no control'}; and the replay does not "
                                 f"show a self-deadlock: {why_not}")
            kind, control_result = "hang", "no completing schedule, and no serial order held"
            for o in _stuck_orders(threads, stuck, behind):
                if serial_run(o, stuck) == "holds":
                    break
            orders_decide = True
        elif explicit:
            kind, control_result, _ = once(control)
        else:
            if default_order and not allowed(order):
                # the sorted order is one the spec forbids: the control is the first serial order it allows
                order = next((o for o in _other_orders(order) if allowed(o)), None)
                if order is None:
                    raise _Undecided(
                        f"no serial order of whole tasks is a behaviour of the spec ({len(serial_skipped)} checked "
                        "with TLC; serial_skipped says why), so there is no serial control: give a control schedule "
                        "([task, step] pairs) that the model completes")
                control_ran = f"serial, the first order the spec allows: {', '.join(order)}"
            kind, control_result, hg0 = once(order, serial=True)
            if kind == "hang" and hg0 and len(hg0.get("threads") or []) == 1:
                hung_at[tuple(order)] = hg0["threads"][0]
            record(order, _ORDER_OUTCOME[kind], control_result)
        if deadlock and explicit and kind != "ok" and stuck is not None and every_run_failed:
            # the completing schedule did not complete (a harness cannot tell the model's branches apart):
            # a self-deadlock is still decided by the serial orders
            for o in _stuck_orders(threads, stuck, behind):
                if serial_run(o, stuck) == "holds":
                    break
            orders_decide = True
        # every replay failed and so did the control (or it did not complete): one control is not enough.
        # The serial orders decide — after a serial control, the others (the order chosen may itself be
        # the failing order); after a control schedule, every one. Not for a deadlock: there a serial
        # order that hangs is the property's failure, not a control that cannot complete.
        if not deadlock:
            orders_decide = kind != "ok" and every_run_failed
            if orders_decide:
                if explicit:
                    if serial_run(threads) != "holds" and len(threads) > 1:
                        for other in tries(_other_orders(threads)):
                            serial_run(other)
                            if serial_orders[-1]["outcome"] == "holds":
                                break
                elif len(threads) > 1:
                    for other in tries(_other_orders(order)):
                        serial_run(other)
                        if serial_orders[-1]["outcome"] == "holds":
                            break
        if not deadlock and blocked is None and (blocked := _blocked_on(serial_orders, hung_at)):
            notes.append(f"serial orders cannot complete: callers wait on {blocked[0]} ({blocked[1]})")
        held = [o for o in serial_orders if o["outcome"] == "holds"]
        hung = [o for o in serial_orders if o["outcome"] == "did not complete"]
        failed = [o for o in serial_orders if o["outcome"] == "fails"]
        if kind == "ok":
            pass                      # the control held
        elif held and orders_decide:
            # the control held in a serial order; when some serial order also fails, the failure
            # depends on the order of the threads (a schedule-dependent race)
            passing_order = held[0]["order"]
            if deadlock and not explicit:
                control_ran = f"serial, order {', '.join(passing_order)}: held (the model has no completing schedule)"
            else:
                control_ran = (f"serial, order {', '.join(passing_order)}: held (the {control_ran} "
                               f"{'failed' if kind == 'fail' else 'did not complete'}: {control_result})")
            control_result = None
        elif stuck is not None and orders_decide and failed:
            # a self-deadlock that hangs in every serial order that can run: no order of the threads,
            # and no interleaving, is needed
            deterministic = True
            control_result = f"{stuck} hangs in serial order {', '.join(failed[0]['order'])}"
        elif hung and not held:
            inconclusive = (f"{INCONCLUSIVE}: serial order {', '.join(hung[0]['order'])} did not complete "
                            f"({hung[0]['message']})" + ("; every serial order that completed fails"
                                                         if len(hung) < len(serial_orders) else "")
                            + (f"; the control schedule ({control_ran}) "
                               f"{'fails' if kind == 'fail' else 'did not complete either'}: {control_result}"
                               if explicit else "")
                            + (f"; serial orders cannot complete: callers wait on {blocked[0]} (further serial "
                               "orders not tried)" if blocked else ""))
        elif kind == "hang" and not deadlock and not orders_decide:
            inconclusive = f"{INCONCLUSIVE}: the control schedule ({control_ran}) did not complete: {control_result}"
        if not deadlock and control_result is not None and orders_decide and inconclusive is None and serial_orders \
                and all(o["outcome"] == "fails" for o in serial_orders):
            if len(threads) == 1 or mode == "loop":
                # one thread; or tasks of one event loop, whose every-order-fails stays deterministic
                # (the every-order-fails race rule below is for threads only)
                deterministic = True
            else:
                # every whole-call order fails, yet two threads take part: a race, not a deterministic defect
                # (the lost stop fails in every serial order and is still a race)
                schedule_all_fail = True
        if error is None and every_run_failed and control_result is None and not deterministic:
            # reproduced: does some serial order of whole calls fail too? Then no thread switch inside a call
            # is needed (a schedule-dependent race); otherwise only the interleaving fails (a race needing a switch)
            # (a serial order in which a thread the code started ran free is not one of whole calls)
            if not any(not o.get("ran_free") for o in failed):
                for o in tries(_orders_to_explore(threads, stuck, deadlock, behind)):
                    if serial_run(o, stuck if deadlock else None) == "fails" and not serial_orders[-1].get("ran_free"):
                        break
                if not deadlock and blocked is None and len(serial_orders) >= 2 \
                        and (blocked := _blocked_on(serial_orders, hung_at)):
                    notes.append(f"serial orders cannot complete: callers wait on {blocked[0]} ({blocked[1]})")
    except _Undecided as exc:
        error, control_result = str(exc), str(exc)
    except _HarnessError as exc:
        error, control_result = str(exc), None
    except ScheduleError as exc:
        error, control_result = f"the schedule could not be followed on the real code: {exc}", None
    for x in seen_started.values():
        notes.append(f"code-started {x['kind']}: " + _started_words(x) + (
            ": adopted and scheduled" if x["scheduled"] else
            f": {x['note']}" if x.get("note") else
            f": not named by the schedule, so it ran free; {FREE_HINT}"))
    for out in seen_output:
        notes.append(f"the code printed or logged during the replay: {out}")
    if serial_skipped:
        notes.append(f"{len(serial_skipped)} serial order(s) of whole tasks not run: the spec forbids them "
                     f"({'; '.join(', '.join(x['order']) for x in serial_skipped)}): {serial_skipped[0]['why']}")
    unchecked = [o for o in serial_orders if str(o.get("spec", "")).startswith(UNCHECKED)]
    if unchecked:
        notes.append(f"{len(unchecked)} serial order(s) {UNCHECKED} ({unchecked[0]['spec'][len(UNCHECKED) + 2:]}); "
                     "a failure in one is not counted as the property failing")
    reproduced = error is None and every_run_failed and (control_result is None or schedule_all_fail) \
        and not deterministic
    # a serial order in which a thread the code started ran free is not a run of whole calls: its failure does
    # not show a schedule-dependent race. It still counts towards every serial order failing, which then says so
    free_failed = [o for o in serial_orders if o["outcome"] == "fails" and o.get("ran_free")]
    failed = [o for o in serial_orders if o["outcome"] == "fails" and not o.get("ran_free")]
    skipped_words = (f" ({len(serial_skipped)} serial order(s) the spec forbids were not run)"
                     if serial_skipped else "")
    if error is None and inconclusive is not None:
        error = (f"{inconclusive}; a control that cannot complete decides nothing, so this is neither a race "
                 "nor a deterministic defect. Give a control that completes (a serial order or a schedule)")
    elif error is None and deterministic and stuck is not None:
        n = len(serial_orders)
        error = (f"{DETERMINISTIC} — a self-deadlock: {stuck} hangs where the model says, after every other thread "
                 f"finished{' (but ' + ', '.join(behind) + ', blocked behind it, not started)' if behind else ''}, "
                 f"in every serial order that can run ({len(failed)} of {n} run; "
                 f"{n - len(failed)} could not run to that point); the failure does not depend on the interleaving, "
                 "and no control schedule is needed")
    elif error is None and control_result is not None and deterministic:
        n = len(serial_orders)
        if explicit:
            every = f"; so does every serial order ({n} order{'s' if n > 1 else ''} run)"
        else:
            every = f", and so does every other serial order ({n} orders run)" if n > 1 else ""
        error = (f"{DETERMINISTIC} — the control also fails ({control_ran}): {control_result}{every}"
                 f"{skipped_words}; the failure does not depend on the interleaving")
    elif error is None and control_result is not None and not schedule_all_fail:
        bad = [o for o in serial_orders if o["outcome"] in (UNCHECKED_FAILS, f"fails ({SPEC_FORBIDS})")]
        if bad and every_run_failed:
            why = (f"serial order(s) {'; '.join(', '.join(o['order']) for o in bad)} failed, but "
                   f"{'were not checked against the spec' if any(o['outcome'] == UNCHECKED_FAILS for o in bad) else 'the spec forbids them'}"
                   f" ({bad[0]['spec']}), so their failure is not counted: this shows neither a deterministic "
                   "defect nor an order-dependent one")
        elif not every_run_failed:
            why = (f"only {len(failures)} of {runs} counterexample-order runs failed, so the failure is shown "
                   "neither to need this interleaving nor to need none")
        else:
            why = ("a deadlock's control must complete, and no serial order decides a deadlock in which more than "
                   "one thread blocks, so this shows neither a race nor a deterministic defect")
        error = f"the control also fails ({control_ran}): {control_result}; {why}"
    sched_kind = None        # a schedule-dependent race: "order" (one order fails while
                           # another schedule holds) or "all" (every whole-call order fails); None otherwise
    if deterministic:
        rkind, label, failing_order = KIND_DETERMINISTIC, DETERMINISTIC, None
        if free_failed:
            caveat = (f"; in {len(free_failed)} of the {len(serial_orders)} serial order(s) a thread the code started "
                      f"ran free alongside the calls ({free_failed[0]['ran_free'][0]}): a failure between a call and a "
                      f"thread it starts may still need their interleaving; to decide, {FREE_HINT}")
            label += caveat
            error = (error or "") + caveat
    elif schedule_all_fail:
        rkind, label, failing_order = KIND_RACE, every_order_fails_label(
            threads, len(serial_orders), control_ran, control_result), None
        sched_kind = "all"
        if free_failed:
            label += (f"; in {len(free_failed)} of the {len(serial_orders)} serial order(s) a thread the code "
                      f"started ran free alongside the calls ({free_failed[0]['ran_free'][0]}): a failure between a "
                      f"call and a thread it starts may still need their interleaving; to decide, {FREE_HINT}")
    elif reproduced and failed:
        failing_order = failed[0]["order"]
        if passing_order is None:
            passing_order = next((o["order"] for o in serial_orders if o["outcome"] == "holds"), None)
        rkind, label = KIND_RACE, scheduling_label(failing_order, passing_order, control_ran)
        sched_kind = "order"
    elif reproduced:
        rkind, label, failing_order = KIND_RACE, RACE_LABEL, None
        undecided = [o for o in serial_orders if o["outcome"] == "did not complete"]
        if undecided and explicit and control_source == "given" and len(undecided) == len(serial_orders):
            # the race rests on the agent's control alone: say so
            label = (f"{RACE_GIVEN_CONTROL}: the given control schedule held and only the counterexample's "
                     f"interleaving fails; no serial order of whole calls completed ({len(undecided)} tried), so "
                     "the serial side shows nothing")
        elif undecided:
            label += f"; {len(undecided)} serial order(s) did not complete and decide nothing"
        if undecided and blocked:
            label += f"; serial orders cannot complete: callers wait on {blocked[0]}"
        elif deadlock and stuck is None:
            label = (f"race: the deadlock is not one thread's alone ({why_not}), so no serial order of whole calls "
                     "reproduces it; a thread switch inside a call is needed")
        if free_failed:
            label += (f"; {len(free_failed)} serial order(s) ({'; '.join(', '.join(o['order']) for o in free_failed)}) "
                      f"failed, but a thread the code started ran free alongside the calls, so they are not runs of "
                      f"whole calls and do not make this a schedule-dependent race; to decide, {FREE_HINT}")
    else:
        rkind = label = failing_order = None
    kind_reason, order_dep = None, rkind == KIND_ORDERING or sched_kind == "order"
    if mode == "loop" and callbacks and rkind in (KIND_RACE, KIND_ORDERING):
        # callbacks of one project event loop, replayed on one thread: the order of whole
        # callbacks, never a race, and no GIL question
        label = callback_ordering_label(loop_name, failing_order)
        if rkind == KIND_RACE:
            passing_order = next((o["order"] for o in serial_orders if o["outcome"] == "holds"), None)
        rkind = KIND_ORDERING
        kind_reason = (f"{CALLBACK_KIND_REASON} (@loop {loop_name}): the replay called them one at a time on one thread "
                       "in the counterexample's order" + (f", and whole workers in order {', '.join(failing_order)} "
                                                          "fail" if failing_order else
                                                          ", and every serial order of whole workers that ran holds"))
    elif mode == "loop" and rkind in (KIND_RACE, KIND_ORDERING):
        # tasks of one event loop: an interleaving at awaits is the loop's order of ready tasks, not
        # a thread switch the runtime chooses: confirm's one-loop kind, never a race, and no GIL question
        held_serial = any(o["outcome"] == "holds" for o in serial_orders)
        label = loop_ordering_label(loop_name, failing_order, held_serial)
        if rkind == KIND_RACE:
            passing_order = next((o["order"] for o in serial_orders if o["outcome"] == "holds"), None)
        rkind = KIND_ORDERING
        kind_reason = (f"{LOOP_KIND_REASON} (@loop {loop_name}): the replay ran them as tasks of one event loop in one "
                       "OS thread" + (f", and whole tasks in order {', '.join(failing_order)} fail" if failing_order
                                      else ", and every serial order of whole tasks that ran holds" if held_serial
                                      else ", and the control schedule completes"))
    elif emulated and rkind == KIND_RACE and sched_kind is None:
        # the spec says these threads are tasks of one loop, and the harness ran them as OS threads: the switch
        # the replay forced may be one the loop never makes. A schedule-dependent
        # race forces no switch inside a call, so the serial orders stand as loop behaviours.
        rkind = KIND_UNDETERMINED
        kind_reason = (f"the spec declares threads {', '.join(emulated[1])} tasks of one event loop (@loop "
                       f"{emulated[0]}), but the harness runs them as OS threads: a thread switch the replay forced "
                       "inside a call may be one the loop never makes, and a race needs an OS-thread switch. Write a "
                       "loop harness (LOOP = True, async workers) to replay them as tasks of one event loop")
        label = f"undetermined: {kind_reason}"
    if mode == "loop" and rkind in (KIND_ORDERING, KIND_DETERMINISTIC):
        gil = {"pauses": [], "gil_reachable": NOT_APPLICABLE, "note": CALLBACK_GIL_NOTE if callbacks else LOOP_GIL_NOTE}
    elif rkind == KIND_UNDETERMINED:
        gil = {"pauses": [], "gil_reachable": None,
               "note": "not analysed: the threads are declared tasks of one event loop and were replayed as OS "
                       "threads (a thread-emulated loop)"}
    elif rkind == KIND_RACE and sched_kind is not None:
        # a schedule-dependent race: whole-call orders, which any runtime can produce, so GIL
        # CPython reaches it; no thread switch inside a call is involved, and no pause is analysed
        gil = {"pauses": [], "gil_reachable": True,
               "note": "GIL reachable: " + (
                   f"serial order {', '.join(failing_order)} fails with no thread switch inside a call; "
                   "whole calls in that order, which any runtime can produce" if sched_kind == "order" else
                   "every serial order of whole calls fails; whole-call orders, which any runtime can produce")}
    elif rkind == KIND_DETERMINISTIC:
        gil = {"pauses": [], "gil_reachable": NOT_APPLICABLE,
               "note": "n/a: the failure needs no interleaving, so no thread switch is involved"}
    elif reproduced and not isolate:
        gil = _gil_replay(h, schedule, threads, copies, timeout, deadlock, grace, switch_model)
    elif reproduced:
        try:
            r = _in_child({**job, "mode": "gil", "plan": schedule, "switch_model": switch_model}, hard)
        except ScheduleError as exc:          # raised in the child before the recorded replay ran
            r = {"kind": "hang", "msg": f"could not run: {exc}"}
        if r.get("child_output"):
            seen_output.setdefault(r["child_output"])
        gil = r.get("gil") or {"pauses": [], "gil_reachable": None,
                               "note": f"the recorded replay did not finish ({str(r.get('msg'))[:300]}); not analysed"}
    else:
        gil = {}
    if rkind == KIND_RACE and sched_kind is None:
        _gate_gil_on_need(gil, run, full, schedule, points, pc_var=pc_var, step_of=step_of, spec=spec, cfg=cfg,
                          deployment=deployment, library=library, root=root)
    return Reproduction(rid, subject, run.violated or run.outcome, schedule, copies, runs, failures,
                        control_result, reproduced, error, control_ran=control_ran, deterministic=deterministic,
                        gil=gil, gil_reachable=gil.get("gil_reachable"),
                        gil_trace_reachable=gil.get("trace_gil_reachable", gil.get("gil_reachable")),
                        order_dependent=order_dep,
                        passing_order=passing_order if (rkind == KIND_ORDERING or order_dep) else None,
                        serial_orders=serial_orders,
                        control_inconclusive=inconclusive, hard_timeout=hard if isolate else None,
                        threads_left=sorted(left), kind=rkind, failing_order=failing_order, label=label, notes=notes,
                        harness=str(harness), serial_hard_timeout=serial_hard if isolate else None,
                        serial_blocked_on=blocked[0] if blocked else None, mode=mode, loop=loop_name,
                        kind_reason=kind_reason, serial_skipped=serial_skipped)


class _Undecided(Exception):
    """A deadlock with no completing schedule that the replays do not show to be a self-deadlock."""


# ---------------------------------------------------------------- serial orders the spec can run

SPEC_FORBIDS = "not a behaviour of the spec"
UNCHECKED = "not checked against the spec"
UNCHECKED_FAILS = f"fails ({UNCHECKED})"
# what to do about a thread the code started that ran free
FREE_HINT = "name it in the harness's ADOPT (spec thread -> the target's qualified name) to have the replay schedule it"


def _started_words(x: dict) -> str:
    return f"{x['name']} ({x['target']}, started by {x['starter']} at {x['where']})"
ORDER_TIMEOUT = 60.0        # seconds: one TLC run asking whether a serial order of whole tasks is a behaviour


def _thread_literal(run: TLCRun, pc_var: str, name: str) -> str | None:
    """The TLA+ value a thread name stands for in the trace's ``pc_var`` (``dxshim.scheduler.pc_map`` drops the
    quotes): an integer for a tuple (``<<"a", "b">>``: threads 1..N) or a bare numeral key, a string for a record
    field or a quoted key; None for a model value (an unquoted name), which cannot be written in the module."""
    raw = (run.trace[0].values.get(pc_var, "") if run.trace else "").strip()
    if raw.startswith("<<"):
        return name if name.isdigit() else None
    if raw.startswith("["):
        return '"' + name + '"'
    if re.search(r'"' + re.escape(name) + r'"\s*:>', raw):
        return '"' + name + '"'
    if name.isdigit() and re.search(r"(?<![\w\"])" + re.escape(name) + r"\s*:>", raw):
        return name
    return None


class _SpecOrders:
    """Whether a serial order of whole tasks is a behaviour of the spec: TLC runs the
    spec with the order's tasks moving in turn, each task's turn running until it can no longer move (it finished,
    or it waits on another) before the next task's first step, and only the order's tasks moving; steps that move no
    task (a saturation step) may happen anywhere. The order is a behaviour when TLC reaches the last task's first
    step. ``check`` returns (True | False | None, why): None when it cannot be decided (no spec, thread ids that are
    model values, a spec not of the form Init /\\ [][Next]_vars, TLC unavailable or ending otherwise). Cached."""

    def __init__(self, spec, cfg, run: TLCRun, pc_var: str, deployment=None, library=None, root=None):
        self.spec, self.cfg, self.run, self.pc_var = Path(spec), Path(cfg), run, pc_var
        self.deployment, self.library, self.root = deployment, library, root
        self._cache: dict[tuple, tuple[bool | None, str]] = {}
        self._parts: tuple | str | None = None

    def _prepared(self):
        if self._parts is None:
            from .confirm import _spec_parts
            from .tla.cfg import load_cfg
            from .tla.text import load_module, read_module
            try:
                text, conf = self.spec.read_text(), load_cfg(self.cfg)
                if self.deployment is not None:
                    from .compose.interfaces import apply_profile
                    text, conf, _ = apply_profile(text, conf, self.deployment)
                mod = read_module(text) if self.deployment is not None else load_module(self.spec)
            except (OSError, ValueError) as exc:
                self._parts = f"the spec could not be read ({exc})"
                return self._parts
            parts = _spec_parts(mod, conf, "invariant")
            ends = [m.start() for m in re.finditer(r"^={4,}\s*$", text, flags=re.M)]
            if isinstance(parts, str):
                self._parts = parts
            elif not ends:
                self._parts = "the module has no closing ==== line"
            else:
                self._parts = (text, conf, parts, ends[-1])
        return self._parts

    def check(self, order) -> tuple[bool | None, str]:
        key = tuple(order)
        if key not in self._cache:
            try:
                self._cache[key] = self._check(list(order))
            except Exception as exc:  # noqa: BLE001 — never a verdict: the order stays unchecked
                self._cache[key] = (None, f"the check could not run ({type(exc).__name__}: {exc})")
        return self._cache[key]

    def _check(self, order: list[str]) -> tuple[bool | None, str]:
        prep = self._prepared()
        if isinstance(prep, str):
            return None, prep
        text, conf, (init, nxt, sub), end = prep
        lits = [_thread_literal(self.run, self.pc_var, t) for t in order]
        if any(x is None for x in lits):
            return None, (f"the thread ids ({', '.join(order)}) cannot be written as TLA+ values (model values, or "
                          f"not keys of {self.pc_var} in the trace)")
        pv, n = self.pc_var, len(order)
        succ = "<<" + ", ".join(str(i + 2) for i in range(n)) + ">>"
        defs = (f"\n\\* added by deixon reproduce: is {', '.join(order)} a serial order of whole "
                "tasks of this spec?\n"
                "VARIABLE dxe_k__, dxe_mv__\n"
                f"DxeOrd__ == <<{', '.join(lits)}>>\n"
                f"DxeSucc__ == {succ}\n"
                f"DxeOnly__(dxe_v) == \\A dxe_u \\in DOMAIN {pv} : dxe_u # dxe_v => {pv}'[dxe_u] = {pv}[dxe_u]\n"
                f"DxeMoves__(dxe_v) == {pv}'[dxe_v] # {pv}[dxe_v] /\\ DxeOnly__(dxe_v)\n"
                f"DxeCan__(dxe_v) == ENABLED (({nxt}) /\\ {pv}'[dxe_v] # {pv}[dxe_v])\n"
                f"DxeInit__ == ({init}) /\\ dxe_k__ = 1 /\\ dxe_mv__ = FALSE\n"
                f"DxeNext__ == ({nxt}) /\\\n"
                f"    \\/ (\\A dxe_u \\in DOMAIN {pv} : {pv}'[dxe_u] = {pv}[dxe_u]) /\\ UNCHANGED <<dxe_k__, dxe_mv__>>\n"
                f"    \\/ DxeMoves__(DxeOrd__[dxe_k__]) /\\ dxe_mv__' = TRUE /\\ UNCHANGED dxe_k__\n"
                f"    \\/ /\\ dxe_k__ # {n} /\\ dxe_mv__ /\\ ~DxeCan__(DxeOrd__[dxe_k__])\n"
                f"       /\\ DxeMoves__(DxeOrd__[DxeSucc__[dxe_k__]])\n"
                f"       /\\ dxe_k__' = DxeSucc__[dxe_k__] /\\ dxe_mv__' = TRUE\n"
                f"DxeSpec__ == DxeInit__ /\\ [][DxeNext__]_<<{sub}, dxe_k__, dxe_mv__>>\n"
                f"DxeNotRun__ == ~(dxe_k__ = {n} /\\ dxe_mv__)\n")
        import shutil
        import tempfile
        from .checker.tlc import run_tlc
        from .tla.cfg import TlcConfig
        out = TlcConfig(**{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                           for k, v in conf.__dict__.items()})
        out.specification, out.init, out.next = "DxeSpec__", None, None
        out.invariants, out.properties, out.check_deadlock, out.symmetry = ["DxeNotRun__"], [], False, None
        library = self.library
        if library is None:
            import types
            from .compose.interfaces import library as _lib
            library = _lib(types.SimpleNamespace(root=Path(self.root or self.spec.parent)), None)
        with tempfile.TemporaryDirectory(prefix="dxe-order-") as d:
            dp = Path(d)
            for f in self.spec.parent.glob("*.tla"):
                if f.name != self.spec.name:
                    shutil.copyfile(f, dp / f.name)
            (dp / self.spec.name).write_text(text[:end] + defs + text[end:])
            (dp / self.cfg.name).write_text(out.render())
            r = run_tlc(dp / self.spec.name, dp / self.cfg.name, timeout=ORDER_TIMEOUT, deadlock=False,
                        library=library)
        what = f"the tasks whole in order {', '.join(order)}"
        if r.outcome == "invariant" and r.violated == "DxeNotRun__":
            return True, f"TLC finds a behaviour of {self.spec.name} that runs {what}"
        if r.outcome == "clean":
            return False, (f"TLC finds no behaviour of {self.spec.name} that runs {what}: the spec's guards forbid "
                           "it (a task cannot take its first step after the tasks before it ran whole)")
        return None, (f"TLC's check of {what} ended {r.outcome}" + (f" ({r.violated})" if r.violated else "")
                      + (f": {r.message[:200]}" if r.message else ""))


class _HarnessError(Exception):
    """A worker exception in a control or serial run that the check did not examine (module docstring, "A harness error")."""


def _failed_loop(mode: str, spec, cfg, full) -> str | None:
    """The loop a loop harness that failed before any replay would have run on: the spec's one ``@loop`` covering
    the counterexample's threads, else ``"harness"``; None for a thread harness."""
    if mode != "loop":
        return None
    from .loopdecl import loop_declarations
    threads = {t for t, _ in full}
    decl, _ = loop_declarations(spec, cfg, threads)
    on = {decl.get(t) for t in threads}
    return next(iter(on)) if len(on) == 1 and None not in on else "harness"


META_TIMEOUT = 60.0     # seconds: the child process that imports the harness to read its points and mode


def _harness_meta_record(path: Path, root: Path, keep: bool = False) -> dict:
    """Import the harness and read what the replay needs before it runs: ``{"points": {(file, line): step or
    (steps...)}, "mode"}``; ``{"import_error"}`` when the import fails (``_import_failure``); ``{"points_error",
    "mode"}`` when ``points()`` raises. ``keep``: also the module itself (``"module"``), for an in-process replay."""
    try:
        h = _load_harness(path, root)
    except Exception as exc:  # noqa: BLE001 — the harness's own error, recorded rather than raised
        return {"import_error": _import_failure(exc)}
    mode = harness_mode(h, path)
    out: dict = {"mode": mode, **({"module": h} if keep else {})}
    import inspect
    asynced = [f for f in ("setup", "check") if inspect.iscoroutinefunction(getattr(h, f, None))]
    if asynced and mode != "loop":
        # only a loop harness has a running loop to await them on
        return {**out, "points_error": f"{HARNESS_FAILED}: {' and '.join(asynced)} {'is' if len(asynced) == 1 else 'are'} "
                                       "`async def`, which only a loop harness (LOOP = True, or async workers) may "
                                       "have: a thread harness calls them with no event loop to await them on"}
    try:
        adopt = harness_adopt(h)
    except ValueError as exc:
        return {**out, "points_error": f"{HARNESS_FAILED}: {exc}"}
    if adopt:
        if mode != "threads":
            return {**out, "points_error": f"{HARNESS_FAILED}: ADOPT names threads the code starts, which only a thread "
                                           "harness replays (the scheduler adopts OS threads; a loop harness has none)"}
        out["adopt"] = adopt
    try:
        pts = h.points()
    except Exception as exc:  # noqa: BLE001
        return {**out, "points_error": f"harness points() failed: {type(exc).__name__}: {exc}"}
    out["points"] = {(str(f), int(n)): (tuple(v) if isinstance(v, (tuple, list, set, frozenset)) else v)
                     for (f, n), v in (pts or {}).items()}
    return out


def _harness_meta(path: Path, root: Path, isolate: bool, limit: float | None = None) -> dict:
    """``_harness_meta_record``, read in a child process when ``isolate``: the calling process (the
    MCP server) never imports the harness, so a harness that patches a module at import time (a stand-in such as
    ``asyncio.coroutine = types.coroutine``) changes only the child's. Not isolated, the harness is imported here and
    returned as ``"module"``, as before."""
    if not isolate:
        return _harness_meta_record(path, root, keep=True)
    limit = max(META_TIMEOUT, limit or 0.0)      # an import is never cut short by a replay's own short limit
    r = _in_child({"mode": "meta", "harness": str(path), "root": str(root)}, limit)
    if "meta" not in r:
        return {"import_error": f"{HARNESS_FAILED}: the harness's import did not finish in its own process "
                                f"({str(r.get('msg'))[:2000]})"}
    m = r["meta"]
    if "points" in m:
        m["points"] = {(f, int(n)): (tuple(v) if isinstance(v, list) else v) for f, n, v in m["points"]}
    if r.get("child_output"):
        m["child_output"] = r["child_output"]
    return m


def _harness_failed(run: TLCRun, harness: Path, subject: str, full, copies: int, runs: int,
                    error: str, mode: str = "threads", loop: str | None = None) -> Reproduction:
    """A recorded reproduction whose harness could not be loaded (or name its points): nothing ran. ``mode`` is
    the harness's (from its source when the import failed: ``harness_source_mode``), never thread mode by
    default for a loop harness."""
    try:
        text = harness.read_text()
    except OSError:
        text = ""
    rid = hashlib.sha256(json.dumps([subject, run.violated or run.outcome, full, copies, text,
                                     "harness failed"]).encode()).hexdigest()[:12]
    return Reproduction(rid, subject, run.violated or run.outcome, list(full), copies, runs, [], None, False,
                        error, control_ran="none: the harness failed before any replay", harness=str(harness),
                        mode=mode, loop=loop)


def _self_deadlocked(hangs: list, run: TLCRun, schedule, pc_var: str, full=None
                     ) -> tuple[str | None, str, list[str]]:
    """The one thread every counted run left blocked, at the point the model's deadlock leaves it (its
    final pc label, or after its last scheduled step), while every other thread finished; or (None, why, []).

    Other threads may be left blocked too when they take no step of the counterexample (``full``, the trace's
    whole schedule): the model's deadlock leaves them where they started, blocked behind the one that blocks
    (a ``remove()`` waiting for the lock a hung ``complete()`` holds). They are returned third (without them,
    a dead writer's hang was labelled a race because two threads were left blocked)."""
    if not hangs or any(not h or not h.get("threads") for h in hangs):
        return None, "a run's hang was not seen by the scheduler (a hard timeout), so which thread blocked is unknown", []
    sets = {tuple(h["threads"]) for h in hangs}
    if len(sets) != 1:
        return None, f"the threads left blocked are {' / '.join(', '.join(s) for s in sorted(sets))}, not one thread", []
    blocked = list(next(iter(sets)))
    stepped = {th for th, _ in (full if full is not None else schedule)}
    moved = [t for t in blocked if t in stepped]
    if len(moved) != 1:
        return None, (f"the threads left blocked are {', '.join(blocked)}, not one thread"
                      + (f" ({', '.join(moved)} each take steps of the counterexample)" if len(moved) > 1 else "")), []
    t, behind = moved[0], sorted(x for x in blocked if x != moved[0])
    at = {h.get("where", {}).get(t) for h in hangs}
    label = _pcs(run.trace[-1].values, pc_var).get(t)
    mine = [s for th, s in schedule if th == t]
    expected = {x for x in ((label or "").lower(), mine[-1] if mine else None) if x}
    if len(at) != 1 or not ({str(a).lower() for a in at if a} & {e.lower() for e in expected}):
        return None, (f"{t} blocks after step {sorted(map(str, at))}, but the model's deadlock leaves it at "
                      f"{label!r} (after its step {mine[-1] if mine else None!r})"), []
    return t, "", behind


def _stuck_last_first(threads: list[str], stuck: str) -> list[list[str]]:
    """Serial orders for a self-deadlock of ``stuck``: every other thread first (sorted), then the rest."""
    first = [t for t in threads if t != stuck] + [stuck]
    return [first] + _other_orders(first)


def _stuck_orders(threads: list[str], stuck: str, behind: list[str] = ()) -> list[list[str]]:
    """Serial orders for a self-deadlock of ``stuck``. With threads blocked only behind it (``behind``), first the
    orders where only they follow it (they never start in the model's deadlock either), then the rest."""
    if not behind:
        return _stuck_last_first(threads, stuck)
    rest = [t for t in threads if t != stuck and t not in behind]
    first = [o + [stuck] + sorted(behind) for o in ([rest] + _other_orders(rest) if rest else [[]])]
    return first + [o for o in _stuck_last_first(threads, stuck) if o not in first]


def _orders_to_explore(threads: list[str], stuck: str | None, deadlock: bool, behind: list[str] = ()
                       ) -> list[list[str]]:
    """After a reproduction, the serial orders that may show a schedule-dependent race: for a deadlock, only the
    orders with the blocked thread last, or followed only by threads blocked behind it that take no step of the
    counterexample (a hang before the others ran decides nothing), and none when more than one thread blocked
    taking steps (a serial run cannot block two threads on each other); otherwise every order."""
    if deadlock:
        if stuck is None:
            return []
        return [o for o in _stuck_orders(threads, stuck, behind) if set(o[o.index(stuck) + 1:]) <= set(behind)]
    return [list(threads)] + _other_orders(list(threads))


_ORDER_OUTCOME = {"ok": "holds", "fail": "fails", "hang": "did not complete"}


def _model_next(trace, pc_var: str, step_of: dict[str, str] | None, stops) -> dict[str, str]:
    """Thread -> the step the counterexample leaves it about to take: its pc in the trace's last state. Only for a
    thread whose every step in the trace was taken from a pc equal to that step's name (a pc names a thread's next
    step, as PlusCal's does: checked on the trace itself, so a spec whose pc names the last step taken gives
    nothing), and only when that pc names a step the harness stops at (``stops``). Empty when the trace cannot be
    read one thread's step at a time."""
    from dxshim.scheduler import pc_map
    prev, ok = None, {}
    for state in trace:
        cur = pc_map(state.values.get(pc_var, ""))
        if prev is not None and state.action not in ("Init", "Stuttering"):
            step = (step_of or {}).get(state.action, state.action.lower())
            if len(state.args) == 1:
                t = state.args[0]
            else:
                moved = [x for x in cur if cur[x] != prev.get(x)]
                if len(moved) != 1:
                    return {}
                t = moved[0]
            ok[t] = ok.get(t, True) and prev.get(t) == step
        prev = cur
    return {t: prev[t] for t, good in ok.items() if good and prev and prev.get(t) in stops}


def _once(h, copies, threads, plan, serial, timeout, deadlock, grace, loop: bool = False, schedule=None,
          root=None, callbacks: bool = False, expect: dict | None = None) -> dict:
    """One run in this process: {kind, msg, hang}, kind 'ok' (msg None), 'fail', or 'hang' (``hang``: the
    threads that never finished, and the step each was last released from). ``loop``: the workers run as tasks
    of one event loop (``_once_loop``); a serial run then delivers the cancel steps of ``schedule`` (the
    counterexample's) to whole tasks. ``expect`` (``_model_next``): where the counterexample leaves each thread,
    checked when ``plan`` is the counterexample's ``schedule`` (``DeterministicScheduler.run``)."""
    if loop and callbacks:
        return _once_callbacks(h, copies, threads, plan, serial, timeout, deadlock, root=root)
    if loop:
        return _once_loop(h, copies, threads, plan, serial, timeout, deadlock, schedule, root=root)
    from dxshim.scheduler import Hang
    ctx = h.setup(copies)
    sched = _thread_scheduler(h, ctx, threads, timeout=timeout, grace=grace if deadlock else None)
    _RUNNING[:] = [sched] if serial else []
    try:
        steps = [tuple(p) for p in plan] if not serial else None
        on_path = expect if expect and schedule is not None and steps == [tuple(p) for p in schedule] else None
        results = sched.run_serial(plan) if serial else sched.run(steps, expect=on_path)
    except Hang as exc:
        return {"kind": "hang", "msg": f"hang: {', '.join(exc.threads)} never finished",
                "hang": {"threads": list(exc.threads), "where": dict(getattr(exc, "where", {}) or {})},
                "started": list(sched.started)}
    msg, unexamined = _outcome_examined(h, ctx, results, sched.errors, deadlock)
    return {"kind": "fail" if msg else "ok", "msg": msg, "hang": None, "unexamined": unexamined,
            "started": list(sched.started)}


def harness_adopt(h) -> dict[str, str]:
    """The harness's ``ADOPT``: spec thread name -> the thread the code starts that it names (the module
    docstring, "Threads the code starts"). Empty when the harness has none; ``ValueError`` when it is not a mapping of names to strings."""
    adopt = getattr(h, "ADOPT", None)
    if adopt is None:
        return {}
    if not isinstance(adopt, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in adopt.items()):
        raise ValueError("ADOPT must map spec thread names to strings (a target's module-qualified name, its plain "
                         f"qualified name, a dotted suffix of it, or a default name <starter>_<k>), got {adopt!r}")
    return dict(adopt)


def _thread_scheduler(h, ctx, threads, *, timeout, grace, record: bool = False):
    """The deterministic scheduler of a thread harness: its workers for the threads it does not adopt, and the
    threads the code starts that ``ADOPT`` names."""
    from dxshim.scheduler import DeterministicScheduler
    adopt = harness_adopt(h)
    own = [t for t in threads if t not in adopt]
    exempt = {str(Path(h.__file__).resolve()), h.__file__} if getattr(h, "__file__", None) else set()
    return DeterministicScheduler(h.workers(ctx, own), timeout=timeout, points=h.points(), grace=grace,
                                  record=record, raise_errors=False, adopt=adopt, exempt=exempt)


class _LoopCheck:
    """A loop harness seen by ``_outcome_examined``: its ``check`` runs on the scheduler's loop thread."""

    def __init__(self, h, sched):
        self._h, self._sched = h, sched

    def check(self, ctx, results):
        return self._sched.call(self._h.check, ctx, results)


def _once_loop(h, copies, threads, plan, serial, timeout, deadlock, schedule=None, root=None) -> dict:
    """``_once`` for a loop harness: ``setup``, ``workers`` and ``check`` run on one event loop
    (``dxshim.loopsched.LoopScheduler``), the workers as its tasks; ``CANCEL`` names the cancelling steps. A task
    that blocks the loop's thread is a hang whose message starts ``loop-blocked`` and names the task. ``root``: the
    code under test, where a task's suspension point is found."""
    from dxshim.loopsched import LoopBlocked, LoopScheduler
    from dxshim.scheduler import Hang
    sched = LoopScheduler(timeout=timeout, points=h.points(), cancels=getattr(h, "CANCEL", None),
                          code_root=root, harness=getattr(h, "__file__", None))
    _RUNNING[:] = [sched] if serial else []
    try:
        ctx = sched.call(h.setup, copies)
        sched.bind(sched.call(h.workers, ctx, threads))
        results = (sched.run_serial(list(plan), [tuple(p) for p in schedule or []]) if serial
                   else sched.run([tuple(p) for p in plan]))
    except LoopBlocked as exc:
        return {"kind": "hang", "msg": str(exc), "loop_blocked": {"task": exc.blocker, "call": exc.call},
                "hang": {"threads": list(exc.threads), "where": dict(exc.where)}}
    except Hang as exc:
        sched.close()
        return {"kind": "hang", "msg": f"hang: {', '.join(exc.threads)} never finished",
                "hang": {"threads": list(exc.threads), "where": dict(getattr(exc, "where", {}) or {})}}
    except BaseException:
        sched.close()
        raise
    try:
        msg, unexamined = _outcome_examined(_LoopCheck(h, sched), ctx, results, sched.errors, deadlock)
    finally:
        sched.close()
    return {"kind": "fail" if msg else "ok", "msg": msg, "hang": None, "unexamined": unexamined}


def _once_callbacks(h, copies, threads, plan, serial, timeout, deadlock, root=None) -> dict:
    """``_once`` for a project loop's callbacks: ``setup``, ``workers``, every callback and
    ``check`` run on one thread (``dxshim.loopsched.CallbackScheduler``), the callbacks in the plan's order (or each
    worker whole, in a serial order). A callback that does not return blocks the loop: a hang whose message starts
    ``loop-blocked``."""
    from dxshim.loopsched import CallbackScheduler, LoopBlocked
    sched = CallbackScheduler(timeout=timeout, points=h.points(), code_root=root, harness=getattr(h, "__file__", None))
    _RUNNING[:] = [sched] if serial else []
    try:
        ctx = sched.call(h.setup, copies)
        sched.bind(sched.call(h.workers, ctx, threads))
        results = sched.run_serial(list(plan)) if serial else sched.run([tuple(p) for p in plan])
    except LoopBlocked as exc:
        return {"kind": "hang", "msg": str(exc), "loop_blocked": {"task": exc.blocker, "call": exc.call},
                "hang": {"threads": list(exc.threads), "where": dict(exc.where)}}
    except BaseException:
        sched.close()
        raise
    try:
        msg, unexamined = _outcome_examined(_LoopCheck(h, sched), ctx, results, sched.errors, deadlock)
    finally:
        sched.close()
    return {"kind": "fail" if msg else "ok", "msg": msg, "hang": None, "unexamined": unexamined}


# ---------------------------------------------------------------- a replay in its own process

class ReplayError(RuntimeError):
    """The harness or the code under test raised outside a worker, in the replay's process."""


_PKG_PARENT = Path(__file__).resolve().parents[1]      # the directory holding deixon_engine
_CHILD = ("import sys; sys.path[:0] = sys.argv[1:3]; "
          "from deixon_engine.repro import child_main; child_main(sys.argv[3])")
_KILL_MARGIN = 5.0     # after the hard timeout: the child's own watchdog writes, then faulthandler, then kill
_STACKS_LIMIT = 8000
_CHILD_OUTPUT_LIMIT = 8000   # the replay child's prints and logs kept in the result


def _in_child(job: dict, hard: float) -> dict:
    """Run one replay (``job``) in a child process with a hard wall-clock limit, and return its result.

    The child writes its result to a file and leaves with ``os._exit``, so threads the code left
    behind (blocked non-daemon threads) never keep it alive. When the limit passes, the child's
    watchdog writes the run's outcome, ``hang (timeout Ns): <stacks of all threads>``, and exits; if
    even that cannot run, ``faulthandler`` dumps the stacks and the parent kills the child. Either way
    the result is written before the child is killed. Whatever the code prints or logs is kept in the
    result (``child_output``, the tail when it runs long), never mixed into this process's stdout; it is
    relayed to this process's stderr only on a terminal, so redirecting stderr into the JSON file cannot
    corrupt it."""
    import subprocess
    import tempfile
    from dxshim.scheduler import ScheduleError
    with tempfile.TemporaryDirectory(prefix="dxe-replay-") as tmp:
        d = Path(tmp)
        job = {**job, "hard_timeout": hard, "result": str(d / "result.json"), "stacks": str(d / "stacks.txt")}
        (d / "job.json").write_text(json.dumps(job))
        killed = False
        with (d / "output.txt").open("wb") as out:
            p = subprocess.Popen([sys.executable, "-c", _CHILD, str(_PKG_PARENT), str(SHIMS), str(d / "job.json")],
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=child_env())
            try:
                p.wait(hard + _KILL_MARGIN)
            except subprocess.TimeoutExpired:
                killed = True
                p.kill()
                p.wait()
        output = (d / "output.txt").read_text(errors="replace")
        result, stacks = d / "result.json", d / "stacks.txt"
        if result.exists():
            r = json.loads(result.read_text())
        else:
            dump = stacks.read_text(errors="replace").strip() if stacks.exists() else ""
            if not (killed or dump):
                raise ReplayError(f"the replay process exited with code {p.returncode} and no result"
                                  + (f"; its output ends: {output[-2000:]}" if output else ""))
            if len(dump) > _STACKS_LIMIT:
                dump = dump[:_STACKS_LIMIT] + f"\n... ({len(dump) - _STACKS_LIMIT} more characters)"
            r = {"kind": "hang", "msg": f"hang (timeout {hard:g}s): "
                 + (dump or "no stacks: the replay process did not respond and was killed")}
    if output:
        if len(output) > _CHILD_OUTPUT_LIMIT:
            output = (f"... ({len(output) - _CHILD_OUTPUT_LIMIT} earlier characters omitted)\n"
                      + output[-_CHILD_OUTPUT_LIMIT:])
        r["child_output"] = output
        if getattr(sys.stderr, "isatty", lambda: False)():
            sys.stderr.write(output)
    if "schedule_error" in r:
        raise ScheduleError(r["schedule_error"])
    if "raised" in r:
        hint = r.get("removed_api")
        raise ReplayError(f"{r['raised']}: {r['message']}\n(raised in the replay process)"
                          + (f"\n{hint}" if hint else "") + f"\n{r['traceback']}")
    return r


_RUNNING: list = []      # the serial run in progress in this process, for the watchdog (``_serial_hang``)


def _serial_hang() -> dict | None:
    """When a serial run reaches the hard timeout, the threads it started and that never finished (in a serial
    run, the one whose call was running), and the step each was last released from: what the scheduler's own
    ``Hang`` would have said. None when no serial run is in progress."""
    if not _RUNNING:
        return None
    sched = _RUNNING[0]
    started = {n for n, _ in sched.log}
    every = sched._everyone()
    hung = sorted(w.name for w in every.values()
                  if not w.finished and (w.name in started or w.last is not None))
    return {"threads": hung, "where": {n: every[n].last for n in hung}} if hung else None


def _thread_stacks() -> str:
    """Every other thread's stack, by thread name: what a replay that hangs is waiting on."""
    import threading
    import traceback
    names = {t.ident: (t.name, t.daemon) for t in threading.enumerate()}
    me, parts = threading.get_ident(), []
    for ident, frame in sys._current_frames().items():
        if ident == me:
            continue
        name, daemon = names.get(ident, (f"thread {ident}", None))
        parts.append(f"--- {name}{' (daemon)' if daemon else ''}:\n" + "".join(traceback.format_stack(frame)[-12:]))
    text = "\n".join(parts)
    return text if len(text) <= _STACKS_LIMIT else text[:_STACKS_LIMIT] + f"\n... ({len(text) - _STACKS_LIMIT} more characters)"


def _exit_joined() -> list:
    """The threads interpreter exit waits for: every non-daemon thread, and every
    ``concurrent.futures`` executor worker (daemon or not, ``_python_exit`` joins it)."""
    import threading
    cf = sys.modules.get("concurrent.futures.thread")
    pool = set(getattr(cf, "_threads_queues", {}).keys()) if cf is not None else set()
    return [t for t in threading.enumerate() if t is not threading.main_thread() and t.is_alive()
            and (not t.daemon or t in pool)]


def _threads_left(wait: float = 0.5) -> list[str]:
    """The threads still alive after a run that interpreter exit would wait for (``_exit_joined``),
    each given ``wait`` seconds in all to end: the threads that would keep a process from exiting."""
    end = time.monotonic() + wait
    alive = _exit_joined()
    for t in alive:
        t.join(max(0.0, end - time.monotonic()))
    return sorted(t.name for t in alive if t.is_alive())


def child_main(job_path: str) -> None:
    """The replay process (``_in_child``): run one replay, write its result, and leave at once.

    It is this process's entry, started from the ``python -c`` string ``_CHILD``. The static facts read that
    string, so its main thread is the ``subprocess:`` context and the watchdog it starts runs beside it:
    both reach ``finish``, as the golden property ``.deixon/ReplayResult.tla`` needs. (It is public so that
    the facts can read the string.)"""
    import faulthandler
    import os
    import threading
    import traceback
    job = json.loads(Path(job_path).read_text())
    os.dup2(2, 1)                      # the code's prints go to the output log, never into a result
    sys.stdout = sys.stderr
    hard = float(job["hard_timeout"])
    lock = threading.Lock()

    def finish(rec: dict) -> None:
        lock.acquire()                 # never released: the first to write ends the process
        tmp = Path(job["result"] + ".tmp")
        tmp.write_text(json.dumps(rec, default=str))
        os.replace(tmp, job["result"])
        sys.stderr.flush()
        os._exit(0)                    # no interpreter shutdown: it would join the code's blocked threads

    # if the watchdog cannot run (a thread stuck holding the GIL), faulthandler dumps every stack and exits
    faulthandler.dump_traceback_later(hard + 2, exit=True, file=open(job["stacks"], "w"))

    def watchdog() -> None:
        time.sleep(hard)
        rec = {"kind": "hang", "msg": f"hang (timeout {hard:g}s): {_thread_stacks()}",
               "threads_left": sorted(t.name for t in _exit_joined())}
        if (hg := _serial_hang()) is not None:
            rec["hang"] = hg
        finish(rec)

    threading.Thread(target=watchdog, name="deixon-replay-watchdog", daemon=True).start()
    from dxshim.scheduler import ScheduleError
    if job["mode"] == "meta":                  # read the harness's points and mode only (``_harness_meta``)
        m = _harness_meta_record(Path(job["harness"]), Path(job["root"]))
        if "points" in m:
            m["points"] = [[f, n, list(v) if isinstance(v, tuple) else v] for (f, n), v in m["points"].items()]
        finish({"meta": m})
    try:
        h = _load_harness(Path(job["harness"]), Path(job["root"]))
        if job["mode"] == "gil":
            rec = {"gil": _gil_replay(h, [tuple(p) for p in job["plan"]], job["threads"], job["copies"],
                                      job["timeout"], job["deadlock"], job["grace"],
                                      job.get("switch_model", "cpython3"))}
        else:
            rec = {**_once(h, job["copies"], job["threads"], job["plan"], job["mode"] == "serial",
                           job["timeout"], job["deadlock"], job["grace"], loop=bool(job.get("loop")),
                           schedule=job.get("schedule"), root=job.get("root"),
                           callbacks=bool(job.get("callbacks")), expect=job.get("expect")),
                   "threads_left": _threads_left()}
    except ScheduleError as exc:
        rec = {"schedule_error": str(exc)}
    except BaseException as exc:  # noqa: BLE001 — reported to the parent, which raises it
        rec = {"raised": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc(),
               "removed_api": _removed_api(exc)}
    finish(rec)


def _other_orders(order: list[str]) -> list[list[str]]:
    """The serial orders to try after ``order`` failed: every other permutation for up to
    ``MAX_PERMUTED`` threads; beyond that, each other rotation and the reverse of each."""
    import itertools
    if len(order) <= MAX_PERMUTED:
        cands = [list(p) for p in itertools.permutations(order)]
    else:
        rots = [order[i:] + order[:i] for i in range(len(order))]
        cands = rots + [list(reversed(r)) for r in rots]
    out = []
    for c in cands:
        if c != list(order) and c not in out:
            out.append(c)
    return out


def _outcome(h, ctx, results, errors, deadlock) -> str | None:
    """A run's outcome: the harness's check message, or, when a worker raised, ``error: <type>:
    <msg>`` (a failure; the check still sees the exception as that worker's result)."""
    return _outcome_examined(h, ctx, results, errors, deadlock)[0]


class _WatchedResults(dict):
    """The results the check sees, recording which workers' results it read (``read``): reading one by key, or
    all of them through ``values``, ``items`` or iteration."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.read: set = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)

    def values(self):
        self.read.update(self.keys())
        return super().values()

    def items(self):
        self.read.update(self.keys())
        return super().items()

    def __iter__(self):
        self.read.update(self.keys())
        return super().__iter__()


def _tb_where(exc: BaseException, frames: int = 3) -> str:
    """The last ``frames`` frames of an exception's traceback, as ``file:line in function``, innermost last."""
    import traceback
    tb = traceback.extract_tb(exc.__traceback__)[-frames:]
    return " <- ".join(f"{Path(f.filename).name}:{f.lineno} in {f.name}" for f in reversed(tb))


def _outcome_examined(h, ctx, results, errors, deadlock) -> tuple[str | None, list[dict]]:
    """``_outcome``, and the worker exceptions the check did not examine: each ``{worker, error, where}`` (``where``:
    the traceback's last frames). A check that raised, or none run (a deadlock), examined none."""
    watched = _WatchedResults(results or {})
    raised = False
    try:
        msg = None if deadlock else h.check(ctx, watched)
    except Exception as exc:  # noqa: BLE001 — a check tripping over a worker's exception
        if not errors:
            raise
        msg, raised = f"the check raised {type(exc).__name__}: {exc}", True
    if not errors:
        return msg, []
    err = "; ".join(f"error: {type(e).__name__}: {e}" + (f" (worker {n})" if len(errors) > 1 else "")
                    for n, e in sorted(errors.items()))
    unexamined = [{"worker": str(n), "error": f"{type(e).__name__}: {e}", "where": _tb_where(e)}
                  for n, e in sorted(errors.items()) if raised or deadlock or n not in watched.read]
    return err + (f"; check: {msg}" if msg else ""), unexamined


def _gil_replay(h, schedule, threads, copies, timeout, deadlock, grace, switch_model="cpython3") -> dict:
    """One more counterexample-order replay, recording the instructions each thread runs, and the
    GIL-reachability of its forced pauses (``dxshim.gil.analyse``). It is not one of the counted
    runs; if it does not fail as they did, it replayed something else and every verdict is
    uncertain."""
    from dxshim.gil import analyse
    from dxshim.scheduler import Hang, ScheduleError
    ctx = h.setup(copies)
    sched = _thread_scheduler(h, ctx, threads, timeout=timeout, grace=grace if deadlock else None, record=True)
    try:
        results = sched.run(schedule)
        msg = _outcome(h, ctx, results, sched.errors, deadlock)
    except Hang as exc:
        msg = f"hang: {', '.join(exc.threads)} never finished"
    except ScheduleError as exc:
        return {"pauses": [], "gil_reachable": None,
                "note": f"the recorded replay could not follow the schedule ({exc}); not analysed"}
    out = analyse(sched.recorder, switch_model=switch_model)
    if not msg or (deadlock and not msg.startswith("hang")):
        for e in out["pauses"]:
            e.update(verdict="uncertain", reason="the recorded replay did not fail as the counted runs did: "
                     + e["reason"])
        out["gil_reachable"] = out["trace_gil_reachable"] = None
        out["note"] = "the recorded replay did not fail as the counted runs did; its verdicts are uncertain"
    return out


NEED_UNCHECKED = "not re-checked: reproduce was given no spec and cfg to re-check the model with"


def _gate_gil_on_need(gil: dict, run: TLCRun, full: list, schedule: list, points: dict, *, pc_var: str,
                      step_of: dict | None, spec, cfg, deployment, library, root) -> None:
    """A finding-level GIL negative (``gil_reachable`` False, "free-threaded only") stands only when the failure
    needs the pauses that make it so (``confirm._pause_needed``): TLC re-checks the spec
    with every pause the analysis calls unreachable for the finding ruled out, for any thread between the same two
    code locations. Still violated: another schedule reaches the failure, so ``gil_reachable`` becomes None,
    uncertain (GIL), with a note. No violation, with the constraint shown to remove only those pauses: the negative
    stands and says so. Anything else (no spec given, a pause that cannot be put in pc labels, TLC unavailable):
    None.

    The other direction: a pause after the thread's last scheduled step that shows a torn state
    (``dxshim.gil._torn``: no switch point anywhere in the model's window of that pause) decides nothing in the
    replay alone, since the failure may not need it. When the finding is otherwise uncertain, the
    same re-check decides it: TLC finds no violation with those pauses ruled out, so the failure needs a pause no
    GIL schedule makes, and the finding is free-threaded only (a ``del cls.monitor`` then ``cls.monitor =
    None``, say). Updates ``gil`` in place."""
    if gil.get("gil_reachable") is False:
        fins, promote = [e for e in gil.get("pauses", []) if e.get("finding") == "unreachable"], False
    elif gil.get("gil_reachable") is None and gil.get("trace_gil_reachable") is False:
        fins, promote = [e for e in gil.get("pauses", []) if e.get("verdict") == "unreachable" and e.get("torn")], True
    else:
        return
    if not fins:
        return
    res, pauses = _pauses_needed(fins, run, full, schedule, points, pc_var=pc_var, step_of=step_of, spec=spec,
                                 cfg=cfg, deployment=deployment, library=library, root=root)
    bound = "" if deployment is not None else " (the spec as written, not bound to a deployment profile)"
    gil["pause_needed"] = {"needed": {"needed": True, "not needed": False}.get(res[0]), "reason": res[1],
                           "pauses": pauses, "for": "a torn state after the schedule" if promote else "the negative"}
    needs = f"with those pauses ruled out ({pauses}), {res[1]}{bound}"
    if promote:
        for e in fins:
            e["pause_needed"] = {"needed": True, "not needed": False}.get(res[0])
            if res[0] != "needed":
                continue
            e["finding_was"], e["finding"] = e.get("finding"), "unreachable"
            e["finding_reason"] = (f"{e['torn']}; the pause is after {e['thread']}'s last scheduled step, but the "
                                   f"failure needs it: {needs}")
        if res[0] == "needed":
            gil["gil_reachable"] = False
            gil.pop("note", None)
        return
    if res[0] == "needed":
        for e in fins:
            e["pause_needed"] = True
            e["finding_reason"] += f"; and the failure needs such a pause: {needs}"
        return
    for e in fins:
        e["pause_needed"] = False if res[0] == "not needed" else None
        e["would_be"], e["finding"] = "unreachable", "uncertain"
    if res[0] == "not needed":
        tail = (f"the failure does not need this pause: with the pauses the GIL rules forbid ruled out ({pauses}), "
                f"{res[1]}{bound}, so another schedule may produce it (that schedule's own pauses were not checked)")
    else:
        tail = f"whether the failure needs this pause could not be checked ({res[1]})"
    for e in fins:
        e["finding_reason"] += f"; but {tail}"
    from dxshim.gil import TRACE_ONLY
    gil["gil_reachable"] = None
    gil["note"] = f"{TRACE_ONLY}; uncertain (GIL) for the finding: {fins[0]['finding_reason']}"


def _pauses_needed(fins: list, run: TLCRun, full: list, schedule: list, points: dict, *, pc_var: str,
                   step_of: dict | None, spec, cfg, deployment, library, root) -> tuple[tuple[str, str], str]:
    """``confirm._pause_needed`` for replay pauses: (("needed" | "not needed" | "unknown", why), the pauses in words).
    A thread's k-th park is released by its k-th scheduled step (a park after its last one: it sits at its final pc
    label), which gives the pc label it paused at and the one it left in its step before; ``confirm._window_pairs``
    adds every pair of labels located at the same two harness points."""
    from .confirm import _guard_labels, _pause_needed, _pcs, _window_pairs
    if spec is None or cfg is None:
        return ("unknown", NEED_UNCHECKED), "the pauses the finding's verdict rests on"
    pos, prev = [], None                  # the trace position of each step of ``full`` (schedule_from_trace's walk)
    for k, state in enumerate(run.trace):
        if prev is not None and state.action not in ("Init", "Stuttering"):
            pos.append(k)
        prev = state
    if len(pos) != len(full):
        return ("unknown", "the trace's steps could not be matched to the schedule"), "the pauses"
    from .tla.text import load_module
    mod = load_module(Path(spec))
    stops = set(points.values())
    kept = [k for k, (_, s) in enumerate(full) if s in stops]
    where: dict[str, set] = {}
    for loc, s in points.items():
        where.setdefault(s, set()).add((str(loc[0]), int(loc[1])))
    loc_of = lambda s: frozenset(where[s]) if s in where else None          # noqa: E731
    step = lambda n: (step_of or {}).get(n, n.lower())                       # noqa: E731
    located = {n: loc_of(step(n)) for n in mod.definitions if loc_of(step(n)) is not None}
    labels = lambda k: _pcs(run.trace[k].values, pc_var)                    # noqa: E731
    pairs, inexact, what = set(), [], []
    for e in fins:
        t, j = e["thread"], e.get("ordinal")
        if j is None:
            return ("unknown", "a pause carries no ordinal"), "the pauses"
        mine = [kept[i] for i, (th, _) in enumerate(schedule) if th == t]
        if j < len(mine):
            r = mine[j]                                           # the step that released this pause
            if full[r][1] != e["step"]:
                return ("unknown", f"thread {t}'s pause at {e['step']} does not match its scheduled step "
                                   f"{full[r][1]}"), "the pauses"
            before = [k for k in range(r) if full[k][0] == t]
            at_label = labels(pos[r] - 1).get(t)
        else:                                                     # parked after its last scheduled step
            before = [k for k in range(len(full)) if full[k][0] == t]
            at_label = labels(len(run.trace) - 1).get(t)
        if not before:
            return ("unknown", f"thread {t} paused before any step of its own: no pc label it left"), "the pauses"
        a = before[-1]
        left = labels(pos[a] - 1).get(t)
        if left is None or at_label is None or labels(pos[a]).get(t) != at_label:
            return ("unknown", f"thread {t}'s pc labels around its pause at {e['step']} could not be read from the "
                               "trace"), "the pauses"
        n_loc = loc_of(e["step"])
        if not any(at_label in _guard_labels(mod, pc_var, n) for n, at in located.items() if at == n_loc):
            # the model's thread at that label does not go on to the step the code is parked at: ruling the label
            # out is not ruling this pause out
            return ("unknown", f"thread {t}'s pc label {at_label!r} enables no action located at the step it is "
                               f"parked at ({e['step']})"), "the pauses"
        ps, x = _window_pairs(mod, pc_var, (left, at_label), located, loc_of(full[a][1]), n_loc)
        pairs |= ps
        if x:
            inexact.append(x)
        what.append(f"thread {t} at pc {at_label!r} (after {full[a][1]}), parked at {e['step']}")
    words = "; ".join(what) + ", and any thread's pause between the same two code locations"
    if library is None:
        import types
        from .compose.interfaces import library as _lib
        library = _lib(types.SimpleNamespace(root=Path(root)), None)      # it reads only the index's root
    return _pause_needed(Path(spec), Path(cfg), run, mod, pc_var, sorted(pairs), None, deployment=deployment,
                         library=library, inexact="; ".join(sorted(set(inexact))) or None), words


def _hangs(rep) -> bool:
    """A counterexample-order run hung, or left non-daemon threads of the code alive: a replay of it
    in the test process would keep that process from exiting."""
    return any(str(f).startswith("hang") for f in rep.failures) or bool(getattr(rep, "threads_left", None))


def failing_test(rep: Reproduction, harness: str | Path, root: str | Path) -> str:
    """A pytest file that replays the counterexample on the real code and fails while the bug exists.

    When the reproduction hangs (``_hangs``), the replay runs in a child process with a hard timeout,
    so pytest never waits on the code's blocked threads at exit. The harness is the one the reproduction
    ran (``rep.harness``) when it is recorded; otherwise ``harness`` resolved as ``resolve_harness`` does."""
    root = Path(root).resolve()
    harness = Path(rep.harness) if getattr(rep, "harness", None) else resolve_harness(harness, root)
    paths = [str(SHIMS), str(root)] + ([str(root / "src")] if (root / "src").is_dir() else [])
    if getattr(rep, "mode", "threads") == "loop":
        # tasks of one event loop: always in a child process, since a task may block the loop's thread;
        # a project loop's callbacks replay through ``replay_callbacks``
        cb = any(str(n).startswith(CALLBACK_NOTE) for n in (rep.notes or ()))
        return _LOOP_TEST.replace("from dxshim.loopsched import replay\n",
                                  "from dxshim.loopsched import replay_callbacks as replay\n" if cb else
                                  "from dxshim.loopsched import replay\n") \
            .replace("@SUBJECT@", rep.subject).replace("@VIOLATED@", str(rep.violated)) \
            .replace("@ID@", rep.id).replace("@NAME@", rep.violated or "property") \
            .replace("@HARD@", repr(float(rep.hard_timeout or 60.0))).replace("@PATHS@", repr(paths)) \
            .replace("@SCHEDULE@", repr([tuple(s) for s in rep.schedule])) \
            .replace("@HARNESS@", repr(str(Path(harness).resolve()))).replace("@COPIES@", str(rep.copies)) \
            .replace("@DEADLOCK@", repr(rep.violated == "deadlock")).replace("@ROOT@", repr(str(root)))
    if _hangs(rep):
        return _HANGING_TEST.replace("@SUBJECT@", rep.subject).replace("@VIOLATED@", str(rep.violated)) \
            .replace("@ID@", rep.id).replace("@NAME@", rep.violated or "property") \
            .replace("@HARD@", repr(float(rep.hard_timeout or 60.0))).replace("@PATHS@", repr(paths)) \
            .replace("@SCHEDULE@", repr([tuple(s) for s in rep.schedule])) \
            .replace("@HARNESS@", repr(str(Path(harness).resolve()))).replace("@COPIES@", str(rep.copies)) \
            .replace("@GRACE@", "0.3" if rep.violated == "deadlock" else "None") \
            .replace("@CHECK@", "None" if rep.violated == "deadlock" else "h.check(ctx, results)")
    return f'''"""Replays {rep.subject}'s counterexample to {rep.violated} (reproduction {rep.id}).

Generated by deixon_engine.repro. It fails while the bug exists and passes once it is fixed.
"""
import importlib.util
import sys

sys.path[:0] = {paths!r}

from dxshim.scheduler import DeterministicScheduler  # noqa: E402

SCHEDULE = {rep.schedule!r}
COPIES = {rep.copies}


def _harness():
    spec = importlib.util.spec_from_file_location("harness", {str(Path(harness).resolve())!r})
    mod = importlib.util.module_from_spec(spec)
    sys.modules["harness"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_{rep.violated or "property"}_holds_in_counterexample_order():
    h = _harness()
    ctx = h.setup(COPIES)
    threads = sorted({{t for t, _ in SCHEDULE}})
    adopt = getattr(h, "ADOPT", None) or {{}}     # threads the code starts, named by the harness
    results = DeterministicScheduler(h.workers(ctx, [t for t in threads if t not in adopt]), points=h.points(),
                                     adopt=adopt).run(SCHEDULE)
    assert h.check(ctx, results) is None
'''


_HANGING_TEST = '''"""Replays @SUBJECT@'s counterexample to @VIOLATED@ (reproduction @ID@) in a child process.

Generated by deixon_engine.repro. It fails while the bug exists and passes once it is fixed. The
counterexample leaves threads of the code blocked, so the replay runs in its own process with a hard
timeout, and that process leaves without waiting on them: pytest never hangs at exit.
"""
import json
import os
import subprocess
import sys
import tempfile

HARD_TIMEOUT = @HARD@

REPLAY = r"""
import importlib.util, json, os, sys
sys.path[:0] = @PATHS@
os.dup2(2, 1)
from dxshim.scheduler import DeterministicScheduler, Hang

SCHEDULE = @SCHEDULE@
spec = importlib.util.spec_from_file_location("harness", @HARNESS@)
h = importlib.util.module_from_spec(spec)
sys.modules["harness"] = h
spec.loader.exec_module(h)
ctx = h.setup(@COPIES@)
threads = sorted(set(t for t, _ in SCHEDULE))
adopt = getattr(h, "ADOPT", None) or {}
sched = DeterministicScheduler(h.workers(ctx, [t for t in threads if t not in adopt]), points=h.points(),
                               grace=@GRACE@, raise_errors=False, adopt=adopt)
try:
    results = sched.run(SCHEDULE)
    msg = "; ".join("error: " + type(e).__name__ + ": " + str(e) for e in sched.errors.values()) or @CHECK@
except Hang as exc:
    msg = "hang: " + ", ".join(exc.threads) + " never finished"
with open(sys.argv[1], "w") as f:
    json.dump(dict(msg=msg), f)
os._exit(0)
"""


def test_@NAME@_holds_in_counterexample_order():
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "outcome.json")
        child = subprocess.Popen([sys.executable, "-c", REPLAY, out])
        try:
            child.wait(timeout=HARD_TIMEOUT)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise AssertionError("the replay hung: no outcome within %ss" % HARD_TIMEOUT) from None
        assert os.path.exists(out), "the replay process exited with code %s and no outcome" % child.returncode
        with open(out) as f:
            msg = json.load(f)["msg"]
        assert msg is None, msg
'''


_LOOP_TEST = _HANGING_TEST.split('REPLAY = r"""')[0].replace(
    "The\ncounterexample leaves threads of the code blocked, so the replay runs in its own process with a hard\n"
    "timeout, and that process leaves without waiting on them: pytest never hangs at exit.",
    "The\nworkers are tasks of one event loop (a loop harness); a task may block the loop's thread, so the replay runs\n"
    "in its own process with a hard timeout, and that process leaves without waiting on it.") + '''REPLAY = r"""
import importlib.util, json, os, sys
sys.path[:0] = @PATHS@
os.dup2(2, 1)
from dxshim.loopsched import replay

spec = importlib.util.spec_from_file_location("harness", @HARNESS@)
h = importlib.util.module_from_spec(spec)
sys.modules["harness"] = h
spec.loader.exec_module(h)
msg = replay(h, @SCHEDULE@, @COPIES@, root=@ROOT@)
if @DEADLOCK@:
    msg = None if msg is None or not (msg.startswith("hang") or msg.startswith("loop-blocked")) else msg
with open(sys.argv[1], "w") as f:
    json.dump(dict(msg=msg), f)
os._exit(0)
"""
''' + _HANGING_TEST.split('os._exit(0)\n"""\n')[1]


def _norm(name: str) -> str:
    return re.sub(r"[\s_-]+", "-", name.strip().lower())


def catalogue_id(name: str) -> str:
    """The property catalogue's meta-pattern id ``name`` names: an id (``data-consistency``) or one of its
    aliases (``lost update``), ignoring case and whether words are joined by spaces, hyphens or underscores.
    Refused, with the ids and aliases, when it names none."""
    from .catalogue import load
    patterns = load()
    hits = {m.id for m in patterns if _norm(name or "") in {_norm(m.id), *(_norm(a) for a in m.aliases)}}
    if len(hits) != 1:
        known = "; ".join(m.id + (f" (aliases: {', '.join(m.aliases)})" if m.aliases else "") for m in patterns)
        raise FindingRefused(f"catalogue {name!r} is not a meta-pattern of the property catalogue "
                             f"(src/deixon_engine/catalogue/meta_patterns.yaml); "
                             + (f"it names several: {sorted(hits)}; " if hits else "")
                             + f"give one of its ids or aliases: {known}")
    return hits.pop()


def reproduction_kind(rep: dict) -> str | None:
    """A recorded reproduction's kind (KINDS), also for records written before kinds were recorded."""
    if rep.get("kind"):
        return rep["kind"]
    if rep.get("deterministic"):
        return KIND_DETERMINISTIC
    if rep.get("order_dependent"):
        return KIND_ORDERING
    return KIND_RACE if rep.get("reproduced") else None


STATIC_RACE_LABEL = ("race: fails only when a thread switch happens inside a call; with each thread running whole "
                     "calls, TLC finds no violation in the model")


def _confirmation_kind(conf: dict) -> tuple[str, str]:
    """A recorded static confirmation's kind and why (``confirm._whole_calls_kind``). One thread is deterministic; a record
    with no kind (written before kinds were decided) is undetermined, never a race by default."""
    threads = sorted({str(t) for t, *_ in conf.get("schedule") or []})
    if len(threads) == 1:
        return KIND_DETERMINISTIC, f"the counterexample has one thread ({threads[0]}): it needs no interleaving"
    if conf.get("kind") in KINDS:
        return conf["kind"], conf.get("kind_reason") or ""
    if conf.get("kind_reason"):             # a record that says why it has no kind (Java, say) keeps its reason
        return KIND_UNDETERMINED, conf["kind_reason"]
    return KIND_UNDETERMINED, ("the confirmation records no kind (recorded before kinds were decided in the model); "
                               "confirm the counterexample again to decide it")


WITHDRAWAL = "withdrawal"     # a findings.jsonl record that withdraws an earlier finding
#: withdrawals of protected findings the
#: person has not agreed to, kept apart from findings.jsonl (whose non-withdrawal rows are all findings)
PROPOSALS = "withdrawal-proposals.jsonl"
PERSON_KEPT = "kept by the person"


def protected(f: dict) -> bool:
    """A finding only the person may withdraw or weaken: a bug, a deterministic defect, or any finding whose
    evidence is "statically confirmed" or stronger."""
    from .evidence import LEVELS, rank
    ev = f.get("evidence") if f.get("evidence") in LEVELS else "model-level"
    return f.get("status") in ("bug", DETERMINISTIC_STATUS) or rank(ev) >= rank("statically confirmed")


def _recorded_profile(root: Path, profile: str) -> str:
    """The profile as the finding record carries it: with the stored deployment model's
    confirmation state when exactly one stored model has that profile (``server (UNCONFIRMED)``), else the
    name as passed. ``none`` (no model) is never annotated, and neither is an ambiguous or missing model."""
    if not profile or profile == "none":
        return profile
    try:
        from .deploy.model import canonical_profile
        from .deploy.store import DeploymentStore
        store = DeploymentStore(root)
        want = canonical_profile(profile)
        hits = [(svc.name, p) for svc in store.dir.iterdir() if svc.is_dir()
                for p in store.profiles(svc.name) if canonical_profile(p) == want]
        if len(hits) != 1:
            return profile
        model = store.load(*hits[0])
    except (Refusal, OSError, ValueError, KeyError):
        return profile
    state = "confirmed" if model.confirmed else "UNCONFIRMED"
    return f"{profile} ({state})"


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _closest_id(want: str, ids: list[str]) -> str | None:
    """The one recorded id a mistyped ``want`` most plausibly names (a user who
    transposes two characters of a confirmation id gets the true one named, not only the garbled id back). The unique closest by edit distance, only when within 3 edits."""
    if not isinstance(want, str) or not ids:
        return None
    scored = sorted((_edit_distance(want, i), i) for i in set(ids) if isinstance(i, str))
    if not scored:
        return None
    (best, bid), *rest = scored
    if best <= 3 and best > 0 and (not rest or rest[0][0] > best):
        return bid
    return None


def _tree_language(root) -> str:
    """The outline language for a tree (precedence: Java, then Go, else Python)."""
    from .index.go import is_go_tree
    from .index.java import is_java_tree
    if is_java_tree(root):
        return "java"
    if is_go_tree(root):
        return "go"
    return "python"


class FindingLog:
    """``.deixon/reproductions.jsonl`` and ``.deixon/findings.jsonl`` under the repository root.

    ``findings.jsonl`` is append-only. A finding is withdrawn (``withdraw``), or superseded by a new one
    (``report(..., supersedes=...)``), by appending a withdrawal record (``"record": "withdrawal"``) that
    names it by index, with the reason; the finding itself is never rewritten. A finding's ``index`` is its
    0-based position among the findings (withdrawal records not counted), so it never changes.
    ``findings()`` leaves withdrawn findings out unless ``include_withdrawn``."""

    def __init__(self, root: str | Path):
        self.dir = state_dir(root)

    def _append(self, name: str, record: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with (self.dir / name).open("a") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")

    def _read(self, name: str) -> list[dict]:
        """One of this log's files, line by line.

        A line that is not JSON is refused, naming the file and the line: this is the same reader
        ``security/admission.py`` relies on for ``confirmations.jsonl``, and the two must agree that an
        unreadable record is a refusal rather than a record that is not there."""
        p = self.dir / name
        if not p.exists():
            return []
        out = []
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise Refusal(f"{name} line {n} is not JSON ({exc}): a record that cannot be read is "
                              "refused, never dropped") from exc
        return out

    def record_reproduction(self, rep: Reproduction) -> None:
        self._append("reproductions.jsonl", asdict(rep))

    def reproduction(self, rid: str) -> dict | None:
        return next((r for r in reversed(self._read("reproductions.jsonl")) if r["id"] == rid), None)

    def confirmed_minimal_bounds(self, cid: str) -> dict:
        """A recorded confirmation's ``minimal_bounds`` ({} when it carries none): the smallest numeric
        bounds at which its confirmed violation still reproduces, reported beside the trace."""
        conf = self.confirmation(cid)
        return (conf or {}).get("minimal_bounds") or {}

    def record_confirmation(self, conf) -> None:
        """Record a static confirmation (``confirm.Confirmation``) in ``confirmations.jsonl``."""
        self._append("confirmations.jsonl", asdict(conf))

    def record_confirmation_record(self, record: dict) -> None:
        """Record a confirmation already as a dict — ``Confirmation.to_dict()``, the form the tool shows.

        One record, one shape: ``_with_admission`` hands the gates the dict it will write here, so the log's
        entry and the answer's ``confirmation`` are the same record rather than two renderings of it."""
        self._append("confirmations.jsonl", dict(record))

    def confirmation(self, cid: str) -> dict | None:
        return next((r for r in reversed(self._read("confirmations.jsonl")) if r["id"] == cid), None)

    def report(self, *, title: str, status: str, subject: str, property: str, catalogue: str,
               reproduction_id: str | None = None, profile: str = "none",
               confirmation_id: str | None = None, supersedes: int | str | None = None) -> dict:
        """Record a finding (the module docstring says what each status needs). ``supersedes``: an earlier
        finding (its index, or its title when one finding still in force has it) that this one replaces; it
        is withdrawn, the reason naming this finding. Refused when it names no finding in force."""
        old = self._resolve(supersedes) if supersedes is not None else None
        if status not in STATUSES:
            raise FindingRefused(f"status must be one of {', '.join(repr(s) for s in STATUSES)}, got {status!r}")
        conf = self.confirmation(confirmation_id) if confirmation_id else None
        if confirmation_id and conf is None:
            hint = ""
            close = _closest_id(confirmation_id, [r.get("id") for r in
                                                  self._read("confirmations.jsonl")])
            if close is not None:
                hint = f"; did you mean {close!r}?"
            raise FindingRefused(f"no static confirmation {confirmation_id!r} is recorded; run "
                                 f"confirm_counterexample first{hint}")
        if status == STRUCTURAL_STATUS:
            if reproduction_id is not None:
                raise FindingRefused(f"a {status} cites a structural confirmation, not a reproduction run: no "
                                     "dynamic replay exists for Alloy instances (static scope); run "
                                     "confirm_alloy_instance and cite its id")
            if conf is None:
                raise FindingRefused(f"a {status} must cite a confirmed structural confirmation; run "
                                     "confirm_alloy_instance first, or report a model-level finding")
            if conf.get("kind") != STRUCTURAL_KIND:
                raise FindingRefused(f"confirmation {confirmation_id} is temporal (kind "
                                     f"{conf.get('kind') or 'undecided'}), not structural; cite a structural "
                                     "confirmation (confirm_alloy_instance), or report with a temporal status")
            if conf["verdict"] != "confirmed":
                raise FindingRefused(f"confirmation {confirmation_id} is {conf['verdict']}, not confirmed ("
                                     f"{'; '.join(conf.get('reasons') or [])[:400]}); report a model-level finding")
        if status in ("bug", DETERMINISTIC_STATUS) and reproduction_id is None and conf is not None:
            if conf.get("kind") == STRUCTURAL_KIND:
                raise FindingRefused(f"confirmation {confirmation_id} is structural (an Alloy instance checked "
                                     f"against the code), so report it with status {STRUCTURAL_STATUS!r}, not as "
                                     f"a {status}")
            if conf["verdict"] != "confirmed":
                raise FindingRefused(f"confirmation {confirmation_id} is {conf['verdict']}, not confirmed ("
                                     f"{'; '.join(conf.get('reasons') or [])[:400]}); report a model-level finding")
            # a defect shown single-threaded: the counterexample has one thread, or the model re-check shows
            # one thread alone reaching the violation (confirm._whole_calls_kind)
            threads = sorted({str(t) for t, *_ in conf.get("schedule") or []})
            ckind, creason = _confirmation_kind(conf)
            if status == DETERMINISTIC_STATUS and ckind != KIND_DETERMINISTIC:
                raise FindingRefused(f"a {status} must cite a reproduction run, or a confirmed static confirmation "
                                     f"shown single-threaded (its counterexample has exactly one thread, or one "
                                     f"thread alone reaches the violation); confirmation {confirmation_id}'s has "
                                     f"{len(threads)} thread(s) ({', '.join(threads) or 'none'}) and its kind is "
                                     f"{ckind} ({creason}): report it as a bug, or as a model-level finding")
            if status == "bug" and ckind == KIND_DETERMINISTIC:
                raise FindingRefused(f"confirmation {confirmation_id} needs no interleaving ({creason}), so report "
                                     f"it with status {DETERMINISTIC_STATUS!r}, not as a bug")
        elif status in ("bug", DETERMINISTIC_STATUS):
            rep = self.reproduction(reproduction_id) if reproduction_id else None
            if rep is None:
                raise FindingRefused(f"a {status} must cite a reproduction run"
                                     + (" or a confirmed static confirmation" if status == "bug" else
                                        " or a confirmed static confirmation whose counterexample has one thread "
                                        "or whose kind is deterministic")
                                     + "; report a model-level finding instead")
            if not rep["reproduced"] and rep.get("control_inconclusive"):
                raise FindingRefused(f"reproduction {reproduction_id}'s control is inconclusive "
                                     f"({rep['control_inconclusive']}): it shows neither a race nor a deterministic "
                                     "defect. Reproduce it again with a control that completes, or report a "
                                     "model-level finding")
            if status == "bug" and not rep["reproduced"]:
                if rep.get("deterministic"):
                    raise FindingRefused(f"reproduction {reproduction_id} fails without any interleaving (every serial "
                                         f"order fails too): report it with status {DETERMINISTIC_STATUS!r}, "
                                         "not as a race")
                raise FindingRefused(f"reproduction {reproduction_id} did not reproduce "
                                     f"({rep.get('error') or 'the property held on the real code'}); this is a "
                                     "model-level finding, possibly an abstraction artefact")
            if status == DETERMINISTIC_STATUS and not rep.get("deterministic"):
                if rep.get("order_dependent"):
                    why = (f"it fails in one serial order and holds in another ({', '.join(rep.get('passing_order') or [])}"
                           "), so it depends on the order of the threads: report it as a bug")
                elif rep["reproduced"]:
                    why = "it reproduced as a race, so report it as a bug"
                else:
                    why = ("its replays did not all fail with every serial order failing too; report a model-level "
                           "finding")
                raise FindingRefused(f"reproduction {reproduction_id} is not a deterministic defect: {why}")
        rep = self.reproduction(reproduction_id) if reproduction_id else None
        # the strongest evidence the finding reached (evidence.py); a replay on the code with
        # stand-ins is "reproduced on the code" (no replay against real services exists yet), a
        # confirmed static confirmation "statically confirmed"
        level = "reproduced on the code" if rep and (rep["reproduced"] or rep.get("deterministic")) else "model-level"
        if level == "model-level" and conf is not None and conf["verdict"] == "confirmed":
            level = "statically confirmed"
        if status in ("bug", DETERMINISTIC_STATUS):
            from .evidence import rank
            from .survey.policy import load_policy
            needed = load_policy(self.dir.parent).evidence.bug_requires
            if rank(level) < rank(needed):
                raise FindingRefused(f"the evidence policy requires a {status} to be {needed!r}; this one is "
                                     f"{level!r}. Report it as a model-level finding, or gather stronger evidence")
        # the kind: from the reproduction; for a confirmed static confirmation, from the model re-check with whole
        # calls the confirmation recorded, never a default race
        kind = kind_reason = None
        if status in ("bug", DETERMINISTIC_STATUS):
            if rep is not None:
                kind = reproduction_kind(rep)
            else:
                kind, kind_reason = _confirmation_kind(conf)
        elif status == STRUCTURAL_STATUS:
            kind, kind_reason = STRUCTURAL_KIND, conf.get("kind_reason") or ""
        cid = catalogue_id(catalogue)
        rec = {"title": title, "status": status, "subject": subject, "property": property, "catalogue": cid,
               "reproduction": reproduction_id, "profile": _recorded_profile(self.dir.parent, profile),
               "evidence": level, "at": time.time(), "kind": kind}
        if _norm(catalogue) != cid:
            rec["catalogue_given"] = catalogue
        if conf is not None:
            rec.update(confirmation=confirmation_id, confirmation_verdict=conf["verdict"],
                       assumptions=conf.get("assumptions", []), not_checked=conf.get("not_checked", []),
                       depends_on=conf.get("depends_on", []), runtime=conf.get("runtime"))
            if conf.get("minimal_bounds"):
                rec["minimal_bounds"] = conf["minimal_bounds"]
        if rep is None and kind is not None:
            rec["kind_reason"] = kind_reason
            order = [str(t) for t in conf.get("kind_order") or []]
            if kind == KIND_ORDERING:
                rec["kind_label"] = ordering_label(order) if order else "ordering: no thread switch inside a call is needed"
                rec["failing_order"] = order or None
            elif kind == KIND_DETERMINISTIC:
                rec["kind_label"] = DETERMINISTIC
            elif kind == STRUCTURAL_KIND:
                rec["kind_label"] = STRUCTURAL_LABEL
            elif kind == KIND_RACE:
                if order:
                    rec["kind_label"] = (f"race: whole calls in order {', '.join(order)} fail; no thread switch "
                                         "inside a call is needed, but one thread alone does not reach it")
                    rec["failing_order"] = order
                else:
                    rec["kind_label"] = STATIC_RACE_LABEL
            else:
                rec["kind_label"] = f"undetermined: {kind_reason}"
            if kind in (KIND_ORDERING, KIND_DETERMINISTIC, STRUCTURAL_KIND):
                rec["gil_reachable"] = NOT_APPLICABLE          # no thread switch inside a call is needed
        if old is not None:
            rec["supersedes"] = old
        if rep is not None:
            # False: GIL CPython cannot produce the interleaving (free-threaded only); None: undecided or not run;
            # "n/a": no thread switch is needed (an ordering or deterministic defect)
            rec["gil_reachable"] = (NOT_APPLICABLE if kind in (KIND_ORDERING, KIND_DETERMINISTIC)
                                    else rep.get("gil_reachable"))
            g = rep.get("gil") or {}
            if rec["gil_reachable"] is None and g.get("trace_gil_reachable") is False and g.get("note"):
                # this trace needs a switch the GIL cannot make, the finding is uncertain (GIL): say both
                rec["gil_note"] = g["note"]
            if kind == KIND_ORDERING:
                failing = rep.get("failing_order") or next(
                    (o["order"] for o in rep.get("serial_orders") or [] if o.get("outcome") == "fails"), None)
                rec.update(order_dependent=True, passing_order=rep.get("passing_order"), failing_order=failing,
                           kind_label=(ordering_label(failing) if failing and rep.get("mode") != "loop"
                                       else rep.get("label")))
            elif kind == KIND_RACE:
                rec["kind_label"] = rep.get("label") or RACE_LABEL
                if rep.get("order_dependent"):
                    failing = rep.get("failing_order") or next(
                        (o["order"] for o in rep.get("serial_orders") or [] if o.get("outcome") == "fails"), None)
                    rec.update(order_dependent=True, passing_order=rep.get("passing_order"), failing_order=failing)
            elif kind == KIND_UNDETERMINED:
                rec["kind_label"] = rep.get("label")      # a thread-emulated loop
            if rep.get("kind_reason"):
                rec["kind_reason"] = rep["kind_reason"]
        if conf is not None and rep is None and status in ("bug", DETERMINISTIC_STATUS):
            # OUT: a statically confirmed finding carries its test outline (not executed)
            rec["outline"] = outline_test(conf, _tree_language(self.dir.parent))
        # T5: a model counterexample rendered as a human-runnable recipe, never a runtime claim.
        # A reproduced finding already ran on the code (its runtime evidence is the reproduction);
        # a static confirmation carries the full outline, and a schedule-less finding gets the
        # honest ``entry: none`` path rather than an invented entry point.
        if conf is not None:
            rec["reproducer_outline"] = RP.build(conf, runtime=conf.get("runtime")).to_dict()
        elif rep is None:
            rec["reproducer_outline"] = RP.entry_none(
                "no model counterexample schedule was recorded for this finding").to_dict()
        if old is not None:
            prev = self._indexed()[old]
            weaker = (prev.get("status") in ("bug", DETERMINISTIC_STATUS) and status not in ("bug", DETERMINISTIC_STATUS))
            from .evidence import LEVELS, rank as _rank
            pev = prev.get("evidence") if prev.get("evidence") in LEVELS else "model-level"
            if protected(prev) and (weaker or _rank(level) < _rank(pev)):
                raise FindingRefused(f"finding {old} ({prev.get('title')!r}) is a {prev.get('status')} at evidence "
                                     f"{pev!r}; superseding it with a {status} at {level!r} weakens it, which needs "
                                     "the person's yes: call withdraw_finding (it asks them, quoting your reason), "
                                     "then report the new finding")
        index = len(self._indexed())
        self._append("findings.jsonl", rec)
        if old is not None:
            self._append("findings.jsonl", {"record": WITHDRAWAL, "withdraws": old, "superseded_by": index,
                                            "reason": f"superseded by finding {index}: {title}", "at": time.time()})
        return {**rec, "index": index}

    def _indexed(self) -> list[dict]:
        """Every finding ever recorded, in order, each with its ``index``."""
        out = []
        for r in self._read("findings.jsonl"):
            if r.get("record") != WITHDRAWAL:
                out.append({**r, "index": len(out)})
        return out

    def _withdrawals(self) -> dict[int, dict]:
        """Finding index -> the record that withdrew it."""
        return {w["withdraws"]: w for w in self._read("findings.jsonl") if w.get("record") == WITHDRAWAL}

    def _resolve(self, finding: int | str) -> int:
        """The index of the finding in force that ``finding`` names: its index (an int, or digits), or its
        title. Refused when it names no finding, one already withdrawn, or (a title) several."""
        every, gone = self._indexed(), self._withdrawals()
        if isinstance(finding, int) or (isinstance(finding, str) and finding.strip().isdigit()):
            i = int(finding)
            if not 0 <= i < len(every):
                raise FindingRefused(f"no finding {i} is recorded ({len(every)} finding(s), indices 0.."
                                     f"{len(every) - 1})" if every else f"no finding {i} is recorded (none are)")
            if i in gone:
                raise FindingRefused(f"finding {i} ({every[i]['title']!r}) is already withdrawn: "
                                     f"{gone[i]['reason']}")
            return i
        title = str(finding or "").strip()
        hits = [f for f in every if f.get("title", "").strip() == title and f["index"] not in gone]
        if len(hits) == 1:
            return hits[0]["index"]
        if hits:
            raise FindingRefused(f"{len(hits)} findings in force are titled {title!r} (indices "
                                 f"{', '.join(str(f['index']) for f in hits)}); name one by its index")
        withdrawn = [f["index"] for f in every if f.get("title", "").strip() == title]
        raise FindingRefused(f"no finding in force is titled {title!r}"
                             + (f" (finding(s) {', '.join(map(str, withdrawn))} with that title are withdrawn)"
                                if withdrawn else "")
                             + "; findings() lists them with their indices")

    def withdraw(self, finding: int | str, reason: str, *, decided_by: dict | None = None) -> dict:
        """Withdraw a recorded finding — by its index, or by its title when one finding in force has it —
        for ``reason``. Append-only: a withdrawal record is added and the finding is left as it was;
        ``findings()`` then leaves it out. Refused for an unknown or already withdrawn finding, an ambiguous
        title, or an empty reason. Refused for a protected finding (``protected``) unless ``decided_by`` is the
        person's accepting elicitation record (``withdraw_finding`` asks them)."""
        if not str(reason or "").strip():
            raise FindingRefused("a withdrawal needs a reason: say why the finding no longer stands")
        i = self._resolve(finding)
        f = self._indexed()[i]
        person = isinstance(decided_by, dict) and decided_by.get("action") == "accept"
        if protected(f) and not person:
            raise FindingRefused(f"finding {i} ({f.get('title')!r}) is a {f.get('status')} at evidence "
                                 f"{f.get('evidence')!r}: withdrawing it needs the person's yes (withdraw_finding "
                                 "asks them by elicitation, quoting your reason)")
        rec = {"record": WITHDRAWAL, "withdraws": i, "title": f.get("title"),
               "reason": str(reason).strip(), "at": time.time()}
        if person:
            rec["decided_by"] = decided_by
        self._append("findings.jsonl", rec)
        return rec

    def propose_withdrawal(self, finding: int, reason: str, outcome: str, why: str | None = None) -> dict:
        """Record a withdrawal of a protected finding the person has not agreed to (``outcome``: refused,
        declined, or ``PERSON_KEPT``); the finding stays in force, and the report marks it."""
        rec = {"withdraws": int(finding), "title": self._indexed()[int(finding)].get("title"),
               "reason": str(reason).strip(), "outcome": outcome, "why": why, "at": time.time()}
        self._append(PROPOSALS, rec)
        return rec

    def proposals(self) -> dict[int, dict]:
        """Finding index -> its latest withdrawal proposal, for findings still in force."""
        gone = self._withdrawals()
        return {r["withdraws"]: r for r in self._read(PROPOSALS) if r.get("withdraws") not in gone}

    def findings(self, include_withdrawn: bool = False) -> list[dict]:
        """The findings in force, each with its ``index``. ``include_withdrawn``: every finding, a withdrawn
        one with ``withdrawn`` (the reason, when, and ``superseded_by`` when a finding replaced it)."""
        gone = self._withdrawals()
        out = []
        for f in self._indexed():
            w = gone.get(f["index"])
            if w is None:
                out.append(f)
            elif include_withdrawn:
                out.append({**f, "withdrawn": {k: w[k] for k in ("reason", "at", "superseded_by", "decided_by") if k in w}})
        return out

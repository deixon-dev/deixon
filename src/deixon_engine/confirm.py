"""Static confirmation of a TLC counterexample: each step checked against the code without running it.

A counterexample from a module (or composition) spec is a model-level finding. When the person's
evidence policy allows only static evidence (``evidence.py``), this is how one earns the level
**statically confirmed**: the trace's schedule is checked, step by step, against the static
concurrency facts (``index/concurrency.py``). Nothing is imported or executed: the code is read with
``ast`` and compiled for ``dis`` only, and the trace comes from a real TLC run.

**Schedule.** The trace's steps as (thread, step) pairs, the thread found from the per-thread
program counter ``pc`` as ``dxshim.scheduler.schedule_from_trace`` finds it (saturation steps
dropped). A step's model writes are the variables whose value the step changed in the trace
(other than ``pc`` and ``@ghost`` variables), and those it primes unconditionally (``x' = F(x)``, not
``x' = x``). A write of the second kind whose value is the same before and after the step (``F(x) = x``
there) is checked like any other, and a failed check stays failed: the second write of a lost update also
stores the value already there, and it is the step that shows the bug. The reason then says how to make a
write the code makes only on some paths conditional in the spec.

**Locations.** Every step names the line a thread is parked at just before the step runs: an
``@at`` tag on the action, or ``<Spec>.points.json`` (``trace/points.py``). A step's *region* is
the code from its location to the thread's next location (the next step of the same thread; for a
thread's last step, the location of its final pc label when one is named, else the function's
exit), transitively through the calls made there. A final pc label that is neither terminal (``done`` ...)
nor the name of a located action leaves that end unknown: the result is uncertain, and says which action the
label enables (otherwise a label such as "register" could confirm a race on the wrong window).

**Preemptions.** Thread A's step s_i followed by other threads' steps before A's next step s_{i+1}
(or before the end, if A never runs again). For each:

1. *contexts* — the functions of A's and each interrupting thread's locations must be reachable
   from execution contexts that can run at once. Different contexts: they can. Both only on the
   "caller" context (the user's own threads): it depends on whether one object of the owning class
   is used by several threads — the sharing question, answered by the person
   (``sharing.SharingAnswers``) or listed as an assumption. Both only on one other context: refuted, one
   thread cannot interrupt itself, but only when that context is provably ONE thread (``_started_once``): a
   single start site, not inside a loop or comprehension, in a function that runs once (the ``__init__`` of a
   class constructed once at such a site); a ``threading.Thread`` subclass counts its construction sites; an
   executor is one thread only with one worker; a thread started once in ``X.__init__`` for ``X``'s own methods,
   with both steps in ``X``'s methods, is one thread per ``X`` object, so one for the counterexample's object.
   Otherwise uncertain, with the reason (a ``ThreadPool.start()`` that starts its
   ``WorkerThread`` s in a loop is one start site but many threads). One modelled thread whose steps run callables handed off to another
   context (``ConcurrencyFacts.handoffs``: an event loop's queue, an executor) together with the code that
   runs them (the loop's drain) is one context, the one that runs the drain; a step function only the
   caller context reaches (a public function the queued work calls) is set aside, as an assumption.
2. *locks* — a lock A holds throughout its pause must not be one an interrupting step holds at its
   location: that thread would block on it. Locksets are the facts' (the context's entry lockset,
   plus the function's own ``with``/acquire blocks at that line). Lock identity is by name, so a
   refutation assumes the threads use one object, as the model's shared state implies. A lock is held
   throughout only if it is held on EVERY normal control-flow path (bytecode, forward edges, no exception
   edges) from the pause's start to where it can end (the window's end, the thread's next location or final
   label): a lock the lexical reading holds but some path releases (a ``with`` left on a branch, a
   ``release()`` in an if or else) gives *uncertain*, naming the release, never a refutation (a lexical
   reading would refute a real deadlock with a lock "held from serve:428 until serve:431" while the
   thread had taken the branch that leaves the ``with``; ``ConcurrencyFacts._engine.held_on_paths``).
3. *switch point* — A must be able to be switched out after s_i's last effect and before s_{i+1}'s
   first: the window runs from the last code access in s_i's region of a state item s_i's variables
   map to (``@code``), to the first such access in s_{i+1}'s region; without that mapping, from
   s_i's location line to s_{i+1}'s (as ``can_switch_between`` measures). A thread paused twice at one
   location, with code run in between (the same action again, or one that changed something), went
   round: through the back-edge of the loop that spans the line (a switch point under threads), or out
   of the function and into it again. A window whose last access is inside a call that blocks after it
   (``ready.wait()`` in the helper that queued the work; the facts' blocking calls, else
   ``_BLOCKING_METHODS``) has a switch point there: a blocking call releases the GIL — unless the call
   re-dereferences the window's own item through its receiver (``self.__thread.join()`` re-reads the checked
   ``__thread`` before ``join`` is entered), in which case a switch inside the call
   cannot serve a failure raised before entry, and the window is undecided without a switch point on another
   line. A load of anything else, or of the item as an argument (``free(self.serialqueue)``), leaves the
   failure to the call's effect, which an in-call switch serves. A thread's last step,
   followed by other threads' steps, is not required to pause before its final pc label: the label is where
   it stops being modelled. Only when its code from its last access to the label conflicts with an access of
   an interrupting step (one of them a write) does the window run to that access. Under CPython with the GIL
   the window needs a switch point (``dxshim.gil`` rules): none ⇒ refuted, real only on free-threaded
   Python; unknown ⇒ uncertain. "None" needs positive knowledge: the window is re-read instruction by
   instruction, and refutes only when it holds
   no call of any kind, no RESUME, no back-edge, no ``with`` and no attribute access that could run Python code
   (a plain attribute of a known class or module only; a receiver of unknown class may run a property). A C call
   whose return lies in the window, before the second access's effect, is a switch point: CPython 3.12+ checks
   the eval breaker after it returns (``b"".join(...)``, ``deque.append``; measured). A call into Python code
   (a project function, ``threading.Thread.is_alive``, ``subprocess.Popen``) is a switch point at its entry.
   Every other "no switch point found" is uncertain, with the reason: a C call CPython may specialise inline
   (``len``, ``isinstance``, ``list.append``), a C call that is the second access itself, an unresolved callee,
   a ``with``, a ctypes foreign function that releases the GIL, or a Python callee at the window's start. An
   interleaving with no switch point is still not refuted when the interrupting steps commute with the paused
   thread's step (next or this one): neither touches what the other writes, in the model (the actions'
   footprints, ghosts aside) and in the code (the regions' accesses); an order with the step on the other side
   of them is then equivalent. Code written for Python 2 (``except X, e:``, a print statement,
   a ``collections`` ABC alias removed in 3.10) carries the assumption that these are CPython 3.12-3.14's rules
   on every switch verdict. A window with no switch point is TLC's trace's, between whole-line step boundaries,
   so it says only that THIS counterexample's interleaving needs a switch the GIL cannot make (kept as
   information, ``detail["trace_gil"]``). The finding is refuted on the GIL only when, at instruction level,
   the paused thread's check-to-use span holds no switch point (its last read before the pause of what an
   interrupting step writes, to its next access of it, the lines on both ends included), or when the
   interrupting steps read what the thread wrote in the step before the pause and no switch point lies from that
   write to the thread's next conflicting access (a torn state no GIL schedule exposes; only for a pause between
   two steps of the counterexample). Otherwise uncertain (GIL), naming the switch point that makes another schedule
   possible (the window TLC picked can refute a finding whose failure switches
   inside a line, after ``time.time()`` returns; ``_finding_gil``). Nor when the paused thread's whole path from its
   step's location to its next step's, calls between them included, holds a switch point, or cannot be established
   statically (different functions with no call resolved between them): uncertain (a
   getter read then a store inside the property setter must not be refuted on the setter's own re-read; ``_step_path``;
   the same holds for tasks of one loop, with suspension points). Free-threaded CPython switches anywhere. asyncio and gevent contexts
   switch only at their own points, whatever the runtime, but only when every interrupting step runs on the
   same execution context (one loop or hub; ``_Code.switch_model``): a coroutine interrupted from another OS
   thread switches at the GIL's points, and unknown or mixed contexts get thread rules, which
   refute less. PyPy's switch points are not modelled
   (uncertain). Python 2 (``runtime="cpython2-gil"``) switches between any two bytecodes:
   the switch check passes. An unknown runtime gives both verdicts and depends on the runtime question.

   *Is the pause needed?* A switch check that would refute (or refute on the GIL) refutes the
   finding only when the failure needs such a pause: otherwise a per-runtime ``cpython-gil`` verdict could be refuted by a
   pause between a moot ``if self._closed and not _anyway`` and ``self._closed = True`` although both threads
   clean up whatever the test says. The pause is judged *essential* in the model, by TLC (``_pause_needed``):
   the spec is re-checked with every such pause ruled out, for every thread whose steps run between the same
   two code locations (an ACTION_CONSTRAINT: while a thread sits at the paused-at pc label, a step must move
   it or move no thread's pc). Still violated: not needed, the check is uncertain (another schedule reaches
   the failure; that schedule's own pauses are not checked). No violation: needed, the refutation stands and
   says so, but only when a second run shows the constraint removed nothing else (no thread starts at such a
   label, a label is entered only from the labels the paused code leaves) and every action at the label runs
   at the paused step's next location. Anything else (TLC unavailable, an error) is uncertain. The re-check
   uses the spec as written unless ``deployment`` (and ``library``) say how it was bound.
4. *effects* (every step, not only preempted ones) — each model write is checked by the kind of
   its variable, read from the tags on its VARIABLES declaration (deixon_engine/skills/model-slice.md,
   "Classifying variables"):

   - **Python state** (``@code``): the write must map to state the step's region writes. An
     attribute (``Class.attr``) is matched exactly; a local (``Class.method.v``) by an assignment
     to it in the region; a function, class or module only coarsely (some state it writes, or the
     region runs in or calls the function; listed as an assumption), and only when the variable
     names no attribute: a write of another attribute never stands for a tagged one. Writes the facts may
     not record are added: ``heapq``/``bisect`` calls write their first argument, ``Event.set()``/``clear()``
     the variable holding the event; a local is also written by a mutation of what it holds
     (``ready.append(x)``, ``ready.set()``), in its function or a nested one that closes over it. A write of the
     attribute's name on a receiver whose class the facts do not know (a container's element, an
     untyped parameter) ⇒ uncertain, never a pass. An attribute that holds a lock (built from
     ``threading.Lock``/``RLock``/``Condition`` or a semaphore, or used in ``with`` or with
     ``acquire()``) stands for who holds it: matched by the region acquiring or releasing it (a call,
     or entering or leaving a ``with`` on it). An attribute that holds a ``threading.Condition``, ``Event``,
     ``Semaphore`` or ``Barrier`` stands for that object's state (its waiters, its flag, its counter): matched by
     a call on it (``wait``/``notify``/``notify_all``/``set``/``clear``/``acquire``/``release``) or a ``with``
     on it, so a lost wake-up can be confirmed. A ``wait``/``wait_for``/``notify``/``notify_all`` on it ON the
     step's own line, or on the line of the thread's next location (which the region stops before), matches too:
     the thread joins the waiters inside ``wait()``, the call the next step is anchored at (recorded as an
     assumption). One object under two names (the facts' must-aliases) is one
     item: an alias's tag matches the canonical item's accesses. A call ``x.m()`` on a receiver whose class the
     facts do not know, when a project method ``m`` writes the variable's state ⇒ uncertain, never a mismatch.
     A generator created in the region (a generator expression, or a call of a project generator function) and
     iterated there (by a ``for``, a comprehension, or a call that iterates it, followed through the project
     functions the facts resolve it to) writes what its body writes, including an object passed in that it
     mutates through a parameter (``iter_queue(self.delay_queue)``'s ``get_nowait()``):
     its body runs inside the consuming call. A consumer the facts cannot resolve ⇒ uncertain; a generator never
     iterated in the region writes nothing there. Candidates of a virtual call that do not iterate it are listed
     as an assumption.
     Database state (``@code sql:...``) or an attribute the facts never see accessed ⇒ uncertain for that step.
   - **External state** (``@external <call> ...``: a ZooKeeper node, a row, a file, a broker),
     checked only on a step that writes it (a step that only reads it is not; ``x' = x`` is no
     write): the region,
     transitively through resolved callees, must make one of the listed calls. A project call
     (``kazoo.client.KazooClient.create``) is matched through the call graph (the call's resolved
     targets, overrides in the class's family included); a library call (``redis.Redis.set``) by
     its class and method — the call's import path ending in ``Redis.set``, or ``.set`` on a
     receiver whose inferred class is ``Redis``. A receiver whose class is known and different
     never matches. A call of that method name matches by name alone, listed as an assumption
     "matched by method name on an untyped receiver", when its receiver's class is unknown, is the
     result of a library factory function (``socket.create_connection()``), or is typed both as a
     project class with that method and as such a value. A project wrapper (``self._sock_send()``
     calling ``self._sock.send()``) matches through the calls of the project functions it reaches. A ctypes
     foreign function (``@external <module>.<global>``, ``CodeIndex.ctypes_targets``) matches the calls the
     facts resolve to it (or to the same symbol of the same library called directly); a call of its name the
     facts do not resolve is taken for it as an assumption, uncertain, never a pass.
   - **Ghost** (``@ghost``): checker-only bookkeeping, never compared to the code; listed as an
     assumption "ghost variables not compared to the code". A ghost is dropped from every step's
     ``changed``/``mentions``, so one that stands for real state would pass with no word: when the code
     keeps an item under a ghost's name, a second assumption names it, the item, and the forms to use
     instead (``@code`` for that item, ``@unclassifiable: <why>`` if no form reaches the state). It
     reports; it decides nothing.
   - **Unclassified** (none of these, or two of them, which the lint refuses): uncertain, whether
     or not a step writes it, and the result says how to classify it.

   A write with no counterpart in the region (Python or external) is an **abstraction mismatch**,
   unless the region holds calls the facts could not resolve (uncertain). Both outcomes, and the
   untyped-call uncertainty above, carry a `diagnostics` entry naming where the tagged state IS
   written outside the region (post-decision, outside the id hash, never verdict-feeding).
   A mismatch is its own
   verdict, ``mismatch``: it shows the spec does not follow the code there, and says nothing about
   whether the interleaving can happen, so it never refutes the counterexample. Only an infeasible
   interleaving refutes: threads that cannot run together, a lock, or no switch point. (Otherwise a
   re-tagging could make a real race "refuted" through a mismatch.) The result's
   ``variables`` section lists each variable's kind and what was checked for it. ``pc`` is the
   program counter the schedule is read from (kind ``program-counter``), never compared.

**Deadlock** (only this is implemented for it): each thread not finished must be parked, at the
location of its final pc label, on a line that makes a blocking call: the facts' blocking calls when
they list them, else the known blocking library calls (``Event.wait``, ``Thread.join``, ``Queue.get``,
``Executor.shutdown(wait=True)``, ``Future.result``, a blocking ``acquire`` …; never ``acquire(False)``,
``get(block=False)`` or ``shutdown(wait=False)``), made there or inside a project function called there.
TLC reports a deadlock only when no action is enabled, so the model never enables their wake-up there.
Otherwise uncertain, never confirmed.

**One event loop** (an ``await logger.complete()`` that holds a thread lock across an
await, while a sibling coroutine's ``contextualize()`` blocks the loop's only thread, would otherwise only be
uncertain). A ``\\* @loop <name>: <threads>`` tag declares modelled threads to be tasks of one asyncio event loop.
It is checked against the code (``_loop_check``), never trusted: each step of a declared task must be coroutine code
(``async def``, an async generator, ``__await__``, a ``@types.coroutine`` generator, or a function only coroutine code
calls) or synchronous code the user's coroutines may call (the caller context; ``depends_on`` then lists
``library_usage``), or a done callback of a task or future the code shows is asyncio's (``_loop_callback``). A step that runs only on another OS thread (a ``threading.Thread`` target, an executor) is a
``mismatch`` naming the step; a step no context reaches, or a tag that cannot be read, is uncertain. An accepted
declaration is an assumption, and then: between declared tasks the switch rules are asyncio's (``switch_model``;
a suspension on the paused or next step's own statement is the pause's switch point when the task's accesses on
its far side commute with the interrupting steps; otherwise a pause at no suspension point refutes only when the
finding's check-to-use span provably holds no suspension (``_finding_gil`` with ``_loop_positive``)
and under the necessity test; a pause, or a check-to-use span, at a call boundary of the code under test, where
control is in the caller's code that may await anything, is uncertain naming the boundary, never refuted
(``_call_boundary``, ``pause_boundary``: a ``pause_reading()`` then ``resume_reading()`` would otherwise
refute a real claim; one call is decided from the path the model has the task take, never from the
call graph's reachability, ``_call_step``); a task parked at an await counts as parked
iff another task of the loop is parked in a synchronous blocking call (``_thread_blocking_on``: not an awaited
one), the reason naming that call; a write of a ``threading.local`` attribute (the facts' ``threadlocal:<attr>``
accesses) is shared by the tasks of the loop, and not shown shared with other threads (uncertain); and a confirmed
failure among the tasks of one loop has kind ``ordering`` (``deterministic`` when whole calls show every order
fails), never ``race``; in whole calls a loop task may be switched out at a label where it may suspend
(``_loop_suspend_labels``). Without the tag the contexts, switch, deadlock and kind rules are unchanged.

**Project event loops**. A tag whose name is a dotted class path (``\\* @loop kombu.asynchronous.hub.Hub: Callbacks``, or
``loop:<path>``) names a loop the code runs itself, detected by structure (``ConcurrencyFacts.project_loops``;
``_project_loop_of``: the class, or a project base class of exactly one detected loop class; loops one driver
while loop drains are one loop named by the driver's class, and a member loop's class, or a subclass of the driver's
class, names it too); a bare name is an asyncio loop as before. A class that is no detected loop is ``uncertain`` naming why. Each declared step must be a
callable handed to that loop, code only such callables call, code its own thread runs, or code the application's
callbacks may call (``library_usage``); a step that runs only on another OS thread is a ``mismatch``
(``_project_loop_check``). An accepted tag depends on the loop's question (``project_loops[...]["question"]``)
until it is answered (``["answer"]``): yes drops the dependency, no makes the tag ``uncertain`` (the thread rules).
Between its callbacks (``project_switch``): a pause BETWEEN whole callbacks passes (model ``project-loop``); a pause
INSIDE one synchronous callback, or between two calls one synchronous function makes (``_common_sync_caller``), is
``uncertain`` naming the question, never "unreachable", and refuted only once the person answers the loop's question
yes (the answer store is ``deploy/answers.py``, ``loop:<class>``). A pause that involves a cross-thread entry (the facts'
``cross_thread``) or a function a thread, pool or greenlet context reaches keeps the thread rules, and its kind is not
relabelled. **Kinds of one-loop failures** (``_plain_order_kind``): a
scheduling race from the whole-call re-check is ``deterministic`` when only one thread moves in the violating behaviour,
or when a PLAIN serial order of whole calls (no thread moves while another is inside a call, blocked or not; no
suspension inside a call taken as a boundary) reaches the violation and every thread moving in it makes application
calls, not callbacks the loop invokes (``_callback_threads``); two separate calls that one synchronous function makes
in sequence are no loop boundary (``_loop_suspend_labels``).

**Not checked, or only in part**, said in every result: branch conditions (``BRANCHES``: one-field, conjunct
and two-field-comparison tests on a step's line refute; failing pure call tests, failing callee-region guards and never-entered
loops are uncertain-only, unmodelled calls stay silent; entry-function insides stay unchecked,
the window check for them being held back); and the initial state
(``INIT``: a literal, empty-container or fresh-lock start against the single ``__init__`` store, one-actor runs;
everything else about the start is not compared).

**Kind**. A *confirmed* counterexample with more than one thread is not by
that a race: some confirmations (a dead writer, a self-join, a child process's ``complete()``) fail in
every order, and, the other way, schedule-dependent failures are races even where whole-call
orders might read them as ``ordering`` or ``deterministic``. The kind (``kind``,
``kind_reason``, ``kind_order``) is decided in the model, as the pause test is (``_whole_calls_kind``): TLC
re-checks the spec with each thread running whole calls — a thread inside a call (at a pc label entered and
left by actions in one function, or in functions the call graph relates) keeps the others still while it can
move; blocked there, it lets them run. A label whose entering and leaving functions the call graph does not
relate (separate calls, or a callback the facts cannot follow) is taken both ways. Still violated: a further
run in which only one thread ever moves decides it — reached, ``deterministic`` (shown single-threaded);
not reached, ``race`` (two threads in this schedule, ``kind_order``; no thread switch inside a call needed).
Clean, and every step of the model moves a pc: ``race``. Anything else (unlocated actions, labels not
readable, TLC unavailable or erroring, an answer that turns on such a label): ``undetermined``, with the
reason. One thread: ``deterministic``. ``ordering`` survives only for tasks of one event loop, whose order is
the loop's. The kind is only as good as the model: state the spec leaves out (state that makes a serial order
safe on the real code) can make a switch-needing race read as a scheduling one.

**Identity.** A confirmation's id is a hash of its content: the counterexample, the runtime, the
locations, the sharing answers, the texts of the spec (its tags), the cfg and the points file, and the
verdict. A re-run after a retag gets a new id.

**Verdict.** *refuted* when any check refutes; else *uncertain* when any is uncertain (or the
step locations do not all resolve); else *confirmed*, with its assumptions listed. Evidence
``statically confirmed`` iff confirmed. ``by_runtime_reasons`` keeps, for the runtime asked and (under an
unknown runtime) for each runtime of ``by_runtime``, the reasons behind that verdict, each naming its check
and the pause it is about, so a per-runtime verdict can be explained.

**Reachability.** Two uncertain-only gates ask whether the confirmed trace can run at all.
A step reading an attribute assigned only under a branch in the constructors, with the condition
unestablished on the path to the use, is uncertain (a disabled component reads state its
``if self.enabled`` setup skipped). An implicated private function with no production caller that
is no context entry and is never passed as an argument is uncertain (dead code); public functions,
callbacks, and thread/spawn targets are exempt. Consequence bundles (does a dropped racing value
escape, what does its creation call, is the store memoizing) are diagnostics: they report, they
decide nothing.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import json
import re
import time
import weakref
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .checker.tlc import TLCRun
from .errors import Refusal
from .index.python import CodeIndex
from .tla.cfg import load_cfg
from .tla.text import identifiers, load_module, primed_variables, top_level_conjuncts
from .trace.points import Point, step_points

VERDICTS = ("confirmed", "refuted", "mismatch", "uncertain")
RUNTIMES = ("cpython-gil", "cpython-free-threaded", "pypy", "cpython2-gil", "unknown")
BRANCHES = ("branch conditions checked only in part: a step on an if test of one mapped field (a Boolean, or an "
            "integer compared with a literal the spec uses), of a conjunction over mapped fields, or comparing "
            "two mapped fields is refuted when the test fails in the state it is taken from. "
            "A failing pure call test, a failing guard in a called function and a never-entered loop yield "
            "uncertain checks, never refutes. A located step further inside that if in the entry function is "
            "uncertain when its test, on one mapped field, fails throughout the window it ran in (null tests on "
            "null literals, truthiness on Booleans: the window check). Not checked: unmodelled calls, "
            "disjunctions, multi-field callee bodies, unresolvable receivers and loop exits or trip counts; "
            "any other path feasibility")
INIT = ("initial state (Init) checked only in part, on one-actor runs: a literal, empty-container or fresh-lock "
        "start against the single __init__ store of the one mapped class; several or no stores, parameters, other "
        "calls, cross-kind empties and multi-actor runs are not compared")
TERMINAL_PCS = {"done", "finished", "fin", "end", "exit", "exited", "returned", "stopped", "completed",
                "terminated"}


class ConfirmRefused(Refusal):
    """The counterexample cannot be confirmed statically as given (no trace, steps not attributable)."""


@dataclass
class Check:
    kind: str                 # location | contexts | locks | switch | effects | deadlock
    status: str               # pass | refuted | uncertain | depends
    reason: str
    detail: dict = field(default_factory=dict)


@dataclass
class Preemption:
    thread: str
    step: str
    index: int                # schedule index of the preempted step
    next_step: str | None
    next_index: int | None
    interrupted_by: list[list[str]]
    checks: list[Check]


@dataclass
class Confirmation:
    id: str
    subject: str
    violated: str | None
    outcome: str
    runtime: str
    verdict: str
    reasons: list[str]
    schedule: list[list[str]]
    locations: dict
    preemptions: list[Preemption]
    effects: list[Check]
    variables: list[dict]
    assumptions: list[str]
    uncertain: list[str]
    depends_on: list[str]
    by_runtime: dict
    not_checked: list[str]
    evidence: str
    at: float = field(default_factory=time.time)
    # runtime -> the reasons behind its verdict, each naming its check and pause
    by_runtime_reasons: dict = field(default_factory=dict)
    # a confirmed counterexample's kind, decided in the model by TLC with each thread running whole calls
    # (``_whole_calls_kind``): race | deterministic | undetermined, with the reason (ordering only for tasks of
    # one event loop); None when not confirmed
    kind: str | None = None
    kind_reason: str | None = None
    kind_order: list = field(default_factory=list)     # the threads in the order their calls start (a scheduling race)
    # Post-decision write-site hints ({step, variable, status, sites}); outside the id hash by
    # construction (the hash inputs are enumerated explicitly), so it moves no verdict, kind, or id
    diagnostics: list = field(default_factory=list)
    # branch notes ({step, action, status: model-only | code-only, ...}; ``branches.branch_notes``), filled
    # after the verdict and outside the id hash, as ``diagnostics``: they report, they decide nothing
    branch_notes: dict = field(default_factory=dict)
    # stub guard: the confirmed spec:cfg, linking a finding to its proving
    # artifact (outside the id hash: the hash inputs are enumerated explicitly)
    spec: str | None = None
    cfg: str | None = None
    # the smallest numeric bounds at which a confirmed violation still reproduces (falsify.minimise_bounds,
    # MinimisedBounds as a dict); filled after the verdict, outside the id hash: it reports, it decides nothing
    minimal_bounds: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# ----------------------------------------------------------------------------- the schedule

@dataclass
class _Step:
    k: int                    # schedule index
    thread: str
    step: str
    action: str
    changed: list[str]        # variables the step changed (pc and ghosts excluded)
    mentions: list[str]       # variables the action's definition names
    state: int                # trace index of the state after the step
    same: list[str] = field(default_factory=list)   # primed unconditionally, but the value did not change


ONE_ACTOR = "actor"


def _pcs(values: dict, pc_var: str) -> dict[str, str]:
    """Thread -> pc label. TLC prints a function as ``(a :> "x" @@ b :> "y")`` or ``[a |-> "x"]``, and one
    whose domain is 1..n as a sequence ``<<"x", "y">>`` (threads 1..n)."""
    raw = values.get(pc_var, "").strip()
    one = re.fullmatch(r'"(\w+)"', raw)
    if one:                                   # a scalar pc is one actor's
        return {ONE_ACTOR: one.group(1)}
    if raw.startswith("<<") and raw.endswith(">>"):
        items = re.findall(r"\"?(\w+)\"?", raw[2:-2])
        return {str(i): v for i, v in enumerate(items, 1)}
    return dict(re.findall(r"\"?(\w+)\"?\s*(?:\|->|:>)\s*\"?(\w+)\"?", raw))


_INIT_LIT = re.compile(r'\s*(-?\d+(?:\.\d+)?|"[^"]*"|TRUE|FALSE)\s*')


def _tla_literal(text: str):
    """A TLA+ literal's value (an int, a string, a bool), ``("all", v)`` for a sequence or a function that maps every
    element to one literal (``<<0, 0>>``, ``[x \\in S |-> 0]``), else None."""
    m = _INIT_LIT.fullmatch(text)
    if m:
        t = m.group(1)
        return t == "TRUE" if t in ("TRUE", "FALSE") else t[1:-1] if t.startswith('"') else float(t)
    seq = re.fullmatch(r"\s*<<(.*)>>\s*", text, re.S)
    if seq:
        vals = [_tla_literal(x) for x in seq.group(1).split(",")] if seq.group(1).strip() else []
        first = vals[0] if vals else None
        ok = first is not None and not isinstance(first, tuple) and all(x == first for x in vals)
        return ("all", first) if ok else None
    fn = re.fullmatch(r"\s*\[\s*\w+\s*\\in\s*[^|]+\|->\s*(.+?)\s*\]\s*", text, re.S)
    if fn:
        v = _tla_literal(fn.group(1))
        return ("all", v) if v is not None and not isinstance(v, tuple) else None
    return None


def _tla_empty(text: str):
    """A TLA+ empty collection's kind: ``"seq"`` for ``<<>>``, ``"set"`` for ``{}``, else None. Counts
    (``0`` for an empty dict) are not read: a count abstracts the container, and the abstraction is the
    agent's, not the code's."""
    s = text.strip()
    if s == "<<>>":
        return "seq"
    if s == "{}":
        return "set"
    return None


def _py_empty(node):
    """An ``__init__`` store of an empty container's kind: ``[]``/``()``/``list()``/``tuple()`` are ``"seq"``;
    ``{}``/``dict()``/``set()`` are ``"set"`` (a dict and a set are both empty here; the model's ``{}`` is a
    set, and emptiness is what is compared, not the type). Bare calls only; anything else is None."""
    if isinstance(node, (ast.List, ast.Tuple)) and not node.elts:
        return "seq"
    if isinstance(node, ast.Set) and not node.elts:
        return "set"
    if isinstance(node, ast.Dict) and not node.keys:
        return "set"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.args and not node.keywords:
        if node.func.id in ("list", "tuple"):
            return "seq"
        if node.func.id in ("dict", "set"):
            return "set"
    return None


def _py_fresh_lock(node):
    """Whether an ``__init__`` store constructs a fresh lock: ``threading.Lock()``/``threading.RLock()``
    with no arguments, which starts unheld. Bare ``Lock()`` (possibly user-defined) and anything else
    are not read."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
        and isinstance(node.func.value, ast.Name) and node.func.value.id == "threading" \
        and node.func.attr in ("Lock", "RLock") and not node.args and not node.keywords


def _py_literal(node):
    """What an ``__init__`` store's value is, in ``_tla_literal``'s terms: a literal, or ``("all", v)`` for a list or
    tuple comprehension whose element is a literal (wrapped in ``tuple(...)``/``list(...)`` or not), or a tuple or
    list display of one literal; else None."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tuple", "list") \
            and len(node.args) == 1 and not node.keywords:
        node = node.args[0]
    if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
        v = _py_literal(node.elt)
        return ("all", v) if v is not None and not isinstance(v, tuple) else None
    if isinstance(node, (ast.Tuple, ast.List)) and node.elts:          # (0., 0., 0.)
        vs = [_py_literal(e) for e in node.elts]
        ok = vs[0] is not None and not isinstance(vs[0], tuple) and all(x == vs[0] for x in vs)
        return ("all", vs[0]) if ok else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        node = ast.Constant(-node.operand.value)
    if isinstance(node, ast.Constant) and node.value is not None:
        v = node.value
        return v if isinstance(v, (bool, str)) else float(v) if isinstance(v, (int, float)) else None
    return None


def _init_checks(index: CodeIndex, mod) -> list:
    """For each ``@code`` attribute variable (``module.Class.attr``) whose Init conjunct sets a
    readable start, the owner class's ``__init__`` stores of ``self.attr``. Decided: equal literals pass and
    different literals mismatch; an empty container on both sides of the same kind passes, against a
    nonempty literal it mismatches; a fresh ``threading.Lock()``/``RLock()`` passes against ``FALSE`` and
    mismatches anything else readable. No store, several stores, parameters, other calls, cross-kind
    empties, counts standing for containers, and bare ``Lock()`` leave it uncertain."""
    init = mod.definitions.get("Init")
    if init is None:
        return []
    starts = {}
    for part in top_level_conjuncts(init.body):
        m = re.fullmatch(r"\s*(\w+)\s*=\s*(.+?)\s*", part, re.S)
        if m and m.group(1) in mod.variables:
            starts[m.group(1)] = (m.group(2), _tla_literal(m.group(2)), _tla_empty(m.group(2)))
    out = []
    for v, (text, want, want_empty) in sorted(starts.items()):
        refs = mod.declaration_tags.get(v, (0, None))[1]
        refs = list(refs.code) if refs is not None else []
        if (want is None and want_empty is None) or len(refs) != 1 or refs[0].count(".") < 2:
            continue
        cls, attr = refs[0].rsplit(".", 1)
        sym = index.symbols.get(cls)
        if sym is None or sym.kind != "class":
            continue
        try:
            tree = index.source_ast(sym.file)
        except SyntaxError:
            continue
        node = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.lineno == sym.start), None)
        ctor = next((n for n in (node.body if node else []) if isinstance(n, ast.FunctionDef) and n.name == "__init__"),
                    None)
        stores = [(a.lineno, a.value) for a in (ast.walk(ctor) if ctor else []) if isinstance(a, ast.Assign)
                  for t in a.targets if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                  and t.value.id == "self" and t.attr == attr]
        where = f"{sym.file}:{stores[0][0]}" if stores else sym.file
        if len(stores) != 1:
            out.append(Check("init", "uncertain", f"the spec starts {v} at {text}; {cls}.__init__ has "
                             f"{len(stores) or 'no'} store(s) of self.{attr}, so where the object starts is not read",
                             {"variable": v}))
            continue
        got, got_empty, got_lock = _py_literal(stores[0][1]), _py_empty(stores[0][1]), \
            _py_fresh_lock(stores[0][1])
        if got is not None and want is not None:
            if got == want:
                out.append(Check("init", "pass", f"{v} starts at {text}, as {cls}.__init__ stores at {where}",
                                 {"variable": v}))
            else:
                out.append(Check("init", "mismatch", f"the spec starts {v} at {text}; {cls}.__init__ stores "
                                 f"{ast.unparse(stores[0][1])} at {where}", {"variable": v}))
        elif got_empty is not None and want_empty is not None:
            if got_empty == want_empty:
                out.append(Check("init", "pass", f"{v} starts empty ({text}), as {cls}.__init__ stores at {where}",
                                 {"variable": v}))
            else:
                out.append(Check("init", "uncertain", f"the spec starts {v} at {text}; {cls}.__init__ stores an "
                                 f"empty {got_empty} at {where}, a different kind of empty, so the start is not read",
                                 {"variable": v}))
        elif got_empty is not None and want is not None:
            out.append(Check("init", "mismatch", f"the spec starts {v} at {text}; {cls}.__init__ stores an empty "
                             f"container at {where}", {"variable": v}))
        elif got is not None and want_empty is not None:
            out.append(Check("init", "mismatch", f"the spec starts {v} empty ({text}); {cls}.__init__ stores "
                             f"{ast.unparse(stores[0][1])} at {where}", {"variable": v}))
        elif got_lock and want is False:
            out.append(Check("init", "pass", f"{v} starts at {text}, as {cls}.__init__ stores a fresh lock at "
                             f"{where}", {"variable": v}))
        elif got_lock and (want is not None or want_empty is not None):
            out.append(Check("init", "mismatch", f"the spec starts {v} at {text}; {cls}.__init__ stores a fresh "
                             f"(unheld) lock at {where}", {"variable": v}))
        else:
            out.append(Check("init", "uncertain", f"the spec starts {v} at {text}; {cls}.__init__ stores a value that "
                             f"is not a literal at {where}", {"variable": v}))
    return out


def schedule_of(run: TLCRun, mod, *, pc_var: str = "pc") -> list[_Step]:
    sat = {n for n, d in mod.definitions.items() if d.tags.saturation}
    ghosts = mod.ghosts()
    out, prev = [], None
    for state in run.trace:
        if prev is None:
            prev = state
            continue
        if state.action in ("Init", "Stuttering") or state.action in sat:
            prev = state
            continue
        before, after = _pcs(prev.values, pc_var), _pcs(state.values, pc_var)
        if len(state.args) == 1:
            thread = str(state.args[0]).strip('"')      # TLC names the actor itself: <Read("a") ...>
        else:
            moved = [t for t in after if after[t] != before.get(t)]
            if len(moved) != 1:
                raise ConfirmRefused(f"step {state.index} ({state.action}) changed the pc of {moved or 'no'} "
                                     f"thread(s); it cannot be attributed to one thread of {pc_var!r}")
            thread = moved[0]
        changed = {v for v in state.values if v != pc_var and v not in ghosts and state.values[v] != prev.values.get(v)}
        d = mod.definitions.get(state.action)
        same: set[str] = set()
        if d is not None:
            # also a write that leaves the value as it was (tmp' = 0 when tmp is 0), when it is unconditional:
            # primed in a top-level conjunct with no IF/CASE/disjunction (a branch may not be the one taken);
            # x' = x is UNCHANGED x spelled out, not a write. Such a write is checked like any other, and a
            # failed check of it stays failed; ``same`` only lets the reason say the value did not change.
            for part in top_level_conjuncts(d.body):
                if not re.search(r"\b(IF|CASE)\b|\\/", part) and not re.fullmatch(r"\s*(\w+)'\s*=\s*\1\s*", part):
                    same |= ((primed_variables(part) & set(mod.variables)) - {pc_var} - ghosts) - changed
        changed = sorted(changed | same)
        mentions = sorted((identifiers(d.body) & set(mod.variables)) - {pc_var} - ghosts) if d else list(changed)
        out.append(_Step(len(out), thread, state.action.lower(), state.action, changed, mentions,
                         state.index, sorted(same)))
        prev = state
    return out


# ----------------------------------------------------------------------------- code queries

class _Code:
    """The static facts, read for one confirmation."""

    def __init__(self, index: CodeIndex, facts):
        self.index, self.facts = index, facts
        self.eng = getattr(facts, "_engine", None)
        self.fns = facts.functions or {}
        # calls the facts leave unresolved that confirm resolves itself; (function, call span) -> targets
        self.more: dict[tuple[str, tuple], list[str]] = {}
        if self.eng is not None and getattr(self.eng, "e", None) is not None:
            self.fns = _with_more_targets(self, self.fns)
        self._closure: dict[str, set[str]] = {}
        self._writes: dict[str, set[str]] = {}
        self._accs: dict[str, list[dict]] = {}
        self._blocking: dict[str, list[tuple[int, str]]] = {}
        self._blocks: dict[str, list | None] = {}

    def lines_of(self, q: str) -> tuple[int, int]:
        fn = self.eng.e.fns[q]
        return fn.node.lineno, fn.node.end_lineno or fn.node.lineno

    def calls(self, q: str, lo: int, hi: int) -> list[tuple[int, list[str], str]]:
        """(line, targets, status) of the calls on lines lo..hi-1 of q."""
        return [(c["line"], c["targets"], c["status"]) for c in self.fns.get(q, {}).get("calls", [])
                if lo <= c["line"] < hi]

    def callees(self, q: str) -> set[str]:
        """Every project function q reaches through calls (q excluded unless recursive)."""
        if q in self._closure:
            return self._closure[q]
        seen, work = set(), [t for c in self.fns.get(q, {}).get("calls", []) for t in c["targets"]]
        while work:
            g = work.pop()
            if g in seen or g not in self.fns:
                continue
            seen.add(g)
            work += [t for c in self.fns[g]["calls"] for t in c["targets"]]
        self._closure[q] = seen
        return seen

    def accesses(self, q: str) -> list[dict]:
        """The facts' accesses of q, plus the writes they may not record (``_extra_writes``)."""
        if q not in self._accs:
            own = list(self.fns.get(q, {}).get("accesses", []))
            seen = {(a["state"], a["line"]) for a in own if a["rw"] == "write"}
            own += [a for a in _extra_writes(self, q) if (a["state"], a["line"]) not in seen]
            self._accs[q] = own
        return self._accs[q]

    def writes_of(self, q: str) -> set[str]:
        """State items q writes itself or through its callees."""
        if q not in self._writes:
            fs = {q} | self.callees(q)
            self._writes[q] = {a["state"] for f in fs for a in self.accesses(f) if a["rw"] == "write"}
        return self._writes[q]

    def blocking_calls(self, q: str) -> list[tuple[int, str, int]]:
        """(line, text, last line) of each call in q's own body that blocks (``_blocking_calls``)."""
        if q not in self._blocking:
            self._blocking[q] = _blocking_calls(self, q)
        return self._blocking[q]

    def blocking_lines(self, q: str) -> list[tuple[int, str]]:
        """(line, text) of each call in q's own body that blocks, itself (``blocking_calls``) or in the
        project functions it calls, transitively ("f() (blocks in x.wait())")."""
        if q in self._blocks:
            return self._blocks[q] or []
        self._blocks[q] = None                      # in progress: a recursive call adds nothing
        out = [(ln, text) for ln, text, _ in self.blocking_calls(q)]
        for c in self.fns.get(q, {}).get("calls", []):
            if c.get("status", "").startswith("arg:"):
                continue                           # a function passed as an argument, not called here
            for t in c["targets"]:
                inner = self.blocking_lines(t) if t in self.fns and t != q else []
                if inner:
                    out.append((c["line"], f"{c.get('text') or t}() (blocks in {inner[0][1]})"))
                    break
        self._blocks[q] = sorted(set(out))
        return self._blocks[q]

    def path_call(self, src: str, dst: str, min_line: int | None = None, max_line: int | None = None):
        """The line in ``src`` of a call that leads (through calls) to ``dst``, within the line bounds;
        and whether the path passes through other frames. None when no such call."""
        best = None
        for c in self.fns.get(src, {}).get("calls", []):
            if (min_line is not None and c["line"] < min_line) or (max_line is not None and c["line"] > max_line):
                continue
            if str(c.get("status", "")).startswith("arg:"):
                continue                           # a function passed as an argument is not called there
                                                   # (``ProcessWatcher(p, self._restart_process)``)
            for t in c["targets"]:
                if t == dst:
                    return c["line"], False
                if t in self.fns and dst in self.callees(t) and best is None:
                    best = (c["line"], True)
        return best

    def model_of(self, q: str, ctxs: set[str], others: set[str] | None = None) -> str:
        return self.switch_model(q, ctxs, others)[0]

    def switch_model(self, q: str, ctxs: set[str], others: set[str] | None, loop: str | None = None) -> tuple[str, str]:
        """(model, why) for a pause of the thread at a point of ``q``: the switch rules depend on where the paused
        step runs (``ctxs``) AND where the interrupting steps run (``others``, the union of their contexts).

        ``loop``: the paused thread and every interrupting thread are tasks of one event loop, declared with
        ``@loop`` and checked against the code (``_loop_check``): the asyncio rules, with that reason.

        A cooperative rule (asyncio: only at await/yield; gevent/eventlet: only at a blocking call) holds only when
        every interrupting step runs where the paused code runs: on the same execution context (one event loop,
        one hub). A step on another OS-thread context interrupts at the GIL's switch points, whatever the paused
        code is, so a coroutine is then judged by thread rules (a selector that
        drives its coroutines on its own thread while ``request_update`` runs on another). Unknown or mixed contexts
        never pick a cooperative model: they get thread rules, which have more switch points and so refute less."""
        if loop:
            return "asyncio", loop
        fn = self.eng.e.fns.get(q)
        is_async = fn is not None and fn.is_async
        ctxs, others = set(ctxs or ()), set(others or ())
        own = {c: self.facts.context(c) for c in sorted(ctxs)}
        oth = {c: self.facts.context(c) for c in sorted(others)}
        what = f"coroutine {q}" if is_async else q
        if not own or not oth or any(v is None for v in own.values()) or any(v is None for v in oth.values()):
            if is_async:
                return "threads", (f"{what} is a coroutine, but where it or the interrupting steps run is not known "
                                   "(an execution context the static facts do not list): judged by the GIL's thread "
                                   "rules, never the asyncio rules")
            return "threads", ""
        own_models = {v.model for v in own.values()}
        oth_models = {v.model for v in oth.values()}
        only = next(iter(own.values()))
        same = (len(own) == 1 and set(oth) == set(own) and only.kind != "caller" and len(only.evidence) <= 1)
        if is_async:
            if same:
                return "asyncio", (f"{what} and the interrupting steps run on one execution context "
                                   f"({next(iter(own))}): another step runs there only when the coroutine suspends")
            if own_models == {"asyncio"} and oth_models == {"asyncio"} and \
                    not any(v.kind == "caller" for v in list(own.values()) + list(oth.values())):
                return "asyncio", (f"{what} and the interrupting steps run only as asyncio tasks or callbacks "
                                   f"({', '.join(sorted(set(own) | set(oth)))}); assumes one event loop runs them all")
            def names(xs):
                xs = sorted(xs)
                return ", ".join(xs[:3]) + (f" and {len(xs) - 3} more" if len(xs) > 3 else "")
            where = (f"it runs on {names(own)} and an interrupting step on {names(oth)}" if set(oth) != set(own) else
                     f"it and the interrupting steps run on {names(own)}, which stand for more than one OS thread")
            return "threads", (f"{what} is a coroutine, but {where}, not one event loop: another OS thread switches it "
                               "at the GIL's switch points, so thread rules apply, not the asyncio rules")
        if len(own_models) == 1:
            m = next(iter(own_models))
            if m == "threads":
                return "threads", ""
            if same or oth_models == {m}:
                return m, ""
            return "threads", (f"{q} runs on a {m} context ({', '.join(sorted(own))}) but an interrupting step runs "
                               f"on {', '.join(sorted(oth))} ({', '.join(sorted(oth_models))}): thread rules apply, "
                               f"not the {m} rules")
        return "threads", ""

    def blocking_call_on(self, q: str, line: int) -> str | None:
        """The text of a call on ``line`` of q that blocks: itself (``_blocking_calls``: the facts' blocking
        calls when they list them, else the known blocking library calls) or through the project
        functions it calls (``executor.shutdown()`` in a project wrapper). None when none does."""
        own = [(lo, hi, text) for lo, text, hi in self.blocking_calls(q)]
        for lo, hi, text in own:
            if lo <= line <= hi:
                return text
        fn = self.eng.e.fns.get(q)
        spans = {}
        if fn is not None:
            for n in _own_nodes(fn.node):
                if isinstance(n, ast.Call):
                    spans.setdefault(n.lineno, max(spans.get(n.lineno, 0), n.end_lineno or n.lineno))
        for ln, text in self.blocking_lines(q):
            if ln <= line <= spans.get(ln, ln):
                return text
        return None

    def local_writes(self, q: str, name: str, lo: int, hi: int) -> bool:
        """Does q write its local ``name`` on lines lo..hi-1: an assignment to it, or a mutation of the object
        it holds (``name[k] = v``, ``name.append(x)``, ``heapq.heappush(name, x)``, ``name.set()`` on an
        Event)?"""
        fn = self.eng.e.fns.get(q)
        if fn is None:
            return False
        e = self.eng.e

        def is_it(x):
            return isinstance(x, ast.Name) and x.id == name

        stack = list(fn.node.body)
        while stack:
            n = stack.pop()
            if lo <= getattr(n, "lineno", -1) < hi:
                if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store):
                    return True
                if isinstance(n, ast.Subscript) and isinstance(n.ctx, (ast.Store, ast.Del)) and is_it(n.value):
                    return True
                if isinstance(n, ast.Call):
                    if isinstance(n.func, ast.Attribute) and n.func.attr in _MUTATING - {"get"} and is_it(n.func.value):
                        return True
                    if isinstance(n.func, ast.Attribute) and n.func.attr == "set" and not n.args and \
                            is_it(n.func.value) and (not e.types(n.func.value, fn) or _is_event(e, n.func.value, fn)):
                        return True                # an Event (or a value of unknown class) the spec says it holds
                    hit = _first_arg_mutation(e, fn, n)
                    if hit is not None and is_it(hit[0]):
                        return True
            for c in ast.iter_child_nodes(n):
                if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    stack.append(c)
        return False


@dataclass
class _Loc:
    step: str
    file: str
    line: int
    func: str | None
    source: str


def _segments(code: _Code, a: _Loc, b: _Loc | None) -> tuple[list[tuple[str, int, int]], str]:
    """The code a thread runs from location ``a`` up to location ``b`` (exclusive), as (function, first
    line, line after the last) segments, and how they were found."""
    f1, l1 = a.func, a.line
    lo1, hi1 = code.lines_of(f1)
    if b is None or b.func is None:
        return [(f1, l1, hi1 + 1)], "to the function's exit (no next location)"
    f2, l2 = b.func, b.line
    lo2, hi2 = code.lines_of(f2)
    if f1 == f2:
        if l1 < l2:
            return [(f1, l1, l2)], "within one function"
        loop = _loop_at(code, f1, l1) if l1 == l2 else None
        if loop is not None:
            # one iteration: from the location to the loop's end, through its back-edge, and from the loop's
            # header back to the location
            return [(f1, l1, (loop.end_lineno or loop.lineno) + 1), (f1, loop.lineno, l2)], \
                f"one iteration of the loop at line {loop.lineno}, through its back-edge"
        if l1 == l2 and a.step == b.step:
            # the same step again on the same line is a second call of the function (a handler
            # taken twice), not a split statement: the region is the rest of the first call
            # and the start of the second
            return [(f1, l1, hi1 + 1), (f1, lo1, l2)], "a second call of the function (the same step again)"
        if l1 == l2:
            # Two steps anchored on one line outside a loop are two accesses of one
            # statement (a load and the call that uses it, split into two actions), not a
            # second call of the function: the region is the line itself. The wrapped
            # reading let any switch point in the whole function serve the pause between
            # them (a blocking constructor call above the append line, say).
            return [(f1, l1, l1 + 1)], "one statement (both locations on one line)"
        return [(f1, l1, hi1 + 1), (f1, lo1, l2)], "around a loop or a second call of the function"
    down = code.path_call(f1, f2, min_line=l1)
    if down is not None:
        c, _ = down
        segs = [(f1, l1, c + 1), (f2, lo2, l2)]
        return segs, f"{f1} calls into {f2} at line {c}"
    up = code.path_call(f2, f1, max_line=l2)
    if up is not None:
        c, _ = up
        return [(f1, l1, hi1 + 1), (f2, c, l2)], f"{f1} returns into {f2} (called at line {c})"
    return [(f1, l1, hi1 + 1), (f2, lo2, l2)], "unrelated functions: the region is over-approximated"


def _region_writes(code: _Code, segs) -> tuple[set[str], int, list[str]]:
    """State items written in the segments (transitively through their calls), the number of calls
    there the facts could not resolve, and the functions run."""
    out, unresolved, ran = set(), 0, []
    for q, lo, hi in segs:
        ran.append(q)
        out |= {a["state"] for a in code.accesses(q) if a["rw"] == "write" and lo <= a["line"] < hi}
        for line, targets, status in code.calls(q, lo, hi):
            if status not in ("proj", "ext") and not status.startswith("arg:") and not targets:
                unresolved += 1
            for t in targets:
                if t in code.fns:
                    out |= code.writes_of(t)
                    ran.append(t)
    return out, unresolved, ran


def _accesses_in(code: _Code, segs, states: set[str], last: bool, reach: tuple | None = None):
    """(function, line) of the last (or first) access in the segments of any of ``states``, an access
    inside a callee counted at the line of its call.

    With ``reach`` = (function, line) of the thread's next location, the last access must be one
    the thread can still go on from to that location: an access on a branch that returns early (the
    ``set_exception(...); return`` arms of a ``_call``) is not on the path the counterexample
    took, so it cannot bound the pause window."""
    hits = []
    for order, (q, lo, hi) in enumerate(segs):
        for a in code.accesses(q):
            if lo <= a["line"] < hi and a["state"] in states:
                hits.append((order, a["line"], q))
        for line, targets, _ in code.calls(q, lo, hi):
            if any(t in code.fns and ({a["state"] for f in ({t} | code.callees(t))
                                       for a in code.accesses(f)} & states) for t in targets):
                hits.append((order, line, q))
    if not hits:
        return None
    if last and reach is not None:
        for o, line, q in sorted(hits, reverse=True):
            if q != reach[0] or not _no_path(code, q, line, reach[1]):
                return q, line
        return None
    o, line, q = max(hits) if last else min(hits)
    return q, line


def _no_path(code: _Code, q: str, line_a: int, line_b: int) -> bool:
    """True only when the facts say no path in q leads from line_a to line_b."""
    ok, why = code.facts.switch_window(q, line_a, line_b)
    return ok is None and "no path" in why


def _region_accesses(code: _Code, segs) -> list[tuple[int, int, str, str, str]]:
    """(segment, line, function, state, read/write) of every access the segments make, an access inside
    a callee counted at the line of its call."""
    out = []
    for order, (q, lo, hi) in enumerate(segs):
        out += [(order, a["line"], q, a["state"], a["rw"]) for a in code.accesses(q) if lo <= a["line"] < hi]
        for line, targets, _ in code.calls(q, lo, hi):
            for t in targets:
                if t in code.fns:
                    out += [(order, line, q, a["state"], a["rw"]) for f in ({t} | code.callees(t))
                            for a in code.accesses(f)]
    return out


def _after(segs, p) -> tuple[int, int]:
    """The position (segment, line) of point p = (function, line) in the segments (its last segment)."""
    return max((o for o, (q, lo, hi) in enumerate(segs) if q == p[0] and lo <= p[1] < hi), default=0), p[1]


_SNAPSHOT_CALLS = frozenset({"list", "dict", "set", "tuple", "frozenset", "sorted", "copy", "deepcopy"})


def _snapshot_call(code: _Code, q: str, line: int) -> str | None:
    """The text of a snapshot-copy call on ``line`` of q (``list(...)``, ``x.copy()``, ...), or None.
    Only unresolved (external) calls count: a call resolved to project code is not the builtin idiom.
    ``reversed``/``iter``/comprehensions are deliberately excluded: they traverse live state."""
    for c in code.fns.get(q, {}).get("calls", []):
        if c.get("line") != line:
            continue
        text = c.get("text") or ""
        if text.split(".")[-1] not in _SNAPSHOT_CALLS:
            continue
        if any(t in code.fns for t in c.get("targets") or []):
            continue
        return text
    return None


def _snapshot_severed(code: _Code, p, paused_segs, inter_segs) -> str | None:
    """The tail branch says the paused thread can park after its step — but when its step's
    read of interfered state feeds a snapshot copy, the copy severs later traversal from the live
    object: no pause after it can expose an interrupting write, so a claimed live observation is
    impossible there. (A plain read keeps the pass: staleness between the check and an unmodelled
    use is still served; and an interrupting step that reads what the paused thread wrote — the
    pika shape — is unaffected.) The reason, or None when the pass stands."""
    paused = _region_accesses(code, paused_segs)
    preads = {a for _, _, _, a, rw in paused if rw == "read"}
    pwrites = {a for _, _, _, a, rw in paused if rw == "write"}
    inter = [x for s in inter_segs for x in _region_accesses(code, s)]
    ireads = {a for _, _, _, a, rw in inter if rw == "read"}
    iwrites = {a for _, _, _, a, rw in inter if rw == "write"}
    interfered = preads & iwrites
    if not interfered or ireads & pwrites:
        return None
    live = {a["state"] for a in code.accesses(p[0]) if a.get("line") == p[1] and a.get("rw") == "read"}
    if not (live & interfered):
        return None
    snap = _snapshot_call(code, p[0], p[1])
    if snap is None:
        return None
    var = sorted(live & interfered)[0]
    return (f"thread snapshots {var} at {p[0]}:{p[1]} ({snap}), and nothing it does after reads {var} "
            f"live, so pausing it there cannot expose an interrupting write to {var}")


def _tail_conflict(code: _Code, segs, p, others: list) -> tuple[str, int, str] | None:
    """A thread's last modelled step, after its last effect ``p`` = (function, line): the first access it
    makes in the rest of its region (up to its final pc label) that conflicts with an access of the
    interrupting steps ``others`` (the same state, one of the two a write): (function, line, state).
    ``others``: (segments, end) of each, ``end`` the point after which an interrupting step's code is not
    modelled either (its own last effect, when it is its thread's last step), else None. None when nothing
    the thread does there conflicts: it is then not required to pause before the label, since the steps
    after it commute with that code."""
    theirs: dict[str, set[str]] = {}
    for s, end in others:
        cut = _after(s, end) if end is not None else None
        for o, line, _, state, rw in _region_accesses(code, s):
            if cut is None or (o, line) <= cut:
                theirs.setdefault(state, set()).add(rw)
    pos = _after(segs, p)
    tail = sorted(x for x in _region_accesses(code, segs) if (x[0], x[1]) > pos)
    for _, line, q, state, rw in tail:
        if state in theirs and (rw == "write" or "write" in theirs[state]):
            return q, line, state
    return None


def _blocks_after(code: _Code, q: str, line: int, states: set[str], seen: set | None = None):
    """The thread's last access of ``states`` is inside a call made on ``line`` of q: does the call block
    after that access, directly or in a function it calls (``ready.wait()`` after scheduling the work)?
    A blocking call releases the GIL, so the thread can be switched out there. (function, line, text) of
    the blocking call, or None. Lines are compared within a function, so a blocking call later in the
    function counts even on another branch."""
    seen = seen if seen is not None else set()
    for _, targets, status in code.calls(q, line, line + 1):
        if status.startswith("arg:"):
            continue                               # passed as an argument, not called here
        for t in targets:
            if t not in code.fns or t in seen:
                continue
            seen.add(t)
            acc = [a["line"] for a in code.accesses(t) if a["state"] in states]
            for c in code.fns[t].get("calls", []):
                if not c["status"].startswith("arg:") and any(
                        g in code.fns and states & {a["state"] for f in ({g} | code.callees(g)) for a in code.accesses(f)}
                        for g in c["targets"]):
                    acc.append(c["line"])
            if not acc:
                continue
            last = max(acc)
            after = [(ln, text) for ln, text in code.blocking_lines(t) if ln > last]
            if after:
                return t, after[0][0], after[0][1]
            deeper = _blocks_after(code, t, last, states, seen)
            if deeper is not None:
                return deeper
    return None


def _called(code: _Code, q: str) -> set[str]:
    """q and every project function it calls, transitively; a function only passed as an argument (a callback
    handed to a thread or a watcher) is not called there."""
    seen, work = set(), [q]
    while work:
        g = work.pop()
        if g in seen or g not in code.fns:
            continue
        seen.add(g)
        work += [t for c in code.fns[g].get("calls", []) if not str(c.get("status", "")).startswith("arg:")
                 for t in c["targets"]]
    return seen


def _closes_over(code: _Code, q: str, fq: str, name: str) -> bool:
    """Is ``name`` in q the local ``name`` of fq: q is fq, or a function nested in it whose ``name`` is
    fq's (a closure variable, not one q binds itself)?"""
    if q == fq:
        return True
    if not q.startswith(fq + "."):
        return False
    e = code.eng.e
    fn, outer = e.fns.get(q), e.fns.get(fq)
    if fn is None or outer is None:
        return False
    return e.binder(fn, name) is outer


def _handoff_index(code: _Code) -> dict[str, set[str]]:
    """Function -> the contexts it runs in because a callable was handed off to them (an event loop, an
    executor: ``ConcurrencyFacts.handoffs``), for every hand-off target and the functions it calls. Empty when
    the facts list no hand-offs."""
    if getattr(code, "_handoff_ix", None) is not None:
        return code._handoff_ix
    out: dict[str, set[str]] = {}
    get = getattr(code.facts, "handoffs", None)
    if callable(get):
        for q in code.fns:
            for h in get(q) or ():
                ctxs = set(h.get("contexts") or ())
                for t in h.get("targets") or ():
                    for g in {t} | (code.callees(t) if t in code.fns else set()):
                        out.setdefault(g, set()).update(ctxs)
    code._handoff_ix = out
    return out


def _drains(code: _Code, q: str) -> bool:
    """Does q drain an event loop's queue (it runs the callables handed to the loop)?"""
    return any(str(c.get("status", "")).startswith("drain:") for c in code.fns.get(q, {}).get("calls", []))


def _loop_context(code: _Code, reach: dict[str, set[str]]):
    """One modelled thread whose steps are an event loop's drain function and callables queued to that loop
    (or code they call) runs on one context: the loop's. ``reach``: each step function's contexts. Returns
    (contexts, why) when the facts list hand-offs and the steps' contexts agree once a step function that only
    the caller context reaches (a public function, which a queued callable may call on the loop's thread) is
    set aside; else None."""
    ix = _handoff_index(code)
    if not ix:
        return None
    looped = [f for f in reach if f in ix or _drains(code, f)]
    if not looped:
        return None
    sets, aside = [], []
    for f, r in reach.items():
        if not r:
            continue
        if r == {"caller"} and f not in ix and not _drains(code, f):
            aside.append(f)
            continue
        sets.append(r | ix.get(f, set()))
    inter = set.intersection(*sets) if sets else set()
    inter.discard("caller")
    if not inter:
        return None
    why = (f"its steps run callables handed off to another context (an event loop's queue, an executor, a "
           f"thread) or the code that runs them ({', '.join(sorted(looped))}): one context, {', '.join(sorted(inter))}")
    if aside:
        why += (f"; {', '.join(sorted(aside))}, reached only from the caller context, is assumed to be called there "
                "by the queued work")
    return inter, why


def _own_nodes(node):
    """The nodes of a function's own body: nested functions, classes and lambdas excluded."""
    stack = list(node.body)
    while stack:
        n = stack.pop()
        yield n
        for c in ast.iter_child_nodes(n):
            if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                stack.append(c)


def _loop_at(code: _Code, q: str, line: int):
    """The innermost loop (for, async for, while) of q's own body that spans ``line``, or None."""
    fn = code.eng.e.fns.get(q)
    if fn is None:
        return None
    best = None
    for n in _own_nodes(fn.node):
        if isinstance(n, (ast.For, ast.AsyncFor, ast.While)) and n.lineno <= line <= (n.end_lineno or n.lineno):
            if best is None or n.lineno >= best.lineno:
                best = n
    return best


# ----------------------------------------------------------------------------- writes and blocking calls the
# facts may not record (each used only when the facts do not provide it: absent means the rule below)

# module functions that mutate their first argument (a list used as a heap or kept sorted)
_FIRST_ARG_MUTATORS = {"heapq": {"heappush", "heappop", "heapify", "heapreplace", "heappushpop"},
                       "bisect": {"insort", "insort_left", "insort_right"}}
# library classes whose method blocks the calling thread: method -> class names (the last segment)
_BLOCKING_METHODS = {
    "shutdown": {"ThreadPoolExecutor", "ProcessPoolExecutor", "InterpreterPoolExecutor", "Executor"},
    "join": {"Thread", "Timer", "Process", "Queue", "JoinableQueue", "Pool", "ThreadPool"},
    "get": {"Queue", "LifoQueue", "PriorityQueue", "SimpleQueue", "JoinableQueue"},
    "put": {"Queue", "LifoQueue", "PriorityQueue", "JoinableQueue"},
    "result": {"Future"},
    "exception": {"Future"},
    "wait": {"Event", "Condition", "Barrier", "Popen"},
    "wait_for": {"Condition"},
    "acquire": {"Lock", "RLock", "Condition", "Semaphore", "BoundedSemaphore", "allocate_lock", "LockType"},
    "__enter__": {"Lock", "RLock", "Condition", "Semaphore", "BoundedSemaphore", "allocate_lock", "LockType"},
    "communicate": {"Popen"},
    "accept": {"socket"}, "recv": {"socket"}, "recv_into": {"socket"}, "recvfrom": {"socket"},
    "sendall": {"socket"}, "connect": {"socket"},
}
# library functions that block (by the module path the call resolves to)
_BLOCKING_FUNCTIONS = {"time.sleep", "select.select", "concurrent.futures.wait", "os.waitpid", "os.wait",
                       "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output"}
# a method of these names blocks even when its receiver's class is not known
_BLOCKING_ANY = {"wait", "wait_for", "acquire", "join", "result"}


def _const_false(x) -> bool:
    """A literal ``False`` or ``0``."""
    return isinstance(x, ast.Constant) and x.value is not None and not isinstance(x.value, str) and not x.value


def _non_blocking_form(c: ast.Call, method: str) -> bool:
    """``acquire(False)``, ``get(block=False)``, ``put(x, False)``, ``shutdown(wait=False)``: the call
    returns at once."""
    kw = {k.arg: k.value for k in c.keywords if k.arg}
    if method in ("acquire", "__enter__"):
        return _const_false(kw.get("blocking")) or bool(c.args and _const_false(c.args[0]))
    if method == "get":
        return _const_false(kw.get("block")) or bool(c.args and _const_false(c.args[0]))
    if method == "put":
        return _const_false(kw.get("block")) or (len(c.args) > 1 and _const_false(c.args[1]))
    if method == "shutdown":
        return _const_false(kw.get("wait")) or bool(c.args and _const_false(c.args[0]))
    return False


def _class_names(e, ts) -> set[str]:
    """The library class names a receiver may be: its external types, and the library bases of its
    project classes."""
    out = set()
    for t in ts:
        if t.startswith("ext:"):
            out.add(t[4:].rsplit(".", 1)[-1])
        elif t in e.classes:
            for k in e.mro(t):
                out |= {b.split(".")[-1] for b in getattr(e.classes.get(k), "ext_bases", []) or []}
    return out


def _blocking_call(e, fn, c: ast.Call) -> str | None:
    """The text of ``c`` when it is a library call that blocks the calling thread, else None. By the
    receiver's class when the facts know it (``_BLOCKING_METHODS``), by the function's module path
    (``_BLOCKING_FUNCTIONS``), else by method name alone for the unambiguous ones (``_BLOCKING_ANY``;
    ``join`` only with no argument or a timeout, never ``sep.join(items)``)."""
    text = ast.unparse(c.func)
    en = e.ext_name(c.func, fn)
    if en and en in _BLOCKING_FUNCTIONS:
        return text
    if not isinstance(c.func, ast.Attribute):
        return None
    from .index.concurrency import _cffi_receiver
    if _cffi_receiver(c.func):
        return text                                # cffi releases the GIL around every C call
    m = c.func.attr
    if m not in _BLOCKING_METHODS or _non_blocking_form(c, m):
        return None
    if e.expr_ref(c.func.value, fn) is not None:
        return None                                # a module or class attribute: handled by name above
    res = e.resolve_call(c, fn)
    if res.targets:
        return None                                # project code: followed through the call graph
    ts = e.types(c.func.value, fn)
    names = _class_names(e, ts)
    if names & _BLOCKING_METHODS[m]:
        return text
    if ts and not all(_factory(t) for t in ts):
        return None                                # a receiver of known class, and another
    if m in _BLOCKING_ANY and (m != "join" or not c.args or
                               (len(c.args) == 1 and isinstance(c.args[0], ast.Constant)
                                and isinstance(c.args[0].value, (int, float)))):
        return text
    return None


def _facts_blocking(code: "_Code", q: str) -> list[dict] | None:
    """The blocking calls q makes in its own body, as the facts list them (``ConcurrencyFacts.blocking_calls``;
    each with at least its line), or None when the facts do not list blocking calls."""
    fn = getattr(code.facts, "blocking_calls", None)
    if callable(fn):
        try:
            got = fn(q, transitive=False)
        except TypeError:
            got = [x for x in fn(q) if not x.get("via")]
        return [x for x in got if isinstance(x, dict) and isinstance(x.get("line"), int)]
    v = code.fns.get(q, {}).get("blocking")
    if isinstance(v, list):
        return [x for x in v if isinstance(x, dict) and isinstance(x.get("line"), int) and not x.get("via")]
    return None


def _blocking_calls(code: "_Code", q: str) -> list[tuple[int, str, int]]:
    """(line, text, last line) of every call in q's own body that blocks the calling thread: the facts' list
    when they give one, else ``_blocking_call`` over q's calls."""
    e = code.eng.e if code.eng is not None else None
    fn = e.fns.get(q) if e is not None else None
    listed = _facts_blocking(code, q)
    if listed is not None:
        ends = {}
        for n in (_own_nodes(fn.node) if fn is not None else ()):
            if isinstance(n, ast.Call):
                ends[n.lineno] = max(ends.get(n.lineno, n.lineno), n.end_lineno or n.lineno)
        def text(x):
            s = str(x.get("call") or x.get("text") or "a blocking call")
            w = x.get("waits_on")
            w = ", ".join(map(str, w)) if isinstance(w, (list, tuple, set)) else w
            return s + (f", waiting on {w}" if w else "")
        return sorted({(x["line"], text(x), ends.get(x["line"], x["line"])) for x in listed})
    if fn is None:
        return []
    out = set()
    for n in _own_nodes(fn.node):
        if isinstance(n, ast.Call):
            text = _blocking_call(e, fn, n)
            if text:
                out.add((n.lineno, text, n.end_lineno or n.lineno))
    return sorted(out)


def _is_event(e, x, fn) -> bool:
    return "Event" in _class_names(e, e.types(x, fn))


def _first_arg_mutation(e, fn, c: ast.Call):
    """(the mutated expression, how) when ``c`` is ``heapq.heappush(x, ...)``, ``bisect.insort(x, ...)``
    or ``ev.set()``/``ev.clear()`` on an Event (a write of the variable holding it); else None."""
    en = e.ext_name(c.func, fn)
    mod, _, name = en.rpartition(".")
    if name in _FIRST_ARG_MUTATORS.get(mod.rsplit(".", 1)[-1], ()) and c.args:
        return c.args[0], f"{mod}.{name}"
    if isinstance(c.func, ast.Attribute) and c.func.attr in ("set", "clear") and not c.args \
            and _is_event(e, c.func.value, fn):
        return c.func.value, f"Event.{c.func.attr}"
    return None


def _extra_writes(code: "_Code", q: str) -> list[dict]:
    """Writes of state items in q's own body made through a call the facts may not count as a write: a
    heap or sorted list mutated by ``heapq``/``bisect`` (their first argument), an Event's ``set()`` or
    ``clear()``."""
    e = code.eng.e if code.eng is not None else None
    fn = e.fns.get(q) if e is not None else None
    if fn is None:
        return []
    out = []
    for n in _own_nodes(fn.node):
        if not isinstance(n, ast.Call):
            continue
        hit = _first_arg_mutation(e, fn, n)
        if hit is None:
            continue
        x, via = hit
        keys, _ = e.state_keys(x, fn)
        keys = keys or e.alias_keys(x, fn)
        out += [{"state": k, "rw": "write", "line": n.lineno, "locks": [], "via": via} for k in keys]
    return out


def _wraps(st: "_Step", nxt: "_Step | None", a: "_Loc | None", b: "_Loc | None") -> bool:
    """The thread pauses twice at one location, and ran code in between: the same action again (a loop
    iteration, or a second call). Its code then goes round, through the loop's back-edge or out of the function
    and in again, never "nowhere" (a ``for`` header reached twice has its loop's
    back-edge between). A step's own effect is not code run between the pauses: different actions on
    one line in a row are one pass of a finer-than-line model, not two iterations."""
    if nxt is None or a is None or b is None or a.func is None or a.func != b.func or a.line != b.line:
        return False
    return nxt.step == st.step


def _switch_wrap(code: _Code, q: str, line: int, model: str) -> tuple[bool | None, str]:
    """Can the thread be switched out while it goes from ``line`` of q round to ``line`` again?"""
    loop = _loop_at(code, q, line)
    if loop is not None:
        if isinstance(loop, ast.AsyncFor):
            return True, f"the thread goes round the async for loop at line {loop.lineno}: its next item is awaited"
        if model == "threads":
            return True, (f"the thread goes round the loop at line {loop.lineno} between its two pauses at line "
                          f"{line}: the loop back-edge (JUMP_BACKWARD) is a switch point")
        return None, (f"the thread goes round the loop at line {loop.lineno}; under {model} a back-edge is not a "
                      "switch point, and the loop body's own switch points were not analysed")
    facts = code.facts
    r = _combine([facts.switch_window(q, line, None, model), facts.switch_window(q, None, line, model)])
    return r[0], f"the thread leaves {q} and calls it again (no loop spans line {line}): {r[1]}"


_LOCK_CTORS = {"Lock", "RLock", "Condition", "Semaphore", "BoundedSemaphore", "allocate_lock"}
_LOCK_METHODS = {"acquire": "acquire", "release": "release", "acquire_lock": "acquire", "release_lock": "release",
                 "__enter__": "acquire", "__exit__": "release"}
_MUTATING = {"append", "extend", "insert", "add", "update", "setdefault", "pop", "popitem", "remove", "discard",
             "clear", "appendleft", "popleft", "extendleft", "rotate", "sort", "reverse", "put", "put_nowait",
             "get", "get_nowait"}


def _lock_uses(code: _Code) -> dict[str, list[tuple[str, str, int, int]]]:
    """Every lock the code uses, by the facts' lock name (``module.Class._lock``): (function, how, first
    line, last line) of each ``with``/``async with`` on it and each ``acquire()``/``release()`` call."""
    if getattr(code, "_locks", None) is not None:
        return code._locks
    e = code.eng.e
    out: dict[str, list] = {}
    for q, fn in e.fns.items():
        for n in _own_nodes(fn.node):
            if isinstance(n, (ast.With, ast.AsyncWith)):
                for it in n.items:
                    for k in e.lock_ids(it.context_expr, fn):
                        out.setdefault(k, []).append((q, "with", n.lineno, n.end_lineno or n.lineno))
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _LOCK_METHODS:
                for k in e.lock_ids(n.func.value, fn):
                    out.setdefault(k, []).append((q, _LOCK_METHODS[n.func.attr], n.lineno, n.lineno))
    code._locks = out
    return out


def _is_lock(code: _Code, fam: set[str], attr: str) -> bool:
    """Does the attribute hold a lock? Built from threading.Lock/RLock/Condition (or a semaphore), or used
    as one: in a ``with`` or with ``acquire()``/``release()`` (the facts' lock rules)."""
    e = code.eng.e
    for c in fam:
        if any(t.split(":")[-1].rsplit(".", 1)[-1] in _LOCK_CTORS for t in getattr(e, "attr_types", {}).get((c, attr), ())):
            return True
    uses = _lock_uses(code)
    return any(f"{c}.{attr}" in uses for c in fam)


def _region_lock_ops(code: _Code, segs, keys: set[str]) -> list[tuple[str, str, int]]:
    """(function, how, line) of each acquire, release, ``with`` entry or exit on one of the locks ``keys``
    that the segments run, transitively through the project functions they call."""
    uses = [(q, how, lo, hi) for k in keys for (q, how, lo, hi) in _lock_uses(code).get(k, [])]
    out = []
    callees: set[str] = set()
    for q, lo, hi in segs:
        for (f, how, a, b) in uses:
            if f != q:
                continue
            if how == "with":
                if lo <= a < hi:
                    out.append((f, "enters a with block on it", a))
                elif lo <= b < hi:
                    out.append((f, "leaves a with block on it", b))
            elif lo <= a < hi:
                out.append((f, f"calls {how}()", a))
        for _, targets, _ in code.calls(q, lo, hi):
            for t in targets:
                if t in code.fns:
                    callees |= {t} | code.callees(t)
    for (f, how, a, _) in uses:
        if f in callees:
            out.append((f, "with" if how == "with" else f"calls {how}()", a))
    return out


def _untyped_writes(code: _Code, segs, fam_attrs: list[tuple[set[str], str]]) -> list[tuple[str, int, str]]:
    """(function, line, text) of each write the segments make (transitively) to an attribute named like one
    of the variable's, on a receiver whose class the facts do not know: it may be the variable's attribute
    or another object's. Writes on a receiver of known class are the facts' (exact) business."""
    e = code.eng.e
    names = {a for _, a in fam_attrs}
    out = []

    def receiver_of(n):
        if isinstance(n, ast.Attribute) and n.attr in names:
            return n.value, n.attr
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Attribute) and n.value.attr in names:
            return n.value.value, n.value.attr
        return None

    def targets(n):
        ts = list(n.targets) if isinstance(n, (ast.Assign, ast.Delete)) else [n.target]
        while ts:
            t = ts.pop()
            if isinstance(t, (ast.Tuple, ast.List)):
                ts += t.elts
            elif isinstance(t, ast.Starred):
                ts.append(t.value)
            else:
                yield t

    def scan(q, lo, hi):
        fn = e.fns.get(q)
        if fn is None:
            return
        for n in _own_nodes(fn.node):
            if not (lo <= getattr(n, "lineno", -1) < hi):
                continue
            hits = []
            if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
                hits = [r for r in map(receiver_of, targets(n)) if r]
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _MUTATING:
                r = receiver_of(n.func.value)
                hits = [r] if r else []
            elif isinstance(n, ast.Call) and (m := _first_arg_mutation(e, fn, n)) is not None:
                r = receiver_of(m[0])
                hits = [r] if r else []
            for recv, attr in hits:
                ts = e.types(recv, fn)
                if (ts and not all(_factory(t) for t in ts)) or e.expr_ref(recv, fn) is not None:
                    # a known class (the facts' exact accesses), or a module/class. The result of a library
                    # function (``heapq.heappop(h)``: an element of the heap) is of a class not known
                    continue
                out.append((q, n.lineno, ast.unparse(n.func if isinstance(n, ast.Call) else n).splitlines()[0]))

    seen = set()
    for q, lo, hi in segs:
        scan(q, lo, hi)
        for _, tg, _ in code.calls(q, lo, hi):
            for t in tg:
                # sorted: the first loose write is reported, and its text enters the confirmation id (the set's
                # order followed PYTHONHASHSEED)
                for g in sorted({t} | code.callees(t)) if t in code.fns else ():
                    if g not in seen:
                        seen.add(g)
                        scan(g, 0, 10 ** 9)
    return out


# ----------------------------------------------------------------------------- @code mapping

@dataclass
class _Map:
    var: str
    states: set[str]          # state items the variable stands for (exact)
    coarse: set[str]          # state items from a function/class/module tag (coarse)
    functions: set[str]       # functions a coarse tag names
    locals: list[tuple[str, str]]   # (function, local name)
    problem: str | None       # why no mapping is possible (uncertain)
    attrs: list[tuple[set[str], str]] = field(default_factory=list)   # (class family, attribute) of each attribute tag
    locks: set[str] = field(default_factory=set)    # lock names, when the tagged attribute holds a lock
    # sync-object names (``mod.Class.attr``), when the tagged attribute holds a threading.Condition, Event,
    # Semaphore or Barrier: the variable models that object's state (its waiters, its flag, its counter)
    sync: set[str] = field(default_factory=set)
    sync_kind: str = ""
    # tagged forms (skeleton item 3): iteration state, ``+=`` temporaries and attribute paths (``_Form``), and the
    # library methods that change state inside a library object (``_Ext``, matched like @external calls)
    forms: list = field(default_factory=list)
    calls: list = field(default_factory=list)


_SYNC_KINDS = {"Condition": "Condition", "Event": "Event", "Semaphore": "Semaphore",
               "BoundedSemaphore": "Semaphore", "Barrier": "Barrier"}
# calls on a synchronisation object that change or observe its state (waiters, flag, counter)
_SYNC_METHODS = {"wait", "wait_for", "notify", "notify_all", "notifyAll", "set", "clear", "is_set", "isSet",
                 "acquire", "release", "__enter__", "__exit__", "reset", "abort"}


def _canonical(code: _Code, state: str) -> str:
    """The state item the facts attribute ``state`` to (one object under two names: the creator's attribute);
    ``state`` itself when the facts know no aliases."""
    canon = getattr(code.facts, "canonical", None)
    if not callable(canon):
        return state
    try:
        return canon(state) or state
    except Exception:  # noqa: BLE001 - older facts: no alias knowledge
        return state


def _sync_kind(code: _Code, fam: set[str], attr: str) -> str:
    """'Condition', 'Event', 'Semaphore' or 'Barrier' when the attribute holds such a threading object (built
    from its constructor, as the facts' attribute types say), else ''."""
    e = code.eng.e
    for c in fam:
        for t in getattr(e, "attr_types", {}).get((c, attr), ()):
            short = str(t).split(":")[-1].rsplit(".", 1)[-1]
            if short in _SYNC_KINDS:
                return _SYNC_KINDS[short]
    return ""


def _local_sync_kind(code: _Code, fq: str, name: str) -> str:
    """'Condition', 'Event', 'Semaphore' or 'Barrier' when local ``name`` of ``fq`` is bound to such a threading
    object's constructor (``lock = threading.Condition(...)``); 'lock' otherwise (a parameter, a Lock)."""
    fn = code.eng.e.fns.get(fq)
    for v in (fn.assigns.get(name, []) if fn is not None else []):
        if isinstance(v, ast.Call):
            f = v.func
            short = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if short in _SYNC_KINDS:
                return _SYNC_KINDS[short]
    return "lock"


def _region_sync_ops(code: _Code, segs, keys: set[str]) -> list[tuple[str, str, int]]:
    """(function, what, line) of each call on one of the sync objects ``keys`` (``_SYNC_METHODS``: wait, notify,
    set, clear, acquire, release ...) and each ``with`` on one, that the segments run (transitively)."""
    e = code.eng.e
    out = []
    for fq, c in _region_call_nodes(code, segs):
        if not (isinstance(c.func, ast.Attribute) and c.func.attr in _SYNC_METHODS):
            continue
        fn = e.fns.get(fq)
        if fn is None:
            continue
        if _on_sync_object(code, fn, c, keys):
            out.append((fq, f"calls {ast.unparse(c.func)}()", c.lineno))
    out += [x for x in _region_lock_ops(code, segs, keys) if x[1].startswith(("enters", "leaves", "with"))]
    return out


def _on_sync_object(code: _Code, fn, c: ast.Call, keys: set[str]) -> bool:
    """Is ``c`` a call on one of the sync objects ``keys`` (its receiver, as the facts name it)?"""
    e = code.eng.e
    recv = c.func.value
    try:
        names, _ = e.state_keys(recv, fn)
        names = list(names) or list(e.alias_keys(recv, fn)) or list(e.lock_ids(recv, fn))
    except Exception:  # noqa: BLE001
        names = []
    return bool((set(names) | {_canonical(code, n) for n in names}) & keys)


# a thread joins a Condition's waiters inside wait() and leaves them inside notify(): calls that straddle a step
_BOUNDARY_SYNC_METHODS = {"wait", "wait_for", "notify", "notify_all", "notifyAll"}


def _boundary_sync_ops(code: _Code, locs: list, keys: set[str]) -> list[tuple[str, str, int]]:
    """(function, what, line) of each ``wait``/``wait_for``/``notify``/``notify_all`` call on one of the sync
    objects ``keys`` made ON the line of one of ``locs`` (the step's own location, and the thread's next location,
    which the region excludes). A thread joins a Condition's waiters inside the ``wait()`` call on the line its
    next step is anchored at (the deadlock rule anchors the blocked label there), so that call is the step's
    write of the waiters as much as the next step's."""
    e = code.eng.e
    out = []
    for loc in locs:
        if loc is None or loc.func is None:
            continue
        fn = e.fns.get(loc.func)
        if fn is None:
            continue
        for c in fn.call_nodes:
            if not (isinstance(c.func, ast.Attribute) and c.func.attr in _BOUNDARY_SYNC_METHODS):
                continue
            if not (c.lineno <= loc.line <= (c.end_lineno or c.lineno)):
                continue
            if _on_sync_object(code, fn, c, keys):
                out.append((loc.func, f"calls {ast.unparse(c.func)}() on line {c.lineno}", c.lineno))
    return out


def _untyped_calls(code: _Code, segs, states: set[str]) -> list[tuple[str, int, str, str]]:
    """(function, line, text, method) of each call the segments make (transitively) of a method on a receiver
    whose class the facts do not know, when some project method of that name writes one of ``states``
    (itself or through its callees): the receiver may be such an object (say,
    ``emitter.stop()`` on an untyped parameter)."""
    if not states:
        return []
    e = code.eng.e
    by_name: dict[str, list[str]] = {}
    for q, f in e.fns.items():
        if getattr(f, "cls", None):
            by_name.setdefault(q.rsplit(".", 1)[-1], []).append(q)
    out = []
    for fq, c in _region_call_nodes(code, segs):
        if not isinstance(c.func, ast.Attribute):
            continue
        fn = e.fns.get(fq)
        if fn is None:
            continue
        try:
            res = e.resolve_call(c, fn)
        except Exception:  # noqa: BLE001
            continue
        if res.targets or (fq, _node_span(c)) in code.more:
            continue                               # resolved by the facts, or by confirm itself
        recv = c.func.value
        ts = e.types(recv, fn)
        if (ts and not all(_factory(t) for t in ts)) or e.expr_ref(recv, fn) is not None:
            continue                               # a receiver of known class, or a module or class
        m = c.func.attr
        cands = [q for q in by_name.get(m, []) if code.writes_of(q) & states]
        if cands:
            out.append((fq, c.lineno, ast.unparse(c.func), ", ".join(sorted(cands)[:2])))
    return out


def _write_sites(code: _Code, states: set[str], segs, cap: int = 5) -> list[dict]:
    """``{func, line}`` writing any of ``states`` outside ``segs``: where the tagged state IS
    written, for the mismatch / untyped-call diagnostic. Same-function sites (outside the span) first,
    then the rest, each sorted, capped. Computed post-decision; it never feeds a verdict."""
    in_span = lambda q, ln: any(g == q and lo <= ln < hi for g, lo, hi in segs)  # noqa: E731
    region_fns = {q for q, _, _ in segs}
    same, other = [], []
    for q in sorted(code.fns):
        for a in code.accesses(q):
            if a["rw"] != "write" or a["state"] not in states or in_span(q, a["line"]):
                continue
            (same if q in region_fns else other).append((q, a["line"]))
    return [{"func": q, "line": ln} for q, ln in sorted(set(same)) + sorted(set(other))][:cap]


# ----------------------------------------------------------------------------- calls confirm resolves
#
# The facts leave some calls unresolved that confirm can resolve from the code, provided every value involved is
# known; an unknown one keeps the call unresolved (and so ``uncertain``), never a guess:
# - a method call on a receiver read through a property, ``self.janitor.stop()`` where the getter
#   returns ``self._janitor``. The index types the getter's return from what ``_janitor`` is assigned, but the store
#   is the setter's parameter (``self._janitor = value``), which no call site types (``pool.janitor = j`` is an
#   attribute store, not a call). Here the getter's returns are followed to the attribute's stores and a setter's
#   parameter to the values stored through the property; the call resolves when that gives exactly one project
#   class (``None`` aside) and every store's value is typed.
# - a call of a callable taken out of a container the project stores callables into, through a
#   local the facts do not follow (``lines, callbacks = self._lines, self._callbacks``, then ``for callback in
#   callbacks: callback(failure)``), or a call of a parameter. Its targets are the callables stored there or passed
#   for the parameter, through ``functools.partial(f, ...)`` (also ``partial`` imported by name) and forwarding
#   parameters; it resolves only when every stored or passed value is a project function or ``None``.

_UNKNOWN = "?"                       # a value whose class (or callable) is not known
_NONE_T = "ext:NoneType"


def _node_span(n) -> tuple:
    return (n.lineno, n.col_offset, n.end_lineno, n.end_col_offset)


def _attr_pairs(fn) -> list[tuple]:
    """(Attribute target, value or None) of each attribute store of ``fn``; a tuple store of a tuple display
    (``self.a, self.b = x, y``) is paired element-wise, other stores without one value give None."""
    out = []
    paired: dict[int, object] = {}
    for n in _own_nodes(fn.node):
        if isinstance(n, ast.Assign) and isinstance(n.value, (ast.Tuple, ast.List)):
            for t in n.targets:
                if isinstance(t, (ast.Tuple, ast.List)) and len(t.elts) == len(n.value.elts) and not any(
                        isinstance(x, ast.Starred) for x in list(t.elts) + list(n.value.elts)):
                    paired.update({id(a): v for a, v in zip(t.elts, n.value.elts)})
    for t, v, _ in fn.attr_assigns:
        out.append((t, v if v is not None else paired.get(id(t))))
    return out


class _More:
    """Lazily built indexes for the two kinds of call above (property receivers, stored callables), over one engine."""

    def __init__(self, code: _Code):
        self.code, self.e = code, code.eng.e
        self._stores: dict[str, list] | None = None     # attribute name -> [(fn, target, value)]
        self._sites: dict[str, list] | None = None      # function -> [(calling fn, call, resolution)]
        self._elems: dict[str, list] | None = None      # attribute name -> [(fn, container, value)]
        self._ty: dict[tuple, set] = {}
        self._param: dict[tuple, tuple] = {}

    # -- the classes a receiver may hold -------------------------------------------------------------------------
    def stores(self) -> dict[str, list]:
        if self._stores is None:
            self._stores = {}
            for fn in self.e.fns.values():
                for t, v in _attr_pairs(fn):
                    self._stores.setdefault(t.attr, []).append((fn, t, v))
        return self._stores

    def attr_types(self, owner: str, attr: str, d: int) -> set:
        """The classes the stores of ``attr`` on objects of class ``owner`` give it (``_UNKNOWN`` when a store's value
        is not typed, or a store's receiver is not typed and may be such an object)."""
        e = self.e
        out = set(e.attr_types.get((owner, attr), set()))
        for fn, t, v in self.stores().get(attr, ()):
            rts = {x for x in e.types(t.value, fn) if x in e.classes}
            if not rts:
                if e.expr_ref(t.value, fn) is None:
                    out.add(_UNKNOWN)          # ``x.attr = v`` on an untyped x: it may be one of owner's objects
                continue
            if not any(owner in e.owners(x, attr) for x in rts):
                continue
            out |= {_UNKNOWN} if v is None else self.types(v, fn, d + 1)
        return out

    def types(self, x, fn, d: int = 0) -> set:
        """The classes of expression ``x`` in ``fn``: the index's, or (when it knows no project class for it) the
        ones traced here: a local's assigned values, a property getter's returns, an attribute's stores, a
        setter's parameter's values stored through the property. ``_UNKNOWN`` marks a value of unknown class."""
        e = self.e
        base = set(e.types(x, fn))
        if any(t in e.classes for t in base) or (base - {_NONE_T}) or d > 8:
            return base or {_UNKNOWN}
        key = (id(x), fn.q if fn is not None else None)
        if key in self._ty:
            return self._ty[key]
        self._ty[key] = {_UNKNOWN}                  # a cycle knows nothing
        out = set(base)
        if isinstance(x, ast.Constant) and x.value is None:
            out = {_NONE_T}
        elif isinstance(x, ast.Name) and fn is not None:
            b = e.binder(fn, x.id)
            if b is None or x.id == b.self_name:
                out.add(_UNKNOWN)
            elif x.id in b.params:
                if b.kind == "setter" and b.cls and len(b.positional) == 2 and x.id == b.positional[1]:
                    for o in e.owners(b.cls, b.node.name):   # values stored through the property
                        out |= self.attr_types(o, b.node.name, d + 1)
                else:
                    out.add(_UNKNOWN)
            elif x.id in b.other_binds or x.id in b.for_iters or x.id in b.anns or not b.assigns.get(x.id):
                out.add(_UNKNOWN)
            else:
                for v in b.assigns[x.id]:
                    out |= self.types(v, b, d + 1)
        elif isinstance(x, ast.Attribute) and fn is not None:
            rts = self.types(x.value, fn, d + 1)
            cls = {t for t in rts if t in e.classes}
            if not cls or rts - cls - {_NONE_T}:
                out.add(_UNKNOWN)
            for t in cls:
                g = e.prop(t, x.attr)
                if g:
                    gf = e.fns.get(g)
                    if gf is None or not gf.returns:
                        out.add(_UNKNOWN)
                        continue
                    for r in gf.returns:
                        out |= self.types(r, gf, d + 1)
                elif e.is_method(t, x.attr):
                    out.add(_UNKNOWN)
                else:
                    for o in e.owners(t, x.attr):
                        out |= self.attr_types(o, x.attr, d + 1)
        else:
            out.add(_UNKNOWN)
        self._ty[key] = out
        return out

    def receiver_targets(self, c: ast.Call, fn) -> list[str]:
        """The project methods ``recv.m(...)`` calls when ``recv`` holds exactly one project class."""
        e = self.e
        if not isinstance(c.func, ast.Attribute):
            return []
        recv = c.func.value
        if e.expr_ref(recv, fn) is not None or any(t in e.classes for t in e.types(recv, fn)):
            return []                               # a module or class, or a receiver the index already types
        ts = self.types(recv, fn)
        cls = {t for t in ts if t in e.classes}
        if len(cls) != 1 or ts - cls - {_NONE_T}:
            return []
        t, m = next(iter(cls)), c.func.attr
        if not e.is_method(t, m) or e.prop(t, m):
            return []
        return sorted(e.virtual(t, m))

    # -- the callables a call of a stored callable or a parameter runs --------------------------------------------
    def sites(self) -> dict[str, list]:
        if self._sites is None:
            self._sites = {}
            for fn in self.e.fns.values():
                for c in fn.call_nodes:
                    res = self.e.resolve_call(c, fn)
                    for g in res.targets:
                        self._sites.setdefault(g, []).append((fn, c, res))
        return self._sites

    def elems(self) -> dict[str, list]:
        """attribute name -> (fn, container, value) of each element store into a container attribute, also through
        ``extend``/``update`` (None as the value when what is added is not a display)."""
        if self._elems is None:
            self._elems = {}
            e = self.e

            def add(fn, cont, vals):
                # a container named by an attribute, or by a local bound to one (``cbs = self._cbs``)
                names = [cont.attr] if isinstance(cont, ast.Attribute) else \
                    [k.rsplit(".", 1)[-1] for k in e.container_keys(cont, fn)] if isinstance(cont, ast.Name) else []
                for a in names:
                    self._elems.setdefault(a, []).extend((fn, cont, v) for v in vals)
            for fn in e.fns.values():
                for cont, v, _ in fn.elem_stores:
                    add(fn, cont, [v])
                for c in fn.call_nodes:
                    F = c.func
                    if isinstance(F, ast.Attribute) and F.attr in ("extend", "extendleft", "update", "__setitem__"):
                        a = c.args[0] if len(c.args) == 1 and not c.keywords else None
                        add(fn, F.value, list(a.elts) if isinstance(a, (ast.List, ast.Tuple, ast.Set)) else
                            list(a.values) if isinstance(a, ast.Dict) and None not in a.keys else [None])
                for n in _own_nodes(fn.node):
                    if isinstance(n, ast.AugAssign):
                        v = n.value
                        add(fn, n.target, list(v.elts) if isinstance(v, (ast.List, ast.Tuple)) else [None])
        return self._elems

    def slot_values(self, key: str) -> tuple[set, bool]:
        """(project functions, complete) stored into the attribute slot ``key``: its element stores and whole-value
        stores. Not complete when a stored value is not a known callable, or a store's receiver is not typed."""
        e = self.e
        attr = key.rsplit(".", 1)[-1]
        out, ok = set(), True
        for fn, cont, v in self.elems().get(attr, ()):
            ks = e.container_keys(cont, fn)
            if not ks:
                ok = ok and e.expr_ref(cont, fn) is not None
                continue
            if key in ks:
                fs, good = self.callable_value(v, fn)
                out |= fs
                ok = ok and good
        for fn, t, v in self.stores().get(attr, ()):
            ks = e.container_keys(t, fn)
            if not ks:
                ok = ok and e.expr_ref(t, fn) is not None
                continue
            if key not in ks:
                continue
            if isinstance(v, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
                continue                            # a display: its elements are element stores
            if isinstance(v, ast.Call) and not v.args and not v.keywords and not e.resolve_call(v, fn).targets \
                    and any(t_.startswith("ext:") for t_ in e.types(v, fn)):
                continue                            # an empty library container (``deque()``)
            fs, good = self.callable_value(v, fn)
            out |= fs
            ok = ok and good
        return out, ok

    def callable_value(self, v, fn, d: int = 0) -> tuple[set, bool]:
        """(project functions, known) a value stored or passed as a callable stands for."""
        e = self.e
        for _ in range(6):                          # functools.partial(f, ...) / partial(f, ...) is f
            if isinstance(v, ast.Call) and v.args and not isinstance(v.args[0], ast.Starred) \
                    and _is_partial(e, v.func, fn):
                v = v.args[0]
            else:
                break
        if v is None or d > 6:
            return set(), False
        if isinstance(v, ast.Constant) and v.value is None:
            return set(), True
        if isinstance(v, ast.Name):
            b = e.binder(fn, v.id)
            if b is not None and v.id in b.params and v.id != b.self_name:
                return self.param_values(b.q, v.id, d + 1)
        if isinstance(v, (ast.Name, ast.Attribute)):
            refs = set(e.func_refs(v, fn))
            if refs and all(r in self.code.fns for r in refs):
                return refs, True
        return set(), False

    def param_values(self, g: str, p: str, d: int = 0) -> tuple[set, bool]:
        """(project functions, complete) the project call sites of ``g`` pass for its parameter ``p``."""
        key = (g, p)
        if key in self._param:
            return self._param[key]
        self._param[key] = (set(), True)            # a forwarding cycle adds nothing
        gf = self.e.fns.get(g)
        sites = self.sites().get(g, [])
        out, ok = set(), bool(sites) and gf is not None
        for fn, c, res in sites if ok else ():
            a = _arg_for(gf, c, p, res.bound)
            if a is None:
                if any(isinstance(x, ast.Starred) for x in c.args) or any(k.arg is None for k in c.keywords):
                    ok = False
                    continue
                dv = _default_of(gf, p)
                if not (isinstance(dv, ast.Constant) and dv.value is None):
                    ok = False
                continue
            fs, good = self.callable_value(a, fn, d + 1)
            out |= fs
            ok = ok and good
        self._param[key] = (out, ok)
        return out, ok

    def slot_keys(self, c: ast.Call, fn) -> tuple[list[str], str | None]:
        """(slot keys, parameter) a call of a local or parameter calls: ``cb(...)`` with ``cb`` bound only from
        elements of (or the value of) attribute slots, directly or through locals and tuple unpacks; or ``p(...)``
        with ``p`` a parameter. ([], None) when any binding is something else."""
        e = self.e
        F = c.func
        if not isinstance(F, ast.Name):
            return [], None
        b = e.binder(fn, F.id)
        if b is None or F.id == b.self_name:
            return [], None
        if F.id in b.params:
            return [], b.q if not (b.assigns.get(F.id) or F.id in b.other_binds or F.id in b.for_iters) else None
        if F.id in b.other_binds or F.id in b.anns:
            return [], None
        keys: set[str] = set()
        srcs = [("elem", it) for it in b.for_iters.get(F.id, ())] + [("value", v) for v in b.assigns.get(F.id, ())]
        if not srcs:
            return [], None
        for how, x in srcs:
            if how == "value" and isinstance(x, ast.Constant) and x.value is None:
                continue
            ks = self.container_of(x, b) if how == "elem" else self.attr_slot(x, b)
            if not ks:
                return [], None
            keys |= set(ks)
        return sorted(keys), None

    def attr_slot(self, x, fn) -> list[str]:
        """``self._cb``: the attribute's key, when it is no method or property."""
        e = self.e
        if not isinstance(x, ast.Attribute):
            return []
        ts = {t for t in e.types(x.value, fn) if t in e.classes}
        if not ts or any(e.is_method(t, x.attr) or e.prop(t, x.attr) for t in ts):
            return []
        return e.container_keys(x, fn)

    def container_of(self, x, fn, d: int = 0) -> list[str]:
        """The attribute containers an iterable expression iterates: ``self._cbs``, ``list(self._cbs)``, a local
        bound only to such values, directly or by a tuple unpack of a display."""
        e = self.e
        if d > 4:
            return []
        if isinstance(x, ast.Call) and len(x.args) == 1 and not x.keywords and isinstance(x.func, ast.Name) \
                and x.func.id in ("list", "tuple", "sorted", "reversed", "iter") and e.binder(fn, x.func.id) is None:
            return self.container_of(x.args[0], fn, d + 1)
        if isinstance(x, ast.Call) and not x.args and not x.keywords and isinstance(x.func, ast.Attribute) \
                and x.func.attr in ("copy", "values"):
            return self.container_of(x.func.value, fn, d + 1)
        if isinstance(x, ast.Attribute):
            return self.attr_slot(x, fn)
        if isinstance(x, ast.Name):
            b = e.binder(fn, x.id)
            if b is None or x.id in b.params or x.id == b.self_name or x.id in b.for_iters:
                return []
            vals = list(b.assigns.get(x.id, ()))
            for v, i in b.unpacks.get(x.id, ()):
                if not (isinstance(v, (ast.Tuple, ast.List)) and i < len(v.elts)):
                    return []
                vals.append(v.elts[i])
            if not vals or (x.id in b.other_binds and not b.unpacks.get(x.id)):
                return []                           # bound some other way too (``with``, ``except``, ``+=``)
            keys: set[str] = set()
            for v in vals:
                if isinstance(v, (ast.List, ast.Tuple)) and not v.elts:
                    continue                        # ``callbacks = []`` holds nothing yet
                ks = self.container_of(v, b, d + 1)
                if not ks:
                    return []
                keys |= set(ks)
            return sorted(keys)
        return []

    def stored_targets(self, c: ast.Call, fn) -> list[str]:
        """The project functions a call of a stored callable or of a parameter runs, when all are known."""
        keys, param = self.slot_keys(c, fn)
        if param is not None:
            fs, ok = self.param_values(param, c.func.id)
        elif keys:
            fs, ok = set(), True
            for k in keys:
                f_, good = self.slot_values(k)
                fs |= f_
                ok = ok and good
        else:
            return []
        return sorted(fs) if ok and fs else []


def _is_partial(e, f, fn) -> bool:
    """``functools.partial``, named through the module or imported by name."""
    if _last_name_of(f) != "partial":
        return False
    try:
        return e.ext_name(f, fn) == "functools.partial"
    except Exception:  # noqa: BLE001
        return False


def _last_name_of(f) -> str:
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _arg_for(gf, c: ast.Call, p: str, bound: bool):
    """The argument a call passes for parameter ``p`` of function ``gf``, or None."""
    params = list(gf.positional)
    if bound and gf.kind in ("method", "property", "setter", "classmethod") and params:
        params = params[1:]
    for k in c.keywords:
        if k.arg == p:
            return k.value
    if p in params:
        i = params.index(p)
        if i < len(c.args) and not any(isinstance(x, ast.Starred) for x in c.args[:i + 1]):
            return c.args[i]
    return None


def _default_of(gf, p: str):
    a = gf.node.args
    pos = a.posonlyargs + a.args
    for x, dv in zip(pos[len(pos) - len(a.defaults):], a.defaults):
        if x.arg == p:
            return dv
    for x, dv in zip(a.kwonlyargs, a.kw_defaults):
        if x.arg == p:
            return dv
    return None


def _with_more_targets(code: _Code, fns: dict) -> dict:
    """The facts' functions, with the targets of the unresolved calls confirm resolves itself filled in
    (``code.more`` records them). The facts are not changed: patched functions are copies."""
    e = code.eng.e
    more = _More(code)
    out = dict(fns)
    for q, rec in fns.items():
        fn = e.fns.get(q)
        calls = rec.get("calls") or []
        if fn is None or len(calls) != len(fn.calls):
            continue
        by_span = {_node_span(c): c for c in fn.call_nodes}
        handled = {(line, text) for _, line, _, st, text, _ in fn.calls if str(st).startswith(("dispatch:", "drain:"))}
        new = None
        for i, (targets, line, _, status, text, span) in enumerate(fn.calls):
            if targets or status != "unresolved" or span not in by_span:
                continue
            c = by_span[span]
            if (line, f"{text}() [stored callables]") in handled:
                continue                            # the facts' own stored-callable edges cover it
            try:
                ts, why = more.receiver_targets(c, fn), "property receiver"
                if not ts:
                    ts, why = more.stored_targets(c, fn), "stored callable"
            except RecursionError:
                ts = []
            ts = [t for t in ts if t in fns]
            if not ts:
                continue
            if new is None:
                new = list(calls)
            new[i] = dict(calls[i], targets=ts, status="proj", via=why)
            code.more[(q, span)] = ts
        if new is not None:
            out[q] = dict(rec, calls=new)
    return out


# ----------------------------------------------------------------------------- writes through a generator

# builtins that iterate an iterable argument to its end (or, ``next``, at least once) before they return
_ITER_BUILTINS = {"list", "tuple", "set", "frozenset", "sorted", "dict", "sum", "min", "max", "any", "all", "next",
                  "bytes", "bytearray"}
# builtins that wrap an iterable in another lazy iterator: whether it is consumed depends on what consumes that
_LAZY_BUILTINS = {"map", "filter", "zip", "enumerate", "iter", "reversed"}
# methods that iterate their (first) argument: ``l.extend(it)``, ``s.update(it)``, ``", ".join(it)``
_ITER_METHODS = {"extend", "update", "join", "writelines", "extendleft"}


@dataclass
class _GenWrite:
    func: str                 # the function that creates the generator
    line: int
    text: str                 # the generator (expression or call), as written
    states: set[str]          # the state items its body writes when it runs
    consumed: str             # "yes" (on a resolved path) or "unknown"
    how: str                  # who consumes it, or why that is not known
    others: list[str] = field(default_factory=list)   # call candidates that do not consume it


def _builtin(e, fn, f) -> str | None:
    """The builtin a call's function names (``list``, not shadowed), or None."""
    if isinstance(f, ast.Name) and e.binder(fn, f.id) is None and e.ref(f.id, fn) == ("builtin", f.id):
        return f.id
    return None


def _bound_param(gf, bound: bool, call: ast.Call, arg) -> str | None:
    """The parameter of ``gf`` that ``arg`` (an argument node of ``call``) binds to, or None (``*args``)."""
    params = list(gf.positional)
    if bound and gf.kind in ("method", "property", "setter", "classmethod") and params:
        params = params[1:]
    for i, a in enumerate(call.args):
        if isinstance(a, ast.Starred):
            return None
        if a is arg:
            return params[i] if i < len(params) else None
    for k in call.keywords:
        if k.value is arg:
            return k.arg if k.arg and k.arg in gf.params else None
    return None


def _param_mutated(code: _Code, g: str, p: str, depth: int = 0) -> bool:
    """Does g mutate the object its parameter ``p`` holds (``p.get_nowait()``, ``p.pop()``, ``p[k] = v``), itself
    or by passing it to a resolved project function that does?"""
    e = code.eng.e
    gf = e.fns.get(g)
    if gf is None or p not in gf.params or depth > 4:
        return False
    if any(a["rw"] == "write" and a["state"] == f"{g}.{p}" for a in code.accesses(g)):
        return True                                # the facts' own record of a mutation through the parameter

    def is_p(x):
        return isinstance(x, ast.Name) and x.id == p

    for n in _own_nodes(gf.node):
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, (ast.Store, ast.Del)) and is_p(n.value):
            return True
        if not isinstance(n, ast.Call):
            continue
        if isinstance(n.func, ast.Attribute) and n.func.attr in _MUTATING - {"get"} and is_p(n.func.value):
            return True
        hit = _first_arg_mutation(e, gf, n)
        if hit is not None and is_p(hit[0]):
            return True
        for a in list(n.args) + [k.value for k in n.keywords]:
            if not is_p(a):
                continue
            try:
                res = e.resolve_call(n, gf)
            except Exception:  # noqa: BLE001
                continue
            for t in res.targets:
                tf = e.fns.get(t)
                q2 = _bound_param(tf, res.bound, n, a) if tf is not None else None
                if q2 and _param_mutated(code, t, q2, depth + 1):
                    return True
    return False


def _source_writes(code: _Code, fn, call: ast.Call) -> tuple[set[str], list[str]]:
    """State items written by the body of the project generator function(s) ``call`` creates a generator of,
    when that body runs: what they write themselves, and the objects passed in that they mutate through a
    parameter (``iter_queue(self.delay_queue)`` takes items with ``queue.get_nowait()``: a write of
    ``delay_queue``). And the generator functions."""
    e = code.eng.e
    try:
        res = e.resolve_call(call, fn)
    except Exception:  # noqa: BLE001
        return set(), []
    gens = [t for t in res.targets if getattr(e.fns.get(t), "is_gen", False)]
    out: set[str] = set()
    for g in gens:
        gf = e.fns[g]
        out |= {s for s in code.writes_of(g) if not any(s == f"{g}.{p}" for p in gf.params)}
        for a in list(call.args) + [k.value for k in call.keywords]:
            p = _bound_param(gf, res.bound, call, a)
            if p and _param_mutated(code, g, p):
                keys, _ = e.state_keys(a, fn)
                keys = keys or e.alias_keys(a, fn)
                out |= set(keys) | {_canonical(code, k) for k in keys}
    return out, gens


def _consumes(code: _Code, t: str, p: str, depth: int = 0, seen: set | None = None) -> tuple[str, str, list[str]]:
    """Does project function t iterate the iterable its parameter ``p`` holds, itself or through the calls it
    passes it to? ("yes" | "unknown" | "no", how). Iterating: a ``for``, a list/set/dict comprehension, an
    unpacking ``*p``, a builtin that iterates (``list(p)``, ``next(p)``), ``x.extend(p)``. Unknown: it is passed
    to a call the facts do not resolve (or an external one), wrapped in another lazy iterator, or re-yielded. The
    third item: the candidates of a call on the way that do not iterate it."""
    e = code.eng.e
    tf = e.fns.get(t)
    seen = seen if seen is not None else set()
    if tf is None or (t, p) in seen or depth > 4:
        return "unknown", f"{t} is not followed further", []
    seen.add((t, p))

    def is_p(x):
        return isinstance(x, ast.Name) and x.id == p

    found: list[tuple[str, str, list[str]]] = []
    for n in _own_nodes(tf.node):
        ln = getattr(n, "lineno", 0)
        if isinstance(n, (ast.For, ast.AsyncFor)) and is_p(n.iter):
            found.append(("yes", f"{t} iterates it (line {ln})", []))
        elif isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp)) and any(is_p(g.iter) for g in n.generators):
            found.append(("yes", f"{t} iterates it in a comprehension (line {ln})", []))
        elif isinstance(n, ast.GeneratorExp) and any(is_p(g.iter) for g in n.generators):
            found.append(("unknown", f"{t} wraps it in another generator expression (line {ln})", []))
        elif isinstance(n, ast.YieldFrom) and is_p(n.value):
            found.append(("unknown", f"{t} re-yields it with yield from (line {ln})", []))
        elif isinstance(n, ast.Starred) and is_p(n.value):
            found.append(("yes", f"{t} unpacks it (line {ln})", []))
        elif isinstance(n, ast.Call):
            args = [a for a in list(n.args) + [k.value for k in n.keywords] if is_p(a)]
            if args:
                found.append(_consumer_call(code, tf, n, args[0], depth, seen))
    for status in ("yes", "unknown"):
        hit = [(h, o) for s, h, o in found if s == status]
        if hit:
            return status, hit[0][0], hit[0][1]
    return "no", f"{t} does not iterate it", []


def _consumer_call(code: _Code, fn, call: ast.Call, arg, depth: int = 0,
                   seen: set | None = None) -> tuple[str, str, list[str]]:
    """Does ``call`` (in fn) iterate ``arg``, a generator passed to it? (status, how, the call's candidate
    targets that do not). Followed into the project functions the facts resolve it to, parameter by parameter."""
    e = code.eng.e
    text = ast.unparse(call.func)
    b = _builtin(e, fn, call.func)
    if b in _ITER_BUILTINS:
        return "yes", f"{b}() iterates it (line {call.lineno})", []
    if b in _LAZY_BUILTINS:
        return "unknown", f"it is wrapped by {b}() (line {call.lineno}), another lazy iterator", []
    if isinstance(call.func, ast.Attribute) and call.func.attr in _ITER_METHODS and call.args and call.args[0] is arg:
        return "yes", f"{text}() iterates it (line {call.lineno})", []
    try:
        res = e.resolve_call(call, fn)
    except Exception:  # noqa: BLE001
        res = None
    targets = [t for t in (res.targets if res is not None else []) if t in e.fns]
    if not targets:
        kind = "an external call" if res is not None and res.status == "ext" else "a call the facts could not resolve"
        return "unknown", f"it is passed to `{text}()` ({fn.q}, line {call.lineno}), {kind}", []
    yes, unk, no = [], [], []
    for t in targets:
        p = _bound_param(e.fns[t], res.bound, call, arg)
        if p is None:
            unk.append((t, f"it is passed to {t} through *args or **kwargs", []))
            continue
        s, how, others = _consumes(code, t, p, depth + 1, seen)
        (yes if s == "yes" else unk if s == "unknown" else no).append((t, how, others))
    via = f"`{text}()` (line {call.lineno})"
    if yes:
        return "yes", f"it is passed to {via}, and {yes[0][1]}", yes[0][2] + [t for t, _, _ in unk + no]
    if unk:
        return "unknown", f"it is passed to {via}, and {unk[0][1]}", unk[0][2] + [t for t, _, _ in no]
    return "no", f"it is passed to {via}, and no candidate iterates it", [t for t, _, _ in no]


def _generator_writes(code: _Code, segs) -> list[_GenWrite]:
    """Writes the segments make through a generator: a generator expression, or a call of a
    project generator function, created in the region and iterated there (passed to a call that iterates it,
    directly or through the project functions it is passed on to; or a ``for``/comprehension over it). Its body
    runs when it is iterated, inside that call, so its writes are the region's. A generator created and never
    iterated in the region writes nothing there; one whose consumer the facts do not resolve gives
    ``consumed="unknown"``. Transitively through the project functions the segments call, as ``_region_writes``."""
    e = code.eng.e
    spans: list[tuple[str, int, int]] = list(segs)
    seen = {q for q, _, _ in segs}
    for q, lo, hi in segs:
        for _, targets, _ in code.calls(q, lo, hi):
            for t in targets:
                for g in sorted(({t} | code.callees(t)) if t in code.fns else set()):
                    if g not in seen and g in e.fns:
                        seen.add(g)
                        lo_, hi_ = code.lines_of(g)
                        spans.append((g, lo_, hi_ + 1))
    # the names of the project's generator functions: a call of any other name creates no generator
    names = {g.rsplit(".", 1)[-1] for g, f in e.fns.items() if getattr(f, "is_gen", False)}
    if not names:
        return []

    def named(c):
        f = c.func
        return (f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None) in names

    out: list[_GenWrite] = []
    for q, lo, hi in spans:
        fn = e.fns.get(q)
        if fn is None:
            continue
        parent = {}
        for n in _own_nodes(fn.node):
            for c in ast.iter_child_nodes(n):
                parent[c] = n
        for n in _own_nodes(fn.node):
            if not (lo <= getattr(n, "lineno", -1) < hi):
                continue
            if isinstance(n, ast.GeneratorExp):
                srcs = [c for g in n.generators for c in ast.walk(g.iter) if isinstance(c, ast.Call)]
                srcs += [c for c in ast.walk(n.elt) if isinstance(c, ast.Call)]
                srcs += [c for g in n.generators for x in g.ifs for c in ast.walk(x) if isinstance(c, ast.Call)]
            elif isinstance(n, ast.Call):
                srcs = [n]
            else:
                continue
            srcs = [c for c in srcs if named(c)]
            if not srcs:
                continue
            states: set[str] = set()
            gens: list[str] = []
            for c in srcs:
                s, g = _source_writes(code, fn, c)
                states |= s
                gens += g
            if isinstance(n, ast.Call) and not gens:
                continue                           # not a generator function's call
            if not states:
                continue
            up = parent.get(n)
            if isinstance(up, ast.comprehension) and isinstance(parent.get(up), ast.GeneratorExp):
                continue                           # a source of a generator expression: counted with it
            if isinstance(parent.get(n), ast.GeneratorExp):
                continue
            text = ast.unparse(n)
            if isinstance(up, (ast.For, ast.AsyncFor)) and up.iter is n:
                got = ("yes", f"the for loop at line {up.lineno} iterates it", [])
            elif isinstance(up, ast.comprehension) and up.iter is n:
                got = ("yes", f"the comprehension at line {n.lineno} iterates it", [])
            elif isinstance(up, ast.Starred):
                got = ("yes", f"it is unpacked at line {n.lineno}", [])
            elif isinstance(up, ast.keyword) and isinstance(parent.get(up), ast.Call):
                got = _consumer_call(code, fn, parent[up], n)
            elif isinstance(up, ast.Call) and n in up.args:
                got = _consumer_call(code, fn, up, n)
            else:
                continue                           # stored, returned or dropped: not iterated in the region
            if got[0] == "no":
                continue
            out.append(_GenWrite(q, n.lineno, text if len(text) <= 80 else text[:77] + "...", states, got[0],
                                 got[1], got[2]))
    return out


def _state_items(code: _Code) -> set[str]:
    return set(code.eng.raw) if code.eng is not None else set()


def _map_attribute(code: _Code, m, items: set[str], sym, ref: str, invisible: list) -> None:
    """Map an attribute symbol onto a variable: its family, the state items the facts see, and the
    lock/sync readings. One object under two names: the facts attribute an alias's accesses to the
    canonical item."""
    eng = code.eng.e
    cls, attr = sym.name.rsplit(".", 1)
    fam = set(eng.mro(cls)) | eng.subclasses(cls) if cls in eng.classes else {cls}
    m.attrs.append((fam, attr))
    hit = {s for s in items if s.rsplit(".", 1)[-1] == attr and s.rsplit(".", 1)[0] in fam}
    hit |= {c2 for c2 in (_canonical(code, f"{c}.{attr}") for c in fam) if c2 in items}
    if _is_lock(code, fam, attr):
        m.locks |= {f"{c}.{attr}" for c in fam}     # who holds it: matched by acquire/release
    sk = _sync_kind(code, fam, attr)
    if sk:
        m.sync |= {f"{c}.{attr}" for c in fam} | {_canonical(code, f"{c}.{attr}") for c in fam}
        m.sync_kind = sk
    if hit:
        m.states |= hit
    elif not m.locks and not m.sync:
        invisible.append(f"{ref} (no access of it in the static facts)")


def _shadow_seen(code: _Code, items: set[str], sym) -> bool:
    """Do the static facts see the attribute ``sym`` names (same hit rule as ``_map_attribute``)? A
    method tag that also names an attribute maps to the attribute only then; otherwise the
    method's coarse reading stands alone, as before."""
    eng = code.eng.e
    cls, attr = sym.name.rsplit(".", 1)
    fam = set(eng.mro(cls)) | eng.subclasses(cls) if cls in eng.classes else {cls}
    if any(s.rsplit(".", 1)[-1] == attr and s.rsplit(".", 1)[0] in fam for s in items):
        return True
    return any(_canonical(code, f"{c}.{attr}") in items for c in fam)


def _map_variable(code: _Code, mod, var: str) -> _Map:
    tags = mod.declaration_tags.get(var)
    refs = tags[1].code if tags else []
    m = _Map(var, set(), set(), set(), [], None)
    if not refs:
        m.problem = f"variable {var} carries no @code tag, so its writes cannot be matched to the code"
        return m
    items = _state_items(code)
    unresolved, invisible = [], []
    for ref in refs:
        form = _form_of(code, ref)
        if isinstance(form, str):
            invisible.append(form)
            continue
        if isinstance(form, list):
            m.calls += form
            continue
        if form is not None:
            m.forms.append(form)
            continue
        sym = code.index.resolve(ref)
        if sym is None:
            unresolved.append(ref)
            continue
        if sym.kind == "sql":
            invisible.append(f"{ref} (database state)")
        elif sym.kind == "attribute":
            _map_attribute(code, m, items, sym, ref, invisible)
        elif sym.kind in ("global", "constant"):
            if sym.name in items:
                m.states.add(sym.name)
            else:
                invisible.append(f"{ref} (no access of it in the static facts)")
        elif sym.kind == "local":
            fq, name = sym.name.rsplit(".", 1)
            m.locals.append((fq, name))
            # a lock or Condition held in a local or parameter (the facts' ``fq:name``): who holds it, and its
            # waiters, are changed by acquire/release/wait/notify and ``with`` on it, never by a store
            key = f"{fq}:{name}"
            if key in _lock_uses(code):
                m.locks.add(key)
                m.sync.add(key)
                m.sync_kind = m.sync_kind or _local_sync_kind(code, fq, name)
        elif sym.kind in ("function", "method"):
            m.functions.add(sym.name)
            m.coarse |= code.writes_of(sym.name)
            shadow = code.index.members().get(sym.name)
            if shadow is not None and shadow.kind == "attribute" \
                    and _shadow_seen(code, items, shadow):
                _map_attribute(code, m, items, shadow, ref, invisible)
        elif sym.kind == "class":
            m.coarse |= {s for s in items if s.startswith(sym.name + ".")}
        elif sym.kind == "module":
            m.coarse |= {s for s in items if s.startswith(sym.name + ".")}
    if not (m.states or m.coarse or m.functions or m.locals or m.locks or m.sync or m.forms or m.calls):
        why = []
        if unresolved:
            why.append(f"@code {', '.join(unresolved)} does not resolve in the code index")
        if invisible:
            why.append(f"{', '.join(invisible)}: state the static facts cannot see (only Python attributes and "
                       "module globals are)")
        m.problem = f"variable {var}: " + "; ".join(why or ["its @code names nothing that holds state"])
    return m


# ----------------------------------------------------------------------------- tagged forms (skeleton item 3)
# State that plain tags could not express: an iteration's snapshot
# or position, the ``+=`` temporary, a parameter's or local's attribute, a lock held in a local, and the life of a
# library object. The grammar is ``skeleton/tagged_forms.py``; here each form is matched against the code with
# the facts' types. A form only ever decides its own variable's effects check: it adds no state item, so the
# switch, ordering and scope checks read the same states as before.

@dataclass
class _Site:
    func: str
    line: int
    end: int
    what: str                 # "iterates `self._d.values()`", "writes `queue._put = ...`", ...
    typed: bool               # False: a receiver whose class the facts do not know (only a name matched)
    exit: bool = False        # ``:ended``: a target's exit, met only by a segment of the target running to its end
    loop: bool = False        # ``:len``: a ``for`` over ``range(len(x), ...)``: met by a segment running its header,
    #                           or leaving its body through the end (the back-edge advances what the range has left)


@dataclass
class _Form:
    ref: str                  # as tagged
    view: str                 # "iter" | "tmp" | "path"
    fq: str | None = None     # the function a path (or a local) is written in
    path: tuple = ()          # (name, attr, ...) as written in fq
    fam: set = field(default_factory=set)     # the class family of an attribute collection
    attr: str = ""
    glob: str = ""            # a module global
    sites: list = field(default_factory=list)
    lib: str = ""             # ``:ended``: the library class (``multiprocessing.Process``)
    kind: str = ""            # ``:ended``: thread | timer | process

    def target(self) -> str:
        return (".".join(self.path) if self.path else self.attr or self.glob) or self.ref

    def verb(self) -> str:
        if self.view == "ended":
            reads = "is_alive() or exitcode" if self.kind == "process" else "is_alive()"
            return f"runs a {self.lib}'s target to its end or reads {reads} on one"
        return {"iter": f"iterates {self.target()}", "tmp": f"reads {self.target()} for a read-modify-write",
                "len": f"reads len({self.target()})"}.get(self.view, f"writes {self.target()}")


def _unparse_line(n) -> str:
    try:
        return ast.unparse(n).splitlines()[0][:100]
    except Exception:  # noqa: BLE001
        return "?"


def _form_of(code: _Code, ref: str):
    """What a tagged form names: None for an ordinary reference (or one that names nothing: the existing report),
    a ``_Form``, a list of library ``_Ext`` (``@code threading.Timer.cancel``: state inside a library object,
    changed by its methods), or a str saying why the form names nothing."""
    from .skeleton import tagged_forms as tf
    idx, e = code.index, code.eng.e
    base, view = tf.split_view(ref)
    if view == "ended":
        got = tf.ended_kind(idx, base)
        if got is None:
            return (f"{ref} ({base} is not threading.Thread, threading.Timer, multiprocessing.Process or a project "
                    "subclass of one)")
        f = _Form(ref, "ended", lib=got[0], kind=got[1])
        sym = idx.resolve(base)
        if sym is not None and sym.kind == "class":
            f.fam = set(e.mro(sym.name)) | e.subclasses(sym.name) if sym.name in e.classes else {sym.name}
        f.sites = _form_sites(code, f)
        if not f.sites:
            return (f"{ref} (no {got[0]} target the facts resolve, and no read of is_alive() or exitcode on such an "
                    "object)")
        return f
    if view is None:
        if idx.resolve(ref) is not None:
            return None
        p = tf.function_prefix(idx, ref)
        if p is not None and len(p[1]) >= 2 and p[0] in e.fns:
            f = _Form(ref, "path", fq=p[0], path=p[1])
        elif tf.library_method(idx, ref):
            kind, _ = idx.external_call(ref)
            head, _, meth = ref.rpartition(".")
            return [_Ext(ref, kind, None, head.rpartition(".")[2], meth)]
        else:
            return None
    else:
        f = _Form(ref, view)
        sym = idx.resolve(base)
        if sym is None:
            p = tf.function_prefix(idx, base)
            if p is None or p[0] not in e.fns:
                return f"{ref} ({base} resolves to nothing in the code index)"
            f.fq, f.path = p
        elif sym.kind == "attribute":
            cls, f.attr = sym.name.rsplit(".", 1)
            f.fam = set(e.mro(cls)) | e.subclasses(cls) if cls in e.classes else {cls}
        elif sym.kind in ("global", "constant"):
            f.glob = sym.name
        elif sym.kind == "local":
            f.fq, name = sym.name.rsplit(".", 1)
            f.path = (name,)
        else:
            return f"{ref} ({base} is a {sym.kind}, not state)"
    f.sites = _form_sites(code, f)
    if not f.sites:
        return f"{ref} (the code never {f.verb()})"
    return f


def _visible(code: _Code, f: _Form, q: str, fn) -> bool:
    """Is f's path (or local) in function q the one f names: q is f's function, or nested in it and the name is
    the outer one's (a closure variable) or a module-level name in both."""
    if f.fq is None:
        return True
    if q == f.fq:
        return True
    if not q.startswith(f.fq + "."):
        return False
    e = code.eng.e
    outer = e.fns.get(f.fq)
    b = e.binder(fn, f.path[0])
    return b is outer or (b is None and e.binder(outer, f.path[0]) is None)


def _form_match(code: _Code, f: _Form, fn, x) -> str | None:
    """"typed" when the expression ``x`` in ``fn`` is the form's collection or state, "untyped" when it may be (an
    attribute of that name on a receiver whose class the facts do not know), else None."""
    e = code.eng.e
    if f.path:
        return "typed" if isinstance(x, (ast.Name, ast.Attribute)) and _unparse_line(x) == ".".join(f.path) else None
    if f.glob:
        if isinstance(x, (ast.Name, ast.Attribute)):
            r = e.expr_ref(x, fn)
            if r is not None and r[0] == "global" and r[1] == f.glob:
                return "typed"
        return None
    if not (isinstance(x, ast.Attribute) and x.attr == f.attr):
        return None
    r = e.expr_ref(x.value, fn)
    if r is not None:
        return "typed" if r[0] == "class" and r[1] in f.fam else None
    ts = e.types(x.value, fn)
    if ts & f.fam:
        return "typed"
    if ts and not all(_factory(t) for t in ts):
        return None                                # a known class, and another
    return "untyped"


def _peeled(e, fn, x, depth: int = 0):
    """(expression, function) for what an iterated expression iterates: ``x`` peeled of ``list(...)``,
    ``.items()``, ..., then a local bound once (``ws = tuple(self.workers)``) followed to its value."""
    from .skeleton.tagged_forms import peel
    y = peel(x)
    yield y, fn
    if isinstance(y, ast.Name) and depth < 3:
        b = e.binder(fn, y.id)
        vals = b.assigns.get(y.id, []) if b is not None else []
        if b is not None and len(vals) == 1 and y.id not in b.other_binds and y.id not in b.params \
                and not b.for_iters.get(y.id):
            yield from _peeled(e, b, vals[0], depth + 1)


def _path_writes(e, fn, path: tuple) -> list[tuple[int, int, str]]:
    """(line, last line, what) of each write of the expression ``path`` (``queue._put``) in fn's own body: a store,
    ``del``, ``+=``, ``setattr``/``delattr``, a mutating or sync method call on it, a first-argument mutation
    (``heapq.heappush``), and the entry and exit of a ``with`` on it."""
    from .skeleton.tagged_forms import own_nodes
    want = ".".join(path)
    out = []

    def it(x) -> bool:
        return isinstance(x, (ast.Name, ast.Attribute)) and _unparse_line(x) == want

    for n in own_nodes(fn.node):
        ln, end = getattr(n, "lineno", 0), getattr(n, "end_lineno", None) or getattr(n, "lineno", 0)
        if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
            ts = list(n.targets) if isinstance(n, (ast.Assign, ast.Delete)) else [n.target]
            while ts:
                t = ts.pop()
                if isinstance(t, (ast.Tuple, ast.List)):
                    ts += t.elts
                elif isinstance(t, ast.Starred):
                    ts.append(t.value)
                elif it(t) or isinstance(t, ast.Subscript) and it(t.value):
                    out.append((ln, end, f"writes `{_unparse_line(n)}`"))
                    break
        elif isinstance(n, ast.Call):
            if isinstance(n.func, ast.Attribute) and n.func.attr in (_MUTATING | _SYNC_METHODS) and it(n.func.value):
                out.append((ln, end, f"calls `{_unparse_line(n.func)}()`"))
            elif isinstance(n.func, ast.Name) and n.func.id in ("setattr", "delattr") and len(n.args) >= 2 \
                    and len(path) >= 2 and _unparse_line(n.args[0]) == ".".join(path[:-1]) \
                    and isinstance(n.args[1], ast.Constant) and n.args[1].value == path[-1]:
                out.append((ln, end, f"calls `{_unparse_line(n)}`"))
            else:
                m = _first_arg_mutation(e, fn, n)
                if m is not None and it(m[0]):
                    out.append((ln, end, f"calls `{_unparse_line(n.func)}()`"))
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            for item in n.items:
                if it(item.context_expr):
                    out.append((ln, ln, f"enters a with block on {want}"))
                    out.append((end, end, f"leaves a with block on {want}"))
    return out


def _ended_targets(code: _Code, f: _Form) -> list[str]:
    """The project functions a ``<class>:ended`` form's objects run as their target: the entries of the facts'
    process contexts (``multiprocessing.Process`` targets; never an ``os.fork()`` child) or of their thread contexts
    started directly (no executor or loop hand-off), a Timer's only for ``threading.Timer``. A project subclass
    narrows them to the contexts whose entries or start evidence name a class of its family."""
    facts = code.facts
    out: set[str] = set()
    if f.kind == "process":
        ctxs = [c for c in (getattr(facts, "process_contexts", None) or [])
                if not any("os.fork()" in ev for ev in c.evidence)]
    else:
        ctxs = []
        for c in facts.contexts:
            if c.kind != "thread" or c.handoff:
                continue
            timer = [ev for ev in c.evidence if "threading.Timer" in ev]
            if f.kind == "timer" and not timer:
                continue
            if f.kind == "thread" and timer and len(timer) == len(c.evidence):
                continue
            ctxs.append(c)
    for c in ctxs:
        if f.fam and not any(q.rsplit(".", 1)[0] in f.fam for q in c.entries) and \
                not any(cls in ev for cls in f.fam for ev in c.evidence):
            continue
        out |= set(c.entries)
    return sorted(q for q in out if q in code.eng.e.fns)


def _ended_reads(e, fn, f: _Form):
    """(node, typed) of each read of the end of such an object in fn's own body: ``x.is_alive()``, and for a
    process ``x.exitcode``. typed: the receiver's class is the form's (a library type of that name, or the project
    family); untyped: the facts do not know it; a receiver known to be another class is no read."""
    from .skeleton.tagged_forms import own_nodes
    short = f.lib.rsplit(".", 1)[-1]
    for n in own_nodes(fn.node):
        recv = None
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "is_alive" \
                and not n.args and not n.keywords:
            recv = n.func.value
        elif f.kind == "process" and isinstance(n, ast.Attribute) and n.attr == "exitcode" \
                and isinstance(n.ctx, ast.Load):
            recv = n.value
        if recv is None:
            continue
        ts = e.types(recv, fn)
        if any(t in f.fam or (t.startswith("ext:") and t[4:] in (f.lib, short)) for t in ts):
            yield n, True
        elif not ts or all(_factory(t) for t in ts):
            yield n, False


def _form_sites(code: _Code, f: _Form) -> list[_Site]:
    """Every place in the code that writes the form's state (whole program, sorted)."""
    from .skeleton.tagged_forms import iterations, own_nodes, read_modify_writes
    e = code.eng.e
    out: list[_Site] = []
    if f.view == "ended":
        for q in _ended_targets(code, f):
            last = code.lines_of(q)[1]
            out.append(_Site(q, last, last, f"runs {q} (a {f.lib}'s target) to its end", True, exit=True))
        for q in sorted(e.fns):
            for n, typed in _ended_reads(e, e.fns[q], f):
                out.append(_Site(q, n.lineno, n.end_lineno or n.lineno,
                                 f"reads `{_unparse_line(n)}` (where the code observes a {f.lib}'s end)", typed))
        return sorted(out, key=lambda s: (s.func, s.line, s.end, s.what))
    for q in sorted(e.fns):
        fn = e.fns[q]
        if not _visible(code, f, q, fn):
            continue
        if f.view == "iter":
            for x, a, b in iterations(fn.node):
                for y, g in _peeled(e, fn, x):
                    t = _form_match(code, f, g, y)
                    if t:
                        out.append(_Site(q, a, b, f"iterates `{_unparse_line(x)}`", t == "typed"))
                        break
        elif f.view == "tmp":
            for t_, a, b, stmt in read_modify_writes(fn.node):
                t = _form_match(code, f, fn, t_)
                if t:
                    out.append(_Site(q, a, b, f"loads {_unparse_line(t_)} in `{_unparse_line(stmt)}`", t == "typed"))
        elif f.view == "len":
            # a length snapshot: ``n = len(x)``, and what ``for _ in range(len(self._processes), n)`` has left
            lens = {}
            for n in own_nodes(fn.node):
                if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "len"
                        and len(n.args) == 1 and not n.keywords and not isinstance(n.args[0], ast.Starred)):
                    continue
                ref = e.expr_ref(n.func, fn)
                if ref is not None and ref[0] != "builtin":
                    continue                       # a project or imported function named len
                for y, g in _peeled(e, fn, n.args[0]):
                    t = _form_match(code, f, g, y)
                    if t:
                        lens[id(n)] = t == "typed"
                        out.append(_Site(q, n.lineno, n.end_lineno or n.lineno, f"reads `{_unparse_line(n)}`",
                                         t == "typed"))
                        break
            for n in own_nodes(fn.node):
                if isinstance(n, (ast.For, ast.AsyncFor)) and isinstance(n.iter, ast.Call) and \
                        isinstance(n.iter.func, ast.Name) and n.iter.func.id == "range":
                    typed = [lens[id(x)] for x in ast.walk(n.iter) if id(x) in lens]
                    if typed:
                        out.append(_Site(q, n.lineno, n.end_lineno or n.lineno,
                                         f"advances `for {_unparse_line(n.target)} in {_unparse_line(n.iter)}` (a "
                                         f"range over the length snapshot)", all(typed), loop=True))
        else:
            out += [_Site(q, a, b, what, True) for a, b, what in _path_writes(e, fn, f.path)]
    return sorted(out, key=lambda s: (s.func, s.line, s.end, s.what))


def _form_hits(code: _Code, forms: list[_Form], segs, nxt: "_Loc | None"):
    """The forms' sites the region runs: (typed hits, untyped hits, hits at the next location), each a list of
    (form, site). A site counts when its lines meet a segment, or it is in a project function the segments call
    (transitively). A ``:tmp`` site also counts at the thread's next location: the load half of the statement the
    next step is anchored at (the store half is that step's)."""
    callees: set[str] = set()
    hits, loose, edge = [], [], []
    for q, lo, hi in segs:
        for f in forms:
            for s in f.sites:
                if s.func != q:
                    continue
                if (lo <= s.line < hi or s.line < lo <= s.end < hi) if s.loop else (s.line < hi and s.end >= lo):
                    if (f, s) not in hits and (f, s) not in loose:
                        (hits if s.typed else loose).append((f, s))
        for _, tg, _ in code.calls(q, lo, hi):
            for t in tg:
                if t in code.fns:
                    callees |= {t} | code.callees(t)
    for f in forms:
        for s in f.sites:
            if s.func in callees and not s.exit and (f, s) not in hits and (f, s) not in loose:
                (hits if s.typed else loose).append((f, s))
            if f.view == "tmp" and nxt is not None and nxt.func == s.func and s.line <= nxt.line <= s.end \
                    and s.typed:
                edge.append((f, s))
    return hits, loose, edge


def _form_effect(code: _Code, st, v: str, m: "_Map", segs, nxt, unresolved: int, region: str, how: str,
                 assumptions: list[str]) -> "Check | None":
    """The effects check of a step that writes a variable tagged with forms (``m.forms``) or library methods
    (``m.calls``): pass when the region makes one of their writes; None when it does not and the variable has
    other references (the ordinary checks then decide); else uncertain (an untyped receiver, unresolved calls)
    or mismatch."""
    head = f"step {st.k} ({st.thread} {st.step}) writes {v}"
    results: list[Check] = []
    if m.forms:
        hits, loose, edge = _form_hits(code, m.forms, segs, nxt)
        if hits or edge:
            f, s = (hits or edge)[0]
            where = f"{s.func}, line {s.line}"
            if hits:
                return Check("effects", "pass", f"{head}: the code from {region} {s.what} ({where}), a write of "
                             f"{f.ref}", {"step": st.k, "variable": v, "how": how, "form": f.ref})
            assumptions.append(f"{v}: {f.ref} is written by the load half of `{s.what.split('`')[1]}` ({where}), the "
                               "statement the thread's next step is anchored at; the model splits it there")
            return Check("effects", "pass", f"{head}: the code {s.what} at the thread's next location ({where}): "
                         f"its load, a write of {f.ref}, comes before the store the next step makes",
                         {"step": st.k, "variable": v, "how": how, "form": f.ref, "boundary": True})
        names = " or ".join(dict.fromkeys(f.verb() for f in m.forms))
        if loose:
            f, s = loose[0]
            results.append(Check("effects", "uncertain", f"{head}: the code from {region} {s.what} ({s.func}, line "
                                 f"{s.line}) on a receiver whose class the static facts do not know, so whether "
                                 f"that is {f.ref} is not known", {"step": st.k, "variable": v, "how": how}))
        elif unresolved:
            results.append(Check("effects", "uncertain", f"{head}, and the code from {region} never {names} that the "
                                 f"facts see; it makes {unresolved} call(s) they could not resolve, which may do so",
                                 {"step": st.k, "variable": v}))
        else:
            results.append(Check("effects", "mismatch", f"abstraction mismatch: {head}, but the code from {region} "
                                 f"never {names} ({how})", {"step": st.k, "variable": v}))
    if m.calls:
        c = _external_check(code, st, v, m.calls, segs, unresolved, region, how, assumptions,
                            what="state inside a library object")
        if c.status == "pass":
            return c
        results.append(c)
    if m.states or m.coarse or m.functions or m.locals or m.locks or m.sync:
        return None
    return next((c for c in results if c.status == "uncertain"), results[0])


# ----------------------------------------------------------------------------- @external calls

CLASSIFY = ("classify it on its VARIABLES declaration (deixon_engine/skills/model-slice.md, \"Classifying variables\"): "
            "@code <module.Class.attr> if it models a Python attribute or local; @external <call> ... (the "
            "client calls that change it) if the state lives in another system; @ghost if it exists only to "
            "state a property; @unclassifiable: <why> if no tag form reaches its state. A variable the code does "
            "not write is @unclassifiable: <why>, whose verdict is uncertain, and never @ghost: @ghost is for "
            "bookkeeping the spec itself keeps")


def _excuse(mod, v: str) -> str:
    """The reason a variable's ``@unclassifiable`` tag gives, in the author's words (never the tag's own name)."""
    tags = mod.declaration_tags.get(v, (0, None))[1]
    why = " ".join(w.strip() for w in (getattr(tags, "unclassifiable", None) or []) if w.strip())
    return why or "no reason given"


def _unclassifiable_line(mod, kind_of: dict[str, str]) -> str | None:
    """The report line for variables the author marked ``@unclassifiable``: it says what cannot be checked and who
    said so. It is an uncertainty, never a pass (an excused variable is still never compared to the code)."""
    excused = sorted(v for v, k in kind_of.items() if k == "unclassifiable")
    if not excused:
        return None
    return ("unclassifiable variable(s) " + "; ".join(f"{v} ({_excuse(mod, v)})" for v in excused)
            + ": the author states no tag form reaches their state, so their writes are not compared to the "
              "code and the verdict stays uncertain")


def _ghost_held_by_the_code(code, mod, ghosts: list[str], steps) -> str | None:
    """The warning for a ``@ghost`` whose name the code keeps an item under: a ghost is never compared to the code
    and is dropped from every step's ``changed``/``mentions``, so one that stands for real state passes silently
    instead of leaving the verdict ``uncertain`` as ``@unclassifiable: <why>`` would. The tag carries no reference,
    so which code item the steps follow is the author's to say and only the name is checkable: the one thing the
    static facts can say against the claim "neither the program nor any other system stores it" is that the code
    does store something under that name, and this line says it. An assumption, never a verdict: nothing here
    decides whether the tag is wrong, it refuses to keep quiet about it."""
    if not ghosts:
        return None
    try:
        members = code.index.members()          # attributes, locals and module globals (``@code``'s own source)
    except Exception:  # noqa: BLE001 - a report, never a verdict: a fault here must not cost the confirmation
        return None

    def plain(name: str) -> str:
        """A variable's name and a code item's compared the way the skeleton writes them (``camel``, ``_attr``)."""
        return re.sub(r"[^a-z0-9]", "", name.lower())

    held: dict[str, list[str]] = {}
    for ref in members:
        held.setdefault(plain(ref.rsplit(".", 1)[-1]), []).append(ref)
    named = []
    for v in ghosts:
        refs = sorted(held.get(plain(v), []))
        if not refs:
            continue
        writing = [str(st.k) for st in steps if st.action in mod.definitions
                   and v in primed_variables(mod.definitions[st.action].body)]
        named.append(f"{v} (the code keeps {', '.join(refs[:3])}"
                     + (f", and step(s) {', '.join(writing)} write it" if writing else "") + ")")
    if not named:
        return None
    return ("@ghost variable(s) " + "; ".join(named) + ": a ghost is never compared to the code and is dropped "
            "from every step's changed/mentions, so a step that changes one of these passes unchecked; if the "
            "steps follow the code's item, mark that item @code, and if no tag form reaches their state, mark it "
            "@unclassifiable: <why> -- never @ghost, which is for bookkeeping the spec itself keeps")


@dataclass
class _Ext:
    name: str                 # as tagged
    kind: str                 # project | library | unresolved | unqualified | ctypes (CodeIndex.external_call)
    target: str | None        # the project function, for a project call
    cls: str                  # the class (or module) segment before the method
    method: str


def _external_calls(code: _Code, mod, var: str) -> list[_Ext]:
    tags = mod.declaration_tags.get(var)
    out = []
    for name in (tags[1].external_calls() if tags else []):
        kind, sym = code.index.external_call(name)
        head, _, method = name.rpartition(".")
        out.append(_Ext(name, kind, sym.name if sym is not None and kind in ("project", "unqualified") else None,
                        head.rpartition(".")[2], method))
    return out


def _region_call_nodes(code: _Code, segs) -> list[tuple[str, ast.Call]]:
    """(function, call node) of every call the segments make, and every call of the project functions
    they reach (transitively, as ``_region_writes`` follows them)."""
    eng = code.eng.e
    out, seen = [], set()
    for q, lo, hi in segs:
        fn = eng.fns.get(q)
        if fn is not None:
            out += [(q, c) for c in fn.call_nodes if lo <= c.lineno < hi]
        for _, targets, _ in code.calls(q, lo, hi):
            for t in targets:
                if t not in code.fns:
                    continue
                for g in sorted({t} | code.callees(t)):
                    gf = eng.fns.get(g)
                    if g in seen or gf is None:
                        continue
                    seen.add(g)
                    out += [(g, c) for c in gf.call_nodes]
    return out


def _factory(t: str) -> str | None:
    """The factory function a receiver's inferred type names (``ext:create_connection``: the result of a
    library function, not a class), or None. Builtin types (``ext:str``) and capitalised names are classes."""
    if not t.startswith("ext:"):
        return None
    name = t[4:].rsplit(".", 1)[-1]
    if not name or name[0].isupper() or isinstance(getattr(builtins, name, None), type):
        return None
    return name


# names one builtin under another spelling: ``io.open`` IS ``builtins.open``
_EXTERNAL_ALIASES = {"io.open": "builtins.open"}
# what a write through the file object ``open()`` returned calls (``f.write(...)``): a change to the file it
# opened, so it counts for ``@external builtins.open`` (a channel's put writing its file)
_FILE_WRITE_METHODS = frozenset({"write", "writelines", "truncate"})
_OPEN_RESULT_TYPES = frozenset({"ext:open", "ext:builtins.open", "ext:io.open"})
# the classes of the file objects open() returns, by mode (``io.FileIO.write`` names ``f.write`` on one)
_IO_FILE_CLASSES = frozenset({"FileIO", "BufferedWriter", "BufferedReader", "BufferedRandom", "TextIOWrapper",
                              "IOBase", "RawIOBase", "BufferedIOBase", "TextIOBase"})


def _canonical_external(name: str) -> str:
    """The canonical spelling of an external call name: ``io.open`` -> ``builtins.open``; others unchanged."""
    return _EXTERNAL_ALIASES.get(name, name)


def _read_only_open(c: ast.Call) -> bool:
    """A call of ``open`` whose mode is a literal that only reads (``open(p)``, ``open(p, 'rb')``): it changes
    no file, so it is not the write a step's ``@external builtins.open`` stands for. A mode that is not a
    literal may write, so it is not read-only."""
    mode = c.args[1] if len(c.args) > 1 else next((k.value for k in c.keywords if k.arg == "mode"), None)
    if mode is None:
        return True                                # the default mode, 'r'
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and not set(mode.value) & set("wax+")


def _call_text(e, fn, c: ast.Call, res) -> str:
    """The import path an external call resolves to, with a call of a builtin (``open(...)``: the facts say
    ``open``) spelled ``builtins.open``, so ``@external builtins.open`` can name it."""
    text = str(res.text or "")
    if isinstance(c.func, ast.Name) and "." not in text and hasattr(builtins, text):
        try:
            ref = e.ref(c.func.id, fn)
        except Exception:  # noqa: BLE001 - an engine without ``ref``: a bare name of a builtin is the builtin
            ref = ("builtin", text)
        if ref is not None and ref[0] == "builtin":
            text = f"builtins.{text}"
    return _canonical_external(text)


def _matches(code: _Code, fq: str, c: ast.Call, x: _Ext) -> tuple[str, str] | None:
    """How the call ``c`` in ``fq`` is the external call ``x``, and why: "resolved" (through the call graph or
    the receiver's known class), "by-name" (a call of that method name on a receiver whose class is not
    known to be another: unknown, the result of a library factory function, or one the facts typed both as
    a project class with that method and as something else), or None.

    A project wrapper (``self._sock_send(...)`` calling ``self._sock.send(...)``) is found by the caller,
    ``_region_call_nodes``, which also reads the calls of every project function the region reaches.

    ``ext:NoneType`` is not a type for this question: None is the None-first idiom's marker,
    never a real API surface (a call on genuine None crashes, so a None-only receiver at a call site
    means missed modelling, not knowledge). It is filtered from the receiver's types up front, so a
    None-only receiver matches by name like an unknown one."""
    e = code.eng.e
    fn = e.fns[fq]
    res = e.resolve_call(c, fn)
    if x.kind == "ctypes":
        return _matches_ctypes(code, fn, c, res, x)
    if x.target is not None:
        if x.target in res.targets:
            return "resolved", ""
        owner, _, m = x.target.rpartition(".")
        if owner in e.classes:
            family = set(e.mro(owner)) | e.subclasses(owner)
            if any(t.rpartition(".")[0] in family and t.rpartition(".")[2] == m for t in res.targets):
                return "resolved", ""
    elif res.status == "ext" and (_call_text(e, fn, c, res).split(".")[-2:]
                                  == _canonical_external(x.name).split(".")[-2:]):
        return "resolved", ""                      # the call's import path names the class and the method
    if (x.target is None and _canonical_external(x.name) == "builtins.open" and isinstance(c.func, ast.Attribute)
            and c.func.attr in _FILE_WRITE_METHODS):
        ts = e.types(c.func.value, fn)
        if ts and ts <= _OPEN_RESULT_TYPES:
            return "file-object", "its receiver is the file object open() returned"
    if (x.target is None and x.name.startswith("io.") and x.cls in _IO_FILE_CLASSES
            and isinstance(c.func, ast.Attribute) and c.func.attr == x.method):
        ts = e.types(c.func.value, fn)
        if ts and ts <= _OPEN_RESULT_TYPES:
            # open() returns an object of one of these io classes (which one, its mode says): the method of
            # that name is the call the tag names
            return "resolved", ""
    if not (isinstance(c.func, ast.Attribute) and c.func.attr == x.method):
        return None                                # another call
    ts = {t for t in e.types(c.func.value, fn) if t != "ext:NoneType"}   # None is no API surface
    if res.targets:
        # resolved to project code. For a library call: the receiver may still be the library's object,
        # when the facts also typed it as a factory's result or another non-project value
        if x.target is None and all(t.rpartition(".")[2] == x.method for t in res.targets):
            other = sorted(t for t in ts if t not in e.classes and (_factory(t) or t == f"ext:{x.cls}"))
            if other:
                return "by-name", (f"its receiver is typed both as project class(es) "
                                   f"{', '.join(sorted({t.rpartition('.')[0] for t in res.targets}))} and as "
                                   f"{', '.join(o[4:] + ('()' if _factory(o) else '') for o in other)}")
        return None                                # resolved to other project code
    if ts:
        if x.target is None:
            if f"ext:{x.cls}" in ts:
                return "resolved", ""
            if any(t in e.classes and any(b.split(".")[-1] == x.cls for k in e.mro(t)
                                          for b in getattr(e.classes.get(k), "ext_bases", []) or [])
                   for t in ts):
                return "resolved", ""              # a project class built on the library's class
            facs = sorted({f for f in map(_factory, ts) if f})
            if facs:                               # a factory's result: its class is not known
                return "by-name", f"its receiver is the result of {', '.join(f + '()' for f in facs)}, whose class is unknown"
        return None                                # the receiver's class is known, and it is another
    if e.expr_ref(c.func.value, fn) is not None:
        return None                                # a module, class or library name: known, and another
    return "by-name", "its receiver's class is unknown"


def _ctypes_info(code: _Code, name: str) -> dict | None:
    """The ctypes target ``name`` names: from the facts (``ConcurrencyFacts.ctypes_targets``) or the index
    (``CodeIndex.ctypes_target``); None when neither knows it."""
    ft = getattr(code.facts, "ctypes_targets", None)
    if isinstance(ft, dict) and name in ft:
        return ft[name]
    get = getattr(code.index, "ctypes_target", None)
    try:
        return get(name) if callable(get) else None
    except Exception:  # noqa: BLE001
        return None


def _matches_ctypes(code: _Code, fn, c: ast.Call, res, x: _Ext) -> tuple[str, str] | None:
    """How the call ``c`` is the ctypes foreign function ``x`` (``@external <module>.<global>``): "resolved" when
    the facts resolve the call to that target (status external, its name as text) or to the same foreign symbol
    of the same library used directly; "ctypes-by-name" when the facts do not resolve it and the call's name is
    the target's (the global's name, or the foreign symbol's), an assumption, never a pass; else None."""
    info = _ctypes_info(code, x.name) or {}
    text = str(getattr(res, "text", "") or "")
    facts_know = bool(getattr(code.facts, "ctypes_targets", None)) or bool(getattr(code.eng.e, "ctypes", None))
    if text == x.name:
        return "resolved", ""
    foreign, lib = info.get("foreign"), str(info.get("lib") or "")
    if foreign and text.rsplit(".", 1)[-1] == foreign and lib and \
            text.rsplit(".", 1)[0].rsplit(".", 1)[-1] == lib.rsplit(".", 1)[-1]:
        ft = getattr(code.facts, "ctypes_targets", None)
        if text in (ft or {}) or text.rsplit(".", 1)[0] in (getattr(code.eng.e, "ctypes", {}) or {}).get("libs", {}):
            return "resolved", ""                  # the same C symbol of the same library, called directly
    called = c.func.attr if isinstance(c.func, ast.Attribute) else c.func.id if isinstance(c.func, ast.Name) else None
    names = {x.name.rsplit(".", 1)[-1]} | ({foreign} if foreign else set())
    if called not in names:
        return None
    if facts_know and text in ((getattr(code.facts, "ctypes_targets", None) or {})):
        return None                                # resolved to another ctypes target
    why = ("the static facts resolve no ctypes targets" if not facts_know else
           f"the facts do not resolve this call (it reads {text or 'nothing'})")
    return "ctypes-by-name", why


# ----------------------------------------------------------------------------- the checks

def _combine(results: list[tuple[bool | None, str]]) -> tuple[bool | None, str]:
    for r in results:
        if r[0] is True:
            return r
    for r in results:
        if r[0] is None:
            return r
    return False, "; ".join(r[1] for r in results)


def _call_from_line(code: _Code, f1: str, l1: int, f2: str) -> bool:
    """Does a call on line ``l1`` of ``f1`` itself lead into ``f2`` (``f2`` called there, or reached through the
    callee called there)? A function passed as an argument is not called there, and calling an ``async def`` that
    the line does not await only creates a coroutine (``_not_run_by_call``)."""
    for c in code.fns.get(f1, {}).get("calls", []):
        if c["line"] != l1 or str(c.get("status", "")).startswith("arg:"):
            continue
        for t in c["targets"]:
            if t in code.fns and _not_run_by_call(code, f1, l1, t):
                continue
            if t == f2 or (t in code.fns and f2 in code.callees(t)):
                return True
    return False


def _call_step(code: _Code, stack: list, q) -> tuple[list | None, str]:
    """One move of a task from the top of its call ``stack`` (frames (function, line), outermost first, the last
    the task's current location) to ``q`` = (function, line). (the new stack, "") when q is
    reached within the same call invocation the model has the task in; (None, why) when it is a call boundary:

    - the same function, a later line: one call, forward;
    - the same function, the same or an earlier line: a loop iteration or a second call, which a static reading
      cannot tell apart: a boundary;
    - the current location's OWN line calls into q's function (directly, or through the callee called there):
      one call, a frame deeper (``await self._helper()`` then a step inside ``_helper``);
    - q's function is a frame the task entered earlier in the model (an outer frame of the stack) and q's line is
      after the line that frame called from: the task returned to its caller within one call;
    - anything else is a boundary, in particular q's function merely REACHABLE from the current function through
      some other call site (say ``connect()`` reaches ``_release_acquired`` through
      ``_create_connection`` at a later line, while the model has the task make a separate ``release()`` call):
      reachability is not the same invocation, and a call the facts cannot follow cannot be told apart from two
      calls."""
    f1, l1 = stack[-1]
    f2, l2 = q
    if f1 == f2:
        if l1 < l2:
            return stack[:-1] + [(f2, l2)], ""
        return None, (f"a call boundary: the task goes from line {l1} of {f1} back to line {l2} of it, which is a "
                      "loop iteration or a second call of the function, and a static reading cannot tell them apart; "
                      "between two calls control is in the caller's code, which the code under test does not include "
                      "and which may suspend")
    if _call_from_line(code, f1, l1, f2):
        return stack + [(f2, l2)], ""
    for i in range(len(stack) - 2, -1, -1):
        g, lg = stack[i]
        if g == f2 and l2 > lg:
            return stack[:i] + [(f2, l2)], ""
    down = code.path_call(f1, f2, min_line=l1)
    up = code.path_call(f2, f1, max_line=l2)
    if down is not None or up is not None:
        how = (f"{f1} reaches {f2} only through its call at line {down[0]}, not from the step's own line {l1}"
               if down is not None else
               f"{f2} calls into {f1} (at line {up[0]}), but the model never had the task in that call of {f2}")
        return None, (f"a call boundary: {f1} (line {l1}) and then {f2} (line {l2}): {how}, so the call graph's "
                      "reachability does not show one invocation; between the end of one call and the start of "
                      "another control is in the caller's code, which the code under test does not include and "
                      "which may suspend (an await between the two calls)")
    return None, (f"a call boundary: {f1} (line {l1}) and {f2} (line {l2}) are separate calls (neither function calls "
                  f"the other), so between the end of the call of {f1} and the start of the call of {f2} control is in "
                  "the caller's code, which the code under test does not include and which may suspend (an await "
                  "between the two calls)")


def _call_stack(code: _Code, seq) -> list:
    """The call stack (``_call_step``) after a task's locations ``seq`` ((function, line), in the model's order); a
    call boundary starts a new stack at the location after it."""
    stack: list = []
    for loc in seq:
        if loc is None or loc[0] is None:
            stack = []
            continue
        nxt = _call_step(code, stack, loc)[0] if stack else None
        stack = nxt if nxt is not None else [tuple(loc)]
    return stack


def _call_boundary(code: _Code, p, q, stack: list | None = None) -> str | None:
    """Does a task's pause from point p = (function, line) to q (same shape) leave one call invocation of the code
    under test? Then control is in the CALLER's code between the two points, which the code under
    test does not include and which may suspend (an application that awaits anything between ``pause_reading()``
    and ``resume_reading()``), so the asyncio rule may not refute the pause. The reason, or None when the pause lies
    wholly inside one call. Decided from the path the model has the task take (``_call_step``), not
    from the call graph's reachability: ``stack``, the task's frames up to p (``_call_stack`` over its earlier
    locations; p alone when omitted).

    q None (the thread never runs again) is no question: the pause is possible anyway."""
    if q is None or p is None:
        return None
    if p[0] is None or q[0] is None:
        return None
    st = list(stack) if stack and tuple(stack[-1]) == (p[0], p[1]) else [(p[0], p[1])]
    return _call_step(code, st, (q[0], q[1]))[1] or None


def _switch(code: _Code, p, q, model: str) -> tuple[bool | None, str]:
    """Can the thread be switched out between point p=(function, line) and q (None: it never runs again)?"""
    facts = code.facts
    f1, l1 = p
    if q is None:
        r = facts.switch_window(f1, l1, None, model)
        return (True, "the thread does not run again: it is switched out at the latest when it ends") \
            if r[0] is not True else r
    f2, l2 = q
    if f1 == f2:
        if l1 <= l2:
            return facts.switch_window(f1, l1, l2, model)
        return _combine([facts.switch_window(f1, l1, None, model), facts.switch_window(f1, None, l2, model)])
    down = code.path_call(f1, f2, min_line=l1)
    if down is not None:
        return _combine([facts.switch_window(f1, l1, down[0], model), facts.switch_window(f2, None, l2, model)])
    up = code.path_call(f2, f1, max_line=l2)
    if up is not None:
        r = _combine([facts.switch_window(f1, l1, None, model), facts.switch_window(f2, up[0], l2, model)])
        if r[0] is False and up[1]:
            return None, r[1] + "; frames in between were not analysed"
        return r
    return _combine([facts.switch_window(f1, l1, None, model), facts.switch_window(f2, None, l2, model)])


# ----------------------------------------------------------------------------- GIL refutation needs positive knowledge
#
# CPython with the GIL switches threads only at eval-breaker checks (``dxshim.gil``): a function's entry
# (RESUME), a loop back-edge, after a C call returns, inside a C call that blocks. The facts' switch window
# answers "no switch point" when it finds none of these between the two accesses. That answer may only refute
# when the window holds no call of any kind, no RESUME, no back-edge, no ``with`` and no attribute access that
# could run Python code (every kind of wrong static GIL refutation seen so far
# had one of these causes: a back-edge, a blocking callee, stdlib Python calls, a coroutine judged by asyncio rules, and
# C calls skipped as "known C code" although CPython 3.12+ checks the eval breaker after a C call returns).
# So a "no switch point" window is re-checked here, one instruction at a time. A C call (``C_BUILTINS``,
# ``C_TYPES`` and the C functions of the standard library, found by introspecting the library itself) whose
# return lies in the window is a switch point; one CPython may specialise inline (``len``, ``isinstance``,
# ``type(x)``, ``list.append``: no check after it, measured) or that is the second access itself is uncertain:
#
# - a call whose callee is not known to be C code (an unresolved callee, a method on a receiver of unknown class)
#   may enter Python code (RESUME): uncertain; one known to be Python (a project function, a stdlib function
#   written in Python) has a switch point at its entry, before its effect;
# - an attribute access that may run a property, a Python descriptor or ``__getattr__`` (a receiver of unknown
#   class included): uncertain (Python known to run there: a switch point);
# - a ``with`` (it calls ``__enter__``/``__exit__``), an import, iteration, a suspension: uncertain.
#
# A call at the window's first instruction whose callee is Python enters it before its effect, and may also
# switch inside it after its effect (``self._add_emitter(e)``: ``set.add`` returns, then the eval-breaker check
# runs): uncertain either way, since the window holds a call.

C_BUILTINS = frozenset({
    "len", "isinstance", "issubclass", "id", "hash", "callable", "getattr", "hasattr", "setattr", "delattr",
    "type", "abs", "min", "max", "sum", "any", "all", "ord", "chr", "divmod", "round", "bool", "int", "float",
    "str", "bytes", "bytearray", "tuple", "list", "dict", "set", "frozenset", "object", "slice", "range",
    "enumerate", "zip", "reversed", "map", "filter", "iter", "next", "sorted", "repr", "format", "pow", "hex",
    "oct", "bin", "vars", "dir", "globals", "locals", "super",
})
# the dunder methods a builtin dispatches to: when an argument's class (a project class) defines one in Python,
# the builtin runs Python code
_BUILTIN_DUNDERS = {
    "len": {"__len__"}, "hash": {"__hash__"}, "bool": {"__bool__", "__len__"}, "int": {"__int__", "__index__"},
    "float": {"__float__"}, "str": {"__str__", "__repr__"}, "repr": {"__repr__"}, "format": {"__format__"},
    "iter": {"__iter__", "__getitem__"}, "next": {"__next__"}, "list": {"__iter__", "__len__"},
    "tuple": {"__iter__", "__len__"}, "set": {"__iter__", "__hash__", "__eq__"}, "frozenset": {"__iter__"},
    "dict": {"__iter__", "keys", "__getitem__"}, "sorted": {"__iter__", "__lt__"}, "min": {"__iter__", "__lt__"},
    "max": {"__iter__", "__gt__", "__lt__"}, "sum": {"__iter__", "__add__", "__radd__"}, "any": {"__iter__", "__bool__"},
    "all": {"__iter__", "__bool__"}, "getattr": {"__getattr__", "__getattribute__"},
    "hasattr": {"__getattr__", "__getattribute__"}, "setattr": {"__setattr__"}, "delattr": {"__delattr__"},
    "isinstance": {"__instancecheck__"}, "issubclass": {"__subclasscheck__"}, "abs": {"__abs__"},
    "round": {"__round__"}, "reversed": {"__reversed__", "__len__", "__getitem__"}, "enumerate": set(),
    "zip": set(), "map": set(), "filter": set(), "dir": {"__dir__"},
}
# builtin calls that take a callable and may call it (a Python key function, a Python callable): only C-level
# when no such argument is passed
_CALLS_BACK = {"sorted": {"key"}, "min": {"key", "default"}, "max": {"key", "default"}, "map": None, "filter": None}
# library classes known by the facts' short name (``ext:deque``): name -> (module, attribute)
C_TYPES = {
    "dict": ("builtins", "dict"), "list": ("builtins", "list"), "set": ("builtins", "set"),
    "frozenset": ("builtins", "frozenset"), "tuple": ("builtins", "tuple"), "str": ("builtins", "str"),
    "bytes": ("builtins", "bytes"), "bytearray": ("builtins", "bytearray"), "int": ("builtins", "int"),
    "float": ("builtins", "float"), "bool": ("builtins", "bool"), "object": ("builtins", "object"),
    "deque": ("collections", "deque"), "defaultdict": ("collections", "defaultdict"),
    "OrderedDict": ("collections", "OrderedDict"), "Counter": ("collections", "Counter"),
    "Lock": ("_thread", "LockType"), "LockType": ("_thread", "LockType"), "allocate_lock": ("_thread", "LockType"),
    "RLock": ("_thread", "RLock"), "Condition": ("threading", "Condition"), "Event": ("threading", "Event"),
    "Semaphore": ("threading", "Semaphore"), "BoundedSemaphore": ("threading", "BoundedSemaphore"),
    "Barrier": ("threading", "Barrier"), "Thread": ("threading", "Thread"), "Timer": ("threading", "Timer"),
    "Queue": ("queue", "Queue"), "LifoQueue": ("queue", "LifoQueue"), "PriorityQueue": ("queue", "PriorityQueue"),
    "SimpleQueue": ("queue", "SimpleQueue"), "Popen": ("subprocess", "Popen"), "socket": ("socket", "socket"),
    "Future": ("concurrent.futures", "Future"), "ThreadPoolExecutor": ("concurrent.futures", "ThreadPoolExecutor"),
    "array": ("array", "array"), "WeakValueDictionary": ("weakref", "WeakValueDictionary"),
    "WeakKeyDictionary": ("weakref", "WeakKeyDictionary"), "WeakSet": ("weakref", "WeakSet"),
}
# standard-library modules never imported to introspect them (side effects on import, or a GUI)
_NO_IMPORT = frozenset({"antigravity", "this", "tkinter", "turtle", "turtledemo", "idlelib", "webbrowser", "pydoc",
                        "ensurepip", "venv", "lib2to3", "test", "__main__", "pdb", "code", "site"})
_C_KINDS = None


def _c_kinds():
    global _C_KINDS
    if _C_KINDS is None:
        import types as _t
        _C_KINDS = (_t.BuiltinFunctionType, _t.MethodDescriptorType, _t.WrapperDescriptorType,
                    _t.ClassMethodDescriptorType, _t.MethodWrapperType, _t.GetSetDescriptorType,
                    _t.MemberDescriptorType)
    return _C_KINDS


def _stdlib(dotted: str):
    """The standard-library object ``dotted`` names (``subprocess.Popen``, ``time.monotonic``), imported from the
    library itself (never the project's code); None when it is not one or cannot be found."""
    import importlib
    import sys as _sys
    parts = dotted.split(".")
    top = parts[0]
    names = getattr(_sys, "stdlib_module_names", ())
    if top != "builtins" and (top not in names or top in _NO_IMPORT or top.startswith("_") and top not in
                              ("_thread", "_collections", "_queue", "_socket", "_io")):
        return None
    for i in range(len(parts), 0, -1):
        mod = ".".join(parts[:i])
        try:
            obj = importlib.import_module(mod)
        except Exception:  # noqa: BLE001 - not a module (an attribute path), or not importable here
            continue
        try:
            for p in parts[i:]:
                obj = getattr(obj, p)
        except AttributeError:
            return None
        return obj
    return None


def _static(cls, name: str):
    import inspect
    try:
        return inspect.getattr_static(cls, name)
    except AttributeError:
        return _MISSING_ATTR


_MISSING_ATTR = object()


def _callable_kind(obj) -> str:
    """'c', 'py' or 'unknown' for a library callable found by introspection."""
    import types as _t
    if obj is None or obj is _MISSING_ATTR:
        return "unknown"
    if isinstance(obj, (staticmethod, classmethod)):
        obj = obj.__func__
    if isinstance(obj, _t.FunctionType) or isinstance(obj, _t.MethodType) and isinstance(obj.__func__, _t.FunctionType):
        return "py"
    if isinstance(obj, _c_kinds()):
        return "c"
    if isinstance(obj, type):
        # constructing a class runs its __new__ and __init__ (and a metaclass __call__)
        kinds = {_callable_kind(_static(obj, m)) for m in ("__new__", "__init__")}
        meta = _callable_kind(_static(type(obj), "__call__"))
        if "py" in kinds or meta == "py":
            return "py"
        return "c" if kinds <= {"c"} and meta == "c" else "unknown"
    return "unknown"


def _library_class(t: str):
    """The library class an ``ext:`` type names, by its short name; None when not known."""
    if not t.startswith("ext:"):
        return None
    short = t[4:].rsplit(".", 1)[-1]
    if short not in C_TYPES:
        return None
    mod, attr = C_TYPES[short]
    return _stdlib(f"{mod}.{attr}")


def _attr_on_class(cls, name: str, store: bool) -> str:
    """'plain', 'py' or 'unknown': does reading (or storing) ``name`` on an instance of library class ``cls`` run
    Python code (a property, a Python descriptor, a Python ``__getattr__``/``__getattribute__``/``__setattr__``)?"""
    import types as _t
    for hook in (("__setattr__",) if store else ("__getattribute__", "__getattr__")):
        if _callable_kind(_static(cls, hook)) == "py":
            return "py"
    a = _static(cls, name)
    if a is _MISSING_ATTR:
        return "plain"                             # an instance attribute
    if isinstance(a, property):
        return "py"
    if isinstance(a, _c_kinds()) or isinstance(a, (_t.FunctionType, staticmethod, classmethod, int, float, str,
                                                   bytes, bool, tuple, frozenset, type(None), type)):
        return "plain"                             # a C descriptor, or a value / method loaded as a value
    tp = type(a)
    hooks = ("__set__",) if store else ("__get__",)
    if any(_callable_kind(_static(tp, h)) == "py" for h in hooks):
        return "py"
    return "plain"


def _ext_base_classes(e, cq: str) -> tuple[list, list[str]]:
    """The library base classes of project class ``cq`` (through its project bases): (classes found in the
    standard library, names not found there)."""
    found, missing = [], []
    for k in e.mro(cq):
        for b in getattr(e.classes.get(k), "ext_bases", []) or []:
            obj = _stdlib(b) if "." in b else _stdlib(f"builtins.{b}")
            if isinstance(obj, type):
                found.append(obj)
            elif b not in ("object", "builtins.object"):
                missing.append(b)
    return found, missing


def _project_dunders(e, ts, names: set[str]) -> str | None:
    """A Python dunder among ``names`` that a project class of the types ``ts`` defines (itself or through its
    library bases), or None."""
    for t in ts:
        if t not in e.classes:
            continue
        for k in e.mro(t):
            c = e.classes.get(k)
            hit = (getattr(c, "dunders", set()) | set(getattr(c, "methods", {}))) & names if c else set()
            if hit:
                return f"{k}.{sorted(hit)[0]}"
        found, _ = _ext_base_classes(e, t)
        for cls in found:
            for n in names:
                if _callable_kind(_static(cls, n)) == "py":
                    return f"{cls.__module__}.{cls.__qualname__}.{n}"
    return None


def _call_kind(e, fn, c: ast.Call) -> tuple[str, str]:
    """('c' | 'py' | 'unknown', text) for the call ``c`` in function ``fn``: 'c' only when its callee is known to
    be C code (``C_BUILTINS`` with arguments that run no Python dunder, a C method of a known library class, a
    C function of the standard library); 'py' when it is known to be Python (a project function, a standard-library
    function or class written in Python); else 'unknown'."""
    text = ast.unparse(c.func) if hasattr(ast, "unparse") else "a call"
    try:
        res = e.resolve_call(c, fn)
    except Exception:  # noqa: BLE001 - an analysis error is not knowledge
        return "unknown", text
    targets = list(getattr(res, "targets", []) or [])
    if targets:
        if all(t in e.fns and (e.fns[t].is_gen or e.fns[t].is_async) for t in targets) and \
                not (getattr(res, "ctor", None) or getattr(res, "ctors", ())):
            return "c", f"{text} (creates a generator or coroutine: no Python code runs)"
        return "py", f"{text} (Python: {', '.join(sorted(targets)[:2])})"
    if getattr(res, "ctor", None) or getattr(res, "ctors", ()):
        return "py", f"{text} (constructs a project class)"
    ct = getattr(e, "ctypes", None) or {}
    rt = str(getattr(res, "text", "") or "")
    info = (ct.get("targets") or {}).get(rt) or (ct.get("libs") or {}).get(rt.rsplit(".", 1)[0])
    if info is not None:
        if info.get("releases_gil", True):
            return "py", f"{text} (a ctypes foreign function: the GIL is released around the foreign call)"
        return "c", f"{text} (a ctypes foreign function that keeps the GIL: PyDLL / PYFUNCTYPE)"
    ref = e.expr_ref(c.func, fn)
    if ref is not None and ref[0] == "class":
        return "py", f"{text} (constructs project class {ref[1]})"
    if ref is not None and ref[0] == "builtin":
        name = ref[1]
        if name not in C_BUILTINS:
            return "unknown", f"{text} (builtin {name} is not on the C-level allowlist)"
        kw = {k.arg for k in c.keywords}
        if name in _CALLS_BACK and (_CALLS_BACK[name] is None or kw & _CALLS_BACK[name]):
            return "unknown", f"{text} (calls back a callable that may be Python)"
        args = [a.value if isinstance(a, ast.Starred) else a for a in c.args] + [k.value for k in c.keywords]
        dunders = _BUILTIN_DUNDERS.get(name, set())
        if name in ("getattr", "hasattr", "setattr", "delattr") and len(c.args) >= 2:
            # an attribute access by name: a property or a Python __getattr__ of the receiver's class runs
            obj = c.args[0]
            attr = c.args[1].value if isinstance(c.args[1], ast.Constant) and isinstance(c.args[1].value, str) else None
            kind, why = _attr_kind(e, fn, obj, attr, store=name in ("setattr", "delattr"))
            if kind != "plain":
                return ("py" if kind == "py" else "unknown"), f"{text} ({why})"
        for a in args:
            hit = _project_dunders(e, e.types(a, fn), dunders) if dunders else None
            if hit:
                return "py", f"{text} (runs the Python {hit})"
        return "c", f"{text} (C builtin {name})"
    if ref is not None and ref[0] in ("ext",):
        obj = _stdlib(ref[1])
        kind = _callable_kind(obj)
        if kind == "unknown":
            return "unknown", f"{text} ({ref[1]} is not a known C-level callable)"
        return kind, f"{text} ({ref[1]} is {'C code' if kind == 'c' else 'written in Python'})"
    if ref is not None and ref[0] in ("func", "module"):
        return "py", f"{text} (Python)"
    if isinstance(c.func, ast.Attribute):
        m = c.func.attr
        ts = e.types(c.func.value, fn)
        if not ts:
            return "unknown", f"{text} (its receiver's class is not known)"
        kinds, why = set(), []
        for t in ts:
            if t in e.classes:
                look = e.lookup(t, m) if hasattr(e, "lookup") else None
                if look:
                    kinds.add("py")
                    why.append(f"{look} is Python")
                    continue
                found, missing = _ext_base_classes(e, t)
                k = "unknown"
                for cls in found:
                    k2 = _callable_kind(_static(cls, m))
                    if k2 != "unknown":
                        k = k2
                        why.append(f"{cls.__module__}.{cls.__qualname__}.{m} is {'C code' if k2 == 'c' else 'Python'}")
                        break
                if k == "unknown":
                    why.append(f"{t}.{m} is not known" + (f" (library base {', '.join(missing)} not analysed)"
                                                          if missing else ""))
                kinds.add(k)
                continue
            cls = _library_class(t)
            if cls is None:
                kinds.add("unknown")
                why.append(f"{t[4:] if t.startswith('ext:') else t} is not a known library class")
                continue
            k = _callable_kind(_static(cls, m))
            kinds.add(k)
            why.append(f"{cls.__module__}.{cls.__qualname__}.{m} is "
                       + {"c": "C code", "py": "written in Python", "unknown": "not known"}[k])
        kind = "py" if "py" in kinds else ("c" if kinds == {"c"} else "unknown")
        return kind, f"{text} ({'; '.join(why)})"
    return "unknown", f"{text} (callee not resolved)"


def _attr_kind(e, fn, recv, attr: str | None, store: bool = False, strict: bool = False) -> tuple[str, str]:
    """('plain' | 'py' | 'unknown', why) for an attribute access ``recv.attr``: does it run Python code (a property,
    a Python descriptor, ``__getattr__``)? A receiver of unknown class is 'plain' unless the name is a property of
    some project class (as the facts' own switch analysis rules; listed in its assumption); with ``strict`` (a
    refutation's window), a receiver of unknown class is 'unknown': nothing shows the access runs no Python."""
    ref = e.expr_ref(recv, fn)
    if ref is not None:
        if ref[0] == "module":
            return "plain", "a module attribute"
        if ref[0] in ("ext", "builtin"):
            obj = _stdlib(ref[1]) if ref[0] == "ext" else _stdlib(f"builtins.{ref[1]}")
            if obj is None:
                return "plain", "an attribute of a library module or class"
            if isinstance(obj, type) and attr is not None:
                a = _static(obj, attr)
                if isinstance(a, property):
                    return "plain", "a class-level property object (not called)"
            return "plain", "an attribute of a library module or class"
        return "plain", "an attribute of a project class or function object"
    if attr is None:
        return "unknown", "an attribute named at run time"
    ts = e.types(recv, fn)
    if not ts:
        if attr in getattr(e, "prop_names", set()):
            return "unknown", f"{attr} is a property of some project class and the receiver's class is unknown"
        if strict:
            return "unknown", (f"{attr} on a receiver whose class is not known: a property, descriptor or "
                               "__getattr__ may run Python code there")
        return "plain", "a receiver of unknown class (assumed a plain attribute)"
    out = "plain"
    why = "a plain attribute"
    for t in ts:
        if t in e.classes:
            for k in e.mro(t):
                c = e.classes.get(k)
                if c is None:
                    continue
                if attr in (c.setters if store else c.props):
                    return "py", f"{k}.{attr} is a Python property"
                if c.dunders & ({"__setattr__"} if store else {"__getattr__", "__getattribute__"}):
                    if store or "__getattribute__" in c.dunders or not any(attr in e.classes[x].attrs
                                                                          for x in e.mro(t) if x in e.classes):
                        return "py", f"{k} defines Python attribute access"
            found, missing = _ext_base_classes(e, t)
            for cls in found:
                k = _attr_on_class(cls, attr, store)
                if k == "py":
                    return "py", f"{cls.__module__}.{cls.__qualname__}.{attr} runs Python code"
            if missing and not any(attr in e.classes[x].attrs for x in e.mro(t) if x in e.classes):
                out, why = "unknown", f"{t}.{attr} may be defined by library base {', '.join(missing)}, not analysed"
            continue
        cls = _library_class(t)
        if cls is None:
            if out == "plain":
                out, why = "unknown", f"{attr} on {t[4:] if t.startswith('ext:') else t}, a class not analysed"
            continue
        k = _attr_on_class(cls, attr, store)
        if k == "py":
            return "py", f"{cls.__module__}.{cls.__qualname__}.{attr} runs Python code"
    return out, why


# horizontal whitespace only (``[ \t]``): ``\s`` crosses a newline, so a bare ``raise`` followed by a line
# ``events, file_changes = {}, []`` read as ``raise X, msg``
_PY2_PATTERNS = (
    ("except X, e:", re.compile(r"^[ \t]*except[ \t]+[A-Za-z_][\w.]*[ \t]*,[ \t]*[A-Za-z_]\w*[ \t]*:", re.M)),
    ("print statement", re.compile(r"^[ \t]*print[ \t]+(?:[\"'>]|[A-Za-z_][\w.]*[ \t]*(?:$|[,%+]|\"))(?![ \t]*=)",
                                   re.M)),
    ("collections ABC alias removed in Python 3.10",
     re.compile(r"\bcollections\.(?:Mutable(?:Set|Mapping|Sequence)|Mapping|Sequence|Iterable|Iterator|Callable|"
                r"Hashable|Sized|Container|MappingView|KeysView|ItemsView|ValuesView|Set)\b|"
                r"^from\s+collections\s+import\s+[^\n]*\b(?:Mutable(?:Set|Mapping|Sequence)|Mapping|Sequence|"
                r"Iterable|Callable|Hashable|Sized|Container)\b", re.M)),
    ("raise X, msg", re.compile(r"^[ \t]*raise[ \t]+[A-Za-z_][\w.]*[ \t]*,[ \t]*\S", re.M)),
)
# syntax Python 3 rejects: a match in a file Python 3 parses is not that syntax
_PY2_SYNTAX_ONLY = frozenset({"print statement", "raise X, msg"})
# id(index) -> (a weak reference to that index, the result): the reference proves the id was not reused by a
# later index after the first was collected (a recycled id returned another tree's verdict)
_PY2_CACHE: dict[int, tuple] = {}


def _census_says_python3(index) -> bool:
    """True when the census's ``python_target`` for this index is ``3.x``: the boundary found no Python 2
    evidence in the package's own files (or metadata rules Python 2 out), so confirm asserts no Python 2 either
    (the two must agree). False when the census cannot read the index (a test double): the scan stands."""
    try:
        from .survey.census import python_target
        target, _ = python_target(index)
    except Exception:  # noqa: BLE001 - an index without the census's fields
        return False
    return isinstance(target, str) and target.startswith("3.x")


def _python2_evidence(code: "_Code") -> str | None:
    """Where the code under study shows it targets Python 2 (``except X, e:``, a print statement, a collections
    ABC alias removed in 3.10, ``raise X, msg``), read from the source text of the index's files; None when
    nothing does. The switch rules applied are CPython 3.12-3.14's, which such code was not written for."""
    index = code.index
    key = id(index)
    hit = _PY2_CACHE.get(key)
    if hit is not None and hit[0]() is index:
        return hit[1]
    found: list[str] = []
    root = Path(getattr(index, "root", "."))
    files = sorted({f for m in getattr(index, "modules", {}).values() for f in getattr(m, "files", [])})
    # vendored code and scripts outside the package say nothing about the library's own target (a vendored
    # ``vendor/selectors34.py`` or an example script would put a false Python 2
    # assumption on every switch verdict); ``census.python2_scope`` names them
    try:
        from .survey.census import python2_scope
        skip = python2_scope(index)
    except Exception:  # noqa: BLE001 - an index without the census's fields: scan everything, as before
        skip = {}
    files = [f for f in files if f not in skip]
    for rel in files:
        try:
            text = (root / rel).read_text(errors="replace")
        except OSError:
            continue
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            tree = None
        parses = tree is not None
        if tree is None and hasattr(index, "source_ast"):
            # the index's rewritten tree (``async`` as a name, Python 2 forms): the same lines, so its string
            # spans are the file's (a module that does not parse must not have a print statement in a
            # docstring cited as Python 2 evidence)
            try:
                tree = index.source_ast(rel)
            except (SyntaxError, ValueError, KeyError, OSError):
                tree = None
        strings = []
        literal: set[int] = set()
        if tree is not None:                # a match inside a string (a docstring's example) is not code
            # by position, not by line: in the rewritten tree ``print "x"`` is a call whose string shares the line
            strings = [((n.lineno, n.col_offset), (n.end_lineno or n.lineno, n.end_col_offset or 0))
                       for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes))]
        else:                               # no tree: skip the lines that start inside a string or a comment
            try:
                from .index.py2 import literal_lines
                literal = literal_lines(text) or set()
            except ImportError:
                literal = set()
        for what, rx in _PY2_PATTERNS:
            if parses and what in _PY2_SYNTAX_ONLY:
                continue
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                pos = (line, len(text[:m.start()].rsplit("\n", 1)[-1].encode()))
                if line in literal or any(lo < pos < hi for lo, hi in strings):
                    continue
                found.append(f"{what} at {rel}:{line}")
                break
        if len(found) >= 3:
            break
    result = "; ".join(found[:3]) if found else None
    if result is not None and _census_says_python3(index):
        result = None
    try:
        _PY2_CACHE[key] = (weakref.ref(index), result)
    except TypeError:                         # an object that takes no weak reference: not cached
        pass
    return result


def _switch_windows(code: _Code, p, q) -> list[tuple[str, int | None, int | None]]:
    """The (function, first line or None for its entry, last line or None for its exit) windows ``_switch``
    asks the facts about, for the pause from point p to point q."""
    f1, l1 = p
    if q is None:
        return [(f1, l1, None)]
    f2, l2 = q
    if f1 == f2:
        return [(f1, l1, l2)] if l1 <= l2 else [(f1, l1, None), (f1, None, l2)]
    down = code.path_call(f1, f2, min_line=l1)
    if down is not None:
        return [(f1, l1, down[0]), (f2, None, l2)]
    up = code.path_call(f2, f1, max_line=l2)
    if up is not None:
        return [(f1, l1, None), (f2, up[0], l2)]
    return [(f1, l1, None), (f2, None, l2)]


def _window_instructions(code: _Code, f: str, la: int | None, lb: int | None, ka: int | None = None,
                         kb: int | None = None):
    """(bytecode, first index, last index, indices on a path between them) of one window, or a reason why the
    window cannot be read instruction by instruction. ``ka``/``kb``: the window's first/last instruction itself,
    when it is known (an access inside a line), instead of the line's access/write that ``_ends``
    picks."""
    eng = code.eng
    get = getattr(eng, "code", None)
    c = get(f) if callable(get) else None
    if c is None or not hasattr(c, "ins") or not hasattr(c, "reach"):
        return f"no bytecode of {f} to re-check the window"
    ends = getattr(eng, "_ends", None)
    if not callable(ends):
        return "the facts expose no window ends"
    a, b = ends(c, la, lb)
    n = len(c.ins)
    if la is None:
        a = 0
    if lb is None:
        b = n - 1
    if ka is not None:
        a = ka
    if kb is not None:
        b = kb
    if a is None or b is None:
        return "an end of the window is not an instruction"
    bounded = lb is not None or kb is not None
    on = [k for k in range(a, b + 1)
          if (k == a or (c.reach[a] >> k) & 1) and (not bounded or k == b or (c.reach[k] >> b) & 1)]
    return c, a, b, on


def _attr_nodes(fn, ins) -> list:
    """The attribute nodes of ``fn``'s own body an attribute instruction may be: those on its line with its name
    (when the instruction's position matches no node exactly)."""
    pos = getattr(ins, "positions", None)
    line = getattr(pos, "lineno", None)
    name = ins.argval if isinstance(ins.argval, str) else None
    node = getattr(fn, "node", None)
    if line is None or name is None or node is None:
        return []
    return [n for n in _own_nodes(node) if isinstance(n, ast.Attribute) and n.attr == name
            and n.lineno <= line <= (n.end_lineno or n.lineno)]


def _blocking_at(code: _Code, fn, c: ast.Call) -> bool:
    """The call is one the facts already know blocks (Thread.join, a blocking
    acquire, ...): it parks the thread and releases the GIL."""
    try:
        blocking = code.blocking_calls(fn.q) if hasattr(code, "blocking_calls") else []
    except Exception:  # noqa: BLE001 - an analysis error is not knowledge
        return False
    return any(ln == c.lineno for ln, _text, _last in blocking)


def _callee_switches(code: _Code, e, fn, c: ast.Call, depth: int = 0) -> str:
    """Where the Python code a call at a window's start runs may switch after the call's effect: "" only when
    every project function it may call is known to have no switch point but its own entry (no call, back-edge,
    property or other Python code inside), else a description. A callee that is not project code: not known."""
    try:
        res = e.resolve_call(c, fn)
    except Exception:  # noqa: BLE001
        return "its callee is not resolved"
    targets = list(getattr(res, "targets", []) or [])
    if not targets:
        # A library callee the facts already know blocks parks the
        # thread and releases the GIL: it may switch after its effect even
        # though its body is not project code the analysis can read.
        if _blocking_at(code, fn, c):
            return ""
        return f"{ast.unparse(c.func)} is not project code the analysis can read"
    eng = code.eng
    for t in targets:
        bc = eng.code(t) if callable(getattr(eng, "code", None)) else None
        if bc is None or not hasattr(bc, "classify"):
            return f"no bytecode of {t}"
        bc.classify("threads")
        kinds = {k: d for k, d in bc.kind.get("threads", {}).items() if not (bc.ins[k].opname == "RESUME")}
        if kinds:
            k, d = min(kinds.items())
            return f"{t} has a switch point inside: {d} (line {bc.line(k)})"
        if bc.maybe.get("threads"):
            k, d = min(bc.maybe["threads"].items())
            return f"{t} may switch inside: {d} (line {bc.line(k)})"
        r = _gil_positive(code, [(t, None, None)], "threads")
        if r[0] is not False:
            return f"{t}: {r[1]}"
    return ""


# C calls CPython 3.13+ may specialise inline (CALL_LEN, CALL_ISINSTANCE, CALL_TYPE_1, CALL_LIST_APPEND): no
# eval-breaker check after them once specialised (probe_switch_r5.py on 3.14.6: 0 switches in 3,000,000 windows
# each, against ~0.9-1.6 million for abs(), deque.append, bytes.join, str(), tuple(), dict.get). Before
# specialisation the generic CALL checks after it returns, so such a call is neither a switch point nor its absence.
_INLINE_C_BUILTINS = {"len": 1, "isinstance": 2, "type": 1}
_INLINE_C_METHODS = {"builtins.list.append"}
# instructions that are, or may be, a switch point or run Python code, beyond calls and attribute accesses
_WITH_OPS = frozenset({"BEFORE_WITH", "BEFORE_ASYNC_WITH", "LOAD_SPECIAL", "WITH_EXCEPT_START"})
_SUSPEND_OPS = frozenset({"YIELD_VALUE", "SEND", "GET_AWAITABLE", "GET_ANEXT", "GET_AITER", "END_ASYNC_FOR",
                          "CLEANUP_THROW"})
_PY_RUNNING_OPS = {"IMPORT_NAME": "an import (runs the import machinery, Python code)",
                   "IMPORT_FROM": "an import (may run a module's __getattr__)",
                   "GET_ITER": "iteration (may call a Python __iter__)",
                   "FOR_ITER": "iteration (may call a Python __next__ or resume a generator)",
                   "LOAD_SUPER_ATTR": "a super() attribute (may run a Python descriptor)",
                   "LOAD_BUILD_CLASS": "a class body (runs Python code)"}


_PLAIN_KEY_TYPES = {"ext:str", "ext:int", "ext:float", "ext:bool", "ext:bytes",
                    "ext:NoneType", "ext:complex"}
_PLAIN_CONTAINER_CALLS = {"pop", "remove", "discard"}


def _plain_container_call(e, fn, node: ast.Call) -> bool:
    """A dict/set ``pop``/``remove``/``discard`` whose receiver is a known
    dict/set and whose arguments are provably plain scalars: their hash and
    equality are C, so no Python code runs before the call's effect.
    Anything unproven (empty or non-plain inferred types) is not plain."""
    if node.keywords or not isinstance(node.func, ast.Attribute) \
            or node.func.attr not in _PLAIN_CONTAINER_CALLS or not node.args:
        return False
    try:
        recv = e.types(node.func.value, fn)
        args = [e.types(a, fn) for a in node.args]
    except Exception:  # noqa: BLE001 - an analysis error is not knowledge
        return False
    if not recv or not recv <= {"ext:dict", "ext:set", "ext:frozenset"}:
        return False
    return all(a and a <= _PLAIN_KEY_TYPES for a in args)


def _inline_c_call(e, fn, node: ast.Call, text: str) -> str | None:
    """The name of a C call CPython may specialise inline, with no eval-breaker check after it; None otherwise."""
    try:
        ref = e.expr_ref(node.func, fn)
    except Exception:  # noqa: BLE001
        ref = None
    if ref is not None and ref[0] == "builtin" and _INLINE_C_BUILTINS.get(ref[1]) == len(node.args) \
            and not node.keywords:
        return ref[1]
    for m in _INLINE_C_METHODS:
        if f"{m} is C code" in text:
            return m
    return None


def _gil_positive(code: _Code, windows, model: str) -> tuple[bool | None, str]:
    """Re-check a window the facts found no switch point in, instruction by instruction (the policy in the module
    comment above): (True, why) when a switch point is known to lie in it (a C call that returns inside it, a call
    into Python code, a back-edge, a RESUME); (False, why) only when the window holds no call of any kind, no
    RESUME, no back-edge, no ``with``, no suspension and no attribute access that could run Python code; else
    (None, why): the analysis found no switch point, but a static reading alone may not refute."""
    if model != "threads":
        return False, ""
    e = code.eng.e
    gil = getattr(code.eng, "gil", None)
    calls = set(getattr(gil, "CALLS", ("CALL", "CALL_KW", "CALL_FUNCTION_EX")))
    seen_ops, maybe, known = [], [], []
    for w in windows:
        f, la, lb = w[:3]
        ka, kb = (w[3], w[4]) if len(w) > 4 else (None, None)
        got = _window_instructions(code, f, la, lb, ka, kb)
        if isinstance(got, str):
            maybe.append(got)
            continue
        c, a, b, on = got
        fn = c.fn
        line_of = c.line if hasattr(c, "line") else (lambda k: None)
        for k in on:
            i = c.ins[k]
            op = i.opname
            where = f"line {line_of(k)} of {f}"
            if op in calls or op.startswith("CALL"):
                node = c.node_at(k, ast.Call) if hasattr(c, "node_at") else None
                if node is None:
                    w = c.node_at(k, (ast.With, ast.AsyncWith, ast.withitem)) if hasattr(c, "node_at") else None
                    if w is not None:
                        maybe.append(f"a with block's __enter__/__exit__ call ({where}): a call, so a static reading "
                                     "alone does not refute")
                    elif op.startswith("CALL_INTRINSIC"):
                        maybe.append(f"an intrinsic call {op} ({where}): a call, so a static reading alone does not "
                                     "refute")
                    else:
                        maybe.append(f"a call the analysis could not match to the source ({where})")
                    continue
                kind, text = _call_kind(e, fn, node)
                if kind == "c":
                    inline = _inline_c_call(e, fn, node, text)
                    if k == b and _plain_container_call(e, fn, node):
                        # dict.pop / set.remove with provably plain keys
                        # (str/int/...): hash and equality are C, so no Python
                        # runs before the effect, and the return's eval-breaker
                        # check is after it — no switch point serves the pause.
                        continue
                    if k == b:
                        # the second access is itself the C call: its eval-breaker check follows its effect
                        maybe.append(f"the second access is a C call ({text}, {where}): no switch point before its "
                                     "effect was found, but a window with a call is not refuted from a static "
                                     "reading alone")
                    elif inline:
                        # The declared runtime profile decides what the
                        # source cannot: whether this call runs specialised.
                        profile = getattr(code, "gil_profile", None)
                        if profile == "warmed":
                            continue           # specialised inline: no eval-breaker check after it
                        if profile == "unwarmed":
                            known.append(f"a C call that returns inside the window ({text}, {where}): the "
                                         "declared runtime runs unwarmed (gil_profile=unwarmed), so it is "
                                         "unspecialised and checks the eval breaker after it returns")
                            continue
                        maybe.append(f"a C call that CPython 3.13+ may specialise inline with no eval-breaker check "
                                     f"after it ({text}, {where}); unspecialised, it checks after it returns: maybe a "
                                     "switch point")
                    else:
                        known.append(f"a C call that returns inside the window ({text}, {where}): CPython 3.12+ checks "
                                     "the eval breaker after a C call returns, so it can switch threads there, before "
                                     "the second access")
                    continue
                if k == a and (la is not None):
                    if _blocking_at(code, fn, node):
                        # A known blocking call at the window's start parks
                        # this thread and releases the GIL, so the interrupting
                        # thread can run during the wait: a switch point.
                        known.append(f"a blocking call at the window's start ({text}, {where}): "
                                     "the thread parks there and releases the GIL, so the other "
                                     "thread can run during the wait")
                        continue
                    loud = _callee_switches(code, e, fn, node)
                    maybe.append(f"the call at the window's start ({text}, {where}) "
                                 + (f"runs code that may switch after its effect ({loud})" if loud else
                                    "enters its callee before its effect; nothing after it was found to switch, but "
                                    "a window with a call is not refuted from a static reading alone"))
                elif kind == "py":
                    known.append(f"a call that releases the GIL before its effect ({text}, {where}): a switch point"
                                 if "ctypes" in text else
                                 f"a call into Python code ({text}, {where}): a switch point at its entry (RESUME)")
                else:
                    maybe.append(f"a call that may run Python code ({text}, {where})")
            elif op == "RESUME":
                if ((i.arg or 0) & 3) < 2:
                    known.append(f"RESUME at a function's entry ({where}): a switch point")
                else:
                    maybe.append(f"RESUME after a suspension ({where})")
            elif op == "JUMP_BACKWARD":
                known.append(f"a loop back-edge, JUMP_BACKWARD ({where}): a switch point")
            elif op == "JUMP_BACKWARD_NO_INTERRUPT":
                maybe.append(f"a back-edge of an await or yield-from loop ({where})")
            elif op in _WITH_OPS:
                maybe.append(f"a with block ({op}, {where}): it calls __enter__/__exit__, so a static reading alone "
                             "does not refute")
            elif op in _SUSPEND_OPS:
                maybe.append(f"a suspension point or awaitable ({op}, {where})")
            elif op in _PY_RUNNING_OPS:
                maybe.append(f"{_PY_RUNNING_OPS[op]} ({op}, {where})")
            elif op.startswith(("LOAD_ATTR", "STORE_ATTR", "DELETE_ATTR")):
                if "NULL|self" in (i.argrepr or ""):
                    continue                       # a method load: the call that follows is judged as a call
                node = c.node_at(k, ast.Attribute) if hasattr(c, "node_at") else None
                nodes = [node] if node is not None else _attr_nodes(fn, i)
                if not nodes:
                    maybe.append(f"an attribute access not matched to the source ({where})")
                    continue
                res = [_attr_kind(e, fn, n.value, n.attr, store=not op.startswith("LOAD_ATTR"), strict=True)
                       for n in nodes]
                kind, why = next((r for r in res if r[0] == "py"), None) or \
                    next((r for r in res if r[0] == "unknown"), None) or res[0]
                node = nodes[0]
                if kind == "plain":
                    seen_ops.append(f"{op} {node.attr}")
                    continue
                if kind == "py" and not (k == a and la is not None):
                    known.append(f"attribute {node.attr} runs Python code ({why}, {where}): a switch point at its "
                                 "entry")
                else:
                    maybe.append(f"attribute {node.attr} may run Python code ({why}, {where})")
    if known:
        return True, "; ".join(known[:2])
    if maybe:
        return None, ("the window is not one a static reading may refute (that needs no call, RESUME, back-edge, "
                      "with or attribute access that could run Python code in it): " + "; ".join(maybe[:3]))
    return False, ("the window holds no call, RESUME, back-edge, with or attribute access that could run Python code"
                   + (f" (plain attribute accesses: {'; '.join(seen_ops[:3])})" if seen_ops else ""))


# ----------------------------------------------------------------------------- a GIL negative must hold for the finding
#
# The window above is the one TLC's trace happened to pick, between two
# step boundaries, and a step boundary is a whole line. The real failure may need a switch INSIDE a line (right
# after ``time.time()`` returns, between a check and a use), which no line-granular step can name. "No switch point
# in this window" therefore says only that THIS counterexample's interleaving needs a switch CPython with the GIL
# cannot make. The finding is refuted on the GIL only when the paused thread's check-to-use span has no switch point
# at instruction level, ends included:
#
# - the check: the paused thread's last read (after its own last write of it), up to the pause, of a state item an
#   interrupting step writes (an earlier read is superseded: a write landing before the re-read is seen by it); the
#   use: its first access of that item after the pause. That is the span in which
#   the interrupting write must land for the stale check to matter, whatever trace exhibits it;
# - the span is re-read instruction by instruction (``_gil_positive``, the call-free rules above: a returning C
#   call is a switch point, an inlined ``len``/``isinstance`` is unknown), from the check's own instruction on its
#   line to the use's own instruction on its line;
# - refuted only when every such check-to-use span is call-free; a known switch point in one makes another schedule
#   possible: uncertain (GIL), naming it; no check-to-use pair at all (the paused thread only writes before the
#   pause, a torn pair of writes): uncertain, since nothing in the trace says the failure needs that pause.


def _binding_access(code: _Code, a, states: set[str]) -> tuple | None:
    """The access that bound a local the step's @at line reads, when the line
    itself touches the state only through that local (``progress =
    self._progress`` then ``if not progress:``): the step's access is the
    binding load above it in the same function."""
    eng = getattr(code, "eng", None)
    e = getattr(eng, "e", None) if eng is not None else None
    fn = e.fns.get(a.func) if e is not None else None
    if fn is None or getattr(fn, "node", None) is None:
        return None
    attrs = {s.rsplit(".", 1)[-1] for s in states}
    used = {n.id for n in ast.walk(fn.node) if isinstance(n, ast.Name) and n.lineno == a.line}
    best = None
    for n in ast.walk(fn.node):
        if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.lineno >= a.line or n.value is None:
            continue
        targets = n.targets if isinstance(n, ast.Assign) else [n.target]
        if not ({t.id for t in targets if isinstance(t, ast.Name)} & used):
            continue
        if any(isinstance(x, ast.Attribute) and x.attr in attrs for x in ast.walk(n.value)):
            if best is None or n.lineno > best[1]:
                best = (a.func, n.lineno)
    return best


def _access_index(code: _Code, f: str, line: int, state: str, *, read: bool, last_if_unmatched: bool) -> int | None:
    """The index of the instruction on ``line`` of ``f`` that accesses ``state`` (its first LOAD of the attribute
    or global for a read, its first access of any kind otherwise); unmatched, the line's first (or last)
    instruction, which widens the span and can only make a refutation less likely."""
    get = getattr(code.eng, "code", None)
    c = get(f) if callable(get) else None
    if c is None or not hasattr(c, "ins"):
        return None
    on = [k for k in range(len(c.ins)) if c.line(k) == line and c.ins[k].opname != "RESUME"]
    if not on:
        return None
    name = state.rsplit(".", 1)[-1]
    attr_ops = ("LOAD_ATTR",) if read else ("LOAD_ATTR", "STORE_ATTR", "DELETE_ATTR")
    glob_ops = ("LOAD_GLOBAL", "LOAD_NAME") if read else ("LOAD_GLOBAL", "LOAD_NAME", "STORE_GLOBAL",
                                                           "DELETE_GLOBAL", "STORE_NAME")
    for k in on:
        i = c.ins[k]
        if (i.opname.startswith(attr_ops) or i.opname in glob_ops) and i.argval == name:
            return k
    return on[-1] if last_if_unmatched else on[0]


def _span_windows(code: _Code, p: tuple, q: tuple) -> list[tuple]:
    """The instruction-level windows from point p = (function, line, instruction) to q (same shape): the line
    windows ``_switch_windows`` gives, with the first and last pinned to the two instructions."""
    wins = [list(w) + [None, None] for w in _switch_windows(code, (p[0], p[1]), (q[0], q[1]))]
    if wins and wins[0][0] == p[0] and wins[0][1] == p[1]:
        wins[0][3] = p[2]
    if wins and wins[-1][0] == q[0] and wins[-1][2] == q[1]:
        wins[-1][4] = q[2]
    if len(wins) == 1 and wins[0][3] is not None and wins[0][4] is not None and wins[0][3] > wins[0][4]:
        # the use comes before the check on one line: the span goes round (a loop or a second call)
        f, la, lb, ka, kb = wins[0]
        wins = [[f, la, None, ka, None], [f, None, lb, None, kb]]
    return [tuple(w) for w in wins]


def _not_run_by_call(code: _Code, q: str, line: int, t: str) -> bool:
    """Does the call of ``t`` on ``line`` of ``q`` only create a coroutine? Calling an ``async
    def`` or a generator-based coroutine runs none of its body: the body runs where the coroutine is awaited
    (``await t()`` / ``yield from t()`` on that line: a delegation, which runs it there) or in the task it is
    handed to (``ensure_future(t())``), never at a call that is not awaited."""
    e = code.eng.e if code.eng is not None else None
    tf = e.fns.get(t) if e is not None else None
    fn = e.fns.get(q) if e is not None else None
    if tf is None or fn is None:
        return False
    coro = tf.is_async or (tf.is_gen and any(isinstance(d, (ast.Name, ast.Attribute))
                                             and ast.unparse(d).endswith("coroutine") for d in tf.node.decorator_list))
    if not coro:
        return False
    name = tf.node.name
    calls = [n for n in _own_nodes(fn.node) if isinstance(n, ast.Call) and n.lineno <= line <= (n.end_lineno or n.lineno)
             and ast.unparse(n.func).rsplit(".", 1)[-1] == name]
    if not calls:
        return False
    awaited = {id(n.value) for n in _own_nodes(fn.node) if isinstance(n, (ast.Await, ast.YieldFrom))}
    return all(id(n) not in awaited for n in calls)


def _region_access_list(code: _Code, segs) -> list[tuple]:
    """((segment, line, read-before-write), function, canonical state, rw, direct) of every access in the
    segments, in program order; an access inside a callee is counted at its call's line (``direct`` False). A
    coroutine created but not awaited at its call runs nothing there (``_not_run_by_call``); a callee's construction
    writes (of the object it creates) are not counted."""
    out = []
    for order, (q, lo, hi) in enumerate(segs):
        for a in code.accesses(q):
            if lo <= a["line"] < hi:
                out.append(((order, a["line"], a["rw"] != "read"), q, _canonical(code, a["state"]), a["rw"], True))
        for line, targets, status in code.calls(q, lo, hi):
            if str(status).startswith("arg:"):
                continue
            for t in targets:
                if t in code.fns and not _not_run_by_call(code, q, line, t):
                    # a callee's construction writes initialise an object it creates, which nothing else can see yet
                    # (``FetchError(..., loop=self._loop)`` is no write of the fetcher's loop)
                    out += [((order, line, a["rw"] != "read"), q, _canonical(code, a["state"]), a["rw"], False)
                            for f in _called(code, t) for a in code.accesses(f)
                            if not (a["rw"] == "write" and a.get("via") == "construction")]
    return sorted(out, key=lambda x: x[0])


def _point(code: _Code, a: tuple, *, read: bool, end: bool, model: str = "threads") -> tuple:
    """(function, line, instruction or None) of an access entry ((..., line, rw key), function, state, rw, direct);
    an access inside a callee has no instruction of its own (its call's line, widest). For tasks of one loop
    a callee's access is pinned to its line's first (start) or last (end) instruction: a delegated
    coroutine (``yield from f()`` / ``await f()``) runs its body at the suspension after the call, and may suspend
    inside it before or after that access."""
    line = a[0][-2]
    if not a[4] and model == "asyncio":
        return a[1], line, _entry_index(code, a, last=end)
    k = _access_index(code, a[1], line, a[2], read=read, last_if_unmatched=end) if a[4] else None
    return a[1], line, k


def _gil_profile_decide(code: _Code, sw: tuple[bool | None, str]) -> tuple[bool | None, str]:
    """A maybe that is only inline specialisation, decided by the declared runtime profile
    (``code.gil_profile``): warmed runs specialised (no eval-breaker check after the call, so no
    switch); unwarmed runs unspecialised (its return checks, so it switches). Any other maybe, and
    every maybe with no profile declared, is returned unchanged."""
    if sw[0] is None and getattr(code, "gil_profile", None) and "may specialise inline" in sw[1]:
        if code.gil_profile == "warmed":
            return False, (f"{sw[1]}; the declared runtime runs warmed (gil_profile=warmed), so the "
                           "specialised call does not switch")
        return True, (f"{sw[1]}; the declared runtime runs unwarmed (gil_profile=unwarmed), so its "
                      "return is a switch point")
    return sw


def _finding_gil(code: _Code, thread: str, before: list[tuple], after: list[tuple], theirs: dict[str, set[str]],
                 trace_why: str, inside: bool = True, alt=None, model: str = "threads",
                 how: list | None = None) -> tuple[bool | None, str]:
    """Does a GIL negative hold for the finding, not only for the trace (comment above)?
    ``before``/``after``: the paused thread's accesses before and after its pause, in program order, each
    ((step, segment, line, rw key), function, state, rw, direct); ``theirs``: state -> the kinds of access the
    interrupting steps make; ``inside``: the thread's next step is in the counterexample (not the code after its
    last step); ``alt``: a callable giving another thread's check-to-use span with a switch point, for the reason.
    (False, why): every check-to-use span is free of switch points, or a torn state no GIL schedule exposes
    (refuted); (True, why): a switch point lies in a check-to-use span (uncertain (GIL), naming it); (None, why):
    undecided.

    ``model`` "asyncio": the same finding-level span, for tasks of one event loop: the points are
    the paused task's suspension points (``_loop_positive``: an await, ``yield from``, ``async with``/``for`` whose
    evaluation suspends, a delegated coroutine call that may suspend), not the GIL's switch points.

    ``how``, when given, receives "torn" for a refutation by a torn state (the thread's own write to
    its next conflicting access: a window that starts at the write, not at the step's location) or "span" for one
    by the check-to-use spans, which the caller must still check against the step's whole path (``_step_path``)."""
    pos = _gil_positive if model == "threads" else (lambda c, w, _m: _loop_positive(c, w))
    tag = "GIL" if model == "threads" else "asyncio"
    sp = "switch point" if model == "threads" else "suspension point"
    under = "under the GIL" if model == "threads" else "of one event loop"

    def _pt(code_, a, **kw):
        return _point(code_, a, model=model, **kw)

    def span(pa, pb):
        # tasks of one loop: a span that leaves one call of the code under test passes through the
        # caller's code, which may suspend: never "no suspension point"
        if model == "asyncio":
            b = _call_boundary(code, pa, pb)
            if b is not None:
                return None, f"maybe a suspension point: {b}"
        return pos(code, _span_windows(code, pa, pb), "threads")

    def clash(a):
        rws = theirs.get(a[2], set())
        return bool(rws) and (a[3] == "write" or "write" in rws)
    if inside:
        # a torn state: the interrupting steps read what the thread wrote before the pause, and its next access that
        # conflicts with them follows with no switch point in between: no GIL schedule exposes that state
        # the write: the earliest the interrupting steps read, in the step just before the pause (an earlier step's
        # write is followed by that step's own switch points, and its bookkeeping is not the state the model splits)
        last_step = before[-1][0][0] if before else None
        w = next((a for a in before if a[0][0] == last_step and a[3] == "write"
                  and "read" in theirs.get(a[2], set())), None)
        u = next((a for a in after if clash(a)), None)
        if w is not None and u is not None:
            r = span(_pt(code, w, read=False, end=False), _pt(code, u, read=False, end=True))
            if r[0] is False:
                if how is not None:
                    how.append("torn")
                return False, (f"and the interrupting steps read {w[2]}, which thread {thread} wrote before the pause "
                               f"({w[1]}:{w[0][-2]}), while its next conflicting access ({u[2]}, {u[1]}:{u[0][-2]}) "
                               f"follows with no {sp} in between at instruction level, ends included: no "
                               f"schedule {under} exposes the state between its two effects")
    written = {s for s, rws in theirs.items() if "write" in rws}
    pairs = []
    for x in sorted(written):
        mine = [a for a in before if a[2] == x]
        w = max((i for i, a in enumerate(mine) if a[3] == "write"), default=-1)
        reads = [a for a in mine[w + 1:] if a[3] == "read"]
        use = next((a for a in after if a[2] == x), None)
        if reads and use is not None:
            pairs.append((x, reads[-1], use))      # the last read: a write before a re-read is seen by it
    if not pairs:
        # no check before the pause that the interrupting steps invalidate and a use after it: nothing says the
        # failure needs the thread paused just there. Name a switch point that makes another schedule possible: an
        # interrupting thread's own check-to-use span (``alt``), else the paused thread's span from its first to its
        # last access that conflicts with the interrupting steps
        named = alt() if alt is not None else None
        named = f"; another schedule is possible: {named}" if named else ""
        first = next((a for a in before if clash(a)), None)
        last = next((a for a in reversed(after) if clash(a)), None)
        if not named and first is None and last is None:
            named = (f"; the facts see no access of the interrupting steps' code that conflicts with thread "
                     f"{thread}'s, so no span could be read")
        elif not named and (first is None or last is None):
            named = (f"; nothing thread {thread} does {'before' if first is None else 'after'} the pause conflicts "
                     "with the interrupting steps, so the pause could be elsewhere")
        elif not named:
            r = span(_pt(code, first, read=False, end=False), _pt(code, last, read=False, end=True))
            span = f"{first[1]}:{first[0][-2]} to {last[1]}:{last[0][-2]}"
            named = (f"; another schedule is possible: in thread {thread}'s span from its first to its last access "
                     f"that conflicts with them ({span}) there is {r[1]}" if r[0] is True else
                     f"; thread {thread}'s span from its first to its last conflicting access ({span}): {r[1]}"
                     if r[0] is None else
                     f"; thread {thread}'s span from its first to its last access that conflicts with them ({span}) "
                     f"has no {sp} either")
        return None, (f"uncertain ({tag}): {trace_why}; but thread {thread} reads nothing before the pause that the "
                      "interrupting steps write and then uses it after the pause (no check-to-use span)"
                      + ("" if inside else ", and its pause is after its last modelled step") + ", so the trace's "
                      "line-granular window does not decide whether the failure needs a switch the "
                      + ("GIL cannot make" if model == "threads" else "loop cannot make (no suspension there)")
                      + named)
    worst: tuple[bool | None, str] = (False, "")
    spans = []
    for x, chk, use in pairs:
        r = span(_pt(code, chk, read=True, end=False), _pt(code, use, read=False, end=True))
        where = f"{x}: checked at {chk[1]}:{chk[0][-2]}, used at {use[1]}:{use[0][-2]}"
        spans.append(where)
        if r[0] is True:
            return True, (f"uncertain ({tag}): {trace_why}; but thread {thread}'s check-to-use span ({where}) holds a "
                          f"{sp} at instruction level, inside the lines: {r[1]}, so another schedule can put "
                          "the interrupting write there")
        if r[0] is None and worst[0] is False:
            worst = (None, f"uncertain ({tag}): {trace_why}; thread {thread}'s check-to-use span ({where}) is not "
                           + ("call-free" if model == "threads" else "known to be free of suspensions") + f": {r[1]}")
    if worst[0] is None:
        return worst
    if how is not None:
        how.append("span")
    return False, (f"and no {sp} lies anywhere in thread {thread}'s check-to-use span"
                   f"{'s' if len(spans) > 1 else ''} ({'; '.join(spans)}), at instruction level, ends included")


# ----------------------------------------------------------------------------- the step path
#
# Take a thread that reads ``num_workers`` through
# a property getter (the read step's ``@at``) and stores through the setter
# ``_set_num_workers`` (the write step's ``@at``). The check-to-use span ``_finding_gil`` reads is
# built from the facts' accesses: the property is a different state item from ``_num_workers``, so the only
# ``_num_workers`` read before the pause is the setter's own ``old_value = self._num_workers`` (the line before its
# store), and that span is call-free. It would refute the GIL runtime for a real lost update:
# the switch lies between the getter's read and the setter's store, across the setter's entry (a Python call).
# A later read supersedes an earlier one only when the use's value derives from it, which a static reading of the
# accesses cannot show (the setter stores ``value``, the getter's result, not its own re-read). So a refutation
# must also hold for the model's own window: the whole path the paused thread takes from its paused step's location
# (the read the model names) to its next step's location (the use), calls between them included:
#
# - the path is the model's: ``_call_step`` from the thread's call stack (the same function forward; a call on the
#   step's own line into the next location's function, a frame deeper; a return to an outer frame the thread
#   entered earlier); from the thread's FIRST read on it of an item the interrupting steps write (the facts' direct
#   accesses; else the first instruction of the step's line: a read the facts do not see, a property's, is
#   somewhere on the path) to the next step's last access, on its line, of such an item (else that line's last
#   instruction). A switch point before that first read shows the thread the interrupting write (a
#   ``close()`` -> ``cleanup()``: the call's entry precedes the check);
# - it is re-read instruction by instruction (``_gil_positive``; ``_loop_positive`` for tasks of one loop): a
#   switch point anywhere on it (a property, a call into Python code, a function's entry, a C call returning, a
#   back-edge) keeps the GIL schedule possible: uncertain (GIL), naming it; an unknown one: uncertain;
# - a path that cannot be established statically (different functions with no call resolved from the step's own
#   line, a return to a frame the model never entered, or the same function at a line not after the step's: a
#   loop or a second call) is never refuted: uncertain, with the reason.
#
# The rule only removes refutations: it is asked only when the check-to-use span would refute. A
# refutation by a torn state (the interrupting steps read what the thread wrote, and its next conflicting access follows
# with no switch point) is not asked: its window starts at that write, and a switch before the write shows the
# interrupting steps the state before both effects, not between them.


def _line_ins(code: _Code, f: str, line: int):
    """(bytecode, indices of ``line``'s instructions but RESUME) of ``f``, or (None, [])."""
    get = getattr(code.eng, "code", None) if code.eng is not None else None
    c = get(f) if callable(get) else None
    if c is None or not hasattr(c, "ins"):
        return None, []
    return c, [k for k in range(len(c.ins)) if c.line(k) == line and c.ins[k].opname != "RESUME"]


def _path_use_index(code: _Code, f: str, line: int, states: set[str]) -> int | None:
    """The path's last instruction on the use's line: its last access of a state item in ``states`` (attribute or
    global, by name), else the line's last instruction (the widest end)."""
    c, on = _line_ins(code, f, line)
    if not on:
        return None
    names = {s.rsplit(".", 1)[-1] for s in states}
    ops = ("LOAD_ATTR", "STORE_ATTR", "DELETE_ATTR", "LOAD_GLOBAL", "LOAD_NAME", "STORE_GLOBAL", "STORE_NAME",
           "DELETE_GLOBAL")
    hits = [k for k in on if c.ins[k].opname.startswith(ops) and c.ins[k].argval in names]
    return max(hits) if hits else on[-1]


def _first_check(code: _Code, entries: list, f: str, lo: int, hi: int, states: set[str]) -> tuple | None:
    """(line, instruction) of the earliest direct read in ``f``, on lines lo..hi, of an item in ``states``, among a
    step region's accesses ``entries`` (``_region_access_list`` order, program order); None when there is none."""
    for e in entries:
        if e[4] and e[3] == "read" and e[2] in states and e[1] == f and lo <= e[0][-2] <= hi:
            return e[0][-2], _access_index(code, f, e[0][-2], e[2], read=True, last_if_unmatched=False)
    return None


def _step_path(code: _Code, a: tuple, b: tuple, stack: list | None, states: set[str],
               model: str = "threads", entries: list | None = None) -> tuple[bool | None, str]:
    """Does the paused thread's whole path from its step's location a = (function, line) to its next step's
    location b hold no switch point (comment above)? (False, why): none, at instruction level;
    (True, why): a switch point lies on it (the GIL schedule is possible); (None, why): unknown, or the path cannot
    be established statically. ``stack``: the thread's frames up to a (``_call_stack``); ``states``: the items
    the interrupting steps write, which pick the use's instruction on b's line; ``entries``: the paused step's
    region accesses, whose earliest direct read of such an item on the path (its first check) starts the path when
    there is one (a switch point before the thread first reads the item shows it the interrupting write)."""
    entries = entries or []
    sp = "switch point" if model == "threads" else "suspension point"
    if a is None or b is None or a[0] is None or b[0] is None:
        return None, "a step's location names no function, so the path between them cannot be read"
    (f1, l1), (f2, l2) = (a[0], a[1]), (b[0], b[1])
    st = list(stack) if stack and tuple(stack[-1]) == (f1, l1) else [(f1, l1)]
    # one line: the path runs inside it, from its first instruction to the use (``_span_windows`` goes round when the
    # use comes first)
    nxt, _why = (st, "") if (f1, l1) == (f2, l2) else _call_step(code, st, (f2, l2))
    if nxt is None:
        if f1 == f2:
            why = (f"the thread goes from line {l1} of {f1} to line {l2} of it, not a later line: a loop iteration "
                   "(a back-edge) or a second call (a function's entry), and a static reading cannot tell which path "
                   "it took")
        else:
            why = (f"{f1} (line {l1}) and then {f2} (line {l2}): no call from the step's own line into {f2}, and no "
                   f"return into a frame of {f2} the model entered, is resolved statically (a property, or a call "
                   "the facts could not follow, is not), so the path between them is not known")
        return None, f"the path from the step's location to the next one's cannot be established: {why}"
    c1, on1 = _line_ins(code, f1, l1)
    if not on1:
        return None, f"no bytecode of line {l1} of {f1} to read the path from"
    ka, kb = on1[0], _path_use_index(code, f2, l2, states)
    if kb is None:
        return None, f"no bytecode of line {l2} of {f2} to read the path to"
    extra = ""
    start = f"{f1}:{l1}"
    if f1 == f2:
        chk = _first_check(code, entries, f1, l1, l2 if l2 >= l1 else 10 ** 9, states)
        la, ka = (chk[0], chk[1] if chk[1] is not None else ka) if chk is not None else (l1, ka)
        if chk is not None and la != l1:
            start = f"{f1}:{l1} (its first read of an item the interrupting steps write, line {la})"
        wins = _span_windows(code, (f1, la, ka), (f2, l2, kb))
    elif len(nxt) > len(st):
        # a frame deeper: the call on the step's own line, then the callee from its entry; when the thread's first
        # read of the item is inside the callee, the path that matters starts there
        chk1 = _first_check(code, entries, f1, l1, l1, states)
        chk2 = _first_check(code, entries, f2, 0, l2, states) if chk1 is None else None
        if chk2 is not None:
            wins = [(f2, chk2[0], l2, chk2[1], kb)]
            start = f"{f1}:{l1} (its first read of an item the interrupting steps write, {f2}:{chk2[0]})"
        else:
            ka = chk1[1] if chk1 is not None and chk1[1] is not None else ka
            wins = [(f1, l1, l1, ka, on1[-1]), (f2, None, l2, None, kb)]
            direct = any(t == f2 for c in code.fns.get(f1, {}).get("calls", []) if c["line"] == l1
                         for t in c["targets"])
            if not direct:
                extra = "the frames between the call and the use's function were not read"
    else:
        # returned to an outer frame: the rest of the step's call, then the caller after the first call on its call
        # line (an earlier call there may be the one returning: then it is read too, which can only widen the path)
        lg = next((lg for g, lg in st[:-1][::-1] if g == f2 and l2 > lg), None)
        c2, on2 = _line_ins(code, f2, lg) if lg is not None else (None, [])
        k2 = next((k for k in on2 if c2.ins[k].opname.startswith("CALL")), None)
        if k2 is None:
            return None, (f"the path returns from {f1} into {f2} at line {lg}, but no call is found on that line to "
                          "read the path from")
        wins = [(f1, l1, None, ka, None), (f2, lg, l2, k2 + 1, kb)]
        if len(st) - len(nxt) > 1:
            extra = "the frames returned through in between were not read"
    r = _gil_positive(code, wins, "threads") if model == "threads" else _loop_positive(code, wins)
    where = f"{start} to {f2}:{l2}"
    if r[0] is True:
        return True, f"a {sp} lies on the path from the step's location to the next one's ({where}): {r[1]}"
    if r[0] is None:
        return None, f"the path from the step's location to the next one's ({where}) is not known to be free of " \
                     f"{sp}s: {r[1]}"
    if extra:
        return None, f"the path from the step's location to the next one's ({where}) holds no {sp} where it was " \
                     f"read, but {extra}"
    return False, f"the whole path from the step's location to the next one's ({where}) holds no {sp} either"


# ----------------------------------------------------------------------------- asyncio: suspension points
#
# Under ``@loop`` the switch check must not refute real one-loop
# interleavings, which it would if the trace's window (the paused step's last access to the next step's first) left out the
# suspension the task really pauses at: on the paused step's own line, before its later accesses
# (``done_set, _ = yield from asyncio.wait(...)``, then ``self._pending_tasks.intersection(done_set)``), or on the next
# step's own line, after its first access (the call's arguments are read, then the task suspends; a delegation
# ``ret = yield from self._metadata_update(...)`` suspends inside the callee). The rules (the thread rules above applied to the
# loop):
#
# - a suspension point is an await, ``yield from``, a coroutine's bare yield, ``async with``/``async for``; a
#   delegation (``await f()`` / ``yield from f()``) suspends when f is project coroutine code that may itself suspend
#   (followed through calls), or a standard-library asyncio coroutine; a delegation to project code that provably
#   never suspends is no suspension point; an unresolved callee is unknown, so it can never support a refutation;
# - a suspension on the paused step's own ``@at`` line is a switch point for the pause after it when nothing the
#   task does after the suspension and before the next step conflicts with the interrupting steps (it then sees the
#   same state the model's order gives it); likewise a suspension on the next step's own ``@at`` line, when nothing
#   the task does on it before the suspension conflicts with them;
# - otherwise the finding-level check-to-use span (``_finding_gil``) decides, with suspension points
#   in place of the GIL's switch points: refuted only when every check-to-use span provably has no suspension.

_ASYNCIO_SUSPENDS = frozenset({"sleep", "wait", "wait_for", "gather", "shield", "as_completed", "open_connection",
                               "open_unix_connection", "start_server", "to_thread", "staggered_race"})


def _suspension_node(c, k: int):
    """The source node of the suspension instruction ``k`` (a YIELD_VALUE) of bytecode ``c``: an Await, YieldFrom,
    Yield, or the AsyncWith/AsyncFor whose implicit await it is; None when unmatched."""
    if not hasattr(c, "node_at"):
        return None
    n = c.node_at(k, (ast.Await, ast.YieldFrom, ast.Yield))
    if n is not None:
        return n
    n = c.node_at(k, (ast.AsyncWith, ast.AsyncFor, ast.withitem))
    if n is not None:
        return n
    line = c.line(k)
    for x in _own_nodes(c.fn.node):
        if isinstance(x, (ast.AsyncWith, ast.AsyncFor)) and \
                (x.lineno == line or any(getattr(i.context_expr, "lineno", None) == line
                                         for i in getattr(x, "items", []))):
            return x
    return None


def _suspends(code: _Code, fq: str, node, depth: int = 0, seen: frozenset = frozenset()) -> tuple[bool | None, str]:
    """Does evaluating the suspension expression ``node`` (in project function ``fq``) suspend the task? (True,
    why): it may, and the analysis knows it can (an await of a future or task, ``async with``/``for``, a bare yield
    of coroutine code, a delegation to project coroutine code that may suspend or to a standard-library asyncio
    coroutine); (False, why): a delegation to project code that provably never suspends; (None, why): unknown (an
    unresolved or non-asyncio library callee, a call returning an awaitable the analysis does not follow)."""
    if isinstance(node, (ast.AsyncWith, ast.withitem)):
        return True, "async with (it awaits __aenter__)"
    if isinstance(node, ast.AsyncFor):
        return True, "async for (it awaits __anext__)"
    if isinstance(node, ast.Yield):
        return True, f"{ast.unparse(node)} (a coroutine's yield to the loop)"
    if not isinstance(node, (ast.Await, ast.YieldFrom)):
        return None, "a suspension instruction not matched to the source"
    text = ast.unparse(node)
    val = node.value
    if not isinstance(val, ast.Call):
        return True, f"{text} (awaits a future, task or awaitable object: the task suspends until it is done)"
    e = code.eng.e
    fn = e.fns.get(fq)
    try:
        res = e.resolve_call(val, fn)
    except Exception:  # noqa: BLE001 - an analysis error is not knowledge
        return None, f"{text}: its callee could not be resolved"
    targets = [x for x in (getattr(res, "targets", None) or []) if x in e.fns]
    if targets and not (getattr(res, "ctor", None) or getattr(res, "ctors", ())):
        verdicts = []
        for tq in targets:
            tf = e.fns[tq]
            if not (tf.is_async or tf.is_gen or tf.node.name == "__await__"):
                verdicts.append((None, f"{text}: awaits what {tq} returns, which the analysis does not follow"))
                continue
            verdicts.append(_may_suspend(code, tq, depth + 1, seen | {fq}))
        hit = next((v for v in verdicts if v[0] is True), None)
        if hit is not None:
            return True, f"{text} (a delegation: {hit[1]})"
        unk = next((v for v in verdicts if v[0] is None), None)
        if unk is not None:
            return None, f"{text} (a delegation: {unk[1]})"
        return False, f"{text} (a delegation to {', '.join(targets)}, which never suspends)"
    rt = str(getattr(res, "text", "") or "")
    if getattr(res, "status", "") == "ext" and rt.startswith("asyncio.") and rt.rsplit(".", 1)[-1] in _ASYNCIO_SUSPENDS:
        return True, f"{text} (the standard-library coroutine {rt} suspends the task)"
    return None, f"{text}: its callee ({rt or ast.unparse(val.func)}) is not resolved to code the analysis can read"


def _may_suspend(code: _Code, q: str, depth: int = 0, seen: frozenset = frozenset()) -> tuple[bool | None, str]:
    """Can running coroutine (or generator) function q, driven by ``await``/``yield from``, suspend the task?
    Followed through its own suspension expressions' delegations."""
    if depth > 8:
        return None, f"{q}: delegations nested too deep to follow"
    if q in seen:
        return None, f"{q} is recursive"
    fn = code.eng.e.fns.get(q) if code.eng is not None else None
    if fn is None:
        return None, f"{q} is not a project function"
    unk = None
    for n in sorted((x for x in _own_nodes(fn.node)
                     if isinstance(x, (ast.Await, ast.YieldFrom, ast.Yield, ast.AsyncWith, ast.AsyncFor))),
                    key=lambda x: (x.lineno, x.col_offset)):
        r = _suspends(code, q, n, depth, seen | {q})
        if r[0] is True:
            return True, f"{q} suspends at line {n.lineno}: {r[1]}"
        if r[0] is None and unk is None:
            unk = (None, f"{q}: {r[1]}")
    return unk if unk is not None else (False, f"{q} has no suspension point")


def _loop_positive(code: _Code, windows) -> tuple[bool | None, str]:
    """``_gil_positive`` for tasks of one event loop: (True, why) when a suspension point the task may suspend at
    lies in the windows, instruction by instruction (a suspension inside a line included); (False, why) only when
    every await/yield in them provably does not suspend, or there is none; (None, why) otherwise."""
    known, maybe, skipped = [], [], []
    for w in windows:
        f, la, lb = w[:3]
        ka, kb = (w[3], w[4]) if len(w) > 4 else (None, None)
        got = _window_instructions(code, f, la, lb, ka, kb)
        if isinstance(got, str):
            maybe.append(got)
            continue
        c, a, b, on = got
        c.classify("asyncio")
        kinds, maybes = c.kind.get("asyncio", {}), c.maybe.get("asyncio", {})
        for k in on:
            where = f"line {c.line(k)} of {f}"
            if k in kinds:
                node = _suspension_node(c, k)
                r = _suspends(code, f, node) if node is not None else \
                    (None, "a suspension instruction not matched to the source")
                if r[0] is True:
                    known.append(f"a suspension point: {r[1]} ({where})")
                elif r[0] is None:
                    maybe.append(f"maybe a suspension point: {r[1]} ({where})")
                else:
                    skipped.append(f"{r[1]} ({where})")
            elif k in maybes:
                maybe.append(f"maybe a suspension point: {maybes[k]} ({where})")
    if known:
        return True, "; ".join(dict.fromkeys(known[:2]))
    if maybe:
        return None, "no suspension point is known in it, but " + "; ".join(dict.fromkeys(maybe[:3]))
    return False, ("no await, yield or async with/for in it suspends the task"
                   + (f" ({'; '.join(skipped[:2])})" if skipped else ""))


def _statement_lines(code: _Code, f: str, line: int) -> tuple[int, int]:
    """The lines of the statement that starts on ``line`` of ``f``: a simple statement's every line, a compound
    statement's header (``if``/``with``/``for`` up to its body); (line, line) when none starts there."""
    fn = code.eng.e.fns.get(f) if code.eng is not None else None
    if fn is None:
        return line, line
    sts = [n for n in _own_nodes(fn.node) if isinstance(n, ast.stmt) and n.lineno == line]
    if not sts:
        return line, line
    st = min(sts, key=lambda n: (n.end_lineno or n.lineno) - n.lineno)
    body = getattr(st, "body", None)
    if isinstance(body, list) and body and isinstance(body[0], ast.stmt):
        return line, max(line, body[0].lineno - 1)
    return line, st.end_lineno or line


def _line_suspensions(code: _Code, f: str, line: int) -> list[tuple[int, bool | None, str]]:
    """(instruction, suspends, why) of each suspension instruction in the statement that starts on ``line`` of
    ``f`` (``_statement_lines``: a multi-line call's await on a continuation line included), for coroutine code."""
    get = getattr(code.eng, "code", None)
    c = get(f) if callable(get) else None
    if c is None or not hasattr(c, "ins"):
        return []
    lo, hi = _statement_lines(code, f, line)
    c.classify("asyncio")
    out = []
    for k in sorted(c.kind.get("asyncio", {})):
        if not lo <= c.line(k) <= hi:
            continue
        node = _suspension_node(c, k)
        r = _suspends(code, f, node) if node is not None else (None, "a suspension instruction not matched to the "
                                                                     "source")
        out.append((k, r[0], r[1]))
    for k in sorted(c.maybe.get("asyncio", {})):
        if lo <= c.line(k) <= hi:
            out.append((k, None, c.maybe["asyncio"][k]))
    return sorted(out)


def _entry_index(code: _Code, ent: tuple, *, last: bool) -> int | None:
    """The instruction of a region access entry ((..., line, rw key), function, state, rw, direct) on its line; an
    access inside a callee (not direct) takes its call line's last (``last``) or first instruction."""
    if ent[4]:
        return _access_index(code, ent[1], ent[0][-2], ent[2], read=ent[3] == "read", last_if_unmatched=last)
    get = getattr(code.eng, "code", None)
    c = get(ent[1]) if callable(get) else None
    if c is None or not hasattr(c, "ins"):
        return None
    on = [k for k in range(len(c.ins)) if c.line(k) == ent[0][-2] and c.ins[k].opname != "RESUME"]
    return (on[-1] if last else on[0]) if on else None


def _own_line_switch(code: _Code, f: str, line: int, entries: list, theirs: dict[str, set[str]], *,
                     side: str) -> tuple[bool | None, str] | None:
    """A suspension on a step's own ``@at`` line as the pause's switch point (comment above).
    ``entries``: the task's region accesses of that step (``_region_access_list`` shape, segment order first);
    ``side`` "after": the paused step's line, the accesses that must not conflict are those after the suspension;
    "before": the next step's line, those before it. (True, why), (None, why) when the only suspension there is
    unknown, None when there is no usable suspension (none, or the task's accesses on the wrong side conflict)."""
    sus = _line_suspensions(code, f, line)
    if not sus:
        return None
    lo, hi = _statement_lines(code, f, line)

    def clash(ent):
        rws = theirs.get(ent[2], set())
        return bool(rws) and (ent[3] == "write" or "write" in rws)

    best = None
    for k, ok, why in (sus if side == "after" else list(reversed(sus))):
        if ok is False:
            continue
        bad = []
        for ent in entries:
            if not clash(ent):
                continue
            order = ent[0][0]
            if order == 0 and ent[1] == f:
                ki = _entry_index(code, ent, last=side == "after")
                if ki is None:
                    bad.append(ent)
                    continue
                if (side == "after" and ki > k) or (side == "before" and ki < k) or \
                        (not ent[4] and lo <= ent[0][-2] <= hi):
                    bad.append(ent)          # an access in a callee in the suspension's statement: either side
            else:
                bad.append(ent)              # another segment of the step's region: not placed against it
        if bad:
            continue
        what = ("nothing the task does after it, up to its next step, conflicts with the interrupting steps"
                if side == "after" else
                "nothing the task does on that line before it conflicts with the interrupting steps")
        place = "the paused step's own line" if side == "after" else "the next step's own line"
        if ok is True:
            return True, (f"the task suspends on {place} ({f}, line {line}), mid-line: {why}; {what}, so the "
                          "interrupting steps can run there with the same effect as in the counterexample")
        if best is None:
            best = (None, (f"{place} ({f}, line {line}) holds an await whose suspension is not known: {why}; "
                           f"{what}, so whether the task can be switched out there is uncertain, not refuted"))
    return best


def _switch_check(sw: tuple[bool | None, str], model: str, runtime: str, approx: str,
                  extra: dict | None = None) -> Check:
    found, why = sw
    note = f" ({approx})" if approx else ""
    if extra:
        c = _switch_check(sw, model, runtime, approx)
        c.detail.update(extra)
        return c
    if model != "threads":
        status = {True: "pass", False: "refuted", None: "uncertain"}[found]
        extra = "" if found else f"; a {model} context switches only at its own points, whatever the runtime"
        return Check("switch", status, f"{model}: {why}{extra}{note}", {"model": model, "switch": found})
    if runtime == "cpython2-gil":
        # Python 2 switches threads between any two bytecodes once its check interval
        # elapses, so the pause is servable at the window's boundaries; the CPython 3.12-3.14 window
        # analysis does not apply (its verdict is quoted as inapplicable context)
        return Check("switch", "pass", f"Python 2 with the GIL switches threads between any two bytecodes, so a "
                     f"switch can land in this window (the CPython 3.12-3.14 window analysis does not apply: "
                     f"{why}){note}", {"model": model, "switch": True})
    if runtime == "cpython-free-threaded":
        return Check("switch", "pass", "free-threaded CPython can switch threads at any point",
                     {"model": model, "switch": found, "gil": why})
    if runtime == "pypy":
        return Check("switch", "uncertain", "PyPy's thread switch points are not modelled",
                     {"model": model, "switch": found})
    if found is True:
        return Check("switch", "pass", f"CPython with the GIL: {why}{note}", {"model": model, "switch": True})
    if found is None:
        return Check("switch", "uncertain", f"CPython with the GIL: {why}{note}", {"model": model, "switch": None})
    if runtime == "unknown":
        return Check("switch", "depends", f"CPython with the GIL cannot switch here ({why}); free-threaded CPython "
                     f"can: depends on which Python runs it{note}", {"model": model, "switch": False})
    return Check("switch", "refuted", f"CPython with the GIL cannot switch threads here ({why}); real only on "
                 f"free-threaded Python{note}", {"model": model, "switch": False})


def _owner(code: _Code, q: str) -> tuple[str, bool]:
    """The class whose object the sharing question is about: the method's class, through enclosing
    functions for a nested one; else the module."""
    fns = code.eng.e.fns
    fn, seen = fns.get(q), set()
    while fn is not None and not fn.cls and fn.outer and fn.outer not in seen:
        seen.add(fn.outer)
        fn = fns.get(fn.outer, fn) if fns.get(fn.outer) is not None else None
    if fn is not None and fn.cls:
        return fn.cls, True
    base = fns.get(q)
    return (base.f.dotted if base is not None else q.rsplit(".", 1)[0]), False


_RUN_ONCE_DEPTH = 6


def _construction_sites(code: _Code, classes: set[str]) -> list[tuple]:
    """(function, call node) of every project call that may construct one of ``classes`` (a call of the class, or
    of a value the facts take for one of several classes including it)."""
    e = code.eng.e
    out = []
    for fn in e.fns.values():
        for c in fn.call_nodes:
            try:
                res = e.resolve_call(c, fn)
            except Exception:  # noqa: BLE001
                continue
            made = ({res.ctor} if getattr(res, "ctor", None) else set()) | set(getattr(res, "ctors", ()) or ())
            if made & classes:
                out.append((fn, c))
    return out


def _runs_once(code: _Code, fn, depth: int = 0, seen: frozenset = frozenset()) -> tuple[bool, str]:
    """Is ``fn`` provably run at most once? Only the ``__init__`` of a class that is constructed at exactly one
    site, itself not in a loop and in a function that runs once. Every other function may be
    called more than once: a public method, a function called from several places or from a loop."""
    q = fn.q
    if depth > _RUN_ONCE_DEPTH or q in seen:
        return False, f"{q} is reached through a chain the analysis does not follow further"
    if fn.outer:
        return False, f"{q} is a nested function, created and run each time its enclosing function runs"
    if not (fn.cls and fn.node.name == "__init__"):
        return False, f"{q} may run more than once (only an __init__ of a class constructed once is known to run once)"
    e = code.eng.e
    subs = {k for k in e.classes if fn.cls in e.mro(k)}
    sites = _construction_sites(code, subs)
    if len(sites) != 1:
        return False, (f"{fn.cls} is constructed at {len(sites)} places" if sites else
                       f"no construction of {fn.cls} was found, so how often {q} runs is not known")
    g, c = sites[0]
    if id(c) in g.loop_calls:
        return False, f"{fn.cls} is constructed inside a loop ({g.f.rel}:{c.lineno})"
    ok, why = _runs_once(code, g, depth + 1, seen | {q})
    if not ok:
        return False, f"{fn.cls} is constructed in {g.q} ({g.f.rel}:{c.lineno}), and {why}"
    return True, f"{q} runs once: {fn.cls} is constructed once, in {g.q} ({g.f.rel}:{c.lineno}), which runs once"


def _started_once(code: _Code, ctx, steps: tuple = ()) -> tuple[bool, str]:
    """Is the execution context ``ctx`` provably ONE thread? (bool, why). A refutation "one thread cannot interrupt itself"
    must not be made about a ``WorkerThread`` that ``ThreadPool.start()`` and
    ``grow()`` start inside loops: one start site, many threads. One thread only when it is provably started once:
    a single start site, not inside a loop or comprehension, in a function that runs once (the ``__init__`` of a
    class constructed once; ``_runs_once``). A ``threading.Thread`` subclass is started where it is constructed: at
    several sites, or inside a loop, it is many threads. An executor is one thread only with one worker; an event
    loop runs the callables handed to it one at a time on its thread. A thread started (once, not in a loop) in
    ``X.__init__`` whose entries and both steps (``steps``: their functions) are ``X``'s own methods is one thread
    per ``X`` object, which is one thread for the counterexample's one object. Anything else: not provably one
    thread."""
    if ctx.handoff == "pool":
        if ctx.workers == 1:
            return True, "an executor with one worker: the work submitted to it runs one at a time"
        return False, (f"an executor with {ctx.workers} workers" if ctx.workers else
                       "an executor whose number of workers is not a literal")
    if ctx.handoff == "loop":
        return True, "an event loop: the callables handed to it run on the loop's thread, one at a time"
    eng, e = code.eng, code.eng.e
    start_ctx = getattr(eng, "_start_ctx", None)
    if not isinstance(start_ctx, dict):
        return False, "the facts do not say where it is started"
    sites, kinds = [], []
    for fn in e.fns.values():
        for c in fn.call_nodes:
            if start_ctx.get(id(c)) == ctx.id:
                sites.append((fn, c, "a start"))
    thread_classes = {k for k, v in start_ctx.items() if isinstance(k, str) and v == ctx.id}
    if thread_classes:
        subs = {k for k in e.classes if any(t in e.mro(k) for t in thread_classes)}
        made = _construction_sites(code, subs)
        sites += [(fn, c, "a construction of " + ", ".join(sorted(thread_classes))) for fn, c in made]
        kinds.append("threading.Thread subclass " + ", ".join(sorted(thread_classes)))
        if not made:
            return False, (f"{', '.join(sorted(thread_classes))} is a threading.Thread subclass, and no construction of "
                           "it was found")
    if not sites:
        return False, "no start site was found"
    uniq = {(fn.q, id(c)) for fn, c, _ in sites}
    if len(uniq) > 1:
        where = ", ".join(sorted({f"{fn.f.rel}:{c.lineno}" for fn, c, _ in sites})[:4])
        return False, f"started at {len(uniq)} places ({where})"
    fn, c, what = sites[0]
    at = f"{fn.f.rel}:{c.lineno}"
    if id(c) in fn.loop_calls:
        return False, f"{what} at {at} is inside a loop or comprehension, so it starts one thread per iteration"
    ok, why = _runs_once(code, fn)
    if ok:
        return True, f"started once: {what} at {at}, not in a loop; {why}"
    # one thread per object: started in X.__init__ (once per X object), its entries X's own methods, and the steps
    # in X's methods, so threads of two X objects work on two objects and never on one (the model's one object)
    owner = _class_of(code, fn.q)
    mine = owner is not None and fn.node.name == "__init__" and not fn.outer and ctx.entries and \
        all(_class_of(code, q) == owner for q in ctx.entries) and steps and \
        all(_class_of(code, q) == owner for q in steps)
    if mine:
        return True, (f"one thread per {owner} object: {what} at {at}, not in a loop, in {owner}.__init__, which runs "
                      f"once per object; its entry and both steps are {owner}'s own methods, so two of these threads "
                      "work on two objects, never on the counterexample's one")
    return False, f"{what} at {at} is in {fn.q}, which may run more than once: {why}"


def _class_of(code: _Code, q: str) -> str | None:
    """The class whose method ``q`` is, through enclosing functions for a nested one; None for a function."""
    owner, is_class = _owner(code, q)
    return owner if is_class else None


# library bases that give a class-body assignment no per-instance meaning (any other library base may be a
# model or record class whose class-body names are per-instance fields: Django, pydantic, attrs ...)
_PLAIN_BASES = frozenset({"object", "threading.Thread", "Thread", "abc.ABC", "ABC", "typing.Generic", "Generic",
                          "Exception", "BaseException"})
_RECORD_DECORATORS = ("dataclass", "attr.s", "attrs", "define", "frozen", "mutable")


def _class_level(code: _Code, cls: str, attr: str) -> str | None:
    """Why ``cls.attr`` is one value shared by every object of the class, or None when it is (or
    may be) per object. Class-level: assigned in the class body of ``cls`` or a project base (with a value), or
    assigned through the class (``Channel.x = ...``, ``cls.x = ...``, ``type(self).x = ...``), and never rebound
    through an object (``self.x = ...``, ``self.x += ...``, ``del self.x``) by a method of the family. A library
    base (other than ``object``-like ones) or a record decorator (``@dataclass``) makes it unknown: None."""
    e = code.eng.e
    if cls not in e.classes:
        return None
    mro = [k for k in e.mro(cls) if k in e.classes]
    fam = set(mro) | set(e.subclasses(cls))
    for k in fam:
        c = e.classes.get(k)
        if c is None:
            continue
        if any(b not in _PLAIN_BASES for b in (c.ext_bases or [])):
            return None
        for d in c.node.decorator_list:
            name = ast.unparse(d.func if isinstance(d, ast.Call) else d)
            if any(name == r or name.endswith("." + r) for r in _RECORD_DECORATORS):
                return None
    body_at = None
    for k in mro:
        for st in e.classes[k].node.body:
            tgts = st.targets if isinstance(st, ast.Assign) else [st.target] if (
                isinstance(st, ast.AnnAssign) and st.value is not None) else []
            if any(isinstance(t, ast.Name) and t.id == attr for t in tgts):
                body_at = body_at or f"{e.classes[k].f.rel}:{st.lineno} (the class body of {k})"
    names = {k.rsplit(".", 1)[-1] for k in fam}
    via_class = None
    for fn in e.fns.values():
        if fn.cls not in fam:
            continue
        me = getattr(fn, "self_name", None)
        for n in ast.walk(fn.node):
            if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
                tgts = n.targets if isinstance(n, (ast.Assign, ast.Delete)) else [n.target]
            else:
                continue
            for t in tgts:
                if not (isinstance(t, ast.Attribute) and t.attr == attr):
                    continue
                v = t.value
                if isinstance(v, ast.Name) and v.id == me and fn.kind != "classmethod":
                    return None                    # rebound on an object: per object from then on
                if (isinstance(v, ast.Name) and (v.id in names or (v.id == me and fn.kind == "classmethod"))) or (
                        isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "type"):
                    via_class = via_class or f"{fn.f.rel}:{n.lineno} (assigned through the class in {fn.q})"
    return body_at or via_class


def _is_test_file(rel: str) -> bool:
    """A file pytest collects as tests, by its name: ``test_*.py``, ``*_test.py`` or ``conftest.py``."""
    name = rel.rsplit("/", 1)[-1]
    return name == "conftest.py" or (name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")))


def _only_shared_instances(code: _Code, cls: str) -> str | None:
    """Why every object of ``cls`` is shared by every object of the classes that hold it (say
    ``Channel._n_channels = AtomicCounter()``, whose ``_value`` is then one counter for every Channel), or None:
    ``cls`` (and its subclasses) is never constructed in a function outside a test module, and is constructed as
    the value of a class-body or module-level assignment."""
    e = code.eng.e
    if cls not in e.classes:
        return None
    fam = {cls} | set(e.subclasses(cls))
    # a test module's constructions are not the library's (a test that builds its own
    # AtomicCounter): read by file name as pytest collects them, not through the index's own rule
    if any(not _is_test_file(fn.f.rel) for fn, _ in _construction_sites(code, fam)):
        return None
    short = {k.rsplit(".", 1)[-1]: k for k in fam}
    if any(k.rsplit(".", 1)[-1] in short and k not in fam for k in e.classes):
        return None                               # another class of the same name: the call is ambiguous
    found = None
    for f in e.files.values():
        if _is_test_file(f.rel):
            continue
        todo = [(f.tree.body, None)]
        while todo and found is None:
            body, owner = todo.pop()
            for st in body:
                if isinstance(st, ast.ClassDef):
                    todo.append((st.body, st.name))
                    continue
                val = st.value if isinstance(st, (ast.Assign, ast.AnnAssign)) else None
                if isinstance(val, ast.Call):
                    name = ast.unparse(val.func).rsplit(".", 1)[-1]
                    if name in short:
                        where = f"the class body of {owner}" if owner else "module level"
                        found = f"{short[name]} is constructed only at {f.rel}:{st.lineno} ({where})"
                        break
        if found:
            break
    return found


def _race_scope(code: _Code, mod, variables, kind_of: dict[str, str]) -> tuple[list[str], list[str]]:
    """``(shared, per_object)``: the race's model variables (``variables``) that are state shared by every object
    of the classes involved (external state, module globals, class-level attributes; each with why) and those
    that are, or may be, one object's. Function locals and ghosts are neither: a local is one
    call's, and a ghost is checker bookkeeping."""
    shared, per_object = [], []
    for v in sorted(variables):
        k = kind_of.get(v)
        if k == "ghost":
            continue
        if k == "external":
            shared.append(f"{v} (external state)")
            continue
        if k != "python-state":
            per_object.append(v)
            continue
        tags = mod.declaration_tags.get(v)
        refs = tags[1].code if tags else []
        whys, obj = [], False
        for ref in refs:
            sym = code.index.resolve(ref)
            if sym is None:
                obj = True
            elif sym.kind == "local":
                continue
            elif sym.kind in ("global", "constant"):
                whys.append(f"module global {sym.name}")
            elif sym.kind == "attribute":
                cls, attr = sym.name.rsplit(".", 1)
                why = _class_level(code, cls, attr)
                held = None if why else _only_shared_instances(code, cls)
                if why is not None:
                    whys.append(f"class attribute {sym.name}, {why}")
                elif held is not None:
                    whys.append(f"attribute {sym.name} of a shared object: {held}")
                else:
                    obj = True
            else:
                obj = True
        if obj or not refs:
            per_object.append(v)
        elif whys:
            shared.append(f"{v} ({'; '.join(whys)})")
    return shared, per_object


def _contexts_check(code: _Code, ca: set[str], cb: set[str], fa: str, fb: str, answers: dict,
                    scope: list[str] | None = None) -> Check:
    """``scope``: when every variable the race needs is shared by every object (``_race_scope``: external
    state, a module global, a class-level attribute), what it is; the threads then need no one object between
    them, so the question whether one object is used by several threads at once does not apply."""
    from .sharing import sharing_id, sharing_text
    facts = code.facts
    common = ca & cb
    # A user-driven pair (caller/callback on both sides) proves no second thread when both sides' static
    # callers converge on one root: every in-tree path to either runs through it, so both sides may run on
    # one thread (say two start methods both called on a single consumer thread). Skipped when a non-caller
    # context is shared (the started-once rule below decides those) and when the sharing question is
    # answered (the person's answer decides); uncertain, never refuted, because static callers
    # under-approximate and the root's own threads are unproven.
    root = _single_static_root(code, fa, fb) if ("caller" in common or not common) else None
    apart = None                                  # a pair that can only run in different processes
    single = None
    for x in sorted(ca):
        for y in sorted(cb):
            if x == y:
                continue
            cx, cy = facts.context(x), facts.context(y)
            if cx is not None and cy is not None and sorted(cx.entries) == sorted(cy.entries):
                continue                          # one start seen under two models: alternatives
            if not facts.same_process(x, y):
                apart = apart or (x, y)
                continue
            if root is not None and cx is not None and cy is not None and \
                    cx.kind in ("caller", "callback") and cy.kind in ("caller", "callback"):
                single = single or (x, y)
                continue                          # this pair proves no second thread; a provable pair still passes
            return Check("contexts", "pass", f"different execution contexts can run at once: {x} and {y}",
                         {"a": x, "b": y})
    if apart and not common:
        return Check("contexts", "uncertain", f"{apart[0]} and {apart[1]} run in different processes (a python -c "
                     "child and its parent): they share no Python objects, and whether they share external state "
                     "(a file, a database) is not decided here", {"a": apart[0], "b": apart[1]})
    if single is not None:
        owner, _ = _owner(code, fb if fb else fa)
        if answers.get(owner) is None:
            return Check("contexts", "uncertain",
                         f"{fa} and {fb} are reached only through {root} in the static call graph (a single "
                         f"static root; the {single[0]}/{single[1]} pair proves no second thread): no second "
                         f"thread reaching them was found, so both sides may run on one thread. Uncertain, not "
                         f"refuted: static callers under-approximate (dynamic dispatch, callbacks, foreign "
                         f"callers) and the root's own threads are unproven",
                         {"root": root, "a": fa, "b": fb, "pair": [single[0], single[1]]})
    if "caller" in common and scope:
        owner, is_class = _owner(code, fb if fb else fa)
        what = f"one {owner} object" if is_class else f"one object of {owner}"
        return Check("contexts", "pass", f"both are reached from the user's own threads (caller context), and the "
                     f"state the race needs is shared by every object, not held by one of its own "
                     f"({'; '.join(scope)}): threads using separate objects race on it, so whether {what} is used "
                     "by several threads at once does not matter", {"scope": "shared", "shared": list(scope),
                                                                     "owner": owner})
    if "caller" in common:
        owner, is_class = _owner(code, fb if fb else fa)
        qid, text = sharing_id(owner), sharing_text(owner, is_class)
        ans = answers.get(owner)
        closing = [f for f in (fa, fb) if f and re.match(r"^a?(close|stop|shutdown|cancel|terminate|disconnect)",
                                                         f.rsplit(".", 1)[-1])]
        if closing and ans is not None and ans.get("lifecycle") is False:
            return Check("contexts", "refuted", f"{closing[0]} runs on the user's own threads, and the person answered "
                         f"that close/stop/shutdown/cancel is never called while the object is in use or by two "
                         f"callers at once ({', '.join(ans.get('derived_from') or [])})",
                         {"question": next((d for d in ans.get("derived_from") or () if d.startswith("lifecycle:")),
                                           qid), "answered": False})
        if ans is not None and ans.get("shared") is False:
            return Check("contexts", "refuted", f"both run only on the user's own threads, and the person answered "
                         f"that one {owner} is not used by several threads at once ({text})",
                         {"question": qid, "answered": False})
        if ans is not None and ans.get("shared") is True:
            return Check("contexts", "pass", f"both run on the user's own threads, and the person answered that one "
                         f"{owner} is used by several threads at once", {"question": qid, "answered": True})
        return Check("contexts", "depends", f"both are reached only from the user's own threads (caller context): "
                     f"depends on: {text} [{qid}]", {"question": qid, "text": text})
    if common:
        c = sorted(common)[0]
        ctx = facts.context(c)
        once, why = _started_once(code, ctx, (fa, fb)) if ctx is not None else (False, f"{c} is not a known context")
        if not once:
            return Check("contexts", "uncertain", f"both run only on {c}, which is not provably one thread ({why}); "
                         "two of its threads may run at once, so one may interrupt the other", {"context": c,
                                                                                               "single": False})
        return Check("contexts", "refuted", f"both run only on {c}, a single thread ({why}): one thread cannot "
                     "interrupt itself", {"context": c, "single": True})
    if not ca or not cb:
        who = fa if not ca else fb
        return Check("contexts", "uncertain", f"no execution context reaches {who} in the static facts (a call they "
                     "could not resolve, or code only a test calls)", {})
    return Check("contexts", "uncertain", "the contexts reaching the two locations are alternatives of one start "
                 "(the same entry under two models)", {})


# ----------------------------------------------------------------------------- one event loop
#
# A spec may declare that some modelled threads are tasks of ONE asyncio event loop, which runs on one OS thread:
#
#     \* @loop <name>: <thread ids, or a set the spec defines or the cfg assigns>
#
# (``\* @loop L: 1, 2, 3``, ``\* @loop L: Coros``, ``\* @loop L: {A, T, B}`` with ``A == 1`` ...). The declaration is
# checked against the code, never trusted (``_loop_check``); an accepted one makes the asyncio switch rules apply
# between those threads, and lets a task suspended at an await count as parked when another task of the loop blocks
# the loop's thread in a synchronous call (deadlock).

#
# The name may be a PROJECT event loop's class, by its dotted path (``\* @loop
# kombu.asynchronous.hub.Hub: Callbacks``, or ``loop:<path>`` as the facts write it); a bare name is an asyncio loop,
# as before (``_project_loop_of``, ``_project_loop_check``).
_LOOP_TAG = re.compile(r"^[\s\\*(/-]*@loop\s+(?P<name>(?:loop:)?[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*)\s*:\s*"
                       r"(?P<what>[^\n]*?)\s*(?:\*\))?\s*$", re.M)
_STANDARD_MODULES = {"Naturals", "Integers", "Reals", "Sequences", "FiniteSets", "Bags", "TLC", "TLCExt",
                     "RealTime", "Json", "IOUtils", "Randomization", "SequencesExt", "FiniteSetsExt", "Functions",
                     "Folds", "Bitwise", "Relation", "Graphs", "UndirectedGraphs", "DyadicRationals", "CSV",
                     "Combinatorics", "Statistics", "BagsExt", "Strings"}


class _Unresolved(Exception):
    """An @loop expression the evaluator cannot read; the message names the expression."""


class _ModelValue(str):
    """A TLC model value (a bare name the cfg assigns or nothing defines): its name is the thread id."""


_SET_TOKEN = re.compile(r'\s*(\.\.|\\[A-Za-z]+|\\|"[^"]*"|\d+|[A-Za-z_]\w*|.)', re.S)
_SET_OPS = {"\\cup": "|", "\\union": "|", "\\cap": "&", "\\intersect": "&", "\\": "-", "\\setminus": "-"}


def _set_value(text: str, mod, conf, *, in_cfg: bool = False, seen: tuple = (), items: bool = False):
    """The value of a constant TLA+ expression an @loop tag names: integers, strings, model values,
    ``{...}``, ``a..b`` (bounds may be arithmetic over constants), ``\\cup``/``\\union``, ``\\cap``/``\\intersect``,
    ``\\``/``\\setminus``, parentheses, and names: a definition without parameters (evaluated, nested to any depth),
    a CONSTANT (the value the cfg assigns), or a bare name nothing defines (a model value). ``in_cfg``: ``text`` is
    a value from the cfg, where a bare name is a model value unless it names a definition (``C <- Def``).
    ``items``: ``text`` is a tag's list (``1, 2``, ``A B``), returned as a list of values.
    Raises ``_Unresolved`` naming what it cannot read (a set-builder, an operator with parameters, a CONSTANT the
    cfg does not assign, ...)."""
    toks: list[tuple[str, int]] = []
    pos = 0
    while pos < len(text):
        m = _SET_TOKEN.match(text, pos)
        if not m or not m.group(1).strip():
            break
        toks.append((m.group(1), m.start(1)))
        pos = m.end()
    i = 0
    whole = text.strip()

    def peek() -> str | None:
        return toks[i][0] if i < len(toks) else None

    def take() -> str:
        nonlocal i
        i += 1
        return toks[i - 1][0]

    def bad(what: str | None = None):
        tok = peek()
        raise _Unresolved(what or (f"`{whole}` (cannot read {tok!r} there)" if tok else f"`{whole}` (ends early)"))

    def need_int(v, op):
        if isinstance(v, bool) or not isinstance(v, int):
            raise _Unresolved(f"`{whole}` ({op} on {v!r}, which is not an integer)")
        return v

    def name(n: str):
        if n in ("TRUE", "FALSE"):
            return n == "TRUE"
        d = mod.definitions.get(n)
        if in_cfg and d is None:
            return _ModelValue(n)
        if n in seen:
            raise _Unresolved(f"{n} (defined in terms of itself)")
        if d is not None:
            if d.params:
                raise _Unresolved(f"{n} (an operator with parameters)")
            try:
                return _set_value(d.body, mod, conf, seen=seen + (n,))
            except _Unresolved as exc:
                raise _Unresolved(f"{exc} in the definition of {n}") from None
        if n in conf.constants:
            return _set_value(conf.constants[n], mod, conf, in_cfg=True, seen=seen + (n,))
        if n in mod.constants:
            raise _Unresolved(f"{n} (a CONSTANT the cfg does not assign)")
        if n in mod.variables:
            raise _Unresolved(f"{n} (a VARIABLE, not a constant set)")
        if any(e not in _STANDARD_MODULES for e in mod.extends):
            raise _Unresolved(f"{n} (not defined in this module; it may come from "
                              f"{', '.join(e for e in mod.extends if e not in _STANDARD_MODULES)})")
        return _ModelValue(n)

    def atom():
        tok = peek()
        if tok is None:
            bad()
        if tok.isdigit():
            take()
            return int(tok)
        if tok.startswith('"'):
            take()
            return tok[1:-1]
        if tok == "-":
            take()
            return -need_int(atom(), "-")
        if tok == "(":
            take()
            v = setexpr()
            if take() != ")":
                bad()
            return v
        if tok == "{":
            start = toks[i][1]
            take()
            out = []
            if peek() == "}":
                take()
                return frozenset()
            # a set-builder ({x \in S : P}, {e : x \in S}): a ':' at this brace's depth
            depth = 0
            for tk, _ in toks[i:]:
                if tk in ("{", "(", "["):
                    depth += 1
                elif tk in ("}", ")", "]"):
                    if depth == 0:
                        break
                    depth -= 1
                elif tk == ":" and depth == 0:
                    raise _Unresolved(f"`{_braces(text, start)}` (a set-builder)")
            while True:
                out.append(setexpr())
                t = peek()
                if t == ",":
                    take()
                    continue
                if t == "}":
                    take()
                    return frozenset(out)
                bad()
        if re.fullmatch(r"[A-Za-z_]\w*", tok):
            take()
            if peek() == "(" or peek() == "[":
                raise _Unresolved(f"`{whole}` ({tok} applied to arguments)")
            return name(tok)
        bad()

    def term():
        v = atom()
        while peek() in ("*", "\\div", "%"):
            op = take()
            r = need_int(atom(), op)
            v = need_int(v, op)
            if op != "*" and r == 0:
                raise _Unresolved(f"`{whole}` (division by zero)")
            v = v * r if op == "*" else v // r if op == "\\div" else v % r
        return v

    def arith():
        v = term()
        while peek() in ("+", "-"):
            op = take()
            r = need_int(term(), op)
            v = need_int(v, op) + (r if op == "+" else -r)
        return v

    def rng():
        v = arith()
        if peek() == "..":
            take()
            hi = need_int(arith(), "..")
            v = frozenset(range(need_int(v, ".."), hi + 1))
        return v

    def setexpr():
        v = rng()
        while peek() in _SET_OPS:
            op = take()
            r = rng()
            for x in (v, r):
                if not isinstance(x, frozenset):
                    raise _Unresolved(f"`{whole}` ({op} on {x!r}, which is not a set)")
            v = v | r if _SET_OPS[op] == "|" else v & r if _SET_OPS[op] == "&" else v - r
        return v

    if not items:
        v = setexpr()
        if peek() is not None:
            bad()
        return v
    out = []
    while peek() is not None:
        out.append(setexpr())
        if peek() == ",":
            take()
    return out


def _braces(text: str, start: int) -> str:
    depth = 0
    for j in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[j], 0)
        if depth == 0:
            return text[start:j + 1]
    return text[start:]


def _ids_of(values) -> list[str]:
    """Thread ids, as the counterexample's pc names them, of an @loop tag's values (a set adds its members)."""
    out: list[str] = []
    for v in values:
        members = sorted(v, key=lambda x: (0, x, "") if isinstance(x, int) else (1, 0, str(x))) \
            if isinstance(v, frozenset) else [v]
        for x in members:
            if isinstance(x, (bool, frozenset, tuple, dict)):
                raise _Unresolved(f"{x!r} (not a thread id)")
            out.append(str(x))
    return out


def _loop_ids(text: str, mod, conf) -> list[str] | None:
    """The thread ids an @loop tag lists: literals (``1``, ``"a"``), ``m..n``, a set ``{...}``, or a constant
    expression over definitions and the cfg's constants (``_set_value``); a bare name nothing defines is a model
    value. None: unreadable (``_loop_unresolved`` says why)."""
    try:
        return _loop_ids_or_raise(text, mod, conf)
    except _Unresolved:
        return None


def _loop_ids_or_raise(text: str, mod, conf) -> list[str]:
    if not (text or "").strip():
        raise _Unresolved("nothing")
    return _ids_of(_set_value(text, mod, conf, items=True))


LOOP_TIMEOUT = 60.0
_LOOP_MARK = "DXE_LOOP_IDS__"


def _top_commas(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        depth += {"{": 1, "(": 1, "[": 1, "}": -1, ")": -1, "]": -1}.get(ch, 0)
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return [p.strip() for p in parts + [cur] if p.strip()]


def _tlc_loop_ids(spec: Path, cfg: Path, what: str, *, deployment=None, library=None,
                  index=None) -> tuple[list[str] | None, str]:
    """Ask TLC for the value of an @loop tag's expression: a probe module EXTENDS the spec, with the
    cfg's constants (and the deployment profile the spec was checked under), and prints the value in an ASSUME;
    a second ASSUME FALSE stops TLC before any state is explored. (ids, "") or (None, why)."""
    import shutil
    import tempfile
    from .checker.tlc import run_tlc
    from .tla.cfg import TlcConfig
    from .tla.values import parse_value
    elems = _top_commas(what)
    if not elems:
        return None, "the tag lists nothing"
    text = spec.read_text()
    conf = load_cfg(cfg)
    if deployment is not None:
        from .compose.interfaces import apply_profile
        text, conf, _ = apply_profile(text, conf, deployment)
    if library is None and index is not None:
        from .compose.interfaces import library as _lib
        library = _lib(index, None)
    probe = "DxeLoopProbe__"
    out = TlcConfig(**{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                       for k, v in conf.__dict__.items()})
    out.invariants, out.properties, out.constraints, out.action_constraints = [], [], [], []
    body = (f"---- MODULE {probe} ----\n"
            f"\\* added by deixon confirm_counterexample: the value of an @loop tag\n"
            f"EXTENDS {spec.stem}, TLC\n"
            f"ASSUME PrintT(<<\"{_LOOP_MARK}\", <<{', '.join(elems)}>>>>)\n"
            f"ASSUME FALSE\n====\n")
    try:
        with tempfile.TemporaryDirectory(prefix="dxe-loop-") as d:
            dp = Path(d)
            for f in spec.parent.glob("*.tla"):
                if f.name != spec.name:
                    shutil.copyfile(f, dp / f.name)
            (dp / spec.name).write_text(text)
            (dp / f"{probe}.tla").write_text(body)
            (dp / f"{probe}.cfg").write_text(out.render())
            r = run_tlc(dp / f"{probe}.tla", dp / f"{probe}.cfg", timeout=LOOP_TIMEOUT, library=library)
    except Refusal as exc:
        return None, f"TLC could not evaluate it ({exc})"
    raw = (r.raw.stdout or "") + "\n" + (r.raw.stderr or "")
    k = raw.find(f'<<"{_LOOP_MARK}"')
    if k < 0:
        msg = re.sub(r"\s+", " ", r.message or raw[-300:]).strip()
        return None, f"TLC could not evaluate it ({r.outcome}: {msg[:300]})"
    lines = raw[k:].splitlines()

    def ranges(s: str) -> str:
        # TLC prints a set of consecutive integers as a..b
        return re.sub(r"(-?\d+)\s*\.\.\s*(-?\d+)", lambda m: "{" + ", ".join(
            str(x) for x in range(int(m.group(1)), int(m.group(2)) + 1)) + "}", s)
    for n in range(1, len(lines) + 1):
        try:
            v = parse_value(ranges(" ".join(lines[:n])))
        except Exception:
            continue
        try:
            vals = [frozenset(x) if isinstance(x, frozenset) else x for x in v[1]]
            return _ids_of(vals), ""
        except (_Unresolved, IndexError, TypeError) as exc:
            return None, f"TLC's value is not a list of thread ids ({exc})"
    return None, "TLC printed a value that could not be read"


def _loop_decls(mod, conf, threads: set[str], tlc=None) -> tuple[dict[str, str], list[str]]:
    """(thread -> loop name, problems) from the spec's ``@loop`` tags. ``tlc``: what = (ids | None, why), asked when
    the tag's expression is beyond ``_set_value`` (``_tlc_loop_ids``)."""
    decl: dict[str, str] = {}
    problems: list[str] = []
    for _, _, c in mod.comments:
        for m in _LOOP_TAG.finditer(c):
            name, what = m.group("name"), m.group("what")
            try:
                ids = _loop_ids_or_raise(what, mod, conf)
            except _Unresolved as exc:
                ids, why = (tlc(what) if tlc is not None else (None, ""))
                if ids is None:
                    problems.append(f"the @loop {name} tag lists {what!r}, which could not be resolved to thread "
                                    f"ids: the spec's definitions and the cfg's constants do not give the value of "
                                    f"{exc}" + (f"; {why}" if why else ""))
                    continue
            for t in ids:
                if t not in threads:
                    problems.append(f"the @loop {name} tag names thread {t}, which is not a thread of the "
                                    f"counterexample's pc ({', '.join(sorted(threads))})")
                elif decl.get(t, name) != name:
                    problems.append(f"thread {t} is declared on two event loops ({decl[t]} and {name})")
                else:
                    decl[t] = name
    return decl, problems


def _callers(code: _Code) -> dict[str, set[str]]:
    """Project function -> the project functions that call it (a function passed as an argument excluded)."""
    if getattr(code, "_callers", None) is None:
        rev: dict[str, set[str]] = {}
        for q, d in code.fns.items():
            for c in d.get("calls", []):
                if str(c.get("status", "")).startswith("arg:"):
                    continue
                for t in c["targets"]:
                    rev.setdefault(t, set()).add(q)
        code._callers = rev
    return code._callers


def _static_roots(code: _Code, q: str) -> set:
    """Functions with no static callers reached by walking ``_callers`` up from ``q`` (itself when nothing
    calls it). Test-file callers are ignored (tests don't ship; production threading is judged); an
    arg-registered callback nothing calls is its own root. ``None`` marks an opaque root (depth cap,
    reference cycle): it breaks singleton convergence."""
    memo = getattr(code, "_roots", None)
    if memo is None:
        memo = code._roots = {}
    if q in memo:
        return memo[q]
    rev = _callers(code)
    eng = getattr(code, "eng", None)
    eng_fns = getattr(getattr(eng, "e", None), "fns", None) or {}

    def walk(g, depth, seen):
        if depth > 25 or g in seen:
            return {None}
        real = set()
        for h in rev.get(g, ()):
            if h not in code.fns:
                continue
            fn = eng_fns.get(h)
            rel = getattr(getattr(fn, "f", None), "rel", "") if fn is not None else ""
            if rel and _is_test_file(rel):
                continue
            real.add(h)
        if not real:
            return {g}
        out = set()
        for h in real:
            out |= walk(h, depth + 1, seen | {g})
        return out

    memo[q] = walk(q, 0, frozenset())
    return memo[q]


# ---------------------------------------------------------------------------
# Reachability gates (uncertain-only) + consequence diagnostics (no verdict
# effect).

_VC1_WINDOW = 0        # reads attributed to a step only on its @at line: ±3 caught
                           # incidental reads a few lines off the race, while true
                           # cases read on the anchor line
_VC1_OTHER_WINDOW = 10  # ± lines around a store for losing-thread effects
_VC1_EFFECT_DEPTH = 6  # transitive callee walk for side effects

# Last-segment callee names treated as side-effecting (I/O, fd, thread,
# process, net, broker). Conservative on purpose: dict.get/list.append-style
# names are deliberately absent; a false "effecting" only suppresses the
# benign-pattern flag, which carries no verdict in these gates.
# Name suffixes that mean split-brain mutual exclusion when the object
# is dropped (each loser proceeds under its own lock). Suffix, not exact:
# real lock types carry prefixes (a ``DefaultWriteLock``, say), which an
# exact list of names cannot match.
_VC2_LOCK_SUFFIXES = ("Lock", "Mutex", "Condition")

# Method calls proving a container holds entries (vs wholesale rebind).
# clear() is deliberately absent: it is itself a wipe, not accumulation.
_VC2_MUTATORS = frozenset({
    "append", "extend", "add", "update", "pop", "remove", "discard",
    "setdefault", "insert", "popitem",
})


_VC1_SAFE = frozenset({
    "len", "list", "dict", "set", "frozenset", "tuple", "str", "int", "float",
    "bool", "bytes", "repr", "isinstance", "issubclass", "hasattr", "getattr",
    "sorted", "reversed", "enumerate", "zip", "range", "min", "max", "sum",
    "any", "all", "abs", "round", "ord", "chr", "hash", "id", "type",
    "callable", "iter", "format", "complex", "divmod", "pow", "hex", "oct",
    "bin", "ascii", "vars", "dir", "len",
})
_VC1_PRIMS = frozenset({
    "open", "socket", "connect", "reconnect", "send", "sendall", "sendto",
    "sendmsg", "recv", "recvfrom", "recvmsg", "listen", "bind", "accept",
    "pipe", "pipe2", "fork", "forkpty", "spawn", "spawnl", "spawnlp",
    "spawnv", "Popen", "run", "check_output", "check_call", "Thread",
    "Process", "create_task", "ensure_future", "gather", "urlopen",
    "urlretrieve", "request", "flock", "lockf", "mkfifo", "consume",
    "publish", "declare", "basic_publish", "basic_consume", "channel",
    "drain_events", "call_repeatedly", "call_after", "call_at", "enter_after",
    "apply_async", "delay",
})


def _vc1_places(locs, steps):
    """(step, func, line, thread) per located step with a resolved function."""
    out = []
    for st in steps or []:
        l = (locs or {}).get(st.step)
        func = getattr(l, "func", None)
        line = getattr(l, "line", None)
        if func and line:
            out.append((st.step, func, line, st.thread))
    return out


def _vc1_self_loads(func_node, recv, lo, hi):
    """self.<attr> names loaded on lines lo..hi of one function body."""
    out = set()
    for n in ast.walk(func_node):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == recv \
                and isinstance(n.ctx, ast.Load) and lo <= getattr(n, "lineno", -1) <= hi:
            out.add(n.attr)
    return out


def _vc1_attr_targets(stmt):
    """(receiver, attr) for Attribute targets of one assignment statement."""
    if isinstance(stmt, ast.Assign):
        nodes = stmt.targets
    elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
        nodes = [stmt.target]
    else:
        return []
    return [(t.value.id, t.attr) for t in nodes
            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)]


def _vc1_exhaustive(node, recv, attr) -> bool:
    """Whether ``node`` (an If/Try) assigns self.<attr> on every branch: an
    if/elif chain ending in else, or a try whose body and every handler
    assign it (a monitor that sets _sleep in both arms: always set)."""
    if isinstance(node, ast.If):
        arms = [node.body]
        orelse = node.orelse
        while len(orelse) == 1 and isinstance(orelse[0], ast.If):
            arms.append(orelse[0].body)
            orelse = orelse[0].orelse
        if not orelse:
            return False
        arms.append(orelse)
        return all(any(r == recv and a == attr
                       for s in arm if isinstance(s, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                       for r, a in _vc1_attr_targets(s)) for arm in arms)
    if isinstance(node, ast.Try):
        bodies = [node.body] + [h.body for h in node.handlers]
        if not node.handlers:
            return False
        return all(any(r == recv and a == attr
                       for s in b if isinstance(s, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                       for r, a in _vc1_attr_targets(s)) for b in bodies)
    return False


def _vc1_ctor_assigns(ctor_node, recv):
    """attr -> [(line, unconditional)] for self.<attr> stores in a
    constructor: top-level, or covered by an exhaustive branch (an
    if/else and try/except assigning on every arm always set)."""
    uncond: dict[str, int] = {}
    for s in ctor_node.body:
        if isinstance(s, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for r, a in _vc1_attr_targets(s):
                if r == recv:
                    uncond.setdefault(a, s.lineno)
    for n in ast.walk(ctor_node):
        if isinstance(n, (ast.If, ast.Try)):
            cands = {a for arm in ([n.body] + ([n.orelse] if isinstance(n, ast.If)
                                               else [h.body for h in n.handlers]))
                       for s in arm if isinstance(s, (ast.Assign, ast.AnnAssign, ast.AugAssign))
                       for r, a in _vc1_attr_targets(s) if r == recv}
            for a in cands:
                if a not in uncond and _vc1_exhaustive(n, recv, a):
                    uncond[a] = n.lineno
    out: dict[str, list] = {}
    for n in ast.walk(ctor_node):
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for r, a in _vc1_attr_targets(n):
                if r == recv:
                    if a in uncond:
                        out.setdefault(a, [(uncond[a], True)])
                    else:
                        out.setdefault(a, []).append((n.lineno, False))
    return out


def _vc1_assigns_before(func_node, recv, line):
    """Attrs stored anywhere before ``line`` in one function body (a use
    that re-establishes the attribute, even under a branch, is self-sufficient
    — a decode that reassigns the decoder. Caveat: a nested store the
    path skips still crashes; this miss is accepted)."""
    return {a for n in ast.walk(func_node)
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and n.lineno < line
            for r, a in _vc1_attr_targets(n) if r == recv}


def _vc1a_checks(code: _Code, locs, steps) -> list:
    """Uncertain when the trace both sets up (conditionally) and uses an
    attribute without establishing the condition: a step reads self.<attr>
    assigned only under a branch in the constructors, and another trace step
    writes it (an init that sets ``state`` under `if enabled`, and a periodic task
    that reads it). Attributes merely read in passing are out of scope (when
    the race is about another attribute, an incidental state read must not
    doubt it). Uncertain-only, never refutes."""
    out, seen = [], set()
    fns = code.eng.e.fns if code.eng is not None else {}
    places = _vc1_places(locs, steps)
    written = set()
    for _n, func, _l, _t in places:
        written |= code.writes_of(func) if func in code.fns else set()
    for name, func, line, _t in _vc1_places(locs, steps):
        fn = fns.get(func)
        if fn is None or not fn.cls or not fn.self_name:
            continue
        loads = _vc1_self_loads(fn.node, fn.self_name, line - _VC1_WINDOW, line + _VC1_WINDOW)
        if not loads:
            continue
        ctor = fns.get(fn.cls + ".__init__")
        if ctor is None:
            continue
        recv = ctor.self_name or fn.self_name
        assigns = _vc1_ctor_assigns(ctor.node, recv)
        own = _vc1_assigns_before(fn.node, fn.self_name, line)
        for attr in sorted(loads):
            if attr in own:
                continue
            if f"{fn.cls}.{attr}" not in written:
                continue
            sites = assigns.get(attr, [])
            if sites and all(not top for _ln, top in sites) and (func, attr) not in seen:
                seen.add((func, attr))
                out.append(Check("reachability", "uncertain",
                    f"{fn.cls}.{attr} is assigned only under a branch in {fn.cls}.__init__ "
                    f"(lines {', '.join(str(ln) for ln, _ in sorted(sites))}); step {name} reads it at "
                    f"{func}:{line} with the condition unestablished: the crashing combination may be "
                    f"unreachable", {"function": func, "attr": attr}))
    return out


def _vc1_prod_callers(code: _Code, rev, eng_fns, func: str) -> set[str]:
    """Production callers of ``func`` (test-file callers excluded: tests don't ship)."""
    prod = set()
    for h in rev.get(func, ()):
        if h not in code.fns:
            continue
        fn = eng_fns.get(h)
        rel = getattr(getattr(fn, "f", None), "rel", "") if fn is not None else ""
        if rel and _is_test_file(rel):
            continue
        prod.add(h)
    return prod


# Decorators that transform a method without registering it anywhere (as
# opposed to registration patterns like circuits' @handler('event')).
_VC1_PLAIN_DECORATORS = frozenset({
    "property", "setter", "getter", "deleter", "staticmethod", "classmethod",
    "abstractmethod", "abstractproperty", "abstractclassmethod",
    "abstractstaticmethod", "final", "override", "lru_cache", "cache",
    "cached_property", "wraps",
})


def _vc1_plain_decorator(d: ast.AST) -> bool:
    """Whether a decorator is a plain descriptor/transform (not registration)."""
    f = d.func if isinstance(d, ast.Call) else d
    if isinstance(f, ast.Name):
        return f.id in _VC1_PLAIN_DECORATORS or f.id.rsplit(".", 1)[-1] in _VC1_PLAIN_DECORATORS
    if isinstance(f, ast.Attribute):
        return f.attr in _VC1_PLAIN_DECORATORS
    return False


def _vc1_walk(node, parent, visit):
    """AST walk carrying the parent (no shared-tree mutation)."""
    visit(node, parent)
    for c in ast.iter_child_nodes(node):
        _vc1_walk(c, node, visit)


def _vc1_ref_index(code: _Code):
    """(refs, decorated) over production code: refs maps (class-or-None, name)
    for every Attribute/Name load that is NOT a call's function position
    (dispatch tables, callback arguments the facts miss, registrations);
    decorated lists dotted functions with a non-descriptor decorator."""
    memo = getattr(code, "_vc1_refs", None)
    if memo is not None:
        return memo
    refs: dict[tuple, set] = {}
    decorated = set()
    fns = code.eng.e.fns if code.eng is not None else {}
    for q, fn in fns.items():
        rel = getattr(getattr(fn, "f", None), "rel", "")
        if rel and _is_test_file(rel):
            continue
        node = getattr(fn, "node", None)
        if node is None:
            continue
        if getattr(node, "decorator_list", None) and \
                any(not _vc1_plain_decorator(d) for d in node.decorator_list):
            decorated.add(q)
        recv = getattr(fn, "self_name", None)
        mod = getattr(getattr(fn, "f", None), "dotted", "")
        cls = getattr(fn, "cls", None)
        assigned = set()
        for n in ast.walk(node):
            tgts: list = []
            if isinstance(n, ast.Assign):
                tgts = list(n.targets)
            elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                tgts = [n.target]
            elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
                tgts = [n.target]
            for t in tgts:
                for x in ast.walk(t):
                    if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                        assigned.add(x.id)

        def visit(n, p):
            if not isinstance(n, (ast.Attribute, ast.Name)) or not isinstance(n.ctx, ast.Load):
                return
            if isinstance(p, ast.Call) and p.func is n:
                return                       # a plain call site, not a reference
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                if n.value.id == recv and cls:
                    refs.setdefault((cls, n.attr), set()).add(q)
                elif n.value.id != recv:
                    refs.setdefault((f"{mod}.{n.value.id}" if mod else n.value.id, n.attr), set()).add(q)
            elif isinstance(n, ast.Name) and n.id not in (assigned | {"self", "cls", "True", "False", "None"}):
                refs.setdefault((None, f"{mod}.{n.id}" if mod else n.id), set()).add(q)

        _vc1_walk(node, None, visit)
    code._vc1_refs = (refs, decorated)
    return refs, decorated


def _vc1_bases(code: _Code, cls: str, depth: int = 0, seen=None) -> set[str]:
    """Dotted base classes of ``cls`` (same-module AST + one import hop each)."""
    if depth > 3 or code.eng is None:
        return set()
    seen = seen or set()
    out = set()
    short = cls.rsplit(".", 1)[-1]
    mod = cls.rpartition(".")[0]
    rel = code.eng.e.dotted_rel.get(mod) if hasattr(code.eng, "e") else None
    f = code.eng.e.files.get(rel) if rel else None
    tree = getattr(f, "tree", None)
    if tree is None:
        return set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.name == short:
            for b in n.bases:
                try:
                    u = ast.unparse(b)
                except Exception:
                    continue
                segs = [p for p in u.split(".") if p.isidentifier()]
                if not segs:
                    continue
                if len(segs) == 1:
                    cand = f"{mod}.{segs[0]}" if mod else segs[0]
                else:
                    cand = ".".join(segs)
                if cand not in seen:
                    seen.add(cand)
                    out.add(cand)
                    out |= _vc1_bases(code, cand, depth + 1, seen)
    return out


def _vc1_live_ref(code: _Code, refs, cls: str | None, meth: str) -> bool:
    """Whether a non-call reference reaches (cls, meth): directly, or through
    a same-package base class (an override runs where the base reference
    resolves; short names compared because references spell receivers
    lexically)."""
    if cls is None:
        return False
    pkg = cls.split(".")[0]
    accept = {(cls, meth)}
    for b in _vc1_bases(code, cls):
        if b.split(".")[0] == pkg:
            accept.add((b, meth))
    accept_shorts = {(c.rsplit(".", 1)[-1], m) for c, m in accept}
    for (rc, rm), _sites in refs.items():
        if rm != meth or rc is None or rc.split(".")[0] != pkg:
            continue
        if (rc, rm) in accept or (rc.rsplit(".", 1)[-1], rm) in accept_shorts:
            return True
    return False


def _vc1_is_live(code: _Code, eng_fns, entries, refs, decorated, func: str) -> bool:
    """Whether ``func`` is a live root: a context entry, a non-call reference
    (dispatch tables, callback arguments — textual, production-only, which
    subsumes the facts' arg: edges and excludes test-only passing), or a
    non-descriptor-decorated method (registration pattern)."""
    if func in entries or func in decorated:
        return True
    fn = eng_fns.get(func)
    if fn is None:
        return False
    cls = getattr(fn, "cls", None)
    meth = func.rsplit(".", 1)[-1]
    if cls is None:
        return (None, func) in refs
    return _vc1_live_ref(code, refs, cls, meth)


def _vc1_reaches_live(code: _Code, rev, eng_fns, is_live, func: str) -> bool:
    """Whether a static caller chain from ``func`` reaches a live root
    (production edges only, depth-capped, cycle-guarded). Base-class
    same-named methods seed the walk too (an override runs where the base
    is called)."""
    if is_live(func):
        return True
    seeds = {func}
    fn = eng_fns.get(func)
    cls = getattr(fn, "cls", None)
    meth = func.rsplit(".", 1)[-1]
    if cls:
        for b in _vc1_bases(code, cls):
            if f"{b}.{meth}" in code.fns:
                seeds.add(f"{b}.{meth}")
    seen, work, depth = set(seeds), list(seeds), 0
    while work and depth <= 25:
        nxt = set()
        for g in work:
            for h in _vc1_prod_callers(code, rev, eng_fns, g):
                if is_live(h):
                    return True
                if h not in seen:
                    seen.add(h)
                    nxt.add(h)
        work = list(nxt)
        depth += 1
    return False


def _vc1b_checks(code: _Code, locs, steps) -> list:
    """Uncertain when an implicated private function is unreachable from any
    execution context: no production caller chain reaches a context entry,
    and it is itself no entry and never passed as an argument (a
    lone caller whose own chain resolves nowhere). Public functions,
    callbacks, and thread/spawn targets are exempt. Uncertain-only, never
    refutes. ("Zero reverse edges" alone is too strict: such a function can
    have a caller in its tree, so the chain clause asks whether that caller
    is itself reached. The callback
    exemption reads textual non-call references, which subsume the facts'
    arg: edges.)"""
    out, seen = [], set()
    rev = _callers(code)
    try:
        entries = {q for c in code.facts.contexts for q in c.entries}
    except AttributeError:
        entries = set()
    eng_fns = code.eng.e.fns if code.eng is not None else {}
    refs, decorated = _vc1_ref_index(code)

    def is_live(func_):
        return _vc1_is_live(code, eng_fns, entries, refs, decorated, func_)

    for _name, func, _line, _t in _vc1_places(locs, steps):
        if func in seen:
            continue
        short = func.rsplit(".", 1)[-1]
        if not short.startswith("_") or (short.startswith("__") and short.endswith("__")):
            continue
        if _vc1_reaches_live(code, rev, eng_fns, is_live, func):
            continue
        seen.add(func)
        out.append(Check("reachability", "uncertain",
            f"{func} is unreachable from any execution context (no production caller chain reaches a "
            f"context entry; not itself an entry, never passed as an argument): step {_name} may "
            f"implicate dead code", {"function": func}))
    return out


def _vc1_callee_dotted(call: ast.Call, cls: str | None, recv: str | None) -> str:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        if isinstance(f.value, ast.Name) and f.value.id == recv and cls:
            return f"{cls}.{f.attr}"
        try:
            return ast.unparse(f)
        except Exception:
            return f.attr
    return ""


def _vc1_resolves(code: _Code, dotted: str) -> bool:
    """Whether a callee resolves to any project function (exact or suffix)."""
    return any(q == dotted or q.endswith("." + dotted) for q in code.fns) if dotted else False


def _vc1_unknown(code: _Code, dotted: str) -> bool:
    """A call the analysis cannot see through: resolves nowhere, and neither
    a known primitive nor a known-pure name (stored callables, dynamic
    dispatch). Unknown calls veto the benign pattern in the losing thread's
    other-effects window (a stored ``_on_ack``, say); in the creation window
    they are reported but do not veto, since unresolvable receiver chains
    (self.app.connection_for_write) are an analysis limit, not evidence."""
    if not dotted:
        return False
    seg = dotted.rsplit(".", 1)[-1].rsplit("(", 1)[0]
    return seg not in _VC1_SAFE and seg not in _VC1_PRIMS and not _vc1_resolves(code, dotted)


def _vc1_effecting(code: _Code, dotted: str, depth: int = 0, seen=None) -> list[str]:
    """Effect chains for a callee: [dotted] when its last segment is a known
    side-effecting primitive, else the transitive chains through the project
    functions it resolves to (suffix match, depth-capped)."""
    seen = seen or set()
    seg = dotted.rsplit(".", 1)[-1].rsplit("(", 1)[0]
    if seg in _VC1_PRIMS:
        return [dotted]
    if depth >= _VC1_EFFECT_DEPTH:
        return []
    cands = [q for q in code.fns if q == dotted or q.endswith("." + dotted)]
    out = []
    for q in sorted(cands):
        if q in seen:
            continue
        fn = code.eng.e.fns.get(q) if code.eng is not None else None
        if fn is None:
            continue
        for c in code.fns.get(q, {}).get("calls", []):
            for t in c["targets"]:
                for chain in _vc1_effecting(code, t, depth + 1, seen | {q}):
                    out.append(f"{dotted} -> {chain}")
    return sorted(set(out))


def _vc1_attr_stores(func_node, recv):
    """(attr, line, value-node, stmt) for self.<attr> = ... stores in one function."""
    out = []
    for n in ast.walk(func_node):
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            tgts = n.targets if isinstance(n, ast.Assign) else [n.target]
            val = n.value
            if val is None:
                continue
            for t in tgts:
                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == recv:
                    out.append((t.attr, n.lineno, val, n))
        elif isinstance(n, ast.AugAssign):
            t = n.target
            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == recv:
                out.append((t.attr, n.lineno, n.value, n))
    return out


def _vc1_escapes(func_node, name: str, skip_line: int):
    """How a stored Name escapes its function (returned / stored / passed), else None."""
    for n in ast.walk(func_node):
        if isinstance(n, ast.Return) and n.value is not None:
            if any(isinstance(x, ast.Name) and x.id == name for x in ast.walk(n.value)):
                return "returned"
    for n in ast.walk(func_node):
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.lineno != skip_line:
            tgts = n.targets if isinstance(n, ast.Assign) else [n.target]
            vals = [n.value] if n.value is not None else []
            if any(isinstance(t, ast.Attribute) for t in tgts) and \
                    any(isinstance(x, ast.Name) and x.id == name for v in vals for x in ast.walk(v)):
                return "stored to another attribute"
    for n in ast.walk(func_node):
        if isinstance(n, ast.Call):
            rec = n.func.value.id if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) else None
            args = list(n.args) + [k.value for k in n.keywords]
            if rec == name or any(isinstance(x, ast.Name) and x.id == name for a in args for x in ast.walk(a)):
                try:
                    where = ast.unparse(n.func)
                except Exception:
                    where = "a call"
                return f"passed to {where}"
    return None


def _vc1_class_table(mod_tree):
    """class name -> (methods, base names) for one module tree."""
    classes = {}
    for n in ast.walk(mod_tree):
        if isinstance(n, ast.ClassDef):
            methods = {m.name for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))}
            bases = []
            for b in n.bases:
                try:
                    bases.append(ast.unparse(b).split(".")[-1])
                except Exception:
                    pass
            classes[n.name] = (methods, bases)
    return classes


def _vc1_chase_ctor(mod_tree, mod_dotted, name):
    """Candidate class names behind ``name = Call(...)`` (same-module
    assignments, chasing one Call-arg hop: register_group(Producers))."""
    assigns = []
    for n in ast.walk(mod_tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    assigns.append(n.value)
    cands = []
    for v in assigns:
        if isinstance(v, ast.Call):
            f = v.func
            if isinstance(f, ast.Name):
                cands.append(f.id)
            elif isinstance(f, ast.Attribute):
                cands.append(f.attr)
            for a in v.args[:1]:
                if isinstance(a, ast.Call) and isinstance(a.func, ast.Name):
                    cands.append(a.func.id)
                elif isinstance(a, ast.Call) and isinstance(a.func, ast.Attribute):
                    cands.append(a.func.attr)
    return cands


def _vc1_has_missing(classes, cands):
    """(found, class, how) for a __missing__ class among candidates (+ direct bases)."""
    for c in cands:
        if c in classes and "__missing__" in classes[c][0]:
            return True, c, "defining __missing__"
        if c in classes:
            for b in classes[c][1]:
                if b in classes and "__missing__" in classes[b][0]:
                    return True, c, f"whose base {b} defines __missing__"
    return False, "", ""


def _vc1_memoize(code: _Code, fn, value: ast.AST):
    """(found, how) for a memoizing structure behind a store value: a
    Subscript whose root resolves (same-function, then module level — chasing
    one Call-arg hop, and across one module-attribute hop via the imports)
    to an instance of a class defining __missing__."""
    subs = [n for n in ast.walk(value) if isinstance(n, ast.Subscript)]
    if not subs:
        return False, "value is not a subscript"
    dotted = ""
    try:
        dotted = ast.unparse(subs[0].value)
    except Exception:
        pass
    parts = [p for p in dotted.split(".") if p.isidentifier()]
    if not parts:
        return False, "subscript root is not a name path"
    mod_tree = getattr(getattr(fn, "f", None), "tree", None)
    mod_dotted = getattr(getattr(fn, "f", None), "dotted", "")
    tried = []
    # one module-attribute hop: pools.producers -> kombu.pools.producers
    target_mod, target_tree, target_dotted, name = mod_tree, mod_tree, mod_dotted, parts[0]
    external_origin = None
    eng = getattr(code.eng, "e", None)
    if len(parts) > 1:
        if eng is not None:
            imp = getattr(fn, "imports", {}).get(parts[0])
            res = None
            if imp is not None:
                try:
                    res = eng._follow(imp)
                except Exception:
                    res = None
            if res is not None and res[0] == "module":
                rel = eng.dotted_rel.get(res[1])
                f = eng.files.get(rel) if rel else None
                if f is not None and f.tree is not None:
                    target_mod, target_tree, target_dotted, name = f.tree, f.tree, res[1], parts[1]
        if target_tree is mod_tree:
            # fall back to installed-but-unindexed source (provenance
            # recorded: the installed version may drift from the tree's pins).
            ext = _vc2_external_module(getattr(fn, "imports", {}).get(parts[0]), parts)
            if ext is not None:
                (target_mod, target_tree, target_dotted, name), external_origin = ext
    cands = []
    for n in ast.walk(fn.node):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    cands += _vc1_ctor_cands(n.value)
    if target_tree is not None:
        cands += [c for c in _vc1_chase_ctor(target_tree, target_dotted, name)]
        classes = _vc1_class_table(target_tree)
        found, hit, how = _vc1_has_missing(classes, cands)
        if found:
            if external_origin is not None:
                return True, f"{dotted} is {target_dotted}.{hit} {how} (external source: {external_origin})"
            return True, f"{dotted} is {target_dotted}.{hit} {how}"
    tried = cands
    return False, f"no __missing__ class found behind {dotted}" + (f" (chased {', '.join(tried)})" if tried else "")


def _vc2_external_module(imp, parts):
    """((tree, tree, dotted, name), origin) for an import not in the indexed
    tree, read from installed source WITHOUT importing it; None when
    unresolvable. find_spec never executes module code."""
    if imp is None or len(parts) < 2:
        return None
    try:
        import importlib.util
        kind, val = imp
        if kind == "import":
            mod_dotted = val
        elif kind == "from":
            base, attr = val
            mod_dotted = f"{base}.{attr}" if base else attr
        else:
            return None
        spec = importlib.util.find_spec(mod_dotted)
        if spec is None or spec.origin is None or not spec.origin.endswith(".py"):
            return None
        with open(spec.origin, "r", encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read())
        return (tree, tree, mod_dotted, parts[1]), spec.origin
    except Exception:
        return None


def _vc1_ctor_cands(v: ast.AST) -> list:
    """Candidate class names behind one assigned value (Call + one arg hop)."""
    cands = []
    if isinstance(v, ast.Call):
        f = v.func
        if isinstance(f, ast.Name):
            cands.append(f.id)
        elif isinstance(f, ast.Attribute):
            cands.append(f.attr)
        for a in v.args[:1]:
            if isinstance(a, ast.Call) and isinstance(a.func, ast.Name):
                cands.append(a.func.id)
            elif isinstance(a, ast.Call) and isinstance(a.func, ast.Attribute):
                cands.append(a.func.attr)
    return cands


def _vc2_is_container_ctor(val: ast.AST) -> bool:
    """A value expression constructing a fresh mutable container."""
    if isinstance(val, (ast.Dict, ast.List, ast.Set)):
        return True
    if isinstance(val, ast.Call) and isinstance(val.func, ast.Name):
        return val.func.id in ("dict", "list", "set", "defaultdict", "OrderedDict", "Counter", "deque")
    return False


def _vc2_class_mutates(code: _Code, cls: str, attr: str) -> bool:
    """Whether any production method of ``cls`` incrementally mutates
    self.<attr>: a subscript store (self.x[k] = v) or a mutator-method call
    (self.x.append/update/...). Test files excluded."""
    fns = code.eng.e.fns if code.eng is not None else {}
    for q, fn in fns.items():
        if getattr(fn, "cls", None) != cls or getattr(fn, "node", None) is None:
            continue
        rel = getattr(getattr(fn, "f", None), "rel", "")
        if rel and _is_test_file(rel):
            continue
        recv = getattr(fn, "self_name", None)
        for n in ast.walk(fn.node):
            if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store):
                v = n.value
                if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) \
                        and v.value.id == recv and v.attr == attr:
                    return True
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                v = n.func.value
                if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) \
                        and v.value.id == recv and v.attr == attr and n.func.attr in _VC2_MUTATORS:
                    return True
    return False


def _vc2_is_lock_ctor(val: ast.AST, stmt: ast.AST) -> bool:
    """A value expression constructing a lock/mutex/condition, or a store
    whose annotation declares one (suffix match: Lock covers RLock and
    TqdmDefaultWriteLock alike; case-sensitive, so Flock/Blocked stay out)."""
    if isinstance(val, ast.Call):
        f = val.func
        name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
        if name.rsplit(".", 1)[-1].endswith(_VC2_LOCK_SUFFIXES):
            return True
    if isinstance(stmt, ast.AnnAssign) and stmt.annotation is not None:
        try:
            ann = ast.unparse(stmt.annotation)
        except Exception:
            ann = ""
        if ann.rsplit(".", 1)[-1].rstrip("() ").endswith(_VC2_LOCK_SUFFIXES):
            return True
    return False


def _vc2_witness(steps, run) -> dict | None:
    """{property, end_values} for model variables changed by steps of ≥2
    threads: the counterexample's concrete harm (e.g. val=1 where NoLostUpdate
    wants 2). None with no run, no trace, or no raced variable."""
    if run is None or not getattr(run, "trace", None):
        return None
    by_thread: dict[str, set] = {}
    for st in steps or []:
        for v in getattr(st, "changed", None) or []:
            by_thread.setdefault(v, set()).add(st.thread)
    raced = sorted(v for v, ts in by_thread.items() if len(ts) >= 2)
    if not raced:
        return None
    end = run.trace[-1].values or {}
    return {"property": run.violated, "end_values": {v: end.get(v) for v in raced}}


def _vc1_consequence(code: _Code, locs, steps, run=None) -> list[dict]:
    """Consequence bundles (diagnostic-only): per attribute stored under ≥2
    threads, whether the losing value escapes, what its creation calls, and
    whether the losing thread has other effects. Harm flags are added
    (split-brain locks, overwrite wipes) and the trace harm witness; all
    diagnostic, none decide."""
    places = _vc1_places(locs, steps)
    if code.eng is None:
        return []
    witness = _vc2_witness(steps, run)
    fns = code.eng.e.fns
    threads_of: dict[str, set] = {}
    for _n, func, _l, thread in places:
        threads_of.setdefault(func, set()).add(thread)
    stores: dict[tuple, list] = {}
    fn_of: dict[str, object] = {}
    for func in threads_of:
        fn = fns.get(func)
        if fn is None or not fn.cls or not fn.self_name:
            continue
        fn_of[func] = fn
        for attr, line, val, stmt in _vc1_attr_stores(fn.node, fn.self_name):
            stores.setdefault((fn.cls, attr), []).append((func, line, val, stmt))
    out = []
    for (cls, attr), sites in sorted(stores.items()):
        threads = {t for func, _l, _v, _s in sites for t in threads_of.get(func, ())}
        if len(threads) < 2:
            continue
        for func, line, val, stmt in sorted(sites):
            fn = fn_of[func]
            # escape via the value name or any co-target of a multi-target
            # store (sock = self.socket = bind_socket(...) returns
            # the loser's socket through the local).
            names = [val.id] if isinstance(val, ast.Name) else []
            tgts = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            names += [t.id for t in tgts if isinstance(t, ast.Name)]
            esc, escapes = None, False
            for nm in names:
                esc = _vc1_escapes(fn.node, nm, line)
                if esc is not None:
                    escapes = True
                    break
            creation, other, unknown, unknown_c = [], [], [], []
            # calls inside the stored value expression (id-set over Call nodes
            # only: context objects like ast.Load are singletons shared across
            # subtrees, so a whole-subtree id-set misfires)
            in_value = {id(n) for n in ast.walk(val) if isinstance(n, ast.Call)}
            for n in ast.walk(fn.node):
                if not isinstance(n, ast.Call):
                    continue
                dotted = _vc1_callee_dotted(n, cls, fn.self_name)
                if id(n) in in_value:
                    for chain in _vc1_effecting(code, dotted):
                        creation.append(chain)
                    if _vc1_unknown(code, dotted):
                        unknown_c.append(dotted)
                elif abs(n.lineno - line) <= _VC1_OTHER_WINDOW:
                    for chain in _vc1_effecting(code, dotted):
                        other.append(f"{n.lineno}: {chain}")
                    if _vc1_unknown(code, dotted):
                        unknown.append(f"{n.lineno}: {dotted}")
            memo, memo_how = _vc1_memoize(code, fn, val)
            # only a freshly constructed value can be benign when dropped: a
            # literal, name, or computed expression is a lost update, a wipe,
            # or an outcome harm instead (a counter, a list of failed
            # hosts, a ``_running`` flag).
            fresh = isinstance(val, (ast.Call, ast.Subscript))
            harm, wipe_evidence = [], None
            if _vc2_is_lock_ctor(val, stmt):
                harm.append("split-brain-lock")
            if _vc2_is_container_ctor(val) and _vc2_class_mutates(code, cls, attr) and not memo:
                harm.append("overwrite-wipe")
                wipe_evidence = "static-exprs-differ"
            benign = fresh and not escapes and not creation and not other and not unknown and not harm
            out.append({"shape": "consequence", "state": f"{cls}.{attr}", "store": f"{func}:{line}",
                        "escapes": escapes, "escaped_how": esc, "fresh_value": fresh,
                        "creation_effects": sorted(set(creation)),
                        "creation_unknown": sorted(set(unknown_c)),
                        "memoize": memo, "memoize_how": memo_how,
                        "other_effects": sorted(set(other)),
                        "unknown_effects": sorted(set(unknown)),
                        "harm": harm, "wipe_evidence": wipe_evidence,
                        "witness": witness,
                        "benign_pattern": benign})
    return out


def _vc1_reach_checks(code: _Code, locs, steps) -> list:
    """The two reachability checks (uncertain-only). No engine: no checks."""
    if code.eng is None:
        return []
    return _vc1a_checks(code, locs, steps) + _vc1b_checks(code, locs, steps)


def _single_static_root(code: _Code, fa: str, fb: str):
    """The one static root ``fa`` and ``fb`` share, when every in-tree static path to either passes through it
    and it is neither side itself (a side nothing calls is user-reachable: no convergence); else None. Sides in
    test files never converge (confirming test-code races is out of scope). A code object without the call
    graph (a stub carrying facts only) never converges: the check below decides as before."""
    fns = getattr(code, "fns", None)
    if not fa or not fb or not isinstance(fns, dict) or fa not in fns or fb not in fns:
        return None
    eng = getattr(code, "eng", None)
    for q in (fa, fb):
        fn = eng.e.fns.get(q) if eng is not None and getattr(eng, "e", None) is not None else None
        rel = getattr(getattr(fn, "f", None), "rel", "") if fn is not None else ""
        if rel and _is_test_file(rel):
            return None
    ra, rb = _static_roots(code, fa), _static_roots(code, fb)
    shared = ra & rb
    if len(shared) == 1 and ra == shared and rb == shared:
        root = next(iter(shared))
        if root is not None and root != fa and root != fb:
            return root
    return None


def _coroutine_code(code: _Code, q: str, seen: frozenset = frozenset()) -> tuple[bool, str]:
    """(is q coroutine code, how): an ``async def`` (or async generator), an ``__await__`` method, a
    ``@types.coroutine`` generator, or a function the code calls only from coroutine code and no execution context
    enters directly."""
    fn = code.eng.e.fns.get(q) if code.eng is not None else None
    if fn is None:
        return False, f"{q} is not a project function"
    if fn.is_async:
        return True, f"{q} is an async {'generator' if fn.is_gen else 'def'}"
    if fn.node.name == "__await__":
        return True, f"{q} is an __await__ method"
    if fn.is_gen and any(isinstance(d, (ast.Name, ast.Attribute)) and ast.unparse(d).endswith("coroutine")
                         for d in fn.node.decorator_list):
        return True, f"{q} is a generator-based coroutine"
    if q in seen:
        return False, ""
    entry = any(q in c.entries for c in code.facts.contexts)
    callers = _callers(code).get(q, set())
    if entry or not callers:
        return False, ""
    for g in sorted(callers):
        ok, _ = _coroutine_code(code, g, seen | {q})
        if not ok:
            return False, ""
    return True, f"{q} is called only from coroutine code ({', '.join(sorted(callers))})"


_DONE_CB = re.compile(r"^(?P<file>.+):(?P<line>\d+) \(\.add_done_callback\(\) in (?P<fn>[\w.#]+)\)$")
_ASYNCIO_FUT = re.compile(r"\basyncio\.(?:Task|Future)\b")
_ASYNCIO_MAKERS = {"create_task", "ensure_future", "create_future", "run_in_executor", "shield", "gather"}


def _asyncio_future_expr(code: _Code, q: str, recv: ast.expr) -> str | None:
    """How the code shows that ``recv`` (the receiver of an ``add_done_callback`` in q) is an asyncio task or future,
    or None: a parameter annotated ``asyncio.Task``/``asyncio.Future``; a local assigned from ``create_task``,
    ``ensure_future``, ``create_future``, ``run_in_executor``, ``shield`` or ``gather`` (or annotated so); or
    ``self.<name>`` where ``<name>`` is a property of q's class whose return annotation is one."""
    fn = code.eng.e.fns.get(q) if code.eng is not None else None
    if fn is None:
        return None
    node = fn.node
    if isinstance(recv, ast.Name):
        a = node.args
        for arg in a.posonlyargs + a.args + a.kwonlyargs:
            if arg.arg == recv.id and arg.annotation is not None and \
                    _ASYNCIO_FUT.search(ast.unparse(arg.annotation)):
                return f"parameter {recv.id} is annotated {ast.unparse(arg.annotation)}"
        for n in _own_nodes(node):
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == recv.id and \
                    _ASYNCIO_FUT.search(ast.unparse(n.annotation)):
                return f"{recv.id} is annotated {ast.unparse(n.annotation)}"
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Call):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                if any(isinstance(x, ast.Name) and x.id == recv.id for x in targets):
                    f = n.value.func
                    last = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
                    if last in _ASYNCIO_MAKERS:
                        return f"{recv.id} is assigned from {ast.unparse(f)}() (line {n.lineno})"
        return None
    if isinstance(recv, ast.Attribute) and isinstance(recv.value, ast.Name) and recv.value.id == "self":
        cls = q.split("#")[0].rsplit(".", 1)[0]
        prop = code.eng.e.fns.get(f"{cls}.{recv.attr}")
        if prop is not None and getattr(prop.node, "returns", None) is not None and \
                _ASYNCIO_FUT.search(ast.unparse(prop.node.returns)):
            return f"self.{recv.attr} is a property returning {ast.unparse(prop.node.returns)}"
    return None


def _loop_callback(code: _Code, ctx) -> str | None:
    """Does a callback context run on an asyncio event loop? Yes (the reason) when every start of
    it is an ``add_done_callback`` whose receiver the code shows is an asyncio task or future
    (``_asyncio_future_expr``): asyncio schedules a future's done callbacks on its loop (``call_soon``), never on
    another OS thread. Say ``writer.add_done_callback(self.__reset_writer)`` with ``writer:
    Optional["asyncio.Task[None]"]``: without this, the callback could not be declared a step of the loop's tasks, so a
    one-loop confirmation would keep kind ``race``. None otherwise (a ``concurrent.futures`` future's callbacks run on
    the thread that completes it)."""
    if ctx is None or ctx.kind != "callback" or not ctx.evidence:
        return None
    whys = []
    for ev in ctx.evidence:
        m = _DONE_CB.match(ev)
        if m is None:
            return None
        q, line = m.group("fn"), int(m.group("line"))
        fn = code.eng.e.fns.get(q) if code.eng is not None else None
        if fn is None:
            return None
        recv = [n.func.value for n in _own_nodes(fn.node) if isinstance(n, ast.Call) and n.lineno == line
                and isinstance(n.func, ast.Attribute) and n.func.attr == "add_done_callback"]
        how = _asyncio_future_expr(code, q, recv[0]) if len(recv) == 1 else None
        if how is None:
            return None
        whys.append(f"{m.group('file')}:{line} registers it with {ast.unparse(recv[0])}.add_done_callback() in {q}, "
                    f"and {how}")
    return ("a done callback of an asyncio task or future (" + "; ".join(whys) + "): asyncio runs it on the "
            "future's event loop, assumed to be this loop")


# ----------------------------------------------------------------------------- project event loops
#
# A ``@loop`` tag may name
# a PROJECT event loop: a class the facts detect by structure (``ConcurrencyFacts.project_loops``: a drained hand-off
# slot under a while loop, ``index/concurrency.py`` "Project event loops"). Its callbacks run whole, one at a time,
# on the loop's thread. So a pause BETWEEN whole callbacks is an ordering, and a pause INSIDE a synchronous callback
# cannot happen on the loop. But project-loop reasoning never refutes: the loop-only premise (no thread
# calls the callbacks or the hand-off methods) is not proven, so such a pause is ``uncertain`` with a dependency on
# the loop's question, never refuted and never "unreachable".

PROJECT_LOOP_MODEL = "project-loop"
PROJECT_LOOP_KIND_REASON = "callbacks of one project event loop run whole, one at a time, on the loop's thread"


def _is_project_loop_name(name: str) -> bool:
    """A tag name that can only mean a project loop: a dotted class path, or ``loop:<path>``. A bare name is an
    asyncio loop (the original grammar, unchanged)."""
    return name.startswith("loop:") or "." in name


def _project_loop_of(code: _Code, name: str) -> tuple[str | None, dict | None, str]:
    """(``loop:<class>``, its ``project_loops`` record, how the name resolved) for a project-loop tag name, or
    (None, None, why not). The name is the loop class's dotted path (``kombu.asynchronous.hub.Hub``), optionally
    prefixed ``loop:``; a project base class of exactly one detected loop class also names it
    (``tornado.ioloop.IOLoop`` for ``tornado.ioloop.PollIOLoop``), and the result says so."""
    facts = code.facts
    loops = {k: v for k, v in (getattr(facts, "project_loops", None) or {}).items()
             if k.startswith("loop:") and isinstance(v, dict)}
    cls = name[len("loop:"):] if name.startswith("loop:") else name
    detected = ", ".join(sorted(k[len("loop:"):] for k in loops)) or "none"
    if f"loop:{cls}" in loops:
        return f"loop:{cls}", loops[f"loop:{cls}"], f"{cls} is a project event loop the facts detect by structure"
    # Loops one driver loop drains are one loop, named by the driver's class; a member loop's id is an alias
    for k, v in sorted(loops.items()):
        if f"loop:{cls}" in (v.get("aliases") or ()):
            return k, v, (f"{cls} is a project event loop the facts detect by structure; the while loop of "
                          f"{', '.join(v.get('merged', {}).get('drivers') or [k[len('loop:'):]])} drains it with "
                          f"{', '.join(a[len('loop:'):] for a in v['aliases'] if a != f'loop:{cls}')}, so they are "
                          f"one loop, {k[len('loop:'):]} ({cls} is its alias)")
    e = code.eng.e if code.eng is not None else None
    classes = getattr(e, "classes", {}) if e is not None else {}
    if cls in classes:
        drv = sorted(k for k, v in loops.items() if v.get("aliases") and v.get("class") in classes
                     and v.get("class") in e.mro(cls))
        if len(drv) == 1:                      # a subclass of a merged loop's driver class (``Select``)
            return drv[0], loops[drv[0]], (f"{cls} is a subclass of {drv[0][len('loop:'):]}, whose while loop drives "
                                           f"the project event loop {drv[0][len('loop:'):]}")

        def named(k):
            return [k[len("loop:"):]] + [a[len("loop:"):] for a in (loops[k].get("aliases") or ())]
        subs = sorted(k for k in loops if any(cls in e.mro(x) for x in named(k) if x in classes))
        if len(subs) == 1:
            return subs[0], loops[subs[0]], (f"{cls} is a base class of {subs[0][len('loop:'):]}, the one project "
                                              "event loop the facts detect among its subclasses")
        if len(subs) > 1:
            return None, None, (f"{cls} is a base class of several detected project event loops "
                                f"({', '.join(s[len('loop:'):] for s in subs)}): name one of them")
        return None, None, (f"{cls} is a project class, but the facts do not detect it as a project event loop (no "
                            f"drained hand-off slot of it, or of a subclass, under a while loop); detected project "
                            f"loops: {detected}")
    return None, None, (f"{cls} is not a class of the code under test, so it names no project event loop; detected "
                        f"project loops: {detected}")


def _project_callback_fns(code: _Code, info: dict) -> dict[str, str]:
    """Function -> why it runs as a callback of the project loop: the callables handed to its slots
    (``callbacks``), and project functions every caller of which is one of these (transitively). Code also called
    from elsewhere is not in it."""
    cbs = set(info.get("callbacks") or ())
    out = {q: "a callable handed to the loop (" + ", ".join(
        f"{h['api']} in {h['function']}:{h['line']}" for h in info.get("handoffs") or () if q in h.get("targets", ())
        ) + ")" if any(q in h.get("targets", ()) for h in info.get("handoffs") or ()) else
        "a callable handed to the loop" for q in cbs}
    rev = _callers(code)
    changed = True
    while changed:
        changed = False
        for q in code.fns:
            if q in out:
                continue
            callers = rev.get(q, set())
            if callers and all(c in out for c in callers) and not any(q in c.entries for c in code.facts.contexts
                                                                        if c.kind != "caller" or not c.loop_thread):
                out[q] = f"called only from the loop's callbacks ({', '.join(sorted(callers))})"
                changed = True
    return out


def _common_sync_caller(code: _Code, f1: str, f2: str) -> tuple[str, int, int] | None:
    """(g, line of its call into f1, line of its call into f2) for a synchronous project function g that calls f1 and
    then, at a later line, f2 (directly, or through a callee called there; ``_call_from_line``), or None. Between
    those two calls g suspends nowhere (it is no coroutine code and no generator), so a task or callback running g
    cannot be switched out there (say ``SSLIOStream.connect`` calls ``IOStream.connect`` and then
    ``wait_for_handshake``: the kind must not say "separate calls" or "an await between the two calls")."""
    fns = code.eng.e.fns if code.eng is not None else {}
    rev = _callers(code)

    def ancestors(f: str) -> set[str]:
        seen, work = set(), [f]
        while work:
            x = work.pop()
            for c in rev.get(x, ()):
                if c not in seen:
                    seen.add(c)
                    work.append(c)
        return seen
    for g in sorted(ancestors(f1) & ancestors(f2)):
        fn = fns.get(g)
        if fn is None or fn.is_async or fn.is_gen or g in (f1, f2) or _coroutine_code(code, g)[0]:
            continue
        lines = sorted({c["line"] for c in code.fns[g].get("calls", []) if not str(c.get("status", "")).startswith("arg:")})
        one = [ln for ln in lines if _call_from_line(code, g, ln, f1)]
        two = [ln for ln in lines if _call_from_line(code, g, ln, f2)]
        if one and two and min(one) < max(two):
            return g, min(one), max(two)
    return None


_THREADLIKE = ("thread", "greenlet")


def _threadlike(ctx) -> bool:
    """A context that is another OS thread (or greenlet) than a project loop's: a thread, a pool, a greenlet."""
    return ctx is not None and (ctx.kind in _THREADLIKE or ctx.handoff == "pool")


def _loop_answer_tail(short: str, cid: str, info: dict) -> tuple[list[str], list[str]]:
    """(assumptions, depends) for a project loop answered neither yes nor no: unanswered keeps an open
    dependency; answered unknown assumes (a pause inside a callback is not refuted) with the question closed."""
    if (info.get("answer") or {}).get("only_loop_thread") == "unknown":
        return ([f"project event loop {short}: assumed (person unsure, loop:{short}): a pause inside a callback "
                 "is not refuted"], [])
    return ([], [f"{info.get('question') or f'Are the callbacks of {short} called only from the loop thread?'} "
                 f"(project event loop {short}: until it is answered, a pause inside a callback is not "
                 "refuted)"])


def _sharing_dep_assumption(facts, answers: dict | None, qid: str, text: str) -> str:
    """The assumption a sharing `depends` becomes: unsure-aware — an answered-unknown owner says assumed,
    never unanswered."""
    owner = next((q.about for q in getattr(facts, "questions", []) or [] if q.id == qid), None)
    rec = (answers or {}).get(owner) if owner else None
    if isinstance(rec, dict) and rec.get("shared") == "unknown":
        first = (rec.get("derived_from") or [None])[0]
        return f"assumed yes (person unsure{f' via {first}' if first else ''}): {text}"
    return f"unanswered sharing question {qid}, assumed yes: {text}"


def _project_loop_check(code: _Code, name: str, cid: str, info: dict, how: str, ts: list[str], steps: list,
                        locs: dict, ok: set, final_pcs: dict, deployment=None
                        ) -> tuple[list[Check], bool, list[str], list[str]]:
    """Check one ``@loop <project loop>`` declaration against the code. A declared step is
    accepted when it is a callable handed to that loop (its slots, ``project_loops[cid]["callbacks"]``), code only
    such callables call, code the loop's own thread runs (``loop:<class>``), or synchronous code the application's
    callbacks may call (the caller context: ``depends_on`` then lists ``library_usage``, as for asyncio). A step that
    runs only on another OS thread (a thread, pool or greenlet context, or another project loop's thread) is a
    ``mismatch``; a step no context reaches, or reached only from contexts neither kind (an asyncio task), is
    ``uncertain``. Returns (checks, accepted, assumptions, depends_on)."""
    facts = code.facts
    cbs = _project_callback_fns(code, info)
    short = cid[len("loop:"):]
    bad: list[Check] = []
    via: dict[str, str] = {}
    also: dict[str, set[str]] = {}
    caller_used = False
    for t in ts:
        places = [(st.step, locs[st.step]) for st in steps if st.thread == t and st.step in ok]
        lab = final_pcs.get(t, "").lower()
        if lab in ok and lab in locs and all(s != lab for s, _ in places):
            places.append((lab, locs[lab]))
        for step, loc in places:
            f = loc.func
            ctxs = {c: facts.context(c) for c in facts.contexts_reaching(f)}
            mine = {c for c, x in ctxs.items() if c == cid or c in (info.get("aliases") or ())}
            user = {c for c, x in ctxs.items() if x is not None and x.kind == "caller" and not x.loop_thread}
            threads = {c for c, x in ctxs.items() if c not in mine and (_threadlike(x) or (x is not None and
                                                                                          x.loop_thread))}
            rest = set(ctxs) - mine - user - threads
            if f in cbs:
                via[f] = cbs[f]
            elif mine:
                via[f] = f"run by the loop's own thread ({cid})"
            elif user:
                via[f] = f"synchronous code the application's callbacks may call (reached from {', '.join(sorted(user))})"
                caller_used = True
            elif not ctxs:
                bad.append(Check("loop", "uncertain", f"thread {t} is declared a callback of project event loop {short} "
                                 f"(@loop {name}), but its step {step} ({loc.file}:{loc.line}) is in {f}, which is not "
                                 "a callable handed to the loop and which no execution context in the static facts "
                                 "reaches: whether it runs on the loop is not shown",
                                 {"loop": name, "project_loop": cid, "thread": t, "step": step}))
                continue
            elif threads and not rest:
                bad.append(Check("loop", "mismatch", f"thread {t} is declared a callback of project event loop {short} "
                                 f"(@loop {name}), but its step {step} ({loc.file}:{loc.line}) is in {f}, which is not "
                                 f"a callable handed to the loop and runs only on {', '.join(sorted(threads))}: "
                                 "another OS thread, not the loop's", {"loop": name, "project_loop": cid,
                                                                       "thread": t, "step": step,
                                                                       "contexts": sorted(threads)}))
                continue
            else:
                bad.append(Check("loop", "uncertain", f"thread {t} is declared a callback of project event loop {short} "
                                 f"(@loop {name}), but its step {step} ({loc.file}:{loc.line}) is in {f}, which is not "
                                 f"a callable handed to the loop and is reached only from {', '.join(sorted(ctxs))}: "
                                 "whether that runs on the loop's thread is not shown",
                                 {"loop": name, "project_loop": cid, "thread": t, "step": step}))
                continue
            if threads:
                also.setdefault(f, set()).update(threads)
    if bad:
        return bad, False, [], []
    text = (f"threads {', '.join(ts)} are assumed to run as callbacks of one project event loop (@loop {name}; "
            f"{how}), each callback whole, one at a time, on the loop's thread; the code shows "
            + "; ".join(f"{f} is {w}" for f, w in sorted(via.items())))
    if also:
        text += ("; " + "; ".join(f"{f} is also reached from {', '.join(sorted(c))}, which is not this loop's thread "
                                  "(the thread rules stay for pauses involving it)" for f, c in sorted(also.items())))
    assumptions = [text]
    ans = info.get("answer") or {}
    if ans.get("only_loop_thread") is True:
        depends = []
        assumptions.append(f"project event loop {short}: its callbacks and hand-offs are called only from the loop's "
                           f"thread ({ans.get('by')}, loop:{short})")
    elif ans.get("only_loop_thread") is False:
        return [Check("loop", "uncertain", f"@loop {name}: the person answered that {short}'s callbacks or hand-offs "
                      f"are called from other threads too ({ans.get('by')}): the thread rules apply",
                      {"loop": name, "project_loop": cid})], False, [], []
    else:
        add_a, depends = _loop_answer_tail(short, cid, info)
        assumptions.extend(add_a)
    if caller_used:
        usage = deployment.get("library_usage") if deployment is not None and \
            "library_usage" in getattr(deployment, "values", {}) else ""
        from .deploy.model import usage_kind
        kind = usage_kind(usage)
        if kind in ("loop", "both"):
            assumptions.append(f"@loop {name}: the library's usage, as answered ({usage!r}), is taken to include calls "
                               f"from callbacks of one {short} loop sharing one object")
        elif kind in ("none", "threads"):
            return [Check("loop", "uncertain", f"@loop {name}: the library's usage, as answered ({usage!r}), does not "
                          f"include calls from callbacks of one {short} loop sharing one object, so the declaration "
                          f"does not match how applications use it", {"loop": name, "project_loop": cid,
                                                                      "usage": usage})], False, [], []
        else:
            depends.append(f"library_usage: whether applications make these calls from callbacks of one {short} loop, "
                           f"sharing one object (@loop {name}) (answer_question usage:<object>)"
                           + (f"; the answer {usage!r} does not say" if usage else ""))
    return [Check("loop", "pass", text, {"loop": name, "project_loop": cid, "threads": ts})], True, assumptions, depends


def _loop_check(code: _Code, decl: dict[str, str], steps: list, locs: dict, ok: set, final_pcs: dict,
                deployment=None, projects: dict | None = None
                ) -> tuple[list[Check], dict[str, str], list[str], list[str]]:
    """Check each @loop declaration against the code: every step of a declared task must be coroutine
    code (``_coroutine_code``) or code the user's coroutines may call (a function the caller context reaches), and
    no step may run only on a context the facts know is another OS thread (a ``threading.Thread`` target, an
    executor). Returns (checks, the accepted thread -> loop, assumptions, depends_on). A project-loop name (a
    dotted class path) is checked by ``_project_loop_check``; an accepted one is recorded in ``projects``
    (name -> (``loop:<class>``, its ``project_loops`` record)); one that names no detected loop is uncertain."""
    facts = code.facts
    checks: list[Check] = []
    accepted: dict[str, str] = {}
    assumptions: list[str] = []
    depends: list[str] = []
    for name in sorted(set(decl.values())):
        ts = sorted(t for t, n in decl.items() if n == name)
        if _is_project_loop_name(name):
            cid, info, how = _project_loop_of(code, name)
            if cid is None:
                checks.append(Check("loop", "uncertain", f"threads {', '.join(ts)} are declared on @loop {name}, "
                                    f"which names no project event loop the code shows: {how}",
                                    {"loop": name, "threads": ts}))
                continue
            pc_, ok_, pa, pd = _project_loop_check(code, name, cid, info, how, ts, steps, locs, ok, final_pcs,
                                                   deployment)
            checks += pc_
            if ok_:
                for t in ts:
                    accepted[t] = name
                assumptions += pa
                depends += pd
                if projects is not None:
                    projects[name] = (cid, info)
            continue
        bad: list[Check] = []
        sync_fs: dict[str, set[str]] = {}       # sync step function -> the user contexts that reach it
        also: dict[str, set[str]] = {}          # sync step function -> other OS-thread contexts that also reach it
        coro: list[str] = []
        caller_used = False
        os_of: dict[str, set[str]] = {}         # task -> the non-caller contexts reaching its coroutine steps
        cb_why: dict[str, str] = {}             # callback context -> why it runs on the loop (``_loop_callback``)
        for t in ts:
            places = [(st.step, locs[st.step]) for st in steps if st.thread == t and st.step in ok]
            lab = final_pcs.get(t, "").lower()
            if lab in ok and lab in locs and all(s != lab for s, _ in places):
                places.append((lab, locs[lab]))
            for step, loc in places:
                f = loc.func
                is_co, how = _coroutine_code(code, f)
                ctxs = {c: facts.context(c) for c in facts.contexts_reaching(f)}
                user = {c for c, x in ctxs.items() if x is not None and x.kind == "caller" and not x.loop_thread}
                loopish = {c for c, x in ctxs.items() if x is not None and x.model == "asyncio"}
                for c, x in ctxs.items():
                    if c not in user and c not in loopish:
                        cb = _loop_callback(code, x)
                        if cb is not None:
                            loopish.add(c)
                            cb_why[c] = cb
                other = set(ctxs) - user - loopish
                if user:
                    caller_used = True
                if is_co:
                    coro.append(how)
                    if other and not user and not loopish:
                        os_of.setdefault(t, set()).update(other)
                    continue
                if not ctxs:
                    bad.append(Check("loop", "uncertain", f"thread {t} is declared a task of event loop {name} "
                                     f"(@loop), but its step {step} ({loc.file}:{loc.line}) is in {f}, which is not "
                                     "coroutine code and which no execution context in the static facts reaches: "
                                     "whether it runs on the loop is not shown", {"loop": name, "thread": t,
                                                                                  "step": step}))
                    continue
                if not user and not loopish:
                    bad.append(Check("loop", "mismatch", f"thread {t} is declared a task of event loop {name} (@loop), "
                                     f"but its step {step} ({loc.file}:{loc.line}) is in {f}, which is not coroutine "
                                     f"code and runs only on {', '.join(sorted(other))}: another OS thread, not a task "
                                     "of the loop", {"loop": name, "thread": t, "step": step,
                                                     "contexts": sorted(other)}))
                    continue
                sync_fs.setdefault(f, set()).update(user | loopish)
                if other:
                    also.setdefault(f, set()).update(other)
        # tasks whose coroutine steps only other OS-thread contexts drive, on disjoint contexts: two loops
        seen_os = [(t, cs) for t, cs in sorted(os_of.items()) if cs]
        for i, (t1, c1) in enumerate(seen_os):
            for t2, c2 in seen_os[i + 1:]:
                if not (c1 & c2):
                    bad.append(Check("loop", "mismatch", f"threads {t1} and {t2} are declared tasks of event loop "
                                     f"{name} (@loop), but thread {t1}'s coroutine code runs only on "
                                     f"{', '.join(sorted(c1))} and thread {t2}'s only on {', '.join(sorted(c2))}: "
                                     "two OS threads, so not one loop", {"loop": name, "threads": [t1, t2]}))
        if bad:
            checks += bad
            continue
        for t in ts:
            accepted[t] = name
        how = "each step is coroutine code"
        if sync_fs:
            how = (f"each step is coroutine code or synchronous code a coroutine may call"
                   f"{' or the loop runs as a callback' if cb_why else ''} "
                   f"({', '.join(sorted(sync_fs))}, reached from {', '.join(sorted(set().union(*sync_fs.values())))})")
        text = (f"threads {', '.join(ts)} are assumed to run as tasks on one event loop (@loop {name}); the code shows "
                f"{how}")
        if also:
            text += ("; " + "; ".join(f"{f} is also reached from {', '.join(sorted(c))}, which is not this loop's "
                                      "thread" for f, c in sorted(also.items())))
        used_cb = sorted(c for c in cb_why if any(c in cs for cs in sync_fs.values()))
        if used_cb:
            text += "; " + "; ".join(f"{c} is {cb_why[c]}" for c in used_cb)
        assumptions.append(text)
        checks.append(Check("loop", "pass", text, {"loop": name, "threads": ts}))
        if caller_used:
            usage = deployment.get("library_usage") if deployment is not None and \
                "library_usage" in getattr(deployment, "values", {}) else ""
            from .deploy.model import usage_kind
            kind = usage_kind(usage)
            if kind in ("loop", "both"):
                assumptions.append(f"@loop {name}: the library's usage, as answered ({usage!r}), is taken to include "
                                   f"calls from tasks of one event loop sharing one object")
            elif kind in ("none", "threads"):
                checks.append(Check("loop", "uncertain", f"@loop {name}: the library's usage, as answered "
                                    f"({usage!r}), does not include calls from several tasks of one event loop "
                                    f"sharing one object", {"loop": name, "usage": usage}))
            else:
                depends.append(f"library_usage: whether applications make these calls from several tasks of one "
                               f"event loop, sharing one object (@loop {name}) (ask_deployment_question)")
    return checks, accepted, assumptions, depends


def _suspends_on(code: _Code, q: str, line: int) -> str | None:
    """The suspension point on ``line`` of q, when q is coroutine code: an await, ``async with``, ``async for``, or a
    yield of an ``__await__`` / generator-based coroutine. None otherwise."""
    fn = code.eng.e.fns.get(q) if code.eng is not None else None
    if fn is None:
        return None
    is_co, _ = _coroutine_code(code, q)
    if not (fn.is_async or fn.node.name == "__await__" or (is_co and fn.is_gen)):
        return None
    for n in _own_nodes(fn.node):
        if getattr(n, "lineno", None) != line:
            continue
        if isinstance(n, ast.Await):
            return f"await {ast.unparse(n.value)}"
        if isinstance(n, ast.AsyncWith):
            return "async with " + ", ".join(ast.unparse(i.context_expr) for i in n.items)
        if isinstance(n, ast.AsyncFor):
            return f"async for over {ast.unparse(n.iter)}"
        if isinstance(n, (ast.Yield, ast.YieldFrom)) and not fn.is_async:
            return ast.unparse(n)
    return None


def _thread_blocking_on(code: _Code, q: str, line: int, depth: int = 0) -> str | None:
    """The text of a call on ``line`` of q that blocks the OS thread itself: a blocking call the
    facts list that is not awaited (a thread lock's ``with``/``acquire``, ``Event.wait``, ``Queue.get``, ``join``,
    ``time.sleep`` ...), or a project call there whose callee makes one. An awaited call (``await ev.wait()`` on
    an asyncio object) suspends the task, not the thread: None."""
    fn = code.eng.e.fns.get(q) if code.eng is not None else None
    if fn is None or depth > 6:
        return None
    awaited = {id(n.value) for n in _own_nodes(fn.node) if isinstance(n, ast.Await)}
    calls_on = {}
    for n in _own_nodes(fn.node):
        if isinstance(n, ast.Call):
            calls_on.setdefault(n.lineno, []).append(n)
    for lo, text, hi in code.blocking_calls(q):
        if not (lo <= line <= hi):
            continue
        if text.startswith("with "):
            return text                          # a synchronous ``with`` on a lock (``async with`` is not listed)
        mine = [c for c in calls_on.get(lo, []) if text.startswith(ast.unparse(c.func))]
        if mine and all(id(c) in awaited for c in mine):
            continue
        return text
    for c in code.fns.get(q, {}).get("calls", []):
        if str(c.get("status", "")).startswith("arg:"):
            continue
        spans = [n for n in calls_on.get(c["line"], [])]
        hi = max([n.end_lineno or n.lineno for n in spans], default=c["line"])
        if not (c["line"] <= line <= hi):
            continue
        for t in c["targets"]:
            if t in code.fns and t != q:
                for lo, text, _ in code.blocking_calls(t):
                    inner = _thread_blocking_on(code, t, lo, depth + 1)
                    if inner:
                        return f"{c.get('text') or t}() (blocks in {inner})"
    return None


def _touches(mod, action: str) -> set[str]:
    """The variables an action reads or writes, UNCHANGED excluded (its own definition only)."""
    d = mod.definitions.get(action)
    if d is None:
        return set(mod.variables)
    return identifiers(re.sub(r"UNCHANGED\s*(<<.*?>>|\w+)", " ", d.body or "", flags=re.S)) & set(mod.variables)


def _is_threadlocal(code: _Code, state: str) -> bool:
    """Does the state item hold a ``threading.local()`` written through its attributes?"""
    e = code.eng.e if code.eng is not None else None
    return bool(e is not None and getattr(e, "_tl_cache", {}).get(state))


_WAIT_METHODS = ("wait", "wait_for")
_COND_NAME = re.compile(r"cond|(^|_)cv$", re.I)


def _is_condition(code: _Code, recv, fn) -> bool:
    """Is ``recv`` a condition variable: a ``threading.Condition`` (by type), a project class that defines ``wait``
    and ``notify``/``notify_all`` (a project's own ``synchronize.Condition``), or an untyped receiver the facts key as
    a lock whose name says condition (``queue_cv``, ``self._cond``)?"""
    e = code.eng.e
    ts = e.types(recv, fn)
    if "ext:Condition" in ts:
        return True
    proj = [t for t in ts if t in e.classes]
    if proj:
        return all(e.lookup(t, "wait") and (e.lookup(t, "notify") or e.lookup(t, "notify_all")) for t in proj)
    return not ts and bool(e.lock_ids(recv, fn)) and bool(_COND_NAME.search(_last_attr(recv) or ""))


def _last_attr(x) -> str:
    return x.attr if isinstance(x, ast.Attribute) else x.id if isinstance(x, ast.Name) else ""


def _cond_lock_ids(code: _Code, recv, fn) -> set[str]:
    """The locks a wait on condition ``recv`` releases: the condition's own key (``with self._cond``) and the lock
    it was built on (``self.queue_cv = threading.Condition(self.lock)``: ``...lock``), from every binding of the
    attribute or local the facts see."""
    e = code.eng.e
    out = {x for x in e.lock_ids(recv, fn) if not x.startswith("?")}
    srcs: list[tuple] = []
    if isinstance(recv, ast.Name):
        b = e.binder(fn, recv.id)
        if b is not None:
            srcs = [(v, b) for v in b.assigns.get(recv.id, [])]
    elif isinstance(recv, ast.Attribute):
        keys = set(e.state_keys(recv, fn)[0])
        if keys:
            for g in e.fns.values():
                for t, v, _ in g.attr_assigns:
                    if v is not None and t.attr == recv.attr and set(e.state_keys(t, g)[0]) & keys:
                        srcs.append((v, g))
    for v, g in srcs:
        if isinstance(v, ast.Call) and "Condition" in (_last_attr(v.func) or ""):
            arg = v.args[0] if v.args else next((k.value for k in v.keywords if k.arg == "lock"), None)
            if arg is not None:
                out |= {x for x in e.lock_ids(arg, g) if not x.startswith("?")}
    return out


def _cond_waits(code: _Code, q: str) -> list[tuple[int, frozenset, str]]:
    """(line, locks released, text) per wait on a condition variable in q's own body. A
    ``Condition.wait`` releases the condition's lock while it blocks and re-acquires it before it returns, so a
    thread paused in it does not hold the lock (stdlib ``threading.Condition``; a project's own ``Condition``, whose
    ``wait`` releases the lock, then ``_woken_count``, and only then re-acquires)."""
    cache = code.__dict__.setdefault("_cwaits", {})
    if q in cache:
        return cache[q]
    out = []
    fn = code.eng.e.fns.get(q) if code.eng is not None else None
    if fn is not None:
        for n in _own_nodes(fn.node):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _WAIT_METHODS \
                    and _is_condition(code, n.func.value, fn):
                ids = _cond_lock_ids(code, n.func.value, fn)
                if ids:
                    out.append((n.lineno, frozenset(ids), ast.unparse(n.func)))
    out.sort(key=lambda x: (x[0], x[2]))
    cache[q] = out
    return out


def _on_every_path(code: _Code, q: str, lo: int, line: int, hi: int) -> bool:
    """Does every path from line ``lo`` to line ``hi`` of q run the simple statement on ``line``? Straight-line code
    only: the three are in one statement list, ``lo``'s statement is simple, and nothing between ``lo``'s statement
    and ``line``'s leaves the list (return, raise, break, continue)."""
    fn = code.eng.e.fns.get(q) if code.eng is not None else None
    if fn is None or not lo < line < hi:
        return False
    leave = (ast.Return, ast.Raise, ast.Break, ast.Continue)
    for n in [fn.node] + list(_own_nodes(fn.node)):
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(n, field, None)
            if not isinstance(stmts, list) or not stmts or not isinstance(stmts[0], ast.stmt):
                continue
            idx = {k: i for i, st in enumerate(stmts) for k in ("lo", "w", "hi")
                   if st.lineno <= {"lo": lo, "w": line, "hi": hi}[k] <= (st.end_lineno or st.lineno)}
            if set(idx) != {"lo", "w", "hi"} or not idx["lo"] < idx["w"] < idx["hi"]:
                continue
            a, w = stmts[idx["lo"]], stmts[idx["w"]]
            if isinstance(a, (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.AsyncFor, ast.AsyncWith)) \
                    or w.lineno != line or isinstance(w, (ast.If, ast.For, ast.While, ast.Try)):
                return False
            return not any(isinstance(x, leave) for st in stmts[idx["lo"]:idx["w"]] for x in ast.walk(st))
    return False


def _wait_impl_locks(code: _Code, fq: str) -> dict[str, str]:
    """When ``fq`` is a project condition's ``wait`` (it is the target of a condition wait call), the locks those
    calls release, with where: they are not held throughout ``fq`` (it releases them while it blocks)."""
    cache = code.__dict__.setdefault("_wimpl", {})
    if fq in cache:
        return cache[fq]
    out: dict[str, str] = {}
    fn = code.eng.e.fns.get(fq) if code.eng is not None else None
    if fn is not None and fn.node.name in _WAIT_METHODS and fn.cls:
        for g in sorted(code.fns):
            for ln, ids, text in _cond_waits(code, g):
                if any(fq in t for _, t, _ in code.calls(g, ln, ln + 1)):
                    for k in ids:
                        out.setdefault(k, f"is released by {text}() at {g}:{ln} while it blocks (a condition wait)")
    cache[fq] = out
    return out


def _escaped_names(code: _Code) -> set[str]:
    """Names of functions the code takes as a value somewhere (``flush = self._flush_some``, a callback passed in
    ``Thread(target=self._run)``): an attribute or name that is loaded but not called there."""
    if getattr(code, "_escaped", None) is not None:
        return code._escaped
    called: set[int] = set()
    names: set[str] = set()
    e = code.eng.e
    trees = [fn.node for fn in e.fns.values()] + [f.tree for f in e.files.values() if getattr(f, "tree", None)]
    for t in trees:
        for n in ast.walk(t):
            if isinstance(n, ast.Call):
                called.add(id(n.func))
        for n in ast.walk(t):
            if id(n) in called:
                continue
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                names.add(n.attr)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                names.add(n.id)
    code._escaped = names
    return names


def _arity_fits(fn, c: ast.Call) -> bool:
    """Can call ``c`` call function ``fn`` (a method through a bound reference) by its arguments?"""
    a = fn.node.args
    if any(isinstance(x, ast.Starred) for x in c.args) or any(k.arg is None for k in c.keywords):
        return True
    pos = list(fn.positional)
    if fn.kind in ("method", "property", "setter", "classmethod") and pos:
        pos = pos[1:]
    if len(c.args) > len(pos) and a.vararg is None:
        return False
    names = set(pos[len(c.args):]) | {x.arg for x in a.kwonlyargs}
    if any(k.arg not in names for k in c.keywords) and a.kwarg is None:
        return False
    required = pos[:max(0, len(pos) - len(a.defaults))]
    given = set(pos[:len(c.args)]) | {k.arg for k in c.keywords}
    kw_req = {x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None}
    return set(required) <= given and kw_req <= given


def _call_nodes(fn) -> dict[tuple, ast.Call]:
    return {(n.lineno, n.col_offset, n.end_lineno, n.end_col_offset): n
            for n in _own_nodes(fn.node) if isinstance(n, ast.Call)}


def _flow_refs(code: _Code, x, fn, depth: int = 0) -> tuple[set[str], bool]:
    """The project functions a callable value may be, followed through locals and parameters (``flush =
    self._flush_some`` or ``self._flush_some_if_lockable`` or None in ``handle_write``, passed to
    ``_flush_exception(flush)`` as its parameter): (functions, complete?). Complete only when every binding and
    every resolved call site's argument names functions (or None); a parameter of a function with no resolved
    caller, or any other value, is not complete."""
    from .index.concurrency import _param_arg
    e = code.eng.e
    if x is None or (isinstance(x, ast.Constant) and x.value is None):
        return set(), True
    if depth > 4:
        return set(), False
    if isinstance(x, ast.Name) and e.binder(fn, x.id) is fn:
        name = x.id
        if name in fn.params:
            out, ok, seen = set(), True, False
            callers = getattr(code, "_proj_callers", None)
            if callers is None:
                callers = {}
                for g in sorted(e.fns):
                    for targets, line, held, status, text, span in e.fns[g].calls:
                        if status == "proj":
                            for t in targets:
                                callers.setdefault(t, []).append((g, span))
                code._proj_callers = callers
            nodes_of: dict[str, dict] = code.__dict__.setdefault("_call_nodes", {})
            for g, span in callers.get(fn.q, ()):
                gf = e.fns[g]
                if g not in nodes_of:
                    nodes_of[g] = _call_nodes(gf)
                c = nodes_of[g].get(span)
                if c is None:
                    return set(), False
                seen = True
                arg = _param_arg(e, c, fn.q, name, isinstance(c.func, ast.Attribute), gf)
                if arg is None:                        # not passed: its default, if it has one
                    dv = _default_of(fn, name)
                    r, k = _flow_refs(code, dv, fn, depth + 1) if dv is not None else (set(), False)
                else:
                    r, k = _flow_refs(code, arg, gf, depth + 1)
                out |= r
                ok = ok and k
            return out, ok and seen
        if name in fn.other_binds or name in fn.for_iters or not fn.assigns.get(name):
            return set(), False
        out, ok = set(), True
        for v in fn.assigns[name]:
            r, k = _flow_refs(code, v, fn, depth + 1)
            out |= r
            ok = ok and k
        return out, ok
    if isinstance(x, (ast.Name, ast.Attribute)):
        r = set(e.func_refs(x, fn))
        return r, bool(r)
    return set(), False


def _default_of(fn, name: str):
    a = fn.node.args
    pos = a.posonlyargs + a.args
    for p, d in zip(pos[len(pos) - len(a.defaults):], a.defaults):
        if p.arg == name:
            return d
    for p, d in zip(a.kwonlyargs, a.kw_defaults):
        if p.arg == name:
            return d
    return None


def _indirect_sites(code: _Code) -> list[tuple[str, int, frozenset, set[str], str, bool]]:
    """The calls the facts leave unresolved (``flush(do_close=...)`` through a parameter holding a
    bound method), each with the project functions it may call: (function, line, locks held there, targets, text,
    exact?). Exact when the callee is a local or parameter whose every value is a known function (``_flow_refs``).
    Otherwise plausible targets: by method name for ``x.m(...)``; for a call through a variable, parameter or other
    expression, any function the code takes as a value; filtered by arity."""
    if getattr(code, "_indirect", None) is not None:
        return code._indirect
    e = code.eng.e
    esc = _escaped_names(code)
    by_name: dict[str, list[str]] = {}
    for q, fn in e.fns.items():
        by_name.setdefault(fn.node.name, []).append(q)
    exact_sites, guessed = [], []
    for g in sorted(e.fns):
        fn = e.fns[g]
        nodes = None
        # a line the facts also resolve another way (a ``dispatch:`` edge through a dict of callables) is not open
        resolved_lines = {line for targets, line, *_ in fn.calls if targets}
        for targets, line, held, status, text, span in fn.calls:
            if status != "unresolved" or targets or line in resolved_lines:
                continue
            nodes = nodes if nodes is not None else _call_nodes(fn)
            c = nodes.get(span)
            if c is None:
                continue
            f = c.func
            if isinstance(f, ast.Name) and e.binder(fn, f.id) is fn:
                refs, complete = _flow_refs(code, f, fn)
                refs = {q for q in refs if q in e.fns}
                if complete:
                    if refs:
                        exact_sites.append((g, line, frozenset(held), refs, text, True))
                    continue
            cands: set[str] = set()
            if isinstance(f, ast.Attribute):
                cands |= set(by_name.get(f.attr, ()))
                if not cands:
                    cands = {q for nm in esc for q in by_name.get(nm, ())}
            elif isinstance(f, ast.Name):
                if e.binder(fn, f.id) is not None:
                    cands = {q for nm in esc for q in by_name.get(nm, ())}
                else:
                    cands = set(by_name.get(f.id, ()))
            else:
                cands = {q for nm in esc for q in by_name.get(nm, ())}
            cands = {q for q in cands if q in e.fns and e.fns[q].node.name != "<lambda>" and _arity_fits(e.fns[q], c)}
            if cands:
                # a call through a local or parameter first: the likeliest indirect caller, cited first
                guessed.append((0 if isinstance(f, ast.Name) else 1, g, line, frozenset(held), cands, text))
    guessed.sort(key=lambda x: (x[0], x[1], x[2], x[5]))
    code._indirect = exact_sites + [(g, line, held, cands, text, False) for _, g, line, held, cands, text in guessed]
    return code._indirect


def _ancestors(code: _Code, fq: str) -> set[str]:
    """``fq`` and every function that reaches it through calls the facts resolve."""
    rev = getattr(code, "_rev", None)
    if rev is None:
        rev = {}
        for g, d in code.fns.items():
            for c in d.get("calls", []):
                for t in c["targets"]:
                    rev.setdefault(t, set()).add(g)
        code._rev = rev
    seen, work = {fq}, [fq]
    while work:
        for g in rev.get(work.pop(), ()):
            if g not in seen:
                seen.add(g)
                work.append(g)
    return seen


def _path_locks(code: _Code, h: str) -> dict[str, frozenset]:
    """Per function reached from ``h`` through calls the facts resolve, the locks held on entry to it on every such
    path, counting from ``h`` with none held (``h`` itself: none)."""
    cache = code.__dict__.setdefault("_plocks", {})
    if h in cache:
        return cache[h]
    entry: dict[str, frozenset] = {h: frozenset()}
    work = [h]
    while work:
        g = work.pop()
        for c in code.fns.get(g, {}).get("calls", []):
            for t in c["targets"]:
                if t not in code.fns:
                    continue
                new = entry[g] | frozenset(c.get("locks", ()))
                old = entry.get(t)
                nl = new if old is None else old & new
                if nl != old:
                    entry[t] = nl
                    work.append(t)
    cache[h] = entry
    return entry


def _entry_locks(code: _Code, ctxs: set[str], fq: str) -> tuple[frozenset, dict[str, str]]:
    """The locks held on entry to ``fq`` in every context of ``ctxs`` that reaches it (the intersection over the
    call paths the facts resolve), and those of them an unresolved call in one of those contexts may reach ``fq``
    without, with where: the caller takes them as not held, and a check that needs them is uncertain. Also
    the locks a condition wait releases when ``fq`` is a project condition's ``wait``. The first set
    includes the second."""
    facts = code.facts
    sets = [locks for c, locks in facts.contexts_reaching(fq).items() if c in ctxs]
    base = frozenset.intersection(*sets) if sets else frozenset()
    if not base:
        return base, {}
    why: dict[str, str] = {}
    for k, w in _wait_impl_locks(code, fq).items():
        if k in base:
            why[k] = w
    if code.eng is not None and getattr(code.eng, "e", None) is not None:
        anc = _ancestors(code, fq)
        sites = _indirect_sites(code)

        def via(g, held, hit):
            """Per context of ``ctxs`` reaching ``g``: the locks held on entry to fq through the call, the
            weakest over its targets (each target's own resolved path to fq counted)."""
            out = []
            for c, locks in facts.contexts_reaching(g).items():
                if c in ctxs:
                    out.append((c, frozenset.intersection(*[locks | held | _path_locks(code, h).get(fq, frozenset())
                                                            for h in sorted(hit)])))
            return out

        # an exact indirect call is a call edge the facts missed: its lockset counts like any other
        for g, line, held, cands, text, exact in sites:
            hit = cands & anc
            if exact and hit:
                for c, ls in via(g, held, hit):
                    base = base & ls
        for k in list(why):
            if k not in base:
                del why[k]
        for g, line, held, cands, text, exact in sites:
            hit = cands & anc
            if not hit or exact:
                continue
            for c, ls in via(g, held, hit):
                for k in sorted(base - ls):
                    bad = [h for h in sorted(hit) if k not in _path_locks(code, h).get(fq, frozenset())]
                    why.setdefault(k, f"may not be held on entry to {fq}: the call {text}() at {g}:{line} (context "
                                      f"{c}), which the facts cannot resolve, may call {', '.join(bad)} "
                                      "without it")
    return base, why


def _held_between(code: _Code, ctxs: set[str], p, q, ends: tuple = ()) -> tuple[frozenset, bool, dict[str, str]]:
    """Locks held throughout the thread's pause between p and q (definite), whether the result is only
    approximate (the two points are in unrelated functions), and the locks the lexical reading holds that a
    control-flow path releases, with where.

    A lock is held throughout only if it is held on EVERY control-flow path from p to q: the lines between
    them, read lexically, are not the paths (say `with self._recv_event:` left on the acquire-success
    branch, while the lines from the acquire to the wait on the other branch all hold it). ``ends`` are
    further lines of p's function where the thread's pause may end (its next location, its final label): a
    path from p to one of them counts too. The path reading only removes locks from the lexical one.

    A condition wait releases its lock while it blocks. One at q's line is where the thread may pause (the
    lock is not held there); one elsewhere in the window, or a window that runs inside a wait (a project
    condition's ``wait``), may release it: such a lock is moved to the released ones (uncertain, never refuted).
    Entry locks an unresolved call may bypass are moved to the released ones too (``_entry_locks``)."""
    extra: dict[str, str] = {}

    def entry(fq):
        locks, why = _entry_locks(code, ctxs, fq)
        extra.update({k: v for k, v in why.items() if k not in extra})
        return locks

    def local(fq, lo, hi, more=()):
        held = code.eng.held_lines(fq)
        lines = [held[x] for x in range(lo, hi + 1) if x in held]
        lex = frozenset.intersection(*lines) if lines else frozenset()
        if lo >= hi or not hasattr(code.eng, "held_on_paths"):
            return lex, {}
        paths = code.eng.held_on_paths(fq, lo, (hi,) + tuple(more))
        if paths is None:
            return lex, {}
        on_paths, why = paths
        return lex & on_paths, {k: v for k, v in why.items() if k in lex - on_paths}

    def waits(fq, lo, hi, at_end: bool, inside: int | None = None) -> frozenset:
        """Locks a condition wait in fq's lines lo..hi releases: those of a wait on line hi when the pause may
        end there (``at_end``) are definitely not held; the others go to ``extra``. ``inside``: the line of a call
        the window runs inside of (a wait there: the thread may be in it)."""
        gone: set[str] = set()
        for ln, ids, text in _cond_waits(code, fq) if code.eng is not None else ():
            if not lo <= ln <= hi:
                continue
            if (at_end and ln == hi and ln != inside) or (inside is None and _on_every_path(code, fq, lo, ln, hi)):
                gone |= ids
            else:
                for k in ids:
                    extra.setdefault(k, f"is released by {text}() at {fq}:{ln} while it blocks (a condition wait)")
        return frozenset(gone)

    def done(h, rough, rel):
        """A lock in ``extra`` is not held throughout: moved to the released ones (uncertain if needed)."""
        rel = dict(rel)
        for k, v in extra.items():
            if k in h and k not in rel:
                rel[k] = v
        return h - set(extra), rough, rel

    f1, l1 = p
    if q is None:
        return frozenset(), False, {}
    f2, l2 = q
    more = tuple(ln for fq, ln in ends if fq == f1)
    if f1 == f2:
        if l1 <= l2:
            h, rel = local(f1, l1, l2, more)
            gone = waits(f1, l1, l2, True)
            return done((h | entry(f1)) - gone, False, rel)
        return done(entry(f1), False, {})
    down = code.path_call(f1, f2, min_line=l1)
    if down is not None:
        h, rel = local(f1, l1, down[0], more)
        waits(f1, l1, down[0], False)
        return done(h | entry(f1), False, rel)
    up = code.path_call(f2, f1, max_line=l2)
    if up is not None:
        h, rel = local(f2, up[0], l2)
        gone = waits(f2, up[0], l2, True, inside=up[0])
        return done((h | entry(f2)) - gone, False, rel)
    return done(entry(f1) & entry(f2), True, {})


def _needs(code: _Code, ctxs: set[str], loc: _Loc) -> tuple[frozenset, dict[str, str]]:
    """The locks the interrupting step needs at its location (its entry locks and the function's own), and the
    entry locks an unresolved call may reach it without, with where."""
    entry, why = _entry_locks(code, ctxs, loc.func)
    own = code.facts.locks_at(loc.func, loc.line)
    return (entry - set(why)) | own, {k: v for k, v in why.items() if k not in own}


def _external_check(code: _Code, st, v: str, calls: list[_Ext], segs, unresolved: int, region: str, how: str,
                    assumptions: list[str], what: str = "external state") -> Check:
    """A step that writes external state ``v``: its region must make one of ``calls`` (module docstring). ``what``
    names the state in the reasons (state inside a library object, for ``@code <library.Class.method>``)."""
    usable = [x for x in calls if x.kind in ("library", "project", "unqualified", "ctypes")]
    head = f"step {st.k} ({st.thread} {st.step}) writes {v} ({what})"
    if not usable:
        return Check("effects", "uncertain", f"{head}, but none of its @external calls ({', '.join(x.name for x in calls) or 'none'}) "
                     "resolves in the code index", {"step": st.k, "variable": v})
    best = None
    for fq, c in _region_call_nodes(code, segs):
        for x in usable:
            got = _matches(code, fq, c, x)
            if got and got[0] == "resolved" and _canonical_external(x.name) == "builtins.open" \
                    and isinstance(c.func, ast.Name) and _read_only_open(c):
                got = None                         # opened to read: not the write the step stands for
            if got and (best is None or (got[0] == "resolved" and best[0] != "resolved")):
                best = (got[0], got[1], fq, c, x)
        if best and best[0] == "resolved":
            break
    names = ", ".join(x.name for x in usable)
    if best is not None:
        got, why, fq, c, x = best
        where = f"{code.eng.e.fns[fq].f.rel}:{c.lineno}"
        text = ast.unparse(c.func)
        detail = {"step": st.k, "variable": v, "call": x.name, "at": where, "matched": got, "how": how}
        if got == "ctypes-by-name":
            # the facts do not resolve this call to the ctypes target: a call of that name is taken for it, as an
            # unresolved call with an assumption, never a pass
            assumptions.append(f"{v}: the call {text}() at {where} ({fq}) is taken to be the ctypes foreign "
                               f"function {x.name} by its name; {why}")
            detail["receiver"] = why
            return Check("effects", "uncertain", f"{head}: the code from {region} calls {text}() at {where}, which "
                         f"may be the ctypes foreign function {x.name} ({why}); the call is not resolved, so the "
                         "write is not confirmed", detail)
        if got == "file-object":
            detail["receiver"] = why
            return Check("effects", "pass", f"{head}: the code from {region} writes through the file object open() "
                         f"returned ({text}() at {where}), a change to the file {x.name} opened", detail)
        if got == "by-name":
            detail["receiver"] = why
            assumptions.append(f"{v}: matched by method name on an untyped receiver: the call {text}() at {where} "
                               f"({fq}) is taken as {x.name}; {why}")
            return Check("effects", "pass", f"{head}: the code from {region} calls {text}() at {where}, matched by "
                         f"method name to {x.name} ({why})", detail)
        return Check("effects", "pass", f"{head}: the code from {region} calls {x.name} ({text}() at {where})", detail)
    if unresolved:
        return Check("effects", "uncertain", f"{head}, and the code from {region} makes none of the calls {names} "
                     f"that the facts see; it makes {unresolved} call(s) they could not resolve, which may make "
                     "one of them", {"step": st.k, "variable": v})
    return Check("effects", "mismatch", f"abstraction mismatch: step {st.k} ({st.thread} {st.step}) writes {v} "
                 f"({what}), but the code from {region} never calls {names} ({how})",
                 {"step": st.k, "variable": v})


# ----------------------------------------------------------------------------- the confirmation

def _tla_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


PAUSE_TIMEOUT = 120.0


def _pause_needed(spec: Path, cfg: Path, run: TLCRun, mod, pc_var: str, pauses: list[tuple[str, str]],
                  index: CodeIndex, deployment=None, library=None, inexact: str | None = None,
                  strict: bool = False) -> tuple[str, str]:
    """Does the failure need one of ``pauses`` (pc label a thread left, pc label it paused at): pauses a switch
    check says the code cannot make, by any thread whose steps run that code? A check refutes the finding only
    when it holds for every way the failure can occur (otherwise a GIL-reachable double
    cleanup could be refuted on a pause the failure does not need). Judged in the model: TLC re-checks the spec with those pauses
    ruled out (an ACTION_CONSTRAINT: while a thread is at a paused-at label, a step must move it, or move no
    thread's pc). Returns ("needed" | "not needed" | "unknown", why):

    - **not needed**: TLC still reaches the same violation. Sound even if the constraint removes more than
      the pauses: it then shows a schedule within fewer behaviours.
    - **needed**: TLC finds none; a second run shows the constraint removed only those pauses (no thread
      starts at a paused-at label, ``DxeInit__``; a paused-at label is entered only from a label the paused
      step's code leaves, ``DxeEnter__``); and ``inexact`` is None (no action at a paused-at label is located
      elsewhere than the paused step's next location). Every step the constraint then removes is another
      thread moving while one sits between those two code locations: a pause there, whether or not the model
      lets the paused thread move on (a forced schedule does not).
    - **unknown**: anything else (TLC unavailable, an error, a timeout, a label that is not a string, a clean
      run that may have removed more than the pauses)."""
    from .checker.tlc import run_tlc
    from .tla.cfg import TlcConfig
    if run.outcome not in ("invariant", "property", "deadlock"):
        return "unknown", f"TLC outcome {run.outcome}"
    labels = sorted({l for _, l in pauses})
    if not labels or any(not re.fullmatch(r"\w+", x) for f, l in pauses for x in (f, l)):
        return "unknown", "a pc label is not a plain string"
    text = spec.read_text()
    conf = load_cfg(cfg)
    if deployment is not None:
        from .compose.interfaces import apply_profile
        text, conf, _ = apply_profile(text, conf, deployment)
    ls = "{" + ", ".join(_tla_str(l) for l in labels) + "}"
    pairs = "{" + ", ".join(f"<<{_tla_str(f)}, {_tla_str(l)}>>" for f, l in sorted(set(pauses))) + "}"
    pv = pc_var
    # ``strict`` (a declared warmed runtime profile): while a thread sits between two code
    # locations the profile decides switch-free, no other thread may run at all, including a step
    # that leaves every pc unchanged (a commit that rebinds state and loops back to its own label);
    # the default also lets such pc-stationary steps through.
    allowed = (f"\\A dxe_th \\in DOMAIN {pv} : {pv}[dxe_th] \\in {ls} => "
               f"({pv}'[dxe_th] # {pv}[dxe_th]" + ("" if strict else f" \\/ {pv}' = {pv}") + ")")
    # DxeAllowed__ is DxeNoPause__ under another name: TLC does not let a property refer to the operator the cfg
    # names as the ACTION_CONSTRAINT ("undefined or not an operator")
    defs = (f"\n\\* added by deixon confirm_counterexample: rule out the pauses a switch check "
            f"forbids\n"
            f"DxeNoPause__ == {allowed}\n"
            f"DxeAllowed__ == {allowed}\n"
            f"DxeInit__ == \\A dxe_th \\in DOMAIN {pv} : {pv}[dxe_th] \\notin {ls}\n"
            f"DxeEnter__ == [][DxeAllowed__ => \\A dxe_th \\in DOMAIN {pv} : ({pv}'[dxe_th] # {pv}[dxe_th] /\\ "
            f"{pv}'[dxe_th] \\in {ls}) => <<{pv}[dxe_th], {pv}'[dxe_th]>> \\in {pairs}]_{pv}\n")
    # TLC checks an invariant on every state it generates, including one reached by a step the ACTION_CONSTRAINT
    # rules out (it only stops exploring there): an invariant broken by a forbidden step read as "still violated"
    # (a double count, say, broken by the very step the constraint forbids). The violated invariant
    # is checked as an action property of the allowed steps instead (the initial states satisfy it: the original
    # run's violation is after a step). Its subscript is the invariant itself: every step that changes its value is
    # checked, whatever variables the module (or a module it instantiates) has
    inv_step = run.outcome == "invariant" and bool(re.fullmatch(r"\w+", run.violated or ""))
    if inv_step:
        defs += f"DxeInvStep__ == [][DxeAllowed__ => ({run.violated})']_<<{run.violated}>>\n"
    ends = [m.start() for m in re.finditer(r"^={4,}\s*$", text, flags=re.M)]
    if not ends:
        return "unknown", "the module has no closing ==== line"
    text = text[:ends[-1]] + defs + text[ends[-1]:]
    import shutil
    import tempfile
    if library is None:
        from .compose.interfaces import library as _lib
        library = _lib(index, None)

    def check(exact: bool) -> TLCRun:
        out = TlcConfig(**{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                           for k, v in conf.__dict__.items()})
        out.invariants = [run.violated] if run.outcome == "invariant" and not inv_step else []
        out.properties = ([run.violated] if run.outcome == "property" else []) + \
            (["DxeInvStep__"] if inv_step else []) + (["DxeInit__", "DxeEnter__"] if exact else [])
        out.action_constraints = list(out.action_constraints) + ["DxeNoPause__"]
        out.check_deadlock = run.outcome == "deadlock"
        with tempfile.TemporaryDirectory(prefix="dxe-pause-") as d:
            dp = Path(d)
            for f in spec.parent.glob("*.tla"):
                if f.name != spec.name:
                    shutil.copyfile(f, dp / f.name)
            (dp / spec.name).write_text(text)
            (dp / cfg.name).write_text(out.render())
            return run_tlc(dp / spec.name, dp / cfg.name, timeout=PAUSE_TIMEOUT,
                           deadlock=run.outcome == "deadlock", library=library)

    target = run.violated or "deadlock freedom"
    try:
        # first the violation alone (sound for "not needed" whatever else the constraint removes), then, on a
        # clean run, the same with the three checks that the constraint removed only the pauses
        r = check(False)
        if (r.outcome == run.outcome and r.violated == run.violated) or \
                (inv_step and r.outcome == "property" and r.violated == "DxeInvStep__"):
            return "not needed", f"TLC still reaches a violation of {target} in the model"
        if r.outcome != "clean":
            return "unknown", f"TLC's re-check ended {r.outcome}" + (f" ({r.violated})" if r.violated else "") + \
                (f": {r.message[:200]}" if r.message else "")
        if inexact:
            return "unknown", (f"TLC finds no violation of {target} with the pauses ruled out, but ruling them out "
                               f"removes more than them ({inexact}), so that does not show the failure needs them")
        r = check(True)
    except Refusal as exc:
        return "unknown", f"TLC could not re-check the model ({exc})"
    if r.outcome in ("invariant", "property") and r.violated in ("DxeInit__", "DxeEnter__"):
        why = {"DxeInit__": "a thread starts at a paused-at label",
               "DxeEnter__": "a paused-at label is also entered by another step"}[r.violated]
        return "unknown", (f"TLC finds no violation of {target} with the pauses ruled out, but ruling them out "
                           f"removes more than them ({why}), so that does not show the failure needs them")
    if r.outcome == "clean":
        return "needed", f"TLC finds no violation of {target} in the model"
    return "unknown", f"TLC's re-check ended {r.outcome}" + (f" ({r.violated})" if r.violated else "") + \
        (f": {r.message[:200]}" if r.message else "")


def _guard_labels(mod, pc_var: str, action: str) -> set[str]:
    """The pc labels an action is guarded on (a top-level conjunct ``pc[t] = "label"``)."""
    d = mod.definitions.get(action)
    if d is None:
        return set()
    out = set()
    for part in top_level_conjuncts(d.body):
        m = re.fullmatch(rf"\s*{re.escape(pc_var)}\s*\[[^\]]*\]\s*=\s*\"(\w+)\"\s*", part)
        if m:
            out.add(m.group(1))
    return out


def _window_pairs(mod, pc_var: str, labs: tuple[str, str], located: dict, a_loc, n_loc
                  ) -> tuple[set[tuple[str, str]], str | None]:
    """Every (label left, label paused at) pair of a pause over the same code as one from ``labs``: any action
    located where the step before the pause is (``a_loc``), followed by any located where the thread's next step is
    (``n_loc``); the code, not the model's thread, decides whether it can switch there (two threads may run
    one ``_cleanup`` through two labels). ``located``: action name -> its location (any comparable value; confirm uses the
    @at point, the replay the harness's points). Also why ruling those labels out may remove more than these
    pauses, if it may (``_pause_needed``'s ``inexact``). Shared by ``confirm_counterexample`` and the replay's GIL
    verdict (``repro``)."""
    pairs = {labs}
    if a_loc is None or n_loc is None:
        return pairs, "a step of the pause has no location"
    froms = {g for n, at in located.items() if at == a_loc for g in _guard_labels(mod, pc_var, n)} | {labs[0]}
    tos = {g for n, at in located.items() if at == n_loc for g in _guard_labels(mod, pc_var, n)} | {labs[1]}
    pairs |= {(f, l) for f in froms for l in tos}
    others = sorted(n for n in mod.definitions if _guard_labels(mod, pc_var, n) & tos and located.get(n) != n_loc)
    why = (f"{', '.join(others)} also run{'s' if len(others) == 1 else ''} from a paused-at label, from another "
           "location") if others else None
    return pairs, why


# ----------------------------------------------------------------------------- an answered value at a predicate guard
#
# Example: ``ready()`` is ``not (self.closing or len(self.jobs) >
# self.settings.job_lookahead or self.pending_out_len)``. At the default lookahead 0 no code is dead (the
# predicate reads run-time state too), so the deployment's regions cannot act on it. But a counterexample STEP taken at
# that guard has a state: with jobs queued, the guard is False at 0, so a spec that takes the step there (its
# constant set to 1, as "needs job_lookahead > 0" specs do) shows a schedule the deployment excludes.
# That holds only when the predicate is one indivisible step: in the spec (no action anchored inside the expression,
# and the step anchored at its start) and in the code (no switch point between its first instruction and its last
# read of modelled state). A spec that pauses inside the expression (the flags read, then the worker empties
# jobs, then len(jobs) read as 0) is untouched by this check, and so is an atomic spec whose code may switch
# inside the expression (free-threaded, or a call there): the answered value does not exclude that interleaving.
#
# A step is refuted here only when all of these hold:
# 1. an answered option (an explicit ``option:`` answer, or ``options: {_unlisted: default}`` resolved to the code
#    default of a real setting, as ``deploy/effects.py`` gates it) guards the statement at the step's location
#    (the option extractor's guard: an ``if``/``while`` test or a predicate's ``return``);
# 2. a CONSTANT of the spec is bound to that option: its ``@code`` names the option's definition (or an attribute
#    token of it), or its declaration comment names the option; the cfg gives it a literal value;
# 3. the spec models the predicate atomically: the step's ``@at`` line is the statement's first line or the line of
#    its first operand, and no located action (the thread's next location included) lies after it, up to the line
#    of the predicate's last read of modelled state (condition 4's operands);
# 4. in the step's state (the trace state before it; ``@code`` variables mapped to ``self.<attr>`` operands, a
#    variable modelling a list by its length read by ``len()``), the guard evaluates to a definite value with the
#    answered value, whatever the operands the spec does not model hold, and not to that value with the cfg's (the
#    opposite, or undecided: with ``pending_out_len`` unmodelled, at lookahead 1 the guard depends on
#    it, while at 0 ``len(self.jobs) > 0`` decides it);
# 5. TLC, from that state with the cfg's value, takes the step to the trace's next state (a control); with the
#    answered value it cannot;
# 6. the runtime is CPython with the GIL, and the predicate's instructions, from its first to its last read of a
#    mapped operand, hold no switch point (``_gil_positive``: positive knowledge only).
# 1-5 with 6 failing (free-threaded, PyPy, a possible switch point) adds an assumption and no check: the verdict is
# what the switch analysis gives. Under an unknown runtime, 1-6 give an uncertain check (refuted with the GIL).

class _Coll:
    """A TLA set, sequence or function value, by its size (a ``len()`` or a truth test reads only that)."""

    def __init__(self, n: int):
        self.n = n

    def __len__(self):
        return self.n

    def __bool__(self):
        return self.n > 0


def _top_items(inner: str) -> int:
    depth, n, quoted = 0, 0, False
    if not inner.strip():
        return 0
    for ch in inner:
        if ch == '"':
            quoted = not quoted
        elif quoted:
            continue
        elif ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        elif ch == "," and depth == 0:
            n += 1
    return n + 1


def _tla_value(text: str):
    """A TLC-printed value as Python: TRUE/FALSE, an integer, a string, or a collection by its size; else
    ``deploy.effects._UNKNOWN``."""
    from .deploy.effects import _UNKNOWN
    t = (text or "").strip()
    if t in ("TRUE", "FALSE"):
        return t == "TRUE"
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if re.fullmatch(r'"(?:[^"\\]|\\.)*"', t):
        return t[1:-1]
    for a, b in (("{", "}"), ("<<", ">>")):
        if t.startswith(a) and t.endswith(b):
            return _Coll(_top_items(t[len(a):-len(b)]))
    if t.startswith("[") and t.endswith("]") and "|->" in t:
        return _Coll(_top_items(t[1:-1]))
    if t.startswith("(") and t.endswith(")") and ":>" in t:
        return _Coll(t.count("@@") + 1)
    return _UNKNOWN


def _py_tla(v) -> str | None:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str) and re.fullmatch(r"[\w .:/-]*", v):
        return f'"{v}"'
    return None


def _constant_comment(mod, const: str) -> str:
    """The comment lines directly above a constant's name in its CONSTANT(S) block, and a comment after it on its
    line."""
    lines = mod.text.splitlines()
    inblock, above = False, []
    for ln in lines:
        s = ln.strip()
        if re.match(r"CONSTANTS?\b", s):
            inblock, above = True, []
            s = re.sub(r"^CONSTANTS?\b", "", s).strip()
            if not s:
                continue
        if not inblock:
            continue
        if not s or re.match(r"(VARIABLES?|ASSUME|-{4,}|={4,})\b", s) or "==" in s:
            inblock, above = False, []
            continue
        if s.startswith("\\*"):
            above.append(s[2:].strip())
            continue
        names = re.findall(r"[A-Za-z_]\w*", s.split("\\*", 1)[0])
        if const in names:
            tail = s.split("\\*", 1)[1] if "\\*" in s else ""
            return " ".join(above + [tail])
        above = []
    return ""


def _next_expr(mod, conf) -> str | None:
    """The next-state relation the cfg checks: its NEXT, or ``N`` in its SPECIFICATION's ``[][N]_v``."""
    if conf.next:
        return conf.next
    d = mod.definitions.get(conf.specification or "")
    if d is None:
        return None
    i = (d.body or "").find("[][")
    if i < 0:
        return None
    br = _bracket_after(d.body, i + 2)
    return br[1:-1].strip() if br else None


def _step_possible(spec: Path, cfg: Path, mod, pre: dict, post: dict, const: str, value: str, index: CodeIndex,
                   deployment=None, library=None) -> tuple[bool | None, str]:
    """Can the spec's next-state relation take the state ``pre`` to ``post`` in one step with ``const`` set to
    ``value``? TLC from ``pre`` alone, with an action property that fails on that very step. (True, why): it can;
    (False, why): it cannot; (None, why): TLC could not say."""
    from .checker.tlc import run_tlc
    from .tla.cfg import TlcConfig
    import shutil
    import tempfile
    text, conf = spec.read_text(), load_cfg(cfg)
    if deployment is not None:
        from .compose.interfaces import apply_profile
        text, conf, _ = apply_profile(text, conf, deployment)
    nxt = _next_expr(mod, conf)
    vs = [v for v in mod.variables if v in pre and v in post]
    if nxt is None or not vs or len(vs) != len(mod.variables):
        return None, "the next-state relation or a variable's value in the trace is not known"
    eq = lambda st: "\n".join(f"    /\\ {v} = {st[v]}" for v in vs)      # noqa: E731
    wrapper = (f"---- MODULE DxeStep__ ----\nEXTENDS {mod.name}, TLC\n"
               f"\\* added by deixon confirm_counterexample: one step of the trace, under one constant's value\n"
               # one copy per role: TLC does not let a property name the operator the cfg uses as INIT or
               # ACTION_CONSTRAINT ("undefined or not an operator"; as in ``_pause_needed``)
               f"DxePre__ ==\n{eq(pre)}\nDxeOnly__ ==\n{eq(pre)}\nDxeFrom__ ==\n{eq(pre)}\n"
               f"DxePost__ ==\n{eq(post)}\nDxeNext__ == {nxt}\n"
               f"DxeNoStep__ == [][~(DxeFrom__ /\\ DxePost__')]_<<{', '.join(vs)}>>\n====\n")
    out = TlcConfig(init="DxePre__", next="DxeNext__", constants={**conf.constants, const: value},
                    properties=["DxeNoStep__"], action_constraints=["DxeOnly__"], check_deadlock=False)
    if library is None:
        from .compose.interfaces import library as _lib
        library = _lib(index, None)
    try:
        with tempfile.TemporaryDirectory(prefix="dxe-step-") as d:
            dp = Path(d)
            for f in spec.parent.glob("*.tla"):
                if f.name != spec.name:
                    shutil.copyfile(f, dp / f.name)
            (dp / spec.name).write_text(text)
            (dp / "DxeStep__.tla").write_text(wrapper)
            (dp / "DxeStep__.cfg").write_text(out.render())
            r = run_tlc(dp / "DxeStep__.tla", dp / "DxeStep__.cfg", timeout=PAUSE_TIMEOUT, deadlock=False,
                        library=library)
    except Refusal as exc:
        return None, f"TLC could not re-check the step ({exc})"
    if r.outcome == "property" and r.violated == "DxeNoStep__":
        return True, f"TLC takes the step with {const} = {value}"
    if r.outcome == "clean":
        return False, f"TLC cannot take the step from that state with {const} = {value}"
    return None, f"TLC's step check ended {r.outcome}" + (f": {r.message[:160]}" if r.message else "")


def _predicate_answers(code: _Code, facts, dep: dict):
    """(extractor, {option name: (raw answer, by)}) of the options an answer fixes: explicit ``option:`` answers,
    and, under ``options: {_unlisted: default}``, every other option that is a real setting with one literal code
    default (``deploy.effects._not_a_setting``: the gate the deployment's own regions use)."""
    from .deploy.options import _Extractor
    from .deploy.effects import _not_a_setting
    x = _Extractor(facts)
    x.keywords()
    x.cli_and_env()
    x.settings_classes()
    x.getters()
    x.guards()
    out = {}
    for a in dep.get("answers") or ():
        subj = str(a.get("subject") or "")
        if subj.startswith("option:") and subj != "option:_unlisted":
            out[subj[len("option:"):]] = (str(a.get("answer")), a.get("by") or "")
    unl = dep.get("options_unlisted")
    if unl is not None:
        for name, o in x.opts.items():
            if name in out or not o.defs or len({d["default"] for d in o.defs}) != 1 or _not_a_setting(x, o):
                continue
            out[name] = ("default", unl.get("by") or "")
    return x, out


def _predicate_steps(code: _Code, facts, dep: dict, mod, conf, run: TLCRun, steps: list, locs: dict, ok: set,
                     points: dict, maps: dict, next_loc) -> list[dict]:
    """The steps conditions 1-5 of the module comment above (all but TLC and the switch analysis) hold for: one record
    per step, with what the refutation needs. Empty, quickly, when nothing could apply."""
    from .deploy.effects import _Eval, _Option, _UNKNOWN
    consts = [c for c in mod.constants if c in conf.constants]
    if not consts or not ok:
        return []
    # cheap gate: some step sits on an if/while/return statement of its function
    cands = []
    for st in steps:
        l = locs.get(st.step) if st.step in ok else None
        fn = code.eng.e.fns.get(l.func) if l is not None else None
        if fn is None:
            continue
        stmts = [n for n in _own_nodes(fn.node) if isinstance(n, (ast.If, ast.While, ast.Return))
                 and n.lineno <= l.line <= (n.end_lineno or n.lineno)]
        if stmts:
            cands.append(st)
    if not cands:
        return []
    x, answered = _predicate_answers(code, facts, dep)
    if not answered:
        return []
    # constants bound to an answered option
    bound: dict[str, tuple[str, str]] = {}
    for c in consts:
        tags = mod.declaration_tags.get(c)
        hits = set()
        for ref in (tags[1].code if tags else []):
            for name in answered:
                o = x.opts.get(name)
                if o is not None and (any(d["entry"] == ref for d in o.defs) or ref.rsplit(".", 1)[-1] in o.attrs):
                    hits.add((name, f"its @code {ref}"))
        if not hits:
            words = set(re.findall(r"[A-Za-z_]\w*", _constant_comment(mod, c)))
            hits = {(name, "its comment names it") for name in answered if name in words and name in x.opts}
        if len({h[0] for h in hits}) == 1:
            bound[c] = sorted(hits)[0]
    if not bound:
        return []
    pos = {s.index: i for i, s in enumerate(run.trace)}
    out = []
    for st in cands:
        l = locs[st.step]
        i = pos.get(st.state)
        if i is None or i == 0:
            continue
        pre, post = run.trace[i - 1].values, run.trace[i].values
        xf = x.fns.get(l.func)
        if xf is None:
            continue
        cls = l.func.rsplit(".", 1)[0]
        fam_of = [(v, fam, attr) for v, m in maps.items() if not m.problem and len(m.attrs) == 1
                  and not m.forms and not m.calls for fam, attr in m.attrs]
        for const, (name, how) in sorted(bound.items()):
            o = x.opts[name]
            g = next((g for g in o.guards if g["function"] == l.func and g["kind"] == "branch"
                      and g["lines"][0] <= l.line <= g["lines"][1]), None)
            if g is None:
                continue
            stmt = next((n for n in _own_nodes(xf.node) if isinstance(n, (ast.If, ast.While, ast.Return))
                         and n.lineno == g["lines"][0]), None)
            pred = (stmt.value if isinstance(stmt, ast.Return) else stmt.test) if stmt is not None else None
            if pred is None:
                continue
            operands = [n for n in ast.walk(pred) if isinstance(n, (ast.Name, ast.Attribute, ast.Call))]
            first = min(n.lineno for n in operands) if operands else pred.lineno
            end = pred.end_lineno or pred.lineno
            rec = {"step": st, "loc": l, "option": name, "answer": answered[name][0], "by": answered[name][1],
                   "constant": const, "bound_by": how, "test": _unparse_line(pred), "pre": pre, "post": post,
                   "lines": (stmt.lineno, end)}
            # 4. the guard in the step's state, with the cfg's value and with the answer
            try:
                cfg_val = ast.literal_eval(conf.constants[const].strip())
            except (ValueError, SyntaxError):
                continue
            opt = _Option(x, o, answered[name][0], {})
            if opt.value is _UNKNOWN or opt.why_ambiguous or isinstance(cfg_val, (set, dict, list, tuple)):
                continue
            reads: list = []
            shown: dict = {}

            def lookup(node):
                if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id == xf.self_name):
                    return _UNKNOWN
                hit = [v for v, fam, attr in fam_of if attr == node.attr and cls in fam]
                if len(hit) != 1 or hit[0] not in pre:
                    return _UNKNOWN
                val = _tla_value(pre[hit[0]])
                if val is not _UNKNOWN:
                    reads.append(node)
                    shown[hit[0]] = pre[hit[0]].strip()
                return val

            class _StateEval(_Eval):
                def val(self, node, depth: int = 0):
                    if isinstance(node, ast.Attribute) and node.attr not in self.ctx.o.attrs:
                        v = lookup(node)
                        if v is not _UNKNOWN:
                            return v
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len" \
                            and len(node.args) == 1 and not node.keywords:
                        v = lookup(node.args[0])
                        if isinstance(v, _Coll):
                            return len(v)
                        if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                            return v                     # a list modelled by its length
                        return _UNKNOWN
                    return super().val(node, depth)

            def truth(value):
                ev = _StateEval(opt, xf, value)
                t = ev.truth(pred)
                return (t if ev.hit and not ev.ambiguity else None), ev

            m_val, _ = truth(cfg_val)
            r_val, ev = truth(opt.value)
            if r_val is None or m_val == r_val:
                continue                       # the answer decides nothing here, or the cfg's value decides the same
            last = max(reads, key=lambda n: (n.end_lineno or n.lineno, n.end_col_offset or 0)) if reads else None
            # 3. atomic in the spec, over the span the switch analysis judges: from the predicate's start to its last
            # read of modelled state (a pause after it, before an operand the spec does not model, changes nothing)
            upto = (last.end_lineno or last.lineno) if last is not None else end
            if not (stmt.lineno <= l.line <= first):
                rec["split"] = f"the step is anchored at line {l.line}, inside the expression (it starts at {first})"
            else:
                inside = sorted({f"{a} (line {p.line})" for a, p in points.items()
                                 if p.file == l.file and l.line < p.line <= upto})
                nl = next_loc(st)
                if nl is not None and nl.file == l.file and l.line < nl.line <= upto:
                    inside.append(f"the thread's next location (line {nl.line})")
                if inside:
                    rec["split"] = (f"the spec pauses inside the expression, before its last read of modelled state "
                                    f"(line {upto}), at {', '.join(inside)}")
            rec.update({"cfg_value": conf.constants[const].strip(), "answer_value": opt.value, "model_guard": m_val,
                        "answer_guard": r_val, "state": shown, "last_read": last, "pred": pred})
            out.append(rec)
    return out


def _predicate_switch(code: _Code, rec: dict) -> tuple[bool | None, str]:
    """``_gil_positive`` over the predicate's instructions, from its first to its last read of a mapped operand."""
    l, pred, last = rec["loc"], rec["pred"], rec["last_read"]
    get = getattr(code.eng, "code", None)
    c = get(l.func) if callable(get) else None
    if c is None or last is None or not hasattr(c, "pos"):
        return None, "the predicate's instructions could not be read"
    lo = (pred.lineno, pred.col_offset)
    hi = (pred.end_lineno or pred.lineno, pred.end_col_offset or 0)
    inside = [k for k, i in enumerate(c.ins) if i.positions is not None and i.positions.lineno is not None
              and lo <= (i.positions.lineno, i.positions.col_offset or 0)
              and (i.positions.end_lineno or i.positions.lineno, i.positions.end_col_offset or 0) <= hi]
    ends = c.pos.get((last.lineno, last.col_offset, last.end_lineno, last.end_col_offset), [])
    if not inside or not ends:
        return None, "the predicate's instructions could not be matched to its source"
    return _gil_positive(code, [(l.func, None, None, min(inside), max(ends))], "threads")


# ----------------------------------------------------------------------------- the kind

KIND_DETERMINISTIC, KIND_ORDERING, KIND_RACE, KIND_UNDETERMINED = "deterministic", "ordering", "race", "undetermined"
KIND_TIMEOUT = PAUSE_TIMEOUT


def _bracket_after(s: str, i: int) -> str | None:
    """The bracketed text starting at the first ``[`` at or after ``i`` (brackets matched), or None."""
    j = s.find("[", i)
    if j < 0:
        return None
    depth = 0
    for k in range(j, len(s)):
        if s[k] == "[":
            depth += 1
        elif s[k] == "]":
            depth -= 1
            if depth == 0:
                return s[j:k + 1]
    return None


def _entered_labels(body: str, pc_var: str) -> set[str] | None:
    """The pc labels an action's ``pc' = [...]`` assignments name (the string literals inside them). None when
    the action primes pc in another form (it cannot be read)."""
    out: set[str] = set()
    for m in re.finditer(rf"\b{re.escape(pc_var)}\s*'", body):
        rest = body[m.end():]
        eq = re.match(r"\s*=\s*", rest)
        if not eq or not rest[eq.end():].startswith("["):
            if re.match(r"\s*=\s*" + re.escape(pc_var) + r"\b(?!\s*\[)", rest):
                continue                                   # pc' = pc
            return None
        br = _bracket_after(rest, eq.end())
        if br is None:
            return None
        out |= set(re.findall(r"\"(\w+)\"", br))
    return out


def _spec_parts(mod, conf, outcome: str) -> tuple[str, str, str] | str:
    """(Init, Next, the subscript) of the behaviour spec the cfg names, or why they cannot be read."""
    if conf.specification:
        d = mod.definitions.get(conf.specification)
        if d is None:
            return f"the SPECIFICATION {conf.specification} is not defined in the module"
        init = nxt = sub = None
        others = []
        for part in top_level_conjuncts(d.body):
            p = part.strip()
            m = re.fullmatch(r"\[\]\s*\[\s*(.+)\s*\]_\s*(\w+|<<.*>>)", p, flags=re.S)
            if m and nxt is None:
                nxt, sub = m.group(1).strip(), m.group(2).strip()
            elif init is None and re.fullmatch(r"\w+", p):
                init = p
            else:
                others.append(p)
        if init is None or nxt is None:
            return f"{conf.specification} is not of the form Init /\\ [][Next]_vars"
        if others and outcome == "property":
            return (f"{conf.specification} has fairness conjuncts ({'; '.join(others)[:120]}), and a temporal "
                    "property's re-check under whole calls would not keep them faithfully")
        return init, nxt, sub
    if conf.init and conf.next:
        return conf.init, conf.next, "<<" + ", ".join(mod.variables) + ">>"
    return "the cfg names neither a SPECIFICATION nor INIT and NEXT"


def _call_boundaries(mod, run: TLCRun, pc_var: str, fn_of: dict, related
                     ) -> tuple[set[str], set[str], set[str], dict[str, list[str]]] | str:
    """(labels inside a call, labels at a call boundary, labels that may be either, unlocated actions with the
    labels they touch), or why they cannot be read.

    A label is a **boundary** when a thread starts there or stops there (no action leaves it, or a terminal name).
    It is **inside a call** when every action entering it and every action leaving it run in one function, or in
    functions one of which calls the other (the call graph, transitively). Otherwise it is **ambiguous**: the
    functions are unrelated in the call graph, which is so for two separate calls (``emit()`` then
    ``complete()``) and also for a call the static facts cannot follow (a sink callback that logs, from inside the
    writer's call), so it is never taken for either alone. ``fn_of``: action -> the function its location is in;
    ``related(a, b)``: a == b, or one reaches the other through calls.

    An action with readable labels but no location (an adversarial ``@origin agent`` action,
    unlocated by design) no longer vetoes the read: its labels are ambiguous, never inside a call, and it is
    reported for the reason. Only truly unreadable labels still bail."""
    init = set(_pcs(run.trace[0].values, pc_var).values())
    if not init:
        return "the initial pc labels could not be read from the trace"
    enters: dict[str, set[str]] = {}
    leaves: dict[str, set[str]] = {}
    unlocated: dict[str, list[str]] = {}
    for n, d in mod.definitions.items():
        if not re.search(rf"\b{re.escape(pc_var)}\s*'", d.body or ""):
            continue
        ent = _entered_labels(d.body, pc_var)
        if ent is None:
            return f"{n} assigns {pc_var}' in a form whose labels cannot be read"
        g = _guard_labels(mod, pc_var, n)
        if not g:
            return f"{n} moves a thread's {pc_var} with no top-level guard {pc_var}[t] = \"label\""
        enters[n], leaves[n] = ent, g
        if fn_of.get(n) is None:
            unlocated[n] = sorted(ent | g)
    labels = set().union(*enters.values(), *leaves.values()) if enters else set()
    mid, bound, amb = set(), set(), set()
    for lab in sorted(labels):
        fin = {fn_of.get(n) for n, e in enters.items() if lab in e}
        fout = {fn_of.get(n) for n, g in leaves.items() if lab in g}
        if lab in init or lab.lower() in TERMINAL_PCS or not fout or not fin:
            bound.add(lab)
        elif None in fin or None in fout:
            amb.add(lab)
        elif all(related(a, b) for a in fin for b in fout):
            mid.add(lab)
        else:
            amb.add(lab)
    return mid, bound, amb, unlocated


def _trace_stationary(run: TLCRun, pc_var: str) -> list[int]:
    """Indexes into ``run.trace`` of steps that move no thread's pc but change state:
    a state whose pc labels equal the previous state's while some other value differs, or whose (or
    whose predecessor's) pc cannot be read at all. A violating behavior with none needs no
    pc-stationary step, so ruling interleaving inside calls out removed none of its steps."""
    out = []
    for i in range(1, len(run.trace)):
        prev, cur = run.trace[i - 1].values, run.trace[i].values
        if pc_var not in prev or pc_var not in cur:
            out.append(i)
            continue
        if _pcs(cur, pc_var) != _pcs(prev, pc_var):
            continue
        if any(k != pc_var and cur.get(k) != prev.get(k) for k in set(cur) | set(prev)):
            out.append(i)
    return out


def _stationary_labels(mod, pc_var: str) -> set[str]:
    """Labels at which a thread may take a pc-stationary step: a self-loop label
    (entered and left by one action) or a guard label of an action with ``pc' = pc``."""
    out = set()
    for n, d in mod.definitions.items():
        body = d.body or ""
        if not re.search(rf"\b{re.escape(pc_var)}\s*'", body):
            continue
        ent = _entered_labels(body, pc_var)
        g = _guard_labels(mod, pc_var, n)
        if ent is None:
            continue                     # unreadable: _call_boundaries already bails on these
        out |= ent & g
        if re.search(rf"\b{re.escape(pc_var)}\s*'\s*=\s*(?!\[)\s*{re.escape(pc_var)}\b", body):
            out |= g
    return out


def _unknown_changers(mod, pc_var: str) -> list[str]:
    """Definitions that change state invisibly to the pc labels: they prime a
    variable but never assign ``pc'``, so no thread can be blamed for their steps. Excludes
    nothing: Init/Next never prime in a valid spec, and a priming saturation action is a changer."""
    out = []
    for n, d in mod.definitions.items():
        body = d.body or ""
        if re.search(rf"\b{re.escape(pc_var)}\s*'", body):
            continue
        if re.search(r"\w+'", body):
            out.append(n)
    return sorted(out)


def _step_ok(pcs: dict, midamb: set[str], statcap: set[str]) -> bool:
    """A pc-stationary step is another thread's atomic act: some thread sits at a
    self-loop label, and none of the threads at one is inside a call (a token thread could have
    taken it instead, so its removal rules nothing out)."""
    labs = set(pcs.values())
    return bool(labs & statcap) and not (labs & midamb & statcap)


def _call_order(run: TLCRun, pc_var: str, bound: set[str]) -> list[str]:
    """The threads in the order their calls start in a trace (a step from a boundary label)."""
    out, prev = [], None
    for st in run.trace:
        cur = _pcs(st.values, pc_var)
        if prev is not None:
            for t, lab in sorted(prev.items()):
                if cur.get(t) != lab and lab in bound:
                    out.append(t)
        prev = cur
    return out


def _loop_suspend_labels(code: _Code, mod, run: TLCRun, pc_var: str, points: dict, loop_threads: set[str],
                         kinds: dict | None = None) -> dict[str, str]:
    """The pc labels at which a task of one event loop may be switched out inside its call (label ->
    why), for the whole-calls kind check (``_whole_calls_kind``). A task's call spans its awaits: another task of the
    loop runs at each, so "no other thread moves while it is inside its call" holds for a loop task only between
    two suspension points. A label counts when the trace has only declared loop tasks at it (never another thread)
    and, for some action entering it and some action leaving it, the code from the one's location to the other's
    holds a suspension point the task may suspend at (``_loop_positive``; ends included, as the switch rules read a
    suspension on a step's own line) or leaves one call (``_call_boundary``). Taking such a label as a call boundary
    only adds behaviours where the loop really may interleave, so it never invents a serial order.

    Two separate calls that a synchronous project function makes one after the other
    (``_common_sync_caller``: ``SSLIOStream.connect`` calls ``IOStream.connect`` and then ``wait_for_handshake``) are
    not taken as a boundary for that reason alone: the caller suspends nowhere between them. ``kinds`` (filled when
    given): label -> "call" (separate calls) or "suspend" (a suspension point inside one call)."""
    if not loop_threads:
        return {}
    seen_loop, seen_other = set(), set()
    for s in run.trace:
        for t, lab in _pcs(s.values, pc_var).items():
            (seen_loop if t in loop_threads else seen_other).add(lab)
    labels = seen_loop - seen_other
    if not labels:
        return {}
    facts = code.facts
    enters, leaves = [], []
    for n, d in mod.definitions.items():
        if not re.search(rf"\b{re.escape(pc_var)}\s*'", d.body or ""):
            continue
        pt = points.get(n.lower())
        f = facts.function_at(pt.file, pt.line) if pt is not None else None
        if f is None:
            continue
        ent = _entered_labels(d.body, pc_var)
        if ent:
            enters.append((ent, (f, pt.line)))
        g = _guard_labels(mod, pc_var, n)
        if g:
            leaves.append((g, (f, pt.line)))
    out: dict[str, str] = {}
    for lab in sorted(labels):
        for e in [loc for ls, loc in enters if lab in ls]:
            for x in [loc for ls, loc in leaves if lab in ls]:
                why = _call_boundary(code, e, x)
                kind = "call"
                if why is not None and e[0] != x[0] and not _coroutine_code(code, e[0])[0] \
                        and not _coroutine_code(code, x[0])[0] and _common_sync_caller(code, e[0], x[0]) is not None:
                    continue                    # one synchronous caller makes both calls, and neither suspends
                if why is None:
                    r = _loop_positive(code, _span_windows(code, (e[0], e[1], None), (x[0], x[1], None)))
                    if r[0] is False:
                        continue
                    why, kind = r[1] or "a suspension point may lie between them", "suspend"
                out[lab] = f"{e[0]}:{e[1]} to {x[0]}:{x[1]}: {why}"
                if kinds is not None:
                    kinds[lab] = kind
                break
            if lab in out:
                break
    return out


def _whole_calls_kind(spec: Path, cfg: Path, run: TLCRun, mod, pc_var: str, threads: list[str], fn_of: dict, related,
                      index: CodeIndex, deployment=None, library=None, step_actions=(), loop_bounds=None) -> dict:
    """``loop_bounds``: labels at which a task of one event loop may suspend inside its call
    (``_loop_suspend_labels``), taken as call boundaries: a loop task's call spans its awaits. The reason names them.
    """
    r = _whole_calls_kind_(spec, cfg, run, mod, pc_var, threads, fn_of, related, index, deployment=deployment,
                           library=library, step_actions=step_actions, loop_bounds=loop_bounds)
    moved = r.get("loop_boundaries")
    if moved:
        r["reason"] += (f" (labels where a task of one event loop may suspend inside its call, taken as call "
                        f"boundaries: " + "; ".join(f"{l} ({loop_bounds[l]})" for l in moved) + ")")
    return r


def _whole_calls_kind_(spec: Path, cfg: Path, run: TLCRun, mod, pc_var: str, threads: list[str], fn_of: dict, related,
                       index: CodeIndex, deployment=None, library=None, step_actions=(), loop_bounds=None,
                       plain: bool = False) -> dict:
    """The kind of a confirmed counterexample, decided in the model: what does the failure
    need — one thread, or two? A label must hold for every way the failure can occur, so TLC re-checks the spec
    with each thread running **whole calls**: once a thread has started a call (it is at a label inside one,
    ``_call_boundaries``), no other thread moves while it can (a new variable holds the thread inside its call; a
    thread blocked inside its call lets the others run, as a blocking call does). Labels that may or may not be
    call boundaries are taken both ways: inside a call (*strict*: fewer behaviours) to show the failure needs no
    switch, at a boundary (*permissive*) to show it needs one. Returns {kind, reason, order?, inside?, ambiguous?}:

    - **race**: TLC finds no violation with whole calls (permissive), and a second run shows every step of the
      model moves some thread's pc (so ruling interleaving inside calls out removed only that); or TLC still
      reaches the violation with whole calls (strict; ``order``: the threads in the order their calls start in
      that behaviour) while one thread alone does not reach it (a further run in which only one thread ever
      moves): the failure needs two threads in this schedule, with no thread switch inside a call.
      Schedule-dependence with two threads is a race, not an ordering defect;
    - **deterministic**: one thread; or the violation is reached with whole calls and with one thread alone (the
      single-mover run): the failure is shown single-threaded. "Fails in every serial order" alone does not make
      it one: every order of two threads can fail, each for schedule reasons (the lost stop);
    - **undetermined**: the re-check cannot run (labels or locations not readable, TLC unavailable, an error, a
      timeout), or the answer turns on a label that may or may not be a call boundary; with the reason. Never a
      guessed race.

    ``ordering`` survives only for tasks of one event loop (the one-loop relabel below, ``_plain_order_kind``):
    their order is the loop's, not a race.

    ``plain``: only ask whether the violation is reached in a PLAIN serial order of whole
    calls: no thread moves while another is inside a call, not even when that one is blocked there (no escape), and
    no label is taken as a boundary except real ones and ``loop_bounds`` (pass only separate-call labels).
    {kind: "plain", order} when TLC reaches it, else {kind: None, reason}."""
    from .checker.tlc import run_tlc
    from .tla.cfg import TlcConfig
    if len(threads) == 1:
        return {"kind": KIND_DETERMINISTIC, "reason": f"the counterexample has one thread ({threads[0]}): it needs "
                                                      "no interleaving"}

    def undetermined(why: str) -> dict:
        return {"kind": KIND_UNDETERMINED, "reason": f"whether the failure needs a thread switch inside a call was "
                                                     f"not decided: {why}"}
    if run.outcome not in ("invariant", "property", "deadlock"):
        return undetermined(f"TLC outcome {run.outcome}")
    if run.outcome != "deadlock" and not re.fullmatch(r"\w+", run.violated or ""):
        return undetermined(f"the violated property {run.violated!r} is not a plain name")
    cb = _call_boundaries(mod, run, pc_var, fn_of, related)
    if isinstance(cb, str):
        return undetermined(cb)
    mid, bound, amb, unlocated = cb
    moved = sorted((mid | amb) & set(loop_bounds or ()))
    if moved:
        mid, amb, bound = mid - set(moved), amb - set(moved), bound | set(moved)
    conf_note = ""
    if unlocated:
        names = "; ".join(f"{n} (labels {', '.join(ls)})" for n, ls in sorted(unlocated.items()))
        either = sorted({l for ls in unlocated.values() for l in ls} & amb)
        conf_note = (f"; confidence: {names} {'has' if len(unlocated) == 1 else 'have'} no location in a "
                     f"project function, so the label rests on the located actions' labels"
                     + (f", with {', '.join(either)} taken either way" if either else ""))
    # every action the counterexample runs must be one whose pc labels were read: an action of an instantiated
    # module (a composition's C!Step) is not, and with its labels unread the constraint would rule nothing out
    unread = sorted({a for a in step_actions if a not in mod.definitions
                     or not re.search(rf"\b{re.escape(pc_var)}\s*'", mod.definitions[a].body or "")})
    if unread:
        return undetermined(f"the counterexample's step(s) {', '.join(unread)} are not actions of {spec.name} that "
                            f"assign {pc_var}' (an instantiated module's actions are not read)")
    text = spec.read_text()
    conf = load_cfg(cfg)
    if deployment is not None:
        from .compose.interfaces import apply_profile
        text, conf, _ = apply_profile(text, conf, deployment)
    parts = _spec_parts(mod, conf, run.outcome)
    if isinstance(parts, str):
        return undetermined(parts)
    init, nxt, sub = parts
    ends = [m.start() for m in re.finditer(r"^={4,}\s*$", text, flags=re.M)]
    if not ends:
        return undetermined("the module has no closing ==== line")
    pv = pc_var

    def module(inside: set[str], escape: bool = True) -> str:
        mids = "{" + ", ".join(_tla_str(l) for l in sorted(inside)) + "}"
        esc = " \\/ ~DxeEn__(dxe_u)" if escape else ""       # a thread blocked inside its call lets the others run
        defs = (f"\n\\* added by deixon confirm_counterexample: each thread runs whole calls\n"
                f"VARIABLE dxe_tok__\n"
                f"DxeMid__(dxe_u) == {pv}[dxe_u] \\in {mids}\n"
                f"DxeMoves__(dxe_u) == {pv}'[dxe_u] # {pv}[dxe_u]\n"
                f"DxeEn__(dxe_u) == ENABLED (({nxt}) /\\ {pv}'[dxe_u] # {pv}[dxe_u])\n"
                f"DxeInit__ == ({init}) /\\ dxe_tok__ = {{}}\n"
                f"DxeNext__ == ({nxt}) /\\ (\\A dxe_u \\in dxe_tok__ : DxeMoves__(dxe_u){esc}) /\\ "
                f"(dxe_tok__' = IF \\E dxe_u \\in DOMAIN {pv} : DxeMoves__(dxe_u) /\\ DxeMid__(dxe_u)' "
                f"THEN {{CHOOSE dxe_u \\in DOMAIN {pv} : DxeMoves__(dxe_u) /\\ DxeMid__(dxe_u)'}} "
                f"ELSE {{dxe_u \\in dxe_tok__ : DxeMid__(dxe_u)'}})\n"
                f"DxeSpec__ == DxeInit__ /\\ [][DxeNext__]_<<{sub}, dxe_tok__>>\n")
        return text[:ends[-1]] + defs + text[ends[-1]:]

    def single() -> str:
        # only one thread ever moves: is the violation reached single-threaded? Steps that
        # move no thread's pc (model bookkeeping, a saturation step) may happen anywhere, as in module().
        # No Cardinality: the spec may not extend FiniteSets. The pairwise clause allows at most one mover
        # per step (the first step included); the token pins that thread for the steps after.
        defs = (f"\n\\* added by deixon confirm_counterexample: only one thread ever moves\n"
                f"VARIABLE dxe_one__\n"
                f"DxeMoves__(dxe_u) == {pv}'[dxe_u] # {pv}[dxe_u]\n"
                f"DxeInit__ == ({init}) /\\ dxe_one__ = {{}}\n"
                f"DxeNext__ == ({nxt}) /\\ (\\A dxe_u \\in DOMAIN {pv} : DxeMoves__(dxe_u) => "
                f"dxe_u \\in dxe_one__ \\/ dxe_one__ = {{}}) /\\ "
                f"(\\A dxe_a, dxe_b \\in DOMAIN {pv} : DxeMoves__(dxe_a) /\\ DxeMoves__(dxe_b) => dxe_a = dxe_b) /\\ "
                f"(dxe_one__' = dxe_one__ \\cup {{dxe_u \\in DOMAIN {pv} : DxeMoves__(dxe_u)}})\n"
                f"DxeSpec__ == DxeInit__ /\\ [][DxeNext__]_<<{sub}, dxe_one__>>\n")
        return text[:ends[-1]] + defs + text[ends[-1]:]
    strict, permissive = module(mid | amb), module(mid)
    attr = text[:ends[-1]] + f"\nDxeAttr__ == [][{pv}' = {pv} => UNCHANGED {sub}]_{sub}\n" + text[ends[-1]:]
    import shutil
    import tempfile
    if library is None:
        from .compose.interfaces import library as _lib
        library = _lib(index, None)

    def check(module_text: str, setup) -> TLCRun:
        out = TlcConfig(**{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                           for k, v in conf.__dict__.items()})
        out.invariants, out.properties = [], []
        setup(out)
        with tempfile.TemporaryDirectory(prefix="dxe-kind-") as d:
            dp = Path(d)
            for f in spec.parent.glob("*.tla"):
                if f.name != spec.name:
                    shutil.copyfile(f, dp / f.name)
            (dp / spec.name).write_text(module_text)
            (dp / cfg.name).write_text(out.render())
            return run_tlc(dp / spec.name, dp / cfg.name, timeout=KIND_TIMEOUT, deadlock=bool(out.check_deadlock),
                           library=library)

    def whole_calls(out):
        out.specification, out.init, out.next = "DxeSpec__", None, None
        out.invariants = [run.violated] if run.outcome == "invariant" else []
        out.properties = [run.violated] if run.outcome == "property" else []
        out.check_deadlock = run.outcome == "deadlock"

    def attributed(out):
        out.properties, out.check_deadlock = ["DxeAttr__"], False

    def ended(r: TLCRun) -> str:
        return f"TLC's re-check ended {r.outcome}" + (f" ({r.violated})" if r.violated else "") + \
            (f": {r.message[:200]}" if r.message else "")

    def violated(r: TLCRun) -> bool:
        return r.outcome == run.outcome and r.violated == run.violated

    target = run.violated or "deadlock freedom"
    inside, either = sorted(mid), sorted(amb)
    where = (f"labels inside a call: {', '.join(inside) or 'none'}"
             + (f"; taken as inside a call too: {', '.join(either)}" if either else ""))
    base = {"inside": inside, "ambiguous": either, **({"loop_boundaries": moved} if moved else {})}
    if plain:
        try:
            r = check(module(mid | amb, escape=False), whole_calls)
        except Refusal as exc:
            return {"kind": None, "reason": f"TLC could not re-check the model ({exc})"}
        if violated(r):
            return {**base, "kind": "plain", "order": _call_order(r, pv, bound)}
        return {**base, "kind": None, "reason": ended(r)}
    try:
        r = check(strict, whole_calls)
        if r.outcome == "clean":
            if amb:
                p = check(permissive, whole_calls)
                if violated(p):
                    return {**base, **undetermined(
                        f"TLC finds no violation of {target} with whole calls when {', '.join(either)} "
                        f"{'is' if len(either) == 1 else 'are'} taken as inside a call, and finds one when "
                        f"{'it is' if len(either) == 1 else 'they are'} taken as call boundaries: the actions entering "
                        "and leaving such a label run in functions the call graph does not relate (separate calls, or "
                        "a call the static facts cannot follow, such as a callback)" + conf_note)}
                if p.outcome != "clean":
                    return {**base, **undetermined(ended(p))}
            a = check(attr, attributed)
            if a.outcome == "clean":
                return {**base, "kind": KIND_RACE,
                        "reason": f"race: with each thread running whole calls (labels inside a call: "
                                  f"{', '.join(inside) or 'none'}{'; and with ' + ', '.join(either) + ' taken either way' if either else ''}), "
                                  f"TLC finds no violation of {target} in the model, so the failure needs a thread "
                                  "switch inside a call" + conf_note}
            if a.outcome == "property" and a.violated == "DxeAttr__":
                stat = _trace_stationary(run, pv)
                if not stat:
                    return {**base, "kind": KIND_RACE,
                            "reason": f"race: with each thread running whole calls (labels inside a call: "
                                      f"{', '.join(inside) or 'none'}{'; and with ' + ', '.join(either) + ' taken either way' if either else ''}), "
                                      f"TLC finds no violation of {target} in the model, so the failure needs a "
                                      f"thread switch inside a call; confidence: model-wide step attribution not "
                                      f"shown (the model has pc-stationary state-changing steps), but every step "
                                      f"of this violating behavior moves a thread's {pv}, so this failure needs "
                                      f"the switch" + conf_note}
                if not _unknown_changers(mod, pv):
                    statcap = _stationary_labels(mod, pv)
                    midamb = mid | amb
                    if all(_step_ok(_pcs(run.trace[i - 1].values, pv), midamb, statcap) for i in stat):
                        return {**base, "kind": KIND_RACE,
                                "reason": f"race: with each thread running whole calls (labels inside a call: "
                                          f"{', '.join(inside) or 'none'}{'; and with ' + ', '.join(either) + ' taken either way' if either else ''}), "
                                          f"TLC finds no violation of {target} in the model, so the failure needs "
                                          f"a thread switch inside a call; confidence: model-wide step attribution "
                                          f"not shown (self-loop labels {', '.join(sorted(statcap)) or 'none'}), but "
                                          f"this violating behavior's {len(stat)} pc-stationary step{'s' if len(stat) != 1 else ''} "
                                          f"{'are' if len(stat) != 1 else 'is'} taken with no thread inside a call "
                                          f"at such a label, so {'they are' if len(stat) != 1 else 'it is'} "
                                          f"another thread's atomic act{'s' if len(stat) != 1 else ''}, and this "
                                          f"failure still needs the switch" + conf_note}
                return {**base, **undetermined(
                    f"TLC finds no violation of {target} with whole calls, but a step of the model moves no "
                    f"thread's {pv} and changes state, so it belongs to no thread's call, and ruling interleaving "
                    "inside calls out may have removed it")}
            return {**base, **undetermined(ended(a))}
        if not violated(r):
            return {**base, **undetermined(ended(r))}
        order = _call_order(r, pv, bound)
        seen = (f"TLC still reaches a violation of {target} with each thread running whole calls ({where}; calls "
                f"start in order {', '.join(order) or 'none'}), so no thread switch inside a call is needed")
        out = {**base, "order": order}
        s = check(single(), whole_calls)
        if violated(s):
            movers = _call_order(s, pv, bound)
            one = f"only thread {movers[0]} moves in it" if movers else "no thread moves in it"
            return {**out, "kind": KIND_DETERMINISTIC,
                    "reason": f"{seen}; and one thread alone reaches the violation ({one}), so the failure is "
                              "shown single-threaded: a deterministic defect" + conf_note}
        if s.outcome != "clean":
            return {**out, **undetermined(ended(s))}
        return {**out, "kind": KIND_RACE,
                "reason": f"race: {seen}; but one thread alone does not reach the violation, so the failure "
                          f"needs two threads in this schedule (calls start in order {', '.join(order) or 'none'}): "
                          "a race that needs no thread switch inside a call" + conf_note}
    except Refusal as exc:
        return {**base, **undetermined(f"TLC could not re-check the model ({exc})")}


def _callback_threads(code: _Code, project, steps: list, locs: dict, ok: set, final_pcs: dict,
                      threads) -> dict[str, str]:
    """Thread -> why it runs a CALLBACK the loop invokes (not a call the application makes): for a project loop, a
    step in a callable handed to it (``_project_callback_fns``); for an asyncio loop, a step reached from a done
    callback of an asyncio task or future (``_loop_callback``). Such a thread's place in the order is the loop's
    (its events'), never one caller's choice."""
    cbs = _project_callback_fns(code, project[1]) if project is not None else {}
    out: dict[str, str] = {}
    for t in threads:
        funcs = [locs[st.step].func for st in steps if st.thread == t and st.step in ok]
        lab = final_pcs.get(t, "").lower()
        if lab in ok and lab in locs:
            funcs.append(locs[lab].func)
        for f in funcs:
            if f in cbs:
                out[t] = f"{f} is {cbs[f]}"
                break
            if project is None:
                cb = next((_loop_callback(code, code.facts.context(c)) for c in code.facts.contexts_reaching(f)
                           if _loop_callback(code, code.facts.context(c))), None)
                if cb:
                    out[t] = f"{f} runs as {cb}"
                    break
    return out


def _plain_order_kind(code: _Code, spec: Path, cfg: Path, run: TLCRun, mod, pc_var: str, kind_threads, fn_of, related,
                      index, deployment, library, step_actions, call_bounds: dict, ck: dict, one_loop: str, project,
                      steps, locs, ok, final_pcs, on_loop) -> tuple[str, str, list]:
    """The kind of a confirmed
    one-loop failure that the whole-call re-check labelled a scheduling race (whole calls in some order reach it;
    formerly ``ordering``). It is ``deterministic`` when

    - only one thread moves in the violating behaviour of whole calls (``ck``'s order): the other tasks are not
      needed at all (say the application's one synchronous ``SSLIOStream.connect`` strands its handshake future;
      the loop task never moves); or
    - a PLAIN serial order of whole calls reaches the violation (``_whole_calls_kind_(plain=True)``: no thread moves
      while another is inside a call, blocked or not, and a label is a boundary only between separate calls, never
      at a suspension inside one), and every thread that moves in it makes calls the application makes, not
      callbacks the loop invokes (``_callback_threads``): one caller making these calls in this order is enough
      (say ``f = ev.wait(); ev.clear(); ev.set()``).

    Otherwise it stays ``ordering``: the failure needs a task paused at a suspension inside its call, or the loop's
    choice of when a callback runs. Returns (kind, reason, order)."""
    order = ck.get("order") or []
    what = (f"callbacks of project event loop {project[0][len('loop:'):]} (@loop {one_loop})" if project is not None
            else f"tasks of one event loop (@loop {one_loop})")
    if order and len(set(order)) == 1:
        return ("deterministic", f"{ck['reason']}; but only thread {order[0]} moves in that behaviour of whole calls: "
                                 f"one caller making these calls is enough, and the other {what} are not needed, so "
                                 "it is a deterministic defect, not an ordering one", order)
    pk = _whole_calls_kind_(spec, cfg, run, mod, pc_var, kind_threads, fn_of, related, index, deployment=deployment,
                            library=library, step_actions=step_actions, loop_bounds=call_bounds, plain=True)
    if pk.get("kind") != "plain":
        return ("ordering", f"{ck['reason']}; and no plain serial order of whole calls (no task inside a call while "
                            f"another moves) reaches it ({pk.get('reason')}): it needs the loop's interleaving", order)
    porder = pk.get("order") or []
    cbt = _callback_threads(code, project, steps, locs, ok, final_pcs, sorted(set(porder)))
    if cbt:
        return ("ordering", f"{ck['reason']}; a plain serial order of whole calls reaches it (calls start in order "
                            f"{', '.join(porder)}), but it includes callbacks the loop invokes ("
                            + "; ".join(f"thread {t}: {w}" for t, w in sorted(cbt.items()))
                            + "), whose place in the order is the loop's, not one caller's", order)
    return ("deterministic", f"{ck['reason']}; but a plain serial order of whole calls reaches it (calls start in "
                             f"order {', '.join(porder)}; no task is inside a call while another moves), each a call "
                             f"the application makes: one caller making these calls in this order is enough, so it "
                             f"is a deterministic defect among {what}, not an ordering one", porder)


def _located(locs):
    def located(step):
        loc = locs.get(step)
        return (loc.file, loc.line, loc.func) if loc is not None and loc.func else None
    return located


def _branch_checks(code, mod, steps, locs, trace, pc_var: str) -> list:
    """``branches.branch_checks`` and ``flow_checks`` for a Python confirmation, over the query
    interface's Python answers. The conjunct/comparison/call/callee/loop checks are Python-only too: other
    languages need their own calibration before enabling."""
    from .branches import branch_checks, callee_checks, call_checks, comparison_checks, conjunct_checks, \
        flow_checks, g1_window_checks, loop_entry_checks
    from .queries import PythonQueries
    q = PythonQueries(code)
    return branch_checks(q, mod, steps, _located(locs), trace, pc_var=pc_var) + \
        conjunct_checks(q, mod, steps, _located(locs), trace, pc_var=pc_var) + \
        comparison_checks(q, mod, steps, _located(locs), trace, pc_var=pc_var) + \
        call_checks(q, mod, steps, _located(locs), trace, pc_var=pc_var) + \
        callee_checks(q, mod, steps, _located(locs), trace, pc_var=pc_var) + \
        loop_entry_checks(q, mod, steps, _located(locs), trace, pc_var=pc_var) + \
        flow_checks(q, mod, steps, _located(locs), pc_var=pc_var) + \
        g1_window_checks(q, mod, steps, _located(locs), trace, pc_var=pc_var)


def _branch_notes(code, mod, steps, locs, pc_var: str) -> dict:
    """``branches.branch_notes`` for a Python confirmation, over the query interface's Python answers."""
    from .branches import branch_notes
    from .queries import PythonQueries

    def located(step):
        loc = locs.get(step)
        return (loc.file, loc.line, loc.func) if loc is not None and loc.func else None
    try:
        from .branches import flow_checks
        q = PythonQueries(code)
        out = branch_notes(q, mod, steps, located, pc_var=pc_var)
        flow_checks(q, mod, steps, located, pc_var=pc_var, notes=out["notes"])     # a decided "no"
        return out
    except Exception as exc:            # a report, never a verdict: a fault here must not cost the confirmation
        return {"notes": [], "error": f"{type(exc).__name__}: {exc}"}


def confirm_counterexample(index: CodeIndex, run: TLCRun, spec: str | Path, cfg: str | Path, *,
                           runtime: str = "unknown", answers=None, facts=None, pc_var: str = "pc",
                           subject: str | None = None, deployment=None, library=None,
                           gil_profile: str | None = None) -> Confirmation:
    """Check a TLC counterexample against the code, statically (module docstring). ``answers``: the
    person's sharing answers (a ``SharingAnswers`` or {owner: record}); ``facts``: precomputed
    concurrency facts of ``index`` (computed when omitted). ``deployment`` (a ``DeploymentModel``) and
    ``library`` (TLC's module directories) are how the spec was checked: a switch check that would refute
    re-checks the model with its pause ruled out (``_pause_needed``), bound the same way; when they are
    omitted, the spec as written and the index's interface library are used, and the result says so."""
    if runtime not in RUNTIMES:
        raise ConfirmRefused(f"runtime must be one of {', '.join(RUNTIMES)}, got {runtime!r}")
    if gil_profile not in (None, "warmed", "unwarmed"):
        raise ConfirmRefused(f"gil_profile must be 'warmed', 'unwarmed' or None, got {gil_profile!r}")
    if run.outcome not in ("invariant", "property", "deadlock") or not run.trace:
        raise ConfirmRefused(f"there is no counterexample to confirm (TLC outcome: {run.outcome})")
    spec, cfg = Path(spec), Path(cfg)
    mod, conf = load_module(spec), load_cfg(cfg)
    if run.outcome == "invariant" and run.violated not in conf.invariants:
        raise ConfirmRefused(f"TLC reported {run.violated!r}, which {cfg.name} does not declare as an invariant")
    if run.outcome == "property" and run.violated not in conf.properties:
        raise ConfirmRefused(f"TLC reported {run.violated!r}, which {cfg.name} does not declare as a property")
    if facts is None:
        from .index.concurrency import concurrency_facts
        facts = concurrency_facts(index)
    if getattr(facts, "_engine", None) is None:
        raise ConfirmRefused("the concurrency facts carry no analysis to query")
    answers = answers.all() if hasattr(answers, "all") else dict(answers or {})
    code = _Code(index, facts)
    code.gil_profile = gil_profile
    from .queries import PythonQueries
    queries = PythonQueries(code)          # the confirmation questions as an interface (queries.py)
    steps = schedule_of(run, mod, pc_var=pc_var)
    if not steps:
        raise ConfirmRefused("the counterexample has no thread step to confirm")
    one_actor = {st.thread for st in steps} == {ONE_ACTOR}      # a one-actor run
    points: dict[str, Point] = step_points(index.root, spec, mod)

    uncertain, reasons_refuted, assumptions, depends = [], [], [], []
    diagnostics: list[dict] = []          # Post-decision hints; never feeds a verdict
    derived_diag: set = set()             # Variables already given a derived-state hint
    timing_diag: set = set()              # Steps already given an effect-timing hint
    # -- locations
    locs: dict[str, _Loc] = {}
    for st in steps:
        if st.step in locs or st.step not in points:
            continue
        p = points[st.step]
        locs[st.step] = _Loc(st.step, p.file, p.line, facts.function_at(p.file, p.line), p.source)
    final_pcs = _pcs(run.trace[-1].values, pc_var)
    for lab in set(final_pcs.values()):
        if lab.lower() in points and lab.lower() not in locs:
            p = points[lab.lower()]
            locs[lab.lower()] = _Loc(lab.lower(), p.file, p.line, facts.function_at(p.file, p.line), p.source)
    missing = sorted({st.step for st in steps} - set(locs))
    if missing:
        uncertain.append(f"step(s) {', '.join(missing)} have no location (@at tag or {spec.stem}.points.json): "
                         "they cannot be checked against the code")
        # (anchor bucket): name each unlocated step and where to anchor it. Post-decision only:
        # an unlocated step is never silently anchored at its @code function (steps of one function
        # would share the anchor and collapse the switch windows between them toward refutation).
        by_lower = {n.lower(): n for n in mod.definitions}
        for name in missing:
            d = mod.definitions.get(by_lower.get(name, ""), None)
            refs = list(d.tags.code) if d is not None else []
            diagnostics.append(
                {"step": name, "status": "uncertain", "shape": "unlocated-step",
                 "code": ", ".join(refs) if refs else None,
                 "hint": f"step {name} has no location, so nothing about it can be checked against "
                         f"the code: give its action an @at tag (file: fragment within Function) or "
                         f"a {spec.stem}.points.json entry"
                         + (f"; its @code names {refs[0]} — anchor it at the line of that function "
                            "the step models" if refs else
                            "; the action carries no @code either — name the function it models "
                            "first, then anchor it there")})
    outside = sorted(l.step for l in locs.values() if l.func is None)
    if outside:
        uncertain.append(f"location(s) of {', '.join(outside)} are not inside a project function")
    ok = {s for s, l in locs.items() if l.func is not None}
    # the person's option and scope answers (deploy/effects.py, ``facts.deployment``): a step whose code does not run
    # under them (a branch an answered option value excludes, code only that branch uses, a module or class the
    # deployment never uses) cannot happen, so the counterexample is refuted, citing the answer; a step in a branch
    # whose guard reads an answered option but cannot be evaluated unambiguously is uncertain and depends on the
    # option's question. Nothing is checked without such an answer
    dep_checks: list[Check] = []
    dep = getattr(facts, "deployment", None) or {}
    if dep:
        from .deploy.effects import step_check
        for s_ in sorted(ok):
            l_ = locs[s_]
            r_ = step_check(dep, l_.func, l_.file, l_.line)
            if r_ is not None:
                dep_checks.append(Check("deployment", r_[0], f"step {s_} ({l_.file}:{l_.line}, {l_.func}): {r_[1]}",
                                        {"step": s_, **r_[2]}))
                if r_[0] == "uncertain":
                    depends.append(f"option:{r_[2]['option']}: whether the guard excludes step {s_} under the "
                                   f"answered value: the code reads the name ambiguously, so which setting the answer "
                                   f"means is the person's to say (answer_question option:{r_[2]['option']})")
    # a thread's final pc label is where its last step's region ends: one that names no located action leaves the
    # end unknown, and reading the region to the function's exit confirmed a race on the wrong window
    # (a label "register" for an action MRegister, say). Say so; never pass silently.
    last_of_thread = {st.thread: st for st in steps}
    actions = {n.lower(): n for n in mod.definitions}
    for t, st in sorted(last_of_thread.items()):
        lab = final_pcs.get(t)
        if lab is None or st.step not in ok:
            continue
        low = lab.lower()
        if low in TERMINAL_PCS or low == st.step or low in locs:
            continue
        named = (f"names action {actions[low]}, which has no location (@at tag or {spec.stem}.points.json)"
                 if low in actions else "names no action of the spec")
        guard = re.compile(rf"\b{re.escape(pc_var)}\s*\[[^\]]*\]\s*=\s*\"{re.escape(lab)}\"")
        enabled = sorted(n for n, d in mod.definitions.items() if guard.search(d.body or ""))
        hint = (f" (the label enables {enabled[0]}: name it {enabled[0].lower()!r})"
                if len(enabled) == 1 else "")
        uncertain.append(f"thread {t}'s final pc label {lab!r} {named}: where its last step ({st.step}, "
                         f"{locs[st.step].file}:{locs[st.step].line}) ends is unknown, so its region was read to "
                         f"the end of {locs[st.step].func} and its pause window was not bounded. Name the label after "
                         f"the action the thread runs next (its lower-case name){hint}, or use a terminal label (done, "
                         "finished, ...) if the thread stops there")

    # -- threads and their contexts
    threads = sorted({st.thread for st in steps})
    tctx: dict[str, set[str]] = {}
    for t in threads:
        funcs = sorted({locs[st.step].func for st in steps if st.thread == t and st.step in ok})
        reach = {f: queries.contexts(f) for f in funcs}        # reachability through the query interface
        known = [r for r in reach.values() if r]
        inter = set.intersection(*known) if known else set()
        if known and not inter:
            loop = _loop_context(code, reach)
            if loop is not None:
                inter, why = loop
                assumptions.append(f"thread {t}: {why}")
            else:
                uncertain.append(f"thread {t}'s steps are reached from different execution contexts; it may stand "
                                 "for more than one thread of the code")
                inter = set.union(*known)
        unreached = [f for f, r in reach.items() if not r]
        if unreached and inter:
            assumptions.append(f"{', '.join(unreached)} is reached by no execution context in the static facts (a "
                               f"call they could not resolve); assumed to run where thread {t}'s other steps run "
                               f"({', '.join(sorted(inter))}), with no lock held on entry")
        tctx[t] = inter

    # -- one event loop: threads a ``@loop`` tag declares tasks of one event loop, checked against the
    # code (``_loop_check``); never trusted. Without the tag nothing changes.
    # a tag's thread set beyond the evaluator (a set-builder, an operator from another module) is asked of TLC with
    # the cfg's constants
    decl, loop_problems = _loop_decls(
        mod, conf, set(final_pcs) | set(threads),
        tlc=lambda what: _tlc_loop_ids(spec, cfg, what, deployment=deployment, library=library, index=index))
    loop_checks: list[Check] = [Check("loop", "uncertain", pr, {}) for pr in loop_problems]
    on_loop: dict[str, str] = {}
    loop_deps: list[str] = []
    projects: dict[str, tuple[str, dict]] = {}     # accepted project-loop names
    if decl and not loop_problems:
        lc, on_loop, la, loop_deps = _loop_check(code, decl, steps, locs, ok, final_pcs, deployment, projects)
        loop_checks += lc
        assumptions += la

    def same_loop(a: str, b: str) -> str | None:
        return on_loop.get(a) if on_loop.get(a) is not None and on_loop.get(a) == on_loop.get(b) else None

    # -- project event loops: the functions of a pause that keep the thread rules
    # (a cross-thread entry is not one-loop): a hand-off method the facts list as a cross-thread entry (a thread
    # context reaches it, or it is public and takes a lock), or any function a thread, pool or greenlet context reaches
    pl_thread_ruled: set[str] = set()       # threads of a pause judged by the thread rules for that reason

    def project_cross(lp: str, funcs) -> str | None:
        cid, info = projects[lp]
        cross = {x["function"]: x["why"] for x in info.get("cross_thread") or ()}
        for f in sorted({f for f in funcs if f}):
            if f in cross:
                return f"{f} is a cross-thread entry of {cid[len('loop:'):]} ({cross[f]})"
            threads = sorted(c for c in facts.contexts_reaching(f) if c != cid and (
                _threadlike(facts.context(c)) or getattr(facts.context(c), "loop_thread", False)))
            if threads:
                return f"{f} is also reached from {', '.join(threads)}, which is not the loop's thread"
        return None

    def next_loc(st: _Step) -> _Loc | None:
        nxt = next((x for x in steps[st.k + 1:] if x.thread == st.thread), None)
        if nxt is not None:
            return locs.get(nxt.step) if nxt.step in ok else None
        lab = final_pcs.get(st.thread, "").lower()
        return locs.get(lab) if lab in ok and lab != st.step else None

    # -- effects, per step, by each variable's kind
    kinds = mod.variable_kinds()
    kind_of = {v: (ks[0] if len(ks) == 1 else "conflict" if ks else "unclassified")
               for v, ks in kinds.items() if v != pc_var}
    maps = {v: _map_variable(code, mod, v) for v, k in kind_of.items() if k == "python-state"}
    exts = {v: _external_calls(code, mod, v) for v, k in kind_of.items() if k == "external"}
    not_compared: dict[str, list[tuple[int, str]]] = {v: [] for v in kind_of}
    effects: list[Check] = []
    # (diagnostics and its dedupe sets are initialised with the locations section, above)
    first_access: dict[int, tuple] = {}
    last_access: dict[int, tuple] = {}
    step_segs: dict[int, list] = {}
    step_states: dict[int, set[str]] = {}
    unreaching: dict[int, bool] = {}
    for st in steps:
        if st.step not in ok:
            continue
        a, b = locs[st.step], next_loc(st)
        segs, how = _segments(code, a, b)
        step_segs[st.k] = segs
        written, unresolved, ran = _region_writes(code, segs)
        gen_writes: list | None = None          # writes through a generator, computed when needed
        region = f"{a.file}:{a.line} ({a.func}) to " + (f"{b.file}:{b.line} ({b.func})" if b else "its function's exit")
        mentioned = set()
        for v in st.mentions:
            m = maps.get(v)
            if m is not None:
                mentioned |= m.states
        step_states[st.k] = mentioned
        last = _accesses_in(code, segs, mentioned, last=True,
                            reach=(b.func, b.line) if b is not None else None) if mentioned else None
        first = _accesses_in(code, segs, mentioned, last=False) if mentioned else None
        if last is not None:
            last_access[st.k] = last
        elif mentioned and _accesses_in(code, segs, mentioned, last=True) is not None:
            unreaching[st.k] = True             # mapped, but every access is on a branch that cannot go on
        if first is not None:
            first_access[st.k] = first
        if st.k not in last_access and mentioned:
            bound = _binding_access(code, a, mentioned)
            if bound is not None:
                last_access[st.k] = bound
        for v in st.mentions:
            if kind_of.get(v) == "external" and v not in st.changed:
                not_compared[v].append((st.k, f"step {st.k} ({st.thread} {st.step}) reads it only: not checked (reads are "
                                       "not required)"))
        if one_actor:
            # one actor's step that leaves an @code variable unchanged must not write it: the spec's claim is
            # that this step does not set it (a variant entry that skips a field)
            for v in sorted(set(mod.variables) - set(st.changed) - {pc_var}):
                m = maps.get(v)
                if kind_of.get(v) != "python-state" or m is None or m.problem:
                    continue
                hit = sorted(m.states & written)
                if hit:
                    effects.append(Check("effects", "mismatch", f"step {st.k} ({st.action}) leaves {v} unchanged, but "
                                         f"its region ({region}) writes {', '.join(hit)}", {"step": st.k, "variable": v}))
        if not st.changed:
            effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) changes no variable but "
                                 f"{pc_var}", {"step": st.k}))
            continue
        for v in st.changed:
            k = kind_of.get(v, "unclassified")
            if k in ("unclassified", "conflict", "unclassifiable"):
                if k == "unclassified":
                    why = f"variable {v} carries no @code, @external or @ghost tag (it is unclassified)"
                elif k == "unclassifiable":
                    why = (f"variable {v} is marked @unclassifiable ({_excuse(mod, v)}): the author says no tag form "
                           "reaches it")
                else:
                    why = f"variable {v} carries two kinds ({' and '.join(kinds[v])}), which the lint refuses"
                effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}): {why}, so its "
                                     "writes cannot be matched to the code", {"step": st.k, "variable": v}))
                continue
            if k == "external":
                effects.append(_external_check(code, st, v, exts[v], segs, unresolved, region, how, assumptions))
                continue
            m = maps[v]
            if m.problem:
                effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}): {m.problem}",
                                     {"step": st.k, "variable": v}))
                # a derived-form tag (:iter/:tmp/:len) the code never produces
                # as tagged: the variable stands for a value derived from state, which is not itself
                # code state. Post-decision only, like the write-site diagnostics: it never feeds a verdict.
                from .skeleton.tagged_forms import split_view
                tags = mod.declaration_tags.get(v)
                for ref in (tags[1].code if tags else []):
                    if split_view(ref)[1] is not None and v not in derived_diag:
                        derived_diag.add(v)
                        diagnostics.append(
                            {"step": st.k, "variable": v, "status": "uncertain", "shape": "derived-state",
                             "tag": ref,
                             "hint": f"variable {v} is tagged to derived state ({ref}) the code never "
                                     "produces as tagged: a value derived from state is not itself code "
                                     "state, so its writes cannot be matched. If it is bookkeeping "
                                     "derived from other state, mark it @ghost and let its steps follow "
                                     "the state it derives from; if the derived value itself matters, "
                                     "model it explicitly with the steps that compute it"})
                continue
            if m.forms or m.calls:
                fc = _form_effect(code, st, v, m, segs, b, unresolved, region, how, assumptions)
                if fc is not None:
                    effects.append(fc)
                    continue
            exact = m.states & written
            loc_hit = [f"{fq}.{n}" for fq, n in m.locals for (q, lo, hi) in segs
                       if _closes_over(code, q, fq, n) and code.local_writes(q, n, lo, hi)]
            if not loc_hit and m.locals:
                # through a function the region calls: a nested function that closes over the local
                loc_hit = [f"{fq}.{n}" for fq, n in m.locals for g in sorted(set(ran))
                           if g != fq and g.startswith(fq + ".") and _closes_over(code, g, fq, n)
                           and code.local_writes(g, n, 0, 10 ** 9)]
            tl = sorted(s_ for s_ in exact if _is_threadlocal(code, s_))
            if tl and len(tl) == len(exact) and not loc_hit:
                # an attribute of a threading.local: each OS thread holds its own. Shared by the
                # model's threads only when they are tasks of one event loop (one thread); otherwise not shown
                apart = sorted({x.thread for x in steps if x.thread != st.thread and not same_loop(x.thread, st.thread)
                                and v in _touches(mod, x.action)})
                if apart:
                    effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}) writes {v}: "
                                         f"the code from {region} writes {', '.join(tl)}, which holds a threading.local "
                                         f"(each OS thread has its own); thread(s) {', '.join(apart)} also use {v} and "
                                         f"are not declared tasks of one event loop with thread {st.thread} (@loop), "
                                         "so whether they see this write is not shown",
                                         {"step": st.k, "variable": v, "how": how, "threadlocal": True}))
                    continue
                lp = on_loop.get(st.thread)
                effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}: the code "
                                     f"from {region} writes {', '.join(tl)}, an attribute of a threading.local (one per "
                                     "OS thread" + (f"; every task of event loop {lp} runs on its one thread and shares "
                                                    "it)" if lp else ")"),
                                     {"step": st.k, "variable": v, "how": how, "threadlocal": True}))
                continue
            if exact or loc_hit:
                effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}: the code "
                                     f"from {region} writes {', '.join(sorted(exact) + loc_hit)}",
                                     {"step": st.k, "variable": v, "how": how}))
                continue
            # through a generator created in the region and iterated by a call there (say
            # ``self.requeue_messages(m for _, m in iter_queue(self.delay_queue))``, whose ``get_nowait()`` runs
            # when the broker consumer's ``requeue()`` iterates it): its body runs inside that call
            if m.states and gen_writes is None:
                gen_writes = _generator_writes(code, segs)
            gen_hits = [g for g in gen_writes or () if (m.states | {_canonical(code, s_) for s_ in m.states}) & g.states] \
                if m.states else []
            gen_yes = [g for g in gen_hits if g.consumed == "yes"]
            if gen_yes:
                g = gen_yes[0]
                effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}: the code "
                                     f"from {region} creates the generator `{g.text}` ({g.func}, line {g.line}), "
                                     f"whose body writes {', '.join(sorted(m.states & g.states) or sorted(g.states))} "
                                     f"when it runs; {g.how}",
                                     {"step": st.k, "variable": v, "how": how, "generator": f"{g.func}:{g.line}"}))
                assumptions.append(f"{v}: written by the body of the generator `{g.text}` ({g.func}, line {g.line}), "
                                   f"which runs when it is iterated: {g.how}"
                                   + (f"; the call's other candidate(s) {', '.join(g.others)} do not iterate it, "
                                      "so with those the write does not happen" if g.others else ""))
                continue
            if m.sync:
                # a Condition's waiters, an Event's flag, a Semaphore's counter: changed by calls on the object
                # (wait, notify, set, clear, acquire, release) and by ``with`` on it, never by attribute writes
                ops = _region_sync_ops(code, segs, m.sync)
                if ops:
                    f_, what, ln = ops[0]
                    effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}, which "
                                         f"stands for the state of the {m.sync_kind} "
                                         f"{', '.join(sorted(m.sync))}: the code from {region} {what} ({f_}, line {ln})",
                                         {"step": st.k, "variable": v, "how": how, "sync": m.sync_kind}))
                    continue
                # a wait()/notify() ON the step's own line or its next location's line: the region stops before
                # the next location, but the thread joins (or wakes) the waiters inside that call
                bops = _boundary_sync_ops(code, [a, b], m.sync)
                if bops:
                    f_, what, ln = bops[0]
                    at = "the step's own location" if ln == a.line and f_ == a.func else "the thread's next location"
                    effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}, which "
                                         f"stands for the state of the {m.sync_kind} "
                                         f"{', '.join(sorted(m.sync))}: the code {what} at {at} ({f_}), and the "
                                         f"thread changes the waiters inside that call",
                                         {"step": st.k, "variable": v, "how": how, "sync": m.sync_kind,
                                          "boundary": True}))
                    assumptions.append(f"{v}: matched by the {m.sync_kind} call on line {ln} ({f_}), at a step "
                                       "boundary; the thread changes the waiters inside that call, which the model "
                                       "splits between two steps")
                    continue
            if m.locks:
                # who holds a lock: the code changes it by acquiring and releasing, which are calls, never
                # attribute writes (otherwise lock-holder variables could never match)
                ops = _region_lock_ops(code, segs, m.locks)
                if ops:
                    f_, what, ln = ops[0]
                    effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}, which "
                                         f"stands for who holds the lock {', '.join(sorted(m.locks & set(_lock_uses(code))) or sorted(m.locks))}: "
                                         f"the code from {region} {what} ({f_}, line {ln})",
                                         {"step": st.k, "variable": v, "how": how, "lock": True}))
                    continue
            # A coarse tag (a function, class or module) is matched by the region writing state of it or
            # running the function, but only when the variable names no attribute: an attribute tag says
            # which state it is, and a write of another attribute is not a write of it (a
            # function's write of another attribute must not satisfy a variable tagged with one).
            coarse = set() if m.attrs else ((m.coarse & written) or ({f for f in m.functions if f in ran}))
            if coarse:
                effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}: matched "
                                     f"coarsely ({v}'s @code names a function, class or module; the region writes "
                                     f"or runs {', '.join(sorted(coarse))})", {"step": st.k, "variable": v,
                                                                               "coarse": True}))
                assumptions.append(f"{v} is tagged with a function, class or module rather than its state; its "
                                   "writes were matched coarsely")
                continue
            # a write of the same attribute name on a receiver whose class the facts do not know (an element
            # of a container, an untyped parameter): it may be the variable's state or another object's
            loose = _untyped_writes(code, segs, m.attrs) if m.attrs else []
            if loose:
                f_, ln, text = loose[0]
                effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}) writes {v}: the "
                                     f"code from {region} writes no {', '.join(sorted({a for _, a in m.attrs}))} of a "
                                     f"known class, but it writes `{text}` ({f_}, line {ln}) on a receiver whose class "
                                     f"the static facts do not know, so whether that is {v}'s state is not known",
                                     {"step": st.k, "variable": v, "how": how, "untyped": [f"{q_}:{l_}" for q_, l_, _ in loose]}))
                continue
            # a call of a method on a receiver whose class the facts do not know, when a project method of that
            # name writes the variable's state: the receiver may be such an object (uncertain, never a mismatch)
            ucalls = _untyped_calls(code, segs, m.states | m.sync | m.coarse)
            if ucalls:
                f_, ln, text, cands = ucalls[0]
                effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}) writes {v}: the "
                                     f"code from {region} calls `{text}()` ({f_}, line {ln}) on a receiver whose "
                                     f"class the static facts do not know, and {cands} of that name writes "
                                     f"{v}'s state, so whether the call writes it is not known",
                                     {"step": st.k, "variable": v, "how": how,
                                      "untyped_calls": [f"{q_}:{l_}" for q_, l_, _, _ in ucalls]}))
                if m.states:
                    diagnostics.append({"step": st.k, "variable": v, "status": "uncertain",
                                        "sites": _write_sites(code, m.states, segs)})
                continue
            # the write may sit just before this step's anchor, in the code the thread ran after its
            # previous step (say a stop(): `worker = self._workers.pop()` on the line before the
            # `worker.join()` the step is anchored at). That is the model's order too, provided no other
            # thread's step in between touches the state; otherwise the orders differ and it stays a mismatch.
            # (Not when the previous step itself writes v in the model: the one code write is then its,
            # and crediting it to this step too would count it twice.)
            prev = next((x for x in reversed(steps[:st.k]) if x.thread == st.thread), None)
            if prev is not None and prev.k in step_segs and v not in prev.changed:
                pw, _, _ = _region_writes(code, step_segs[prev.k])
                early = sorted(m.states & pw)
                if early:
                    others = [x for x in steps[prev.k + 1:st.k] if x.thread != st.thread]
                    unlocated = [x for x in others if x.k not in step_segs]
                    between = [x for x in others if x.k in step_segs]
                    touch = [x for x in between if _accesses_in(code, step_segs[x.k], set(early), last=False)]
                    if not touch and unlocated:
                        effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}) writes {v}: "
                                             f"the code writes {', '.join(early)} just before this step's anchor, but "
                                             + ", ".join(f"step {x.k} ({x.thread} {x.step})" for x in unlocated)
                                             + " of another thread in between has no location, so whether it touches "
                                             "it is unknown", {"step": st.k, "variable": v}))
                        continue
                    if not touch:
                        effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}: "
                                             f"the code writes {', '.join(early)} just before this step's anchor, "
                                             f"after step {prev.k} ({prev.step}); no other thread's step in between "
                                             "touches it, so the order is the model's", {"step": st.k, "variable": v,
                                                                                       "early": True}))
                        assumptions.append(f"{v}: written just before its step's anchor (in the code after the "
                                           f"thread's previous step), with no other thread touching it in between")
                        continue
                    effects.append(Check("effects", "mismatch", f"abstraction mismatch: step {st.k} ({st.thread} "
                                         f"{st.step}) writes {v}, but the code writes {', '.join(early)} earlier, "
                                         f"after step {prev.k} ({prev.step}), and "
                                         + ", ".join(f"step {x.k} ({x.thread} {x.step})" for x in touch)
                                         + " of another thread touches it in between: the order differs from the "
                                         "model's", {"step": st.k, "variable": v}))
                    continue
            if gen_hits:
                g = gen_hits[0]
                effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}) writes {v}: the "
                                     f"code from {region} creates the generator `{g.text}` ({g.func}, line {g.line}), "
                                     f"whose body writes {', '.join(sorted(m.states & g.states) or sorted(g.states))} "
                                     f"when it runs, but whether it runs there is not known: {g.how}",
                                     {"step": st.k, "variable": v, "how": how, "generator": f"{g.func}:{g.line}"}))
                continue
            target = sorted(m.states) if m.attrs else sorted(m.states | m.coarse | m.functions)
            if unresolved:
                effects.append(Check("effects", "uncertain", f"step {st.k} ({st.thread} {st.step}) writes {v}, and "
                                     f"the code from {region} "
                                     + (f"neither writes nor acquires or releases {', '.join(sorted(m.locks))}"
                                        if m.locks else f"writes none of {', '.join(target or [v])}")
                                     + f" that the facts see; it makes {unresolved} call(s) they could not resolve, "
                                     "which may do so", {"step": st.k, "variable": v}))
                continue
            if m.locks:
                effects.append(Check("effects", "mismatch", f"abstraction mismatch: step {st.k} ({st.thread} "
                                     f"{st.step}) writes {v}, which stands for who holds the lock "
                                     f"{', '.join(sorted(m.locks))}, but the code from {region} never acquires or "
                                     f"releases it ({how})", {"step": st.k, "variable": v}))
                continue
            effects.append(Check("effects", "mismatch", f"abstraction mismatch: step {st.k} ({st.thread} {st.step}) "
                                 f"writes {v}, but the code from {region} never writes "
                                 f"{', '.join(target or [n for _, n in m.locals] or [a for _, a in m.attrs])} "
                                 f"({how})", {"step": st.k, "variable": v}))
            if m.states:
                diagnostics.append({"step": st.k, "variable": v, "status": "mismatch",
                                    "sites": _write_sites(code, m.states, segs)})

    # -- a primed write that leaves the value as it was is still a write the code must make: exempting it
    # would also exempt the second write of a lost update (which stores the value already there), the very
    # step that shows the bug. Say so, so the spec can make a conditional write conditional.
    for i, c in enumerate(effects):
        k_, v_ = c.detail.get("step"), c.detail.get("variable")
        if c.status != "pass" and v_ is not None and k_ is not None and v_ in steps[k_].same:
            st = steps[k_]
            effects[i] = Check("effects", c.status, f"{c.reason}. Step {k_} ({st.thread} {st.step}) primes {v_} but "
                               f"leaves its value as it was: if the code writes {v_} only on some paths, write the "
                               f"spec's update conditionally (IF ... THEN {v_}' = ... ELSE UNCHANGED {v_})",
                               {**c.detail, "same_value": True})

    # -- variables: kind, and what was checked for each
    ghosts_ = sorted(v for v, k in kind_of.items() if k == "ghost")
    if ghosts_:
        assumptions.append(f"ghost variables not compared to the code: {', '.join(ghosts_)}")
        held = _ghost_held_by_the_code(code, mod, ghosts_, steps)
        if held:
            assumptions.append(held)
    uncl = sorted(v for v, k in kind_of.items() if k == "unclassified")
    if uncl:
        uncertain.append(f"unclassified variable(s) {', '.join(uncl)}: their writes cannot be compared to the code; "
                         + CLASSIFY)
    excused = _unclassifiable_line(mod, kind_of)
    if excused:
        uncertain.append(excused)
    clash = sorted(v for v, k in kind_of.items() if k == "conflict")
    if clash:
        uncertain.append(f"variable(s) {', '.join(clash)} carry two kinds (@code, @external, @ghost, "
                         "@unclassifiable); a variable is exactly one")
    variables: list[dict] = []
    if pc_var in mod.variables:
        variables.append({"name": pc_var, "kind": "program-counter", "tags": [],
                          "note": "the per-thread program counter the schedule is read from; not compared to the code",
                          "checked": []})
    for v, k in sorted(kind_of.items()):
        checked = [{"step": c.detail.get("step"), "status": c.status, "reason": c.reason}
                   for c in effects if c.detail.get("variable") == v]
        checked += [{"step": k_, "status": "not checked", "reason": r} for k_, r in not_compared[v]]
        checked.sort(key=lambda x: (x["step"] is None, x["step"] or 0))
        tags = mod.declaration_tags.get(v, (0, None))[1]
        entry = {"name": v, "kind": k if k != "conflict" else "unclassified", "checked": checked}
        if k == "python-state":
            entry["tags"] = list(tags.code)
            entry["note"] = (f"each step's write compared to the code's writes of {', '.join(tags.code)}"
                             + (f" ({maps[v].problem})" if maps[v].problem else ""))
        elif k == "external":
            entry["tags"] = [x.name for x in exts[v]]
            entry["calls"] = [{"name": x.name, "kind": x.kind, "target": x.target} for x in exts[v]]
            entry["note"] = ("a step that writes it must call one of these in its code region (transitively); a "
                             "step that only reads it is not checked")
        elif k == "ghost":
            entry["tags"] = []
            entry["note"] = "checker-only bookkeeping: not compared to the code"
        elif k == "unclassifiable":
            entry["tags"] = []
            entry["reason"] = _excuse(mod, v)
            entry["note"] = (f"marked @unclassifiable: {_excuse(mod, v)}; the author says no tag form reaches it, so "
                             "its writes are not compared to the code (never a pass)")
        else:
            entry["tags"] = []
            entry["note"] = ("carries two kinds (" + " and ".join(kinds[v]) + "), which the lint refuses; "
                             if k == "conflict" else "unclassified: ") + CLASSIFY
        if not checked and k in ("python-state", "external"):
            entry["checked"] = [{"step": None, "status": "not checked", "reason": "no step of the counterexample "
                                 "writes it"}]
        variables.append(entry)

    # -- commuting steps: an interleaving equivalent to one with the thread's step on the other side of the
    # interrupting steps. Footprints are read from the actions' definitions (and the operators they use),
    # UNCHANGED excluded, ghosts excluded (checker bookkeeping: a ghost schedule orders every step, and it is no
    # state of the code); a step that reads another thread's pc conflicts with every step.
    foot_cache: dict[str, tuple | None] = {}

    def footprint(st: _Step):
        if st.action in foot_cache:
            return foot_cache[st.action]
        d = mod.definitions.get(st.action)
        if d is None:
            foot_cache[st.action] = None
            return None
        texts, todo, seen = [], [st.action], set()
        while todo:
            n = todo.pop()
            if n in seen or n not in mod.definitions:
                continue
            seen.add(n)
            body = mod.definitions[n].body
            texts.append(body)
            todo += [x for x in identifiers(body) if x in mod.definitions and x not in seen]
        text = re.sub(r"UNCHANGED\s*(<<.*?>>|\w+)", " ", "\n".join(texts), flags=re.S)
        allv = set(mod.variables) - mod.ghosts()      # ghosts are checker bookkeeping, not code effects
        param = (re.findall(r"\w+", d.params or "") or [None])[0]
        other_pc = bool(re.search(rf"\b{re.escape(pc_var)}\s*\[\s*(?!{re.escape(param)}\s*\])", text)) if param \
            else pc_var in identifiers(text)
        touch = (identifiers(text) & allv) - {pc_var}
        writes = ((primed_variables(text) & allv) - {pc_var}) | set(st.changed)
        foot_cache[st.action] = (writes, touch | writes, other_pc)
        return foot_cache[st.action]

    def code_footprint(x: "_Step"):
        """(written, accessed) state items of the step's code region; None when the step has no region."""
        segs = step_segs.get(x.k)
        if segs is None:
            return None
        acc = []                            # (state, rw): the region's own accesses and its callees' (a function
        for q, lo, hi in segs:              # passed as an argument is not called there)
            acc += [(a["state"], a["rw"]) for a in code.accesses(q) if lo <= a["line"] < hi]
            for _, targets, status in code.calls(q, lo, hi):
                if str(status).startswith("arg:"):
                    continue
                for t in targets:
                    if t in code.fns:
                        acc += [(a["state"], a["rw"]) for f in _called(code, t) for a in code.accesses(f)]
        w = {st_ for st_, rw in acc if rw == "write"}
        return w, {st_ for st_, _ in acc} | w

    def commutes_with(x: "_Step | None", others: list, side: str) -> str | None:
        if x is None or not others:
            return None
        fx = footprint(x)
        if fx is None:
            return None
        cx = code_footprint(x)
        if cx is None:
            return None
        for y in others:
            fy = footprint(y)
            if fy is None or fx[2] or fy[2] or (fx[0] & fy[1]) or (fy[0] & fx[1]):
                return None
            cy = code_footprint(y)          # the code's accesses too: the model may leave a shared item out
            if cy is None or (cx[0] & cy[1]) or (cy[0] & cx[1]):
                return None
        names = ", ".join(f"{y.thread} {y.step}" for y in others)
        touched = ", ".join(sorted(fx[1])) or "nothing but its program counter"
        where = ("its next step" if side == "next" else "this step")
        return (f"the interrupting steps ({names}) touch none of the variables {where} ({x.thread} {x.step}) reads or "
                f"writes ({touched}), nor does their code touch what its code writes (or write what it reads), so an "
                f"order with {where} on the other side of them is equivalent; "
                "whether the code can be switched out there was not analysed, so this is not a refutation")

    # -- code written for Python 2: the switch rules applied are CPython 3.12-3.14's
    py2_why = _python2_evidence(code)
    py2 = (f"assumption: the switch rules are CPython 3.12-3.14's, and the code targets an older runtime "
           f"(Python 2: {py2_why})") if py2_why else None

    # -- the paused thread's accesses on each side of a pause, and the interrupting steps'
    acc_cache: dict[int, list] = {}

    def region_list(k: int) -> list:
        if k not in acc_cache:
            acc_cache[k] = _region_access_list(code, step_segs[k]) if k in step_segs else []
        return acc_cache[k]

    def thread_sides(st: _Step, nxt: "_Step | None", p, label_next=()) -> tuple[list, list]:
        """The paused thread's accesses before and after its pause. ``label_next``: for a thread's last step, the
        segment of its final label's own line, which then also counts after the pause."""
        mine = [x for x in steps if x.thread == st.thread]
        before, after = [], []
        for x in mine:
            if x.k < st.k:
                before += [((x.k,) + pos, q, s, rw, d) for pos, q, s, rw, d in region_list(x.k)]
        own = [((st.k,) + pos, q, s, rw, d) for pos, q, s, rw, d in
               (_region_access_list(code, step_segs[st.k] + list(label_next)) if label_next and st.k in step_segs
                else region_list(st.k))]
        if nxt is None and st.k in step_segs:
            cut = _after(step_segs[st.k], p)
            before += [a for a in own if (a[0][1], a[0][2]) <= cut]
            after += [a for a in own if (a[0][1], a[0][2]) > cut]
        else:
            before += own
            for x in mine:
                if nxt is not None and x.k >= nxt.k:
                    after += [((x.k,) + pos, q, s, rw, d) for pos, q, s, rw, d in region_list(x.k)]
        return before, after

    def other_alt(st: _Step, inter: list, model: str = "threads") -> str | None:
        """An interrupting thread's own check-to-use span that holds a switch point: its read, in its interrupting
        steps, of an item the paused thread writes, and its next access of that item in its later steps (say
        the second stop() checks ``_start_time``, and its use after ``time.time()`` returns can see None)."""
        mine = {s for x in steps if x.thread == st.thread for _, _, s, rw, _ in region_list(x.k) if rw == "write"}
        for t in sorted({x.thread for x in inter}):
            ks = [x.k for x in inter if x.thread == t]
            reads = [((x.k,) + pos, q, s, rw, d) for x in inter if x.thread == t
                     for pos, q, s, rw, d in region_list(x.k) if rw == "read" and s in mine]
            later = [((x.k,) + pos, q, s, rw, d) for x in steps if x.thread == t and x.k > max(ks)
                     for pos, q, s, rw, d in region_list(x.k)]
            for chk in reads:
                use = next((a for a in later if a[2] == chk[2]), None)
                if use is None:
                    continue
                wins = _span_windows(code, _point(code, chk, read=True, end=False),
                                     _point(code, use, read=False, end=True))
                r = _gil_positive(code, wins, "threads") if model == "threads" else _loop_positive(code, wins)
                if r[0] is True:
                    return (f"thread {t}'s check of {chk[2]} ({chk[1]}:{chk[0][-2]}) and its use "
                            f"({use[1]}:{use[0][-2]}) have a "
                            f"{'switch' if model == 'threads' else 'suspension'} point between them at instruction "
                            f"level: {r[1]}")
        return None

    def interrupting_accesses(inter: list) -> dict[str, set[str]]:
        """State item -> the kinds of access the interrupting steps make: their code regions' accesses, and what
        their actions read and write in the model, through the variables' @code (the counterexample's own claim of
        what they observe)."""
        theirs: dict[str, set[str]] = {}
        for x in inter:
            for _, _, s, rw, _ in region_list(x.k):
                theirs.setdefault(s, set()).add(rw)
            f = footprint(x)
            if f is None:
                continue
            for v in f[1]:
                m = maps.get(v)
                if m is None or m.problem:
                    continue
                for s in m.states:
                    theirs.setdefault(_canonical(code, s), set()).add("write" if v in f[0] else "read")
        return theirs

    # -- preemptions
    # -- a switch check refutes the finding only when the failure needs that pause
    by_index = {s.index: s for s in run.trace}
    need_cache: dict[tuple, tuple[str, str]] = {}

    def pause_labels(st: _Step) -> tuple[str, str] | None:
        """(the pc label the thread left in step st, the label it paused at), as strings in the trace."""
        after, before = by_index.get(st.state), by_index.get(st.state - 1)
        if after is None or before is None:
            return None
        f, l = _pcs(before.values, pc_var).get(st.thread), _pcs(after.values, pc_var).get(st.thread)
        raw = after.values.get(pc_var, "")
        if f is None or l is None or f'"{l}"' not in raw or f'"{f}"' not in before.values.get(pc_var, ""):
            return None
        return f, l

    init_labels = set(_pcs(run.trace[0].values, pc_var).values()) if run.trace else set()

    def pause_boundary(st: _Step, nxt: "_Step | None", p, q, inter: list) -> str | None:
        """Is the task's pause after step st at a call boundary of
        the code under test, where control is in the caller's code (which may suspend: an application awaiting
        between ``pause_reading()`` and ``resume_reading()``)? The reason, or None when the pause lies wholly
        inside one call invocation. A boundary is:

        - in the model: the thread is back at a label a thread starts at (its step returned to its caller);
        - in the code: the step's region (its ``@at`` to the thread's next location) leaves one call
          (``_call_boundary``: unrelated functions, or the same function at a line not after the first). The task
          may then pause at the boundary. When nothing it does after the boundary, up to the pause's end q,
          conflicts with the interrupting steps, that pause has the counterexample's effect (as ``_own_line_switch``
          asks of a suspension on a step's own line); when something does (say ``resume_reading``'s own ``if
          self._recv_paused:`` check, before the ``@at`` line, falls in the PAUSED step's region), the trace's window
          inside the second call is an artefact of where the ``@at`` sits, and the reason says the effect of a pause
          at the boundary is not decided. Either way never refuted;
        - otherwise the pause's own window (p to q) leaves one call (``_call_boundary``)."""
        return boundary_parts(st, nxt, p, q, inter)[1]

    def boundary_parts(st: _Step, nxt: "_Step | None", p, q, inter: list) -> tuple[str | None, str | None]:
        """``pause_boundary``'s answer with its kind (for project loops): ("init", why) the thread is
        back at a starting label; ("clean", why) its step's region leaves one call and nothing after the boundary
        conflicts; ("clash", why) it leaves one call but something after the boundary conflicts; ("window", why)
        the pause's own window leaves one call; (None, None) no boundary."""
        labs = pause_labels(st)
        if labs is not None and labs[1] in init_labels:
            return "init", (f"a call boundary: after step {st.step} thread {st.thread} is back at label {labs[1]!r}, where a "
                    "thread starts, so its step returned to its caller and its next step is another call; between "
                    "them control is in the caller's code, which the code under test does not include and which may "
                    "suspend")
        a, b = locs.get(st.step), next_loc(st)
        if a is not None and b is not None and a.func and b.func and st.k in step_segs:
            seq = [(locs[x.step].func, locs[x.step].line) if x.step in locs else None
                   for x in steps[:st.k + 1] if x.thread == st.thread]
            why = _call_boundary(code, (a.func, a.line), (b.func, b.line), _call_stack(code, seq))
            if why is not None:
                def upto(entries):
                    out = []
                    for e in entries:
                        if q is not None and (e[1], e[0][1]) == (q[0], q[1]):
                            break
                        out.append(e)
                    return out
                after = upto([e for e in region_list(st.k) if e[0][0] >= 1])
                if nxt is not None and nxt.k in step_segs:
                    after += upto(region_list(nxt.k))
                theirs = interrupting_accesses(inter)
                clash = [e for e in after if theirs.get(e[2]) and (e[3] == "write" or "write" in theirs[e[2]])]
                where = (f"The step's code runs from {a.file}:{a.line} to {b.file}:{b.line} across that boundary "
                         "(an @at marks where a step starts, and its code runs to the thread's next location)")
                if not clash:
                    return "clean", (f"{why}. {where}, and nothing the task does after the boundary, up to the pause's end, "
                            "conflicts with the interrupting steps, so the task may pause at the boundary with the "
                            "counterexample's effect")
                named = ", ".join(dict.fromkeys(f"{e[2]} ({e[1]}:{e[0][1]})" for e in clash[:3]))
                return "clash", (f"{why}. {where}; after the boundary, before the pause's end, the task accesses {named}, "
                        "which the interrupting steps also access (a write on one side), so whether a pause at the "
                        "boundary has the counterexample's effect is not decided statically, and the window the "
                        "trace names inside the second call is not the only place the task can be switched out")
        w = _call_boundary(code, p, q)
        return ("window", w) if w is not None else (None, None)

    def step_path(st: _Step, nxt: "_Step | None", inter: list, model: str) -> tuple[bool | None, str] | None:
        """The paused thread's whole path from its step's location to its next step's
        (``_step_path``), or None when there is no next step in the counterexample (its pause after its last step
        is judged by the final-label rules)."""
        if nxt is None or st.step not in locs or nxt.step not in locs:
            return None
        a_, b_ = locs[st.step], locs[nxt.step]
        seq = [(locs[x.step].func, locs[x.step].line) if x.step in locs else None
               for x in steps[:st.k + 1] if x.thread == st.thread]
        written = {s_ for s_, rws in interrupting_accesses(inter).items() if "write" in rws}
        return _step_path(code, (a_.func, a_.line), (b_.func, b_.line), _call_stack(code, seq), written, model,
                          entries=region_list(st.k))

    def same_window(st: _Step, labs: tuple[str, str]) -> tuple[set[tuple[str, str]], str | None]:
        """``_window_pairs`` for the pause after step st, located by the spec's @at points."""
        nxt = next((x for x in steps[st.k + 1:] if x.thread == st.thread), None)
        a_pt = points.get(st.step)
        n_step = nxt.step if nxt is not None else final_pcs.get(st.thread, "").lower()
        n_pt = points.get(n_step)
        at = lambda pt: (pt.file, pt.line) if pt is not None else None      # noqa: E731
        located = {n: at(points[n.lower()]) for n in mod.definitions if n.lower() in points}
        return _window_pairs(mod, pc_var, labs, located, at(a_pt), at(n_pt))

    def _profile_free_pairs() -> set[tuple[str, str]]:
        """Under a declared ``warmed`` profile, every pause pair of the spec whose code window
        the same switch analysis decides switch-free (a ``len``-only maybe the profile decides, at
        instruction level), not only the trace's pair: TLC's alternative schedules may pause at any
        of them, and the profile decides them all alike. Pairs the analysis leaves undecided or
        finds a switch in are not ruled out."""
        located: dict[str, tuple[str, int]] = {}
        for n in mod.definitions:
            pt = points.get(n.lower())
            if pt is not None:
                fn = facts.function_at(pt.file, pt.line)
                if fn is not None:
                    located[n] = (fn, pt.line)
        guards = {n: _guard_labels(mod, pc_var, n) for n in located}
        by_guard: dict[str, list[str]] = {}
        for n, gs in guards.items():
            for g in gs:
                by_guard.setdefault(g, []).append(n)
        cache: dict[tuple, bool] = {}

        def free(p: tuple, q: tuple) -> bool:
            if (p, q) not in cache:
                sw = _gil_profile_decide(code, _switch(code, p, q, "threads"))
                cache[(p, q)] = sw[0] is False and \
                    _gil_positive(code, _switch_windows(code, p, q), "threads")[0] is False
            return cache[(p, q)]

        out: set[tuple[str, str]] = set()
        for n, loc in located.items():
            targets: set[str] = set()
            for part in top_level_conjuncts(mod.definitions[n].body):
                if f"{pc_var}'" in part:
                    targets |= set(re.findall(r'"(\w+)"', part))
            for f in guards[n]:
                for l in targets:
                    if any(free(loc, located[t]) for t in by_guard.get(l, [])):
                        out.add((f, l))
        return out

    def _gate_on_need(blocked: list) -> None:
        """Every switch check that would refute (or refute on the GIL) stays so only when the failure needs
        one of those pauses: TLC finds no violation with all of them ruled out, for every thread whose steps
        run the same code. Otherwise it is uncertain."""
        if not blocked:
            return
        labs = [(st, pause_labels(st)) for _, _, st in blocked]
        if any(l is None for _, l in labs):
            res = ("unknown", "a paused thread's pc labels could not be read from the trace as strings")
        else:
            pairs, whys = set(), []
            for st, l in labs:
                ps, why = same_window(st, l)
                pairs |= ps
                if why:
                    whys.append(why)
            warmed = getattr(code, "gil_profile", None) == "warmed"
            if warmed:
                pairs |= _profile_free_pairs()   # The profile decides every such window alike
            key = (frozenset(pairs), "; ".join(sorted(set(whys))) or None, warmed)
            if key not in need_cache:
                need_cache[key] = _pause_needed(spec, cfg, run, mod, pc_var, sorted(pairs), index,
                                                deployment=deployment, library=library, inexact=key[1],
                                                strict=warmed)
            res = need_cache[key]
        what = "; ".join(f"thread {st.thread} after {st.step} (step {st.k}), at pc {l[1]!r}" if l else
                         f"thread {st.thread} after {st.step} (step {st.k})" for st, l in labs)
        what += ", and any thread's pause between the same two code locations"
        if getattr(code, "gil_profile", None) == "warmed":
            what += (", and any thread's pause between code locations the declared runtime profile "
                     "(gil_profile=warmed) decides switch-free")
        bound = "" if deployment is not None else " (the spec as written, not bound to a deployment profile)"
        for checks, i, st in blocked:
            c = checks[i]
            if res[0] == "needed":
                checks[i] = Check(c.kind, c.status, f"{c.reason}; and the failure needs such a pause: with the "
                                  f"pauses the switch rules forbid ruled out ({what}), {res[1]}{bound}",
                                  {**c.detail, "pause_needed": True})
            elif res[0] == "not needed":
                checks[i] = Check(c.kind, "uncertain", f"{c.reason}; but the failure does not need this pause: "
                                  f"with the pauses the switch rules forbid ruled out ({what}), {res[1]}{bound}, "
                                  "so another schedule may produce it (that schedule's own pauses were not "
                                  "checked); not refuted", {**c.detail, "pause_needed": False,
                                                            "would_refute": c.status})
            else:
                checks[i] = Check(c.kind, "uncertain", f"{c.reason}; but whether the failure needs this pause "
                                  f"could not be checked ({res[1]}), so it is not refuted",
                                  {**c.detail, "pause_needed": None, "would_refute": c.status})

    scope_cache: dict[tuple, list[str] | None] = {}

    def race_scope(st: "_Step", nxt: "_Step | None", others: list) -> list[str] | None:
        """What makes the race need no one shared object: the variables of the paused thread's step and
        its next one and of the interrupting thread's steps, when every one that is state is shared by every
        object (external, module-level or class-level), with why; else None."""
        vs: set[str] = set()
        for x in [st, nxt] + list(others):
            if x is None:
                continue
            fx = footprint(x)
            if fx is None:
                return None
            vs |= fx[1]
        key = tuple(sorted(vs))
        if key not in scope_cache:
            shared, per_object = _race_scope(code, mod, vs, kind_of)
            scope_cache[key] = shared if shared and not per_object else None
        return scope_cache[key]

    def project_switch(st: _Step, nxt: "_Step | None", p, q, inter: list, tail, wrap, a: _Loc, pl, lp: str
                       ) -> tuple[tuple[bool | None, str], dict]:
        """The switch check of a pause among callbacks of one project event loop: True
        when the pause lies BETWEEN whole callbacks (the loop runs other callbacks there: an ordering), else None
        (uncertain), False only once the loop's question is answered yes. A pause inside one synchronous callback
        cannot happen on the loop's thread, but that premise (no other thread calls the callbacks or the hand-off
        methods) is the loop's open question, so until the person answers it (``project_loops[cid]
        ["answer"]``) it does not refute: it is uncertain, naming the question, with the thread rules' answer as a
        note."""
        cid, info = pl
        short = cid[len("loop:"):]
        question = info.get("question") or f"Are {short}'s callbacks called only from the loop's thread?"
        base = {"project_loop": cid, "loop_question": question}
        if tail is not None:
            return (True, f"{tail}; the loop runs other callbacks once it returns"), {**base, "between": "end"}
        if q is None:
            return (True, f"thread {st.thread} does not run again: its callback runs to its end, and the loop runs "
                          "other callbacks after it"), {**base, "between": "end"}
        cbs = set(info.get("callbacks") or ())
        b = next_loc(st)
        kind, why = boundary_parts(st, nxt, p, q, inter)
        inside_why = None
        if kind == "init":
            return (True, f"between whole callbacks of {short}: after step {st.step} thread {st.thread} is back at "
                          "a label a thread starts at, so its call returned to the loop, which runs other callbacks "
                          "before the thread's next one"), {**base, "between": "returned"}
        if kind in ("clean", "window") and a.func and b is not None and b.func:
            loops_over = a.func == b.func and b.line <= a.line and _loop_at(code, a.func, a.line) is not None
            cc = _common_sync_caller(code, a.func, b.func) if a.func != b.func else None
            if loops_over:
                inside_why = (f"thread {st.thread} goes from line {a.line} of {a.func} back to line {b.line} of it, "
                              "which may be a loop iteration inside one callback as well as a second callback")
            elif cc is not None:
                inside_why = (f"{cc[0]} calls {a.func} (line {cc[1]}) and then {b.func} (line {cc[2]}) and does not "
                              "suspend between them, so the pause may be inside one callback that runs it")
            else:
                both = a.func in cbs and b.func in cbs
                where = (f"{a.func} (line {a.line}) and then {b.func} (line {b.line})" if a.func != b.func else
                         f"line {a.line} of {a.func} and then line {b.line} of it, a second call")
                if not both:
                    assumptions.append(f"@loop {lp}: thread {st.thread}'s calls {where} are assumed to be made from "
                                       f"separate callbacks of {short} (made from one callback, no other callback "
                                       "could run between them)")
                return (True, f"between whole callbacks of {short}: thread {st.thread}'s step and its next one are "
                              f"separate calls ({where})"
                              + ("" if both else ", assumed made from separate callbacks")
                              + "; the loop runs other callbacks between whole callbacks"), \
                    {**base, "between": "callbacks" if both else "calls"}
        if kind == "clash":
            inside_why = f"the pause may be at a call boundary, but {why}"
        fn = code.eng.e.fns.get(p[0]) if code.eng is not None and p is not None else None
        if inside_why is None and fn is not None and fn.is_gen and q is not None and q[0] == p[0]:
            ys = sorted(n.lineno for n in _own_nodes(fn.node) if isinstance(n, (ast.Yield, ast.YieldFrom))
                        and p[1] <= n.lineno <= q[1])
            if ys:
                return (True, f"between whole runs of a generator callback of {short}: {p[0]} yields at line "
                              f"{ys[0]}, and the loop resumes it later (a yield is a suspension)"), \
                    {**base, "between": "yield"}
        if inside_why is None:
            inside_why = (f"the pause lies inside one call of {a.func}" + (f" (from line {p[1]} of {p[0]} to line "
                                                                            f"{q[1]} of {q[0]})" if q else ""))
        if (info.get("answer") or {}).get("only_loop_thread") is True:
            return (False, f"a pause inside one synchronous callback of {short} ({inside_why}): its callbacks run only "
                           f"on the loop's thread ({info['answer']['by']}), where no other callback runs inside one"), \
                {**base, "inside_callback": True, "answered": True}
        thr = _switch_wrap(code, a.func, a.line, "threads") if wrap else _switch(code, p, q, "threads")
        # an answered-unknown loop rests on the unsure answer, not an open question (a no keeps today's text)
        qref = ("the loop's question, answered unknown (person unsure, loop:{})".format(short)
                if (info.get("answer") or {}).get("only_loop_thread") == "unknown"
                else "the loop's open question, \"{}\"".format(question))
        return (None, f"a pause inside one synchronous callback of {short} ({inside_why}): on the loop's thread no "
                      "other callback runs there, but project-loop reasoning does not refute: it rests "
                      f"on {qref} If some do run on another thread, the thread "
                      f"rules apply: {thr[1] or 'no switch-point analysis'}"), \
            {**base, "inside_callback": True, "thread_rules_switch": thr[0]}

    def preemptions_for(rt: str) -> list[Preemption]:
        out = []
        blocked: list = []
        for st in steps:
            j = next((x.k for x in steps[st.k + 1:] if x.thread == st.thread), None)
            inter = steps[st.k + 1:j] if j is not None else steps[st.k + 1:]
            if not inter:
                continue
            nxt = steps[j] if j is not None else None
            checks: list[Check] = []
            pre = Preemption(st.thread, st.step, st.k, nxt.step if nxt else None, j,
                             [[x.thread, x.step] for x in inter], checks)
            out.append(pre)
            if st.step not in ok or (nxt is not None and nxt.step not in ok) or any(x.step not in ok for x in inter):
                checks.append(Check("location", "uncertain", "a step of this preemption has no location in the code"))
                continue
            a = locs[st.step]
            # contexts
            for t in sorted({x.thread for x in inter}):
                fb = next(locs[x.step].func for x in inter if x.thread == t)
                lp = same_loop(st.thread, t)
                cross_t = None
                if lp and lp in projects:
                    cross_t = project_cross(lp, [a.func, locs[nxt.step].func if nxt is not None else None]
                                            + [locs[x.step].func for x in inter if x.thread == t])
                if lp and lp in projects and cross_t is None:
                    c = Check("contexts", "pass", f"threads {st.thread} and {t} are callbacks of project event loop "
                              f"{projects[lp][0][len('loop:'):]} (@loop, checked against the code): the loop runs its "
                              "callbacks one at a time on its thread, in an order its events decide",
                              {"loop": lp, "project_loop": projects[lp][0]})
                elif lp and lp not in projects:
                    c = Check("contexts", "pass", f"threads {st.thread} and {t} are tasks of event loop {lp} (@loop, "
                              "checked against the code): tasks of one loop run concurrently, interleaving where "
                              "they suspend", {"loop": lp})
                else:
                    c = _contexts_check(code, tctx[st.thread], tctx[t], a.func, fb, answers,
                                        scope=race_scope(st, nxt, [x for x in inter if x.thread == t]))
                    if cross_t is not None:
                        c = Check(c.kind, c.status, f"{c.reason}; the thread rules stand although threads "
                                  f"{st.thread} and {t} are declared on @loop {lp}: {cross_t}",
                                  {**c.detail, "project_loop_thread_rules": cross_t})
                c.detail["with"] = t
                checks.append(c)
            # the pause window: after s_i's last effect, before s_{i+1}'s first
            p = last_access.get(st.k)
            approx = ""
            if p is None:
                p = (a.func, a.line)
                approx = ("window from the step's location: none of its mapped accesses lies on a path to the "
                          "thread's next location" if unreaching.get(st.k) else
                          "window from the step's location: its variables' writes are not mapped to code")
            tail = None
            label_next: list = []          # the final label's own line, when the thread's pause must end before it
            if nxt is not None:
                q = first_access.get(nxt.k) or (locs[nxt.step].func, locs[nxt.step].line)
            else:
                lab = final_pcs.get(st.thread, "").lower()
                q = (locs[lab].func, locs[lab].line) if lab in ok and lab != st.step else None
                if q is not None and st.k in step_segs:
                    # the final label is where the thread stops being modelled, not a point it must pause
                    # at: it needs a switch point only before code that conflicts with a later step of
                    # another thread (a pause demanded between the last write and a
                    # `return` would refute a real race)
                    last_of = {x.thread: x.k for x in steps}
                    # the final label's own line too: when it names a located action, the model says
                    # the thread has not run that line's effect, so a pause moved past it is not the same schedule
                    # (say ``del cls.monitor``, then the final label at ``cls.monitor = None``, which the
                    # interrupting ``cls.monitor is None`` reads: "confirmed" on the GIL would be wrong for a free-threaded-only race)
                    lab_seg = [(locs[lab].func, locs[lab].line, locs[lab].line + 1)] if locs[lab].func else []
                    hit = _tail_conflict(code, step_segs[st.k] + lab_seg, p,
                                         [(step_segs[x.k], (last_access.get(x.k) or (locs[x.step].func, locs[x.step].line))
                                           if last_of[x.thread] == x.k else None)
                                          for x in inter if x.k in step_segs])
                    if hit is None:
                        tail = (f"thread {st.thread} is not modelled after this step: nothing its code does from "
                                f"{p[0]}:{p[1]} to its final label {lab!r} ({locs[lab].file}:{locs[lab].line}) "
                                "conflicts with the interrupting steps, so it can be switched out after the label "
                                "(at the latest when it ends)")
                        q = None
                    else:
                        q = (hit[0], hit[1])
                        if lab_seg and (hit[0], hit[1]) == (lab_seg[0][0], lab_seg[0][1]):
                            label_next = lab_seg
                        approx = (approx + "; " if approx else "") + (
                            f"window to line {hit[1]} of {hit[0]}, where the thread, after its last modelled "
                            f"step, accesses {hit[2]}, which an interrupting step also accesses")
            wrap = _wraps(st, nxt, a, locs.get(nxt.step) if nxt is not None else None)
            if wrap:
                # paused twice at one location with code run in between: the pause spans the way round
                # (the loop's back-edge, or a return and a second call), whatever the accesses' lines
                p = q = (a.func, a.line)
                approx = ""
            # where the pause may end besides q: the thread's next location, or its final label's
            ends = []
            if nxt is not None:
                ends.append((locs[nxt.step].func, locs[nxt.step].line))
            else:
                lab_ = final_pcs.get(st.thread, "").lower()
                if lab_ in ok and lab_ != st.step:
                    ends.append((locs[lab_].func, locs[lab_].line))
            held, rough, released = _held_between(code, tctx[st.thread], p, q, tuple(ends))
            for x in inter:
                need, need_why = _needs(code, tctx[x.thread], locs[x.step])
                both = sorted(held & need)
                # A lock the interrupting step needs on the resolved paths, but an unresolved call may reach
                # its location without, is not needed for certain
                released = dict(released)
                for k in sorted(held & set(need_why)):
                    released.setdefault(k, need_why[k].replace("may not be held on entry to",
                                                                f"may not be needed by thread {x.thread} on entry to", 1))
                rel = sorted(set(released) & (need | set(need_why)) - set(both))
                if rel and not rough and not both:
                    checks.append(Check("locks", "uncertain", f"thread {x.thread} needs {', '.join(rel)} at "
                                        f"{locs[x.step].file}:{locs[x.step].line} ({x.step}), and thread {st.thread} "
                                        f"holds it from {p[0]}:{p[1]} on some paths, but not on every path from there to where "
                                        f"its pause can end ({', '.join(dict.fromkeys([f'{q[0]}:{q[1]}'] + [f'{f_}:{l_}' for f_, l_ in ends if f_ == p[0]]))}): "
                                        + "; ".join(f"{k} {released[k]}" if released[k].startswith(("is ", "may "))
                                                    else f"{k} is released by {released[k]}" for k in rel)
                                        + ". The check does not follow branch conditions, so it cannot say which "
                                        "path the thread took, and it does not refute",
                                        {"locks": rel, "with": x.thread, "released": {k: released[k] for k in rel}}))
                    continue
                if both and not rough:
                    checks.append(Check("locks", "refuted", f"thread {x.thread} would block on {', '.join(both)} at "
                                        f"{locs[x.step].file}:{locs[x.step].line} ({x.step}): thread {st.thread} holds "
                                        f"it from {p[0]}:{p[1]} until "
                                        f"{f'{q[0]}:{q[1]}' if q else 'it runs again'} (assuming both use one object, "
                                        "as the model's shared state implies)", {"locks": both, "with": x.thread}))
                elif both:
                    checks.append(Check("locks", "uncertain", f"{', '.join(both)} may be held by {st.thread} across its "
                                        f"pause (its two points are in unrelated functions) and is needed by "
                                        f"{x.thread} at {x.step}", {"locks": both, "with": x.thread}))
            if not any(c.kind == "locks" for c in checks):
                checks.append(Check("locks", "pass", f"no lock {st.thread} holds throughout its pause "
                                    f"({', '.join(sorted(held)) or 'none held'}) is needed at the interrupting "
                                    "steps' locations", {"held": sorted(held)}))
            # the switch rules: where the paused step runs and where the interrupting steps run
            others_ctx = set().union(*(tctx[x.thread] for x in inter)) if all(tctx[x.thread] for x in inter) \
                else set()
            lp = on_loop.get(st.thread)
            loop_why = None
            if lp and lp not in projects and all(same_loop(x.thread, st.thread) for x in inter):
                loop_why = (f"threads {', '.join(sorted({st.thread} | {x.thread for x in inter}))} are tasks of one "
                            f"event loop (@loop {lp}, checked against the code): thread {st.thread} is switched out "
                            "only where it suspends (await, async with/for, a yield of coroutine code)")
            if lp and lp in projects and all(same_loop(x.thread, st.thread) for x in inter):
                # callbacks of one project event loop: between whole callbacks, or not at all
                # on the loop; never refuted. A cross-thread entry keeps the thread rules
                cross = project_cross(lp, [a.func, locs[nxt.step].func if nxt is not None else None]
                                      + [locs[x.step].func for x in inter])
                if cross is None:
                    sw, extra = project_switch(st, nxt, p, q, inter, tail, wrap, a, projects[lp], lp)
                    checks.append(_switch_check(sw, PROJECT_LOOP_MODEL, rt, approx, extra))
                    continue
                pl_thread_ruled.add(st.thread)
                approx = (approx + "; " if approx else "") + (f"judged by the thread rules although the threads are "
                                                              f"declared on @loop {lp}: {cross}")
            model, model_why = code.switch_model(p[0], tctx[st.thread], others_ctx, loop=loop_why)
            if model_why:
                approx = (approx + "; " if approx else "") + model_why
            if tail is not None:
                sw = (True, tail)
                if not wrap:
                    sev = _snapshot_severed(code, p, step_segs.get(st.k, []) + lab_seg,
                                            [step_segs[x.k] for x in inter if x.k in step_segs])
                    if sev is not None:
                        sw = (None, sev)
            else:
                sw = _switch_wrap(code, a.func, a.line, model) if wrap else _switch(code, p, q, model)
            sw = _gil_profile_decide(code, sw)   # The declared runtime profile, if any
            boundary = None
            if sw[0] is not True and model == "asyncio" and tail is None:
                # tasks of one loop: a pause between the end of one call of the code under test and
                # the start of another is in the caller's code, which may suspend, as a thread's may switch there
                boundary = pause_boundary(st, nxt, p, q, inter)
                if boundary is not None:
                    sw = (None, f"uncertain (asyncio): {sw[1]} in the code under test's window; but the pause may be "
                                f"at {boundary}")
            if sw[0] is not True and model != "asyncio" and not wrap and last_access.get(st.k) == p:
                # the last access is inside a call made on p's line: a blocking call after it in that call
                # (an Event.wait, a join) releases the GIL, and parks a greenlet
                blk = _blocks_after(code, p[0], p[1], step_states.get(st.k, set()))
                if blk is not None:
                    sw = (True, f"switch point inside the call on line {p[1]} of {p[0]}, after the step's last "
                                f"access: it blocks in {blk[2]} ({blk[0]}, line {blk[1]}), and a blocking call "
                                "releases the GIL")
            if sw[0] is False and model == "threads":
                # "no switch point" refutes only with positive knowledge that the window runs C code alone
                wins = ([(a.func, a.line, None), (a.func, None, a.line)] if wrap else _switch_windows(code, p, q))
                pos = _gil_positive(code, wins, model)
                sw = (pos[0], f"{sw[1]}; but {pos[1]}") if pos[0] is not False else (False, f"{sw[1]}; {pos[1]}")
            if sw[0] is False and model == "threads":
                # an interleaving the GIL cannot produce may still be equivalent to one it can: when the
                # interrupting steps touch nothing the thread's next (or this) step touches, the thread can run
                # that step on the other side of them and be switched out elsewhere
                com = commutes_with(nxt, inter, "next") or commutes_with(st, inter, "this")
                if com:
                    sw = (None, f"{sw[1]}; but {com}")
            gil_extra = {"call_boundary": True} if boundary is not None else None
            if sw[0] is False and model == "threads":
                # the window is this trace's, at line granularity: refute the finding only when the paused thread's
                # check-to-use span has no switch point at instruction level
                before, after = thread_sides(st, nxt, p, label_next)
                trace_why = ("this counterexample's interleaving needs a thread switch where CPython with the GIL "
                             f"cannot switch ({sw[1]})")
                # a final label whose own line conflicts is the thread's next step in the model: its pause is
                # inside the counterexample, so a torn state counts there too
                how: list = []
                fin = _finding_gil(code, st.thread, before, after, interrupting_accesses(inter), trace_why,
                                   inside=nxt is not None or bool(label_next), alt=lambda: other_alt(st, inter),
                                   how=how)
                # a torn state's window starts at the thread's own write, not at its step's location
                path = step_path(st, nxt, inter, "threads") if how == ["span"] and not wrap else None
                if fin[0] is False and path is not None and path[0] is not False:
                    # the check-to-use span is the facts' accesses; the model's own window, its
                    # step's location to its next step's, calls included, must hold no switch point either
                    sw = (None, f"uncertain (GIL): {trace_why}; {fin[1][len('and '):]}; but {path[1]}"
                                + (", so another schedule can put the interrupting write there" if path[0] else ""))
                    gil_extra = {"trace_gil": "unreachable", "finding_gil": "uncertain",
                                 "step_path": "switch" if path[0] else "unknown"}
                elif fin[0] is False:
                    sw = (False, f"{sw[1]}; {fin[1]}" + (f"; {path[1]}" if path is not None else ""))
                    gil_extra = {"trace_gil": "unreachable", "finding_gil": "refuted"}
                else:
                    sw = (None, fin[1])
                    gil_extra = {"trace_gil": "unreachable", "finding_gil": "uncertain"}
            if sw[0] is False and model == "asyncio":
                # tasks of one loop: the trace's window, between whole-line step boundaries, may
                # leave out the suspension the task really pauses at. A suspension on the paused step's own line
                # (or the next step's) is the switch point when the task's accesses on the far side of it commute
                # with the interrupting steps; otherwise the finding's check-to-use span decides, with suspension
                # points in place of the GIL's switch points: refuted only when no span can suspend
                theirs = interrupting_accesses(inter)
                own = None
                if not wrap and st.k in step_segs and a.func:
                    own = _own_line_switch(code, a.func, a.line, region_list(st.k), theirs, side="after")
                if (own is None or own[0] is not True) and not wrap and nxt is not None and nxt.k in step_segs \
                        and locs[nxt.step].func:
                    nl = locs[nxt.step]
                    own2 = _own_line_switch(code, nl.func, nl.line, region_list(nxt.k), theirs, side="before")
                    if own2 is not None and (own is None or own2[0] is True):
                        own = own2
                if own is not None and own[0] is True:
                    sw = (True, f"{sw[1]} in the trace's window (from the step's last access to the next one's "
                                f"first); but {own[1]}")
                    gil_extra = {"trace_switch": "none", "own_line": "suspends"}
                else:
                    before, after = thread_sides(st, nxt, p, label_next)
                    trace_why = (f"this counterexample's interleaving needs task {st.thread} switched out where it "
                                 f"does not suspend ({sw[1]})")
                    how = []
                    fin = _finding_gil(code, st.thread, before, after, theirs, trace_why,
                                       inside=nxt is not None or bool(label_next),
                                       alt=lambda: other_alt(st, inter, "asyncio"), model="asyncio", how=how)
                    path = step_path(st, nxt, inter, "asyncio") if how == ["span"] and not wrap else None
                    if fin[0] is False and path is not None and path[0] is not False:
                        # the task's whole path from its step's location to its next step's
                        sw = (None, f"uncertain (asyncio): {trace_why}; {fin[1][len('and '):]}; but {path[1]}"
                                    + (f"; {own[1]}" if own is not None else ""))
                        gil_extra = {"trace_switch": "none", "finding_span": "uncertain",
                                     "step_path": "suspends" if path[0] else "unknown"}
                    elif fin[0] is False and own is None:
                        sw = (False, f"{sw[1]}; {fin[1]}" + (f"; {path[1]}" if path is not None else ""))
                        gil_extra = {"trace_switch": "none", "finding_span": "refuted"}
                    elif fin[0] is False:
                        sw = (None, f"{sw[1]}; {fin[1]}; but {own[1]}")
                        gil_extra = {"trace_switch": "none", "finding_span": "refuted", "own_line": "unknown"}
                    else:
                        sw = (None, fin[1] + (f"; {own[1]}" if own is not None else ""))
                        gil_extra = {"trace_switch": "none", "finding_span": "uncertain"}
            if sw[0] is None and model == "asyncio" and tail is None:
                # tasks of one loop: an undecided window (no path in one iteration, a
                # call boundary) gets the same own-line rescue as a refuted one: a suspension on the paused
                # (or next) step's own line is the pause's switch point when the task's accesses on the far
                # side of it do not conflict with the interrupting steps. Upgrade-only: on anything but True
                # the pause keeps its undecided reading (never refutes, never demotes).
                theirs = interrupting_accesses(inter)
                own = None
                if not wrap and st.k in step_segs and a.func:
                    own = _own_line_switch(code, a.func, a.line, region_list(st.k), theirs, side="after")
                if (own is None or own[0] is not True) and not wrap and nxt is not None \
                        and nxt.k in step_segs and locs[nxt.step].func:
                    nl = locs[nxt.step]
                    own2 = _own_line_switch(code, nl.func, nl.line, region_list(nxt.k), theirs, side="before")
                    if own2 is not None and (own is None or own2[0] is True):
                        own = own2
                if own is not None and own[0] is True:
                    sw = (True, f"{sw[1]}; but {own[1]}")
                    gil_extra = dict(gil_extra or {}) | {"trace_switch": "none", "own_line": "suspends"}
            if py2 is not None and model == "threads" and rt in ("cpython-gil", "unknown"):
                sw = (sw[0], f"{sw[1]} [{py2}]")
            checks.append(_switch_check(sw, model, rt, approx, gil_extra))
            if checks[-1].status in ("refuted", "depends"):
                blocked.append((checks, len(checks) - 1, st))
            # the later-call shape (the item re-read inside the later call) is a step-semantics problem, not a
            # missing switch fact: name the authoring fix, post-decision only (never a verdict).
            if checks[-1].kind == "switch" and checks[-1].status == "uncertain" \
                    and "only switch point is inside the later call" in checks[-1].reason \
                    and ("effect-timing", st.k) not in timing_diag:
                timing_diag.add(("effect-timing", st.k))
                diagnostics.append(
                    {"step": st.k, "thread": st.thread, "status": "uncertain", "shape": "effect-timing",
                     "at": f"{q[0]}:{q[1]}" if q else None,
                     "hint": "the only switch point is inside the later blocking call, before its "
                             "effect and after the call's own loads on its line, so it cannot serve a "
                             "failure the modelled step raises before the call is entered. If the real "
                             "failure can only arise after the call's loads or its effect, split the "
                             "step at the call: one step ending at the call's entry, and the "
                             "failure-raising effect in the step located at or after the call line. "
                             "If the failure is genuinely raised before entry, model the check and "
                             "the call as separate steps so the confirmation can judge the window "
                             "between them"})
        _gate_on_need(blocked)
        return out

    # -- deadlock
    dead: list[Check] = []
    if run.outcome == "deadlock":
        for t, lab in sorted(final_pcs.items()):
            if lab.lower() in TERMINAL_PCS:
                continue
            loc = locs.get(lab.lower())
            if loc is None or loc.func is None:
                dead.append(Check("deadlock", "uncertain", f"thread {t} ends at pc {lab!r}, which names no location "
                                  "in the code; whether it blocks there cannot be checked"))
                continue
            call = code.blocking_call_on(loc.func, loc.line)
            if call:
                dead.append(Check("deadlock", "pass", f"thread {t} is parked at {loc.file}:{loc.line}, a blocking call "
                                  f"({call}); TLC found no enabled action, so the model never enables its wake-up"))
                continue
            # a task of one event loop: it cannot resume while another task of the loop blocks the
            # loop's only thread in a synchronous call (a thread lock, Event.wait, Queue.get, join, time.sleep ...)
            blocker = None
            if on_loop.get(t):
                for u, lab_u in sorted(final_pcs.items()):
                    lu = locs.get(lab_u.lower())
                    if u == t or not same_loop(u, t) or lu is None or lu.func is None:
                        continue
                    sync = _thread_blocking_on(code, lu.func, lu.line)
                    if sync:
                        blocker = (u, lu, sync)
                        break
            if blocker is not None:
                u, lu, sync = blocker
                where = _suspends_on(code, loc.func, loc.line)
                how = (f"suspended at line {loc.line} ({where})" if where else
                       f"waiting to run at line {loc.line}, which is no suspension point (whether it can pause there "
                       "is the switch checks' question)")
                dead.append(Check("deadlock", "pass", f"thread {t} is a task of event loop {on_loop[t]} (@loop): the "
                                  f"loop's only thread is blocked in `{sync}` ({lu.func}, line {lu.line}) by task {u}, "
                                  f"so task {t} {how} ({loc.file}) can never resume", {"loop": on_loop[t],
                                                                                         "blocked_by": u}))
            else:
                dead.append(Check("deadlock", "uncertain", f"thread {t} is parked at {loc.file}:{loc.line}, which "
                                  "makes no blocking call (wait/acquire/get/join ...): the model's deadlock may be "
                                  "an abstraction artefact"))
        if not dead:
            dead.append(Check("deadlock", "uncertain", "every thread's final pc is terminal; nothing is blocked"))

    # -- an answered option value at a predicate guard (module comment above
    # ``_Coll``): refuted only on CPython with the GIL, when the spec and the code both take the predicate at once
    pred_checks: dict[str, list[Check]] = {}
    if dep:
        for rec in _predicate_steps(code, facts, dep, mod, conf, run, steps, locs, ok, points, maps, next_loc):
            st, l = rec["step"], rec["loc"]
            shown = (f"default ({_py_tla(rec['answer_value']) or repr(rec['answer_value'])})"
                     if str(rec["answer"]).strip().lower() == "default" else rec["answer"])
            head = (f"step {st.k} ({st.thread} {st.step}) at {l.file}:{l.line} ({l.func}): `{rec['test']}` reads "
                    f"{rec['option']} = {shown} ({rec['by']})")
            state = ", ".join(f"{k} = {v}" for k, v in sorted(rec["state"].items()))
            model = ("undecided (it depends on state the spec does not model)" if rec["model_guard"] is None
                     else rec["model_guard"])
            flip = (f"in the step's state ({state}) it is {rec['answer_guard']} with the answer, {model} "
                    f"with {rec['constant']} = {rec['cfg_value']}, the cfg's value the spec takes the step with "
                    f"({rec['constant']} stands for the option: {rec['bound_by']})")
            detail = {"step": st.k, "option": rec["option"], "answer": rec["answer"], "constant": rec["constant"],
                      "predicate": rec["test"]}
            if rec.get("split"):
                assumptions.append(f"{head}; {flip}; but {rec['split']}, so the answered value does not exclude "
                                   "the interleaving that pauses there: not refuted on the answer")
                continue
            sw = _predicate_switch(code, rec)
            if runtime in ("cpython-free-threaded", "pypy", "cpython2-gil") or sw[0] is not False:
                why = ("free-threaded CPython can switch threads inside it" if runtime == "cpython-free-threaded" else
                       "PyPy's switch points are not modelled" if runtime == "pypy" else
                       "Python 2 can switch threads between any two bytecodes inside it"
                       if runtime == "cpython2-gil" else
                       f"the code may switch threads inside it before its last read of modelled state ({sw[1]})")
                assumptions.append(f"{head}; {flip}; but {why}, so a schedule that pauses inside the predicate may "
                                   "take the step: not refuted on the answer")
                continue
            ans = _py_tla(rec["answer_value"])
            ctl = _step_possible(spec, cfg, mod, rec["pre"], rec["post"], rec["constant"], rec["cfg_value"], index,
                                 deployment=deployment, library=library) if ans is not None else (None, "")
            got = _step_possible(spec, cfg, mod, rec["pre"], rec["post"], rec["constant"], ans, index,
                                 deployment=deployment, library=library) if ctl[0] is True else (None, "")
            if got[0] is not False:
                assumptions.append(f"{head}; {flip}; but TLC did not show the spec cannot take the step with the "
                                   f"answer ({got[1] or ctl[1] or 'the answered value has no TLA+ form'}): not refuted "
                                   "on the answer")
                continue
            reason = (f"{head}; {flip}; {got[1]} (control: {ctl[1]}); the spec takes the predicate in one step, and "
                      f"the code cannot switch threads inside it before its last read of modelled state ({sw[1]}): "
                      f"the deployment's answer excludes the step")
            pred_checks.setdefault("cpython-gil", []).append(Check("deployment", "refuted", reason, dict(detail)))
            pred_checks.setdefault("unknown", []).append(Check(
                "deployment", "uncertain", reason + " on CPython with the GIL; free-threaded CPython can switch "
                "inside the predicate", dict(detail)))

    # a step anchored at a Boolean guard's test that goes into a branch the trace's state makes it fail
    branch = _branch_checks(code, mod, steps, locs, run.trace, pc_var)
    # a one-actor counterexample's claim includes where the object starts: each literal Init of an attribute
    # variable against what __init__ stores
    init_checks = _init_checks(index, mod) if one_actor else []
    # reachability gates (uncertain-only) + consequence diagnostics (decide nothing)
    reach_checks = _vc1_reach_checks(code, locs, steps)
    diagnostics.extend(_vc1_consequence(code, locs, steps, run))

    def verdict_for(rt: str):
        pres = preemptions_for(rt)
        checks = [c for p in pres for c in p.checks] + loop_checks + effects + dead + dep_checks + \
            pred_checks.get(rt, []) + branch + init_checks + reach_checks
        refuted = [c.reason for c in checks if c.status == "refuted"]
        mismatched = [c.reason for c in checks if c.status == "mismatch"]
        unsure = list(uncertain) + [c.reason for c in checks if c.status == "uncertain"]
        deps = [c.reason for c in checks if c.status == "depends" and c.kind != "switch"]
        rt_dep = [c.reason for c in checks if c.status == "depends" and c.kind == "switch"]
        if refuted:
            v = "refuted"
        elif mismatched:
            v = "mismatch"                      # fix the spec: it does not follow the code here
            unsure = mismatched + unsure
        elif unsure or rt_dep:
            v = "uncertain"
        else:
            v = "confirmed"
        return v, pres, refuted, unsure, deps, rt_dep

    def explained(rt: str, r: tuple) -> list[str]:
        """The reasons behind one runtime's verdict, each naming the check and the pause it is about (a per-runtime
        "refuted" stored without the check that refuted could not be explained)."""
        v_, pres_ = r[0], r[1]
        if v_ == "confirmed":
            return []
        want = ("refuted",) if v_ == "refuted" else ("mismatch", "uncertain", "depends")
        out = []
        for p_ in pres_:
            for c in p_.checks:
                if c.status in want:
                    out.append(f"{c.kind} {c.status}: thread {p_.thread} paused after {p_.step} (step {p_.index}), "
                               f"interrupted by " + ", ".join(f"{a} {b}" for a, b in p_.interrupted_by)
                               + f": {c.reason}")
        # the branch checks too (they decide the verdict, so they explain it)
        for c in loop_checks + effects + dead + dep_checks + pred_checks.get(rt, []) + init_checks + branch + \
                reach_checks:
            if c.status in want:
                out.append(f"{c.kind} {c.status}: {c.reason}")
        if v_ != "refuted":
            out += list(uncertain)
        return out

    v, pres, refuted, unsure, deps, rt_dep = verdict_for(runtime)
    by_runtime = {}
    by_runtime_reasons = {runtime: explained(runtime, (v, pres))}
    if runtime == "unknown":
        # the switch check cannot refute under an unknown runtime (it "depends"); say what each runtime gives
        per = {rt: verdict_for(rt) for rt in ("cpython-gil", "cpython-free-threaded")}
        by_runtime = {rt: r[0] for rt, r in per.items()}
        by_runtime_reasons.update({rt: explained(rt, r) for rt, r in per.items()})
        if by_runtime["cpython-gil"] != by_runtime["cpython-free-threaded"]:
            unsure = unsure + [f"depends on the runtime question (which Python runs the code): "
                               f"{by_runtime['cpython-gil']} on CPython with the GIL, "
                               f"{by_runtime['cpython-free-threaded']} on free-threaded CPython"] + rt_dep
    if runtime == "unknown" and by_runtime.get("cpython-gil") != by_runtime.get("cpython-free-threaded"):
        depends.append("python_runtime: which Python runs the code (ask_deployment_question)")
    depends += sorted({re.search(r"depends on: (.*)$", d).group(1) for d in deps if "depends on: " in d})
    depends += loop_deps
    if one_actor:
        depends.append(f"one actor: the object's users can run its steps in this order "
                       f"({', '.join(st.action for st in steps)}); no thread is involved")
    for d in deps:
        m = re.search(r"depends on: (.*) \[(.*)\]$", d)
        if m:
            assumptions.append(_sharing_dep_assumption(facts, answers, m.group(2), m.group(1)))
    ctx_pass = [c for p in pres for c in p.checks if c.kind == "contexts" and c.status == "pass"]
    if any(c.detail.get("scope") != "shared" for c in ctx_pass) or deps:
        assumptions.append("the counterexample's threads use one shared object, as the model's shared state implies")
    elif ctx_pass:
        # The race's state is shared by every object (class-level, module-level or external)
        held = sorted({x for c in ctx_pass for x in c.detail.get("shared", [])})
        assumptions.append("the counterexample's threads may use separate objects: the state the race needs is "
                           f"shared by every object ({'; '.join(held)}), so no one object need be shared")
    if runtime in ("cpython-gil", "unknown"):
        assumptions.append(f"switch points read from {facts.interpreter} bytecode ({facts.switch_analysis}); "
                           + facts.assumption)
        if py2:
            assumptions.append(py2)
    elif runtime == "cpython2-gil":
        assumptions.append("Python 2 switch rules applied: the GIL is released between any two "
                           "bytecodes once the check interval elapses, so every window holds a switch point; the "
                           f"CPython 3.12-3.14 bytecode analysis ({facts.switch_analysis}) does not apply")
    reasons = refuted if v == "refuted" else (unsure if v in ("uncertain", "mismatch") else [])
    sched = [[st.thread, st.step] for st in steps]
    loc_out = {s: {"file": l.file, "line": l.line, "function": l.func, "source": l.source} for s, l in locs.items()}
    # one id per distinct confirmation: the spec's text (its tags), the cfg and the points file are part of
    # it, and so is the verdict, so a re-run after a retag never reuses an id
    texts = []
    for f in (spec, cfg, spec.with_name(f"{spec.stem}.points.json")):
        try:
            texts.append(hashlib.sha256(f.read_bytes()).hexdigest())
        except OSError:
            texts.append(None)
    cid = hashlib.sha256(json.dumps([subject or mod.name, run.violated or run.outcome, sched, runtime, loc_out,
                                     {k: v.get("shared") for k, v in sorted(answers.items())}, texts, v, by_runtime,
                                     reasons],
                                    sort_keys=True, default=str).encode()).hexdigest()[:12]
    if v == "confirmed":
        fn_of = {n: facts.function_at(points[n.lower()].file, points[n.lower()].line)
                 for n in mod.definitions if n.lower() in points}
        loops = {on_loop.get(t) for t in threads}
        one_loop = next(iter(loops)) if len(loops) == 1 and None not in loops else None
        # tasks of one loop that took no step of the counterexample but are parked in it (a task waiting on the
        # loop) are threads of the failure too: the one-thread shortcut must not decide their kind
        kind_threads = sorted(set(threads) | {t for t in final_pcs if one_loop and on_loop.get(t) == one_loop
                                               and final_pcs[t].lower() not in TERMINAL_PCS})
        lb_kinds: dict[str, str] = {}
        loop_bounds = _loop_suspend_labels(code, mod, run, pc_var, points,
                                           {t for t in kind_threads if on_loop.get(t)}, kinds=lb_kinds)
        related = lambda a, b: a == b or b in code.callees(a) or a in code.callees(b)      # noqa: E731
        ck = _whole_calls_kind(spec, cfg, run, mod, pc_var, kind_threads, fn_of, related, index,
                               deployment=deployment, library=library, step_actions={st.action for st in steps},
                               loop_bounds=loop_bounds)
        kind, kind_reason, kind_order = ck["kind"], ck["reason"], ck.get("order") or []
        project = projects.get(one_loop) if one_loop else None
        if one_loop and project is not None and pl_thread_ruled:
            # a pause of a cross-thread entry was judged by the thread rules: the kind is the
            # whole-call re-check's, not the one-loop label
            kind_reason += (f" (not relabelled for project event loop {project[0][len('loop:'):]}: thread(s) "
                            f"{', '.join(sorted(pl_thread_ruled))} paused where the thread rules stand)")
        elif one_loop and kind == "race" and kind_order and run.outcome == "invariant":
            # a scheduling race among tasks of one loop: refined to a plain
            # serial order of whole calls when one caller making those calls is enough (a deterministic defect),
            # else ordering (the loop's interleaving or its callbacks' place in the order)
            kind, kind_reason, kind_order = _plain_order_kind(
                code, spec, cfg, run, mod, pc_var, kind_threads, fn_of, related, index, deployment, library,
                {st.action for st in steps}, {k: v for k, v in loop_bounds.items() if lb_kinds.get(k) == "call"},
                ck, one_loop, project, steps, locs, ok, final_pcs, on_loop)
        elif one_loop and kind in ("race", "undetermined"):
            # every thread of the counterexample is a task of one event loop: they interleave only
            # where they suspend, so no OS-thread preemption is needed and there is no GIL question. Whole calls
            # cannot say more for coroutines (a task's call spans its awaits): ordering, never race
            kind, kind_order = "ordering", []
            if project is not None:
                kind_reason = (f"{PROJECT_LOOP_KIND_REASON} (@loop {one_loop}): the failure needs no thread switch "
                               "the runtime chooses, only the loop's order of whole callbacks (the whole-call re-check: "
                               + (ck["reason"] if ck["reason"].startswith(ck["kind"]) else f"{ck['kind']}: {ck['reason']}")
                               + ")")
            else:
                kind_reason = (f"tasks of one event loop (@loop {one_loop}) interleave only at their awaits: the "
                               "failure needs no thread switch the runtime chooses, only the loop's order of ready tasks "
                               "(the whole-call re-check, where a task suspending inside its call counts as a switch: " + (ck["reason"] if ck["reason"].startswith(ck["kind"])
                                                         else f"{ck['kind']}: {ck['reason']}") + ")")
    else:
        kind, kind_reason, kind_order = None, f"not decided: the verdict is {v}", []
    minimal_bounds: dict = {}
    if v == "confirmed":
        # Report-only, beside the trace: the smallest numeric bounds at which the violation still
        # reproduces (design 2026-12-16-counterexample-minimisation). The verdict and the id hash
        # above never see it; a budget-stopped search reports the original bounds and says so.
        from dataclasses import asdict as _asdict
        from .falsify import minimise_bounds as _minimise_bounds
        try:
            minimal_bounds = _asdict(_minimise_bounds(mod, conf, run))
        except Exception:
            minimal_bounds = {}
    return Confirmation(
        id=cid, subject=subject or mod.name, violated=run.violated, outcome=run.outcome, runtime=runtime,
        verdict=v, reasons=reasons, schedule=sched, locations=loc_out, preemptions=pres,
        effects=loop_checks + effects + dead + dep_checks + pred_checks.get(runtime, []) + branch,
        variables=variables, assumptions=sorted(dict.fromkeys(assumptions)), uncertain=unsure, depends_on=sorted(dict.fromkeys(depends)),
        by_runtime=by_runtime, by_runtime_reasons=by_runtime_reasons, not_checked=[BRANCHES, INIT],
        evidence="statically confirmed" if v == "confirmed" else "model-level", kind=kind, kind_reason=kind_reason,
        kind_order=kind_order, diagnostics=diagnostics,
        branch_notes=_branch_notes(code, mod, steps, locs, pc_var),
        spec=str(spec), cfg=str(cfg), minimal_bounds=minimal_bounds)

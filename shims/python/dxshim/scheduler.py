"""Deterministic scheduler for Python threads.

Code under test marks its interleaving points with a comment on the line:

    q = self.qty            # @step read
    self.qty = q - 1        # @step write

Every thread runs under a line tracer that parks it just before a marked line executes.
The scheduler then releases one thread at a time, in the order a schedule gives — for
example the order of a TLC counterexample — and waits until that thread parks again at
its next marker or finishes. So a given schedule produces the same interleaving on every
run, whatever the OS scheduler does.

Real code need not carry markers: ``points`` maps (file, line) to a step name, and
``locate`` finds a line by a fragment of its source, so a reproduction harness names its
interleaving points without editing the code under test. ``markers(path)`` lists a file's
``# @step`` markers as such points (a reproduction counts a harness file's markers as points).

A schedule that cannot be followed (a thread is not parked at the expected step, or does
not park again within the timeout because it is blocked on a real lock) raises
``ScheduleError``: the counterexample is not reproducible as given, which the caller
reports instead of guessing.

**A thread that waits mid-schedule**. A released thread that blocks inside a waiting call
(``threading.Condition.wait`` or ``wait_for``, and so ``Event.wait``, ``Semaphore.acquire``, ``Queue.get`` ...)
instead of parking at its next step is accepted, in the strict mode too, when the schedule releases another
thread's step before naming this thread again: the model's wake-up is that other thread's step (the one that
notifies), and the waiting thread must have woken and parked at its next step by the time the schedule names it.
A thread that waits when the schedule names it next with no other step between (nothing could wake it), or that
is blocked on a plain lock, is refused, with what to model. The scheduler reads where a thread waits from its
stack (``waiting_in``); a timed wait that returns on its own lets the thread run to its next step unscheduled,
as in the ``grace`` mode.

**Threads the code starts**. The scheduler used to control only the threads it creates for
the harness's workers; a thread the code under test started (``t = threading.Thread(target=self._serve); t.start()``)
ran free, so a "serial" order still overlapped it with its starter. During ``run`` and ``run_serial``, every
``threading.Thread.start`` (a ``Thread`` subclass's too) made by a thread the scheduler runs — a worker, or a thread
it adopted — is **adopted**: it gets a scheduler name, recorded in ``started`` (the name, the target's qualified
name, the starter, and where in the code it was started):
- its name is the spec thread an ``adopt`` entry gives it (``{"ses": "Server._serve"}``: the first start whose
  target's qualified name is that, or ends with ``.`` and that, or whose default name is that; ``"acc:..."``
  restricts the starter), else the default ``<starter>_<k>``, the starter's k-th start (1-based). The entry may
  name the module too (``{"ses": "pkg.mod.Server._serve"}``), which matches exactly;
- when the run names it (the schedule, ``expect`` or the serial order), it is **scheduled**: it parks before its
  first line (``ENTRY``) as soon as it starts, and its starter goes on only once it has. The schedule's first step
  for it releases it to run to that step (its code before its first labelled line runs then, as a harness worker's
  runs before the schedule starts), and from there it is released step by step like a worker. In ``run_serial`` it
  runs as a whole call in its slot of the order; a slot that comes before any call started it is a ``ScheduleError``
  (that order cannot run: the code starts that thread);
- otherwise it **runs free**, untraced, as before, and ``started`` says so (``scheduled`` False). A process
  (``multiprocessing``'s ``start``) or a ``_thread.start_new_thread`` is never adopted: it is recorded with
  ``kind`` "process" or "_thread" and a ``note`` that it ran free, and a schedule that names it is a
  ``ScheduleError`` that says why.
A thread started directly from a file in ``exempt`` (the harness's own file) is not adopted: the harness's threads are
unchanged. ``started`` is filled per run (reset at its start).
"""

from __future__ import annotations

import dis
import inspect
import linecache
import re
import sys
import threading
from dataclasses import dataclass, field
from typing import Callable

_MARK = re.compile(r"#\s*@step\s+(\w+)")
_WAIT_SETTLE = 0.05          # a thread seen inside the same wait twice this far apart is waiting
_WAIT_FUNCS = {"wait", "wait_for"}
_CALL = object()             # a call, in a worker's ``passed``
_GEN_FLAGS = inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR
_RESUME = dis.opmap.get("RESUME")
_YIELDS = {dis.opmap[n] for n in ("YIELD_VALUE", "YIELD_FROM") if n in dis.opmap}
ENTRY = "<start>"            # an adopted thread parked before its first line
_HERE = __file__


def _target_names(thread) -> list[str]:
    """The qualified names a started thread runs: its target's (through ``functools.partial`` and bound methods) and,
    for a ``Thread`` subclass that overrides ``run``, ``<Class>.run``. Each both with its module and plain
    (ADOPT matches the dotted ``mod.Class.method`` names spec authors write, not only the module-less
    ``__qualname__``); the plain qualified name stays last, which is what the ``started`` record shows."""
    import functools
    out = []
    run = getattr(type(thread), "run", None)
    if run is not None and run is not threading.Thread.run:
        cls = type(thread)
        if getattr(cls, "__module__", None):
            out.append(f"{cls.__module__}.{cls.__qualname__}.run")
        out.append(f"{cls.__qualname__}.run")
    fn = getattr(thread, "_target", None)
    while isinstance(fn, functools.partial):
        fn = fn.func
    fn = getattr(fn, "__func__", fn)
    if fn is not None:
        qn = getattr(fn, "__qualname__", None) or getattr(fn, "__name__", None) or type(fn).__qualname__
        if getattr(fn, "__module__", None):
            out.append(f"{fn.__module__}.{qn}")
        out.append(qn)
    return out or ["<none>"]


def _start_site(depth: int) -> str:
    """``file:line in function`` of the first frame above ``depth`` outside ``threading``, ``multiprocessing`` and
    this module: where the code started a thread."""
    import os
    f = sys._getframe(depth)
    std = os.path.dirname(threading.__file__) + os.sep
    lib = (std + "multiprocessing", std + "concurrent", threading.__file__, _HERE)
    while f is not None and f.f_code.co_filename.startswith(lib):
        f = f.f_back
    if f is None:
        return "?"
    return f"{os.path.basename(f.f_code.co_filename)}:{f.f_lineno} in {getattr(f.f_code, 'co_qualname', f.f_code.co_name)}"


def _matches(pattern: str, names: list[str], default: str, starter: str) -> bool:
    if ":" in pattern:
        who, pattern = pattern.split(":", 1)
        if who != starter:
            return False
    return pattern == default or any(n == pattern or n.endswith("." + pattern) for n in names)


# The key a call's tracer record is filed under: the frame's id, which CPython reuses for later frames. Tests
# replace it to make a reuse certain rather than up to the allocator.
_call_key = id


def _fresh_call(frame) -> bool:
    """Whether a 'call' trace event starts a new call, rather than a generator or coroutine resuming in the frame it
    suspended in (which also yields a 'call' event). A function's call always starts one; a generator's starts one
    at its first ``RESUME`` (oparg 0: the function's start; a resume after a yield or await has another)."""
    if not frame.f_code.co_flags & _GEN_FLAGS:
        return True
    i, code = frame.f_lasti, frame.f_code.co_code
    if _RESUME is not None and 0 <= i < len(code) - 1 and code[i] == _RESUME:
        return code[i + 1] & 3 == 0
    return i < 0


def _prime_opcode_events() -> None:
    """Make later ``sys.settrace`` calls deliver opcode events on CPython 3.12.

    3.12 turns opcode events on only in a settrace call made after some frame set ``f_trace_opcodes``
    (an interpreter-wide setting that persists). Unprimed, whether a worker got them raced with the other
    workers' first call events: about half the two-thread runs got none. It must run before any worker
    exists: setting it while another thread runs traced code crashes 3.12 (segfault). Hence once, at
    import. 3.13+ need no priming."""
    if sys.version_info[:2] == (3, 12):
        sys._getframe().f_trace_opcodes = True


_prime_opcode_events()


def _call_ends(frame) -> bool:
    """Whether a 'return' trace event ends the call: not a generator or coroutine suspending at a yield or await."""
    if not frame.f_code.co_flags & _GEN_FLAGS:
        return True
    i, code = frame.f_lasti, frame.f_code.co_code
    return not (0 <= i < len(code) and code[i] in _YIELDS)


class ScheduleError(RuntimeError):
    pass


@dataclass
class _Worker:
    name: str
    fn: Callable[[], object]
    at: str | None = None            # marker the thread is parked at, or None
    last: str | None = None          # the step it was last released from (where a hung thread blocked)
    finished: bool = False
    result: object = None
    error: BaseException | None = None
    waiting: str | None = None       # where it waits inside a Condition.wait, released but not parked
    passed: list = field(default_factory=list)   # since its last release: (step, code, line) per labelled line it
                                                 # ran, (_CALL, code) per call it made into a file with labels
    go: threading.Event = field(default_factory=threading.Event)
    parked: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None


_SPANS: dict[str, dict[int, int]] = {}
_WITH_BODIES: dict[str, dict[int, tuple[int, int]]] = {}


def _parse_spans(filename: str) -> None:
    import ast
    spans: dict[int, int] = {}
    bodies: dict[int, tuple[int, int]] = {}
    try:
        tree = ast.parse(open(filename).read())
    except (OSError, SyntaxError):
        tree = None
    for node in ast.walk(tree) if tree else ():
        if isinstance(node, (ast.With, ast.AsyncWith)) and node.body:
            bodies[node.lineno] = (node.body[0].lineno, node.end_lineno or node.body[-1].lineno)
        if isinstance(node, ast.stmt) and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                               ast.ClassDef, ast.If, ast.For, ast.While,
                                                               ast.With, ast.Try, ast.AsyncWith, ast.AsyncFor)):
            spans[node.lineno] = max(spans.get(node.lineno, node.lineno), node.end_lineno or node.lineno)
    _SPANS[filename], _WITH_BODIES[filename] = spans, bodies


def _statement_end(filename: str, lineno: int) -> int:
    """Last line of the simple statement that starts at ``lineno`` (the line itself if unknown)."""
    if filename not in _SPANS:
        _parse_spans(filename)
    return _SPANS[filename].get(lineno, lineno)


def _with_body(filename: str, lineno: int) -> tuple[int, int] | None:
    """(first, last) line of the block of the ``with`` statement that starts at ``lineno``, if any."""
    if filename not in _WITH_BODIES:
        _parse_spans(filename)
    return _WITH_BODIES[filename].get(lineno)


def _marker(filename: str, lineno: int) -> str | None:
    m = _MARK.search(linecache.getline(filename, lineno))
    return m.group(1) if m else None


def waiting_in(thread: threading.Thread | None) -> str | None:
    """Where ``thread`` is blocked inside ``threading.Condition.wait`` (or ``wait_for``; ``Event.wait``,
    ``Semaphore.acquire``, ``Barrier.wait`` and ``queue.Queue`` wait through it): the waiting call and the
    first frame outside ``threading`` and ``queue`` that made it, as ``Condition.wait in fn (file:line)``.
    None when it is not waiting there (running, parked, blocked on a plain lock, or finished)."""
    import os
    import queue
    if thread is None or thread.ident is None:
        return None
    frame = sys._current_frames().get(thread.ident)
    lib = {os.path.abspath(threading.__file__), os.path.abspath(queue.__file__)}
    f = frame
    while f is not None:
        code = f.f_code
        if code.co_name in _WAIT_FUNCS and os.path.abspath(code.co_filename) == os.path.abspath(threading.__file__) \
                and getattr(code, "co_qualname", "").startswith("Condition."):
            caller = f.f_back
            while caller is not None and os.path.abspath(caller.f_code.co_filename) in lib:
                caller = caller.f_back
            if caller is None:
                return f"Condition.{code.co_name}"
            c = caller.f_code
            return (f"Condition.{code.co_name} in {getattr(c, 'co_qualname', c.co_name)} "
                    f"({os.path.basename(c.co_filename)}:{caller.f_lineno})")
        f = f.f_back
    return None


def markers(path) -> dict[tuple[str, int], str]:
    """(file, line) -> step for every ``# @step <name>`` marker in the file at ``path``: the points a
    file's markers name, in the form ``points`` takes (the path as given, made absolute)."""
    import os
    path = os.path.abspath(str(path))
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return {}
    return {(path, i): m.group(1) for i, line in enumerate(lines, start=1) if (m := _MARK.search(line))}


def locate(module, fragment: str, *, within=None, occurrence: int | None = None,
           strict: bool = False) -> tuple[str, int]:
    """(file, line) of a line of ``module``'s source file containing ``fragment``.

    By default the first such line of the whole file (``module`` may be any object of that
    file). ``within`` (a function, method or class, or its dotted name as a string, such as
    ``"Client.reconnect"``, looked up in ``module``'s module, or a fully qualified
    ``"pkg.mod.Client.reconnect"``) searches only its own source lines, in its own file. ``occurrence`` picks the n-th match (1-based) of the searched lines. ``strict``
    refuses a fragment that matches more than one line unless ``occurrence`` says which,
    listing the matches, instead of silently taking the first."""
    import inspect
    if isinstance(within, str):
        within = _resolve_dotted(module, within)
    if within is not None:
        target = inspect.unwrap(getattr(within, "__func__", within))
        path = inspect.getsourcefile(target)
        src, start = inspect.getsourcelines(target)
        where = getattr(target, "__qualname__", repr(target))
    else:
        path = inspect.getsourcefile(module)
        src, start, where = open(path).read().splitlines(), 1, path
    hits = [(i, line) for i, line in enumerate(src, start=start) if fragment in line]
    if not hits:
        raise ScheduleError(f"no line of {where} contains {fragment!r}")
    if occurrence is not None:
        if not 1 <= occurrence <= len(hits):
            raise ScheduleError(f"occurrence {occurrence} of {fragment!r} asked, but {where} has "
                                f"{len(hits)}: " + "; ".join(f"{path}:{i}: {t.strip()}" for i, t in hits))
        return path, hits[occurrence - 1][0]
    if strict and len(hits) > 1:
        raise ScheduleError(f"{fragment!r} is ambiguous in {where}: {len(hits)} lines match ("
                            + "; ".join(f"{path}:{i}: {t.strip()}" for i, t in hits)
                            + "); pass within= or occurrence=")
    return path, hits[0][0]


def _resolve_dotted(module, dotted: str):
    """The object a dotted name names: looked up attribute by attribute in ``module``'s module (or
    ``module`` itself, when it is a module), else imported as a fully qualified name. A property
    resolves to its getter; a classmethod or staticmethod through the class to its function."""
    import importlib
    import inspect
    import types

    def walk(obj, parts):
        for part in parts:
            raw = inspect.getattr_static(obj, part) if isinstance(obj, type) else getattr(obj, part)
            if isinstance(raw, property):
                raw = raw.fget
            elif isinstance(raw, (classmethod, staticmethod)):
                raw = raw.__func__
            obj = raw
        return obj

    parts = [p for p in dotted.split(".") if p]
    if not parts:
        raise ScheduleError(f"within={dotted!r} names nothing")
    home = module if isinstance(module, types.ModuleType) else inspect.getmodule(module)
    if home is not None:
        try:
            return walk(home, parts)
        except AttributeError:
            pass
    for cut in range(len(parts) - 1, 0, -1):
        try:
            mod = importlib.import_module(".".join(parts[:cut]))
        except ImportError:
            continue
        try:
            return walk(mod, parts[cut:])
        except AttributeError:
            break
    where = getattr(home, "__name__", repr(module))
    raise ScheduleError(f"within={dotted!r}: no such function, method or class in {where} (nor importable "
                        "as a fully qualified name)")


class Hang(ScheduleError):
    """The schedule was followed, and then these threads never finished: blocked for good.
    ``where``: for each hung thread, the step it was last released from (None: never released)."""

    def __init__(self, threads: list[str], log: list[tuple[str, str]], where: dict[str, str | None] | None = None):
        self.threads, self.log, self.where = threads, list(log), dict(where or {})
        super().__init__(f"threads {threads} never finished after the schedule {log}")


class DeterministicScheduler:
    """``grace=None`` (strict): a released thread must park again at its next step. With a
    ``grace`` in seconds, a thread that does not park within it is taken as *blocked* (on a
    condition or a lock another thread will release) and the schedule continues; it must
    have parked by the time the schedule names it again. A thread still unfinished when
    nothing else can run is reported as ``Hang`` — how a deadlock or lost wakeup shows on
    real code."""

    def __init__(self, workers: dict[str, Callable[[], object]], *, timeout: float = 5.0,
                 points: dict[tuple[str, int], str] | None = None, grace: float | None = None,
                 record: bool = False, raise_errors: bool = True, adopt: dict[str, str] | None = None,
                 exempt=()):
        """``record``: also record every bytecode instruction each worker executes and where it was
        parked (``self.recorder``, a ``dxshim.gil.Recorder``), for ``dxshim.gil.analyse``. Off by
        default: it traces every opcode, which is slow.

        ``raise_errors``: a worker that raised has its exception re-raised when the run ends (the
        default). False: the run returns normally, the worker's result is the exception object, and
        ``errors`` names each worker that raised — so a caller can judge the run's outcome.

        ``adopt``: spec thread name -> the thread the code starts that it names; ``exempt``: files whose own
        ``start()`` calls are not adopted (the module docstring). A scheduled adopted thread's result (or
        exception) is in the run's results under its name; ``errors`` stays the workers' own."""
        self.workers = {n: _Worker(n, f) for n, f in workers.items()}
        self.adopt = {str(k): str(v) for k, v in (adopt or {}).items()}
        self.exempt = {str(f) for f in exempt}
        self.adopted: dict[str, _Worker] = {}      # scheduled adopted threads of the current run, by name
        self.started: list[dict] = []              # every start a scheduled thread made in the current run
        self._names: set[str] = set()              # the names the current run schedules
        self._ident: dict[int, str] = {}           # OS thread -> its scheduler name, for the threads it runs or adopted
        self._counts: dict[str, int] = {}
        self._bound: set[str] = set()
        self._alock = threading.Lock()
        if record:
            from .gil import Recorder
            self.recorder = Recorder()
        else:
            self.recorder = None
        self.timeout = timeout
        self.grace = grace
        self.raise_errors = raise_errors
        self.log: list[tuple[str, str]] = []
        self.points = {(str(f), int(n)): s for (f, n), s in (points or {}).items()}
        self._label_files: dict[str, bool] = {}

    def _step_at(self, filename: str, lineno: int) -> str | None:
        return self.points.get((filename, lineno)) or _marker(filename, lineno)

    def _labelled(self, filename: str) -> bool:
        """Whether a file has a labelled line: a point, or a ``# @step`` marker."""
        got = self._label_files.get(filename)
        if got is None:
            got = self._label_files[filename] = (filename in {f for f, _ in self.points}
                                                 or any(_MARK.search(t) for t in linecache.getlines(filename)))
        return got

    def _tracer_for(self, w: _Worker):
        # _call_key(frame) -> [span of the marked statement the call parked at, line of its previous line event], for
        # the call that frame runs NOW. A finished frame's id is reused by later frames (a later
        # call of the same function then did not park at the line it had parked at, silently), so the record is
        # made new when a call starts and dropped when it ends; a generator or coroutine keeps its record across a
        # yield or await (``_fresh_call``, ``_call_ends``).
        calls: dict[int, list] = {}
        key = _call_key
        rec = self.recorder
        log = rec.log(w.name) if rec is not None else None

        def local(frame, event, arg):
            if event == "opcode":
                rec.on_opcode(log, frame)
                return local
            if event == "return":
                if log is not None:
                    rec.on_return(log, frame)
                if _call_ends(frame):
                    calls.pop(key(frame), None)
            if event == "line":
                # A statement spread over several lines yields line events for its first line
                # more than once (before and after its continuation lines). That is one
                # arrival: after parking at a marked line, the call does not park there again
                # until execution has left that statement.
                st = calls.setdefault(key(frame), [None, None])
                line, span = frame.f_lineno, st[0]
                prev, st[1] = st[1], line
                if span is not None and not (span[0] <= line <= span[1]):
                    st[0] = span = None
                # Python 3.14 also yields a line event for a ``with`` line when its block exits,
                # with the context (a lock) still held. Only the entry is an arrival: a ``with``
                # line reached straight from inside its own block is the exit.
                body = _with_body(frame.f_code.co_filename, line)
                leaving = body is not None and prev is not None and body[0] <= prev <= body[1]
                label = None if leaving else self._step_at(frame.f_code.co_filename, line)
                if label is not None:
                    w.passed.append((label, frame.f_code, line))
                step = None if span is not None else label
                if step is not None:
                    st[0] = (line, _statement_end(frame.f_code.co_filename, line))
                    w.at = step
                    w.go.clear()
                    if log is not None:
                        rec.on_park(log, step, frame)
                    w.parked.set()
                    if not w.go.wait(self.timeout * 4):
                        raise ScheduleError(f"thread {w.name} was never released from step {step!r}")
                    if log is not None:
                        rec.on_release(log)
            return local

        def global_(frame, event, arg):
            if frame.f_code.co_filename == _HERE:
                return None                       # the scheduler's own code (an adopted start): not the code's
            if _fresh_call(frame):
                calls[key(frame)] = [None, None]  # a new call: its frame may reuse a finished one's id
            if self._labelled(frame.f_code.co_filename):
                w.passed.append((_CALL, frame.f_code))
            if log is not None:
                rec.on_call(log, frame)
                # opcode events reach only a frame whose f_trace is already set (3.13, 3.14)
                frame.f_trace = local
                frame.f_trace_opcodes = True
            return local
        return global_

    def _run(self, w: _Worker, adopted: bool = False):
        self._ident[threading.get_ident()] = w.name
        if adopted:
            # a scheduled thread the code started: park before its first line until the schedule (or its
            # serial slot) releases it
            w.at = ENTRY
            w.go.clear()
            w.parked.set()
            if not w.go.wait(self.timeout * 4):
                w.error = ScheduleError(f"thread {w.name} (started by the code) was never released from its start")
                w.at, w.finished = None, True
                self._ident.pop(threading.get_ident(), None)
                w.parked.set()
                return
        if self.recorder is not None:
            self.recorder.bind(self.recorder.log(w.name))
        sys.settrace(self._tracer_for(w))
        try:
            w.result = w.fn()
        except BaseException as exc:  # recorded and re-raised by the scheduler
            w.error = exc
        finally:
            sys.settrace(None)
            if self.recorder is not None:
                self.recorder.log(w.name).finished = True      # thread exit: a switch point
            w.at, w.finished = None, True
            self._ident.pop(threading.get_ident(), None)
            w.parked.set()

    # -- threads the code starts (the module docstring) ---------------------------------------
    def _everyone(self) -> dict[str, _Worker]:
        """The workers and the scheduled adopted threads of the current run, by name."""
        return {**self.workers, **self.adopted}

    def _install(self, names) -> None:
        """Adopt the starts made from here on by the threads this scheduler runs, until ``_uninstall``."""
        import _thread
        self._names = {str(n) for n in names}
        self.adopted, self.started, self._counts, self._bound = {}, [], {}, set()
        sched = self
        orig = threading.Thread.start

        def start(thread, *a, **k):
            return sched._on_start(thread, orig, a, k)

        self._saved = [(threading.Thread, "start", orig)]
        threading.Thread.start = start
        try:
            import multiprocessing.process as mp
        except ImportError:  # pragma: no cover
            mp = None
        if mp is not None:
            porig = mp.BaseProcess.start

            def pstart(proc, *a, **k):
                sched._unadopted(proc, "process", getattr(proc, "_target", None))
                return porig(proc, *a, **k)
            self._saved.append((mp.BaseProcess, "start", porig))
            mp.BaseProcess.start = pstart
        torig = _thread.start_new_thread

        def tstart(fn, *a, **k):
            sched._unadopted(None, "_thread", fn)
            return torig(fn, *a, **k)
        self._saved.append((_thread, "start_new_thread", torig))
        _thread.start_new_thread = tstart

    def _uninstall(self) -> None:
        for owner, attr, orig in reversed(getattr(self, "_saved", [])):
            setattr(owner, attr, orig)
        self._saved = []

    def _starter(self, depth: int) -> str | None:
        """The scheduler name of the thread making a start, when the start is to be adopted: made by a thread this
        scheduler runs (or adopted), and not directly from an ``exempt`` file."""
        starter = self._ident.get(threading.get_ident())
        if starter is None:
            return None
        caller = sys._getframe(depth)
        while caller is not None and caller.f_code.co_filename == _HERE:
            caller = caller.f_back
        if caller is not None and caller.f_code.co_filename in self.exempt:
            return None
        return starter

    def _name_for(self, starter: str, names: list[str]) -> str:
        self._counts[starter] = k = self._counts.get(starter, 0) + 1
        default = f"{starter}_{k}"
        for spec_name, pattern in self.adopt.items():
            if spec_name not in self._bound and _matches(pattern, names, default, starter):
                self._bound.add(spec_name)
                return spec_name
        return default

    def _unadopted(self, obj, kind: str, target) -> None:
        """Record a start the scheduler cannot adopt (a process, a ``_thread`` start): it runs free."""
        starter = self._starter(3)
        if starter is None:
            return
        import functools
        while isinstance(target, functools.partial):
            target = target.func
        target = getattr(target, "__func__", target)
        tname = getattr(target, "__qualname__", None) or getattr(target, "__name__", None) or repr(target)
        with self._alock:
            name = self._name_for(starter, [tname])
            self.started.append({"name": name, "target": tname, "starter": starter, "where": _start_site(3),
                                 "kind": kind, "scheduled": False,
                                 "note": ("a process: the scheduler cannot run its steps, so it was not adopted and "
                                          "ran free" if kind == "process" else
                                          "started through _thread.start_new_thread, not threading.Thread: not "
                                          "adopted, it ran free")})

    def _on_start(self, thread, orig, a, k):
        starter = self._starter(3)
        if starter is None:
            return orig(thread, *a, **k)
        names = _target_names(thread)
        with self._alock:
            name = self._name_for(starter, names)
            scheduled = name in self._names and name not in self.workers and name not in self.adopted
            self.started.append({"name": name, "target": names[-1], "starter": starter, "where": _start_site(3),
                                 "kind": "thread", "scheduled": scheduled})
        body = thread.run
        if not scheduled:
            sched = self

            def run_free():
                me = threading.get_ident()
                sched._ident[me] = name     # what it starts is named after it
                try:
                    return body()
                finally:
                    sched._ident.pop(me, None)
            thread.run = run_free
            return orig(thread, *a, **k)
        w = _Worker(name, body)
        w.thread = thread
        self.adopted[name] = w
        thread.run = lambda: self._run(w, adopted=True)
        out = orig(thread, *a, **k)
        if not w.parked.wait(self.timeout):
            raise ScheduleError(f"thread {name}, started by {starter}, never reached its start")
        return out

    def _missing(self, name: str, where: str) -> str:
        """Why ``name`` is not a thread of the run: an unknown name, or a thread the code was to start."""
        pattern = self.adopt.get(name)
        bad = next((s for s in self.started if s["name"] == name), None)
        if pattern is None and bad is None:
            seen = "; ".join(f"{s['name']} ({s['target']}, by {s['starter']} at {s['where']})" for s in self.started)
            return f"{where} names unknown worker {name!r}" + (f" (code-started so far: {seen})" if seen else "")
        if bad is not None and not bad["scheduled"]:
            return f"{where} names {name}, which the code started as a {bad['kind']} ({bad['where']}): {bad.get('note') or 'it ran free'}"
        seen = "; ".join(f"{s['name']} ({s['target']}, by {s['starter']} at {s['where']})" for s in self.started)
        return (f"{where} names {name}, the thread the code starts that ADOPT names ({pattern!r})"
                + ", but no call before it started such a thread" + (f" (code-started so far: {seen})" if seen else
                                                                      " (no thread was started)"))

    def _release(self, w: _Worker, step: str | None, *, may_wait: bool = False, next_step: str | None = None) -> None:
        """Release ``w`` from ``step`` and wait for it to park again. Strict mode (no ``grace``): with
        ``may_wait`` (another thread's step comes before ``w``'s next one), ``w`` may instead block inside a
        Condition.wait, to be woken by that step (module docstring)."""
        w.last = step
        w.waiting = None
        w.passed = []
        w.parked.clear()
        w.go.set()
        if self.grace is not None:
            w.parked.wait(self.grace)
            return
        where = self._await_park(w, settle=may_wait)
        if where is None:
            return
        if may_wait and where:
            w.waiting = where
            return
        after = repr(step) if step is not None else "its start (a thread the code started)"
        if where:
            raise ScheduleError(
                f"{w.name} did not reach its next step after {after}: it waits inside {where}, and "
                + (f"the schedule names {w.name} again (at {next_step!r}) before any other thread's step"
                   if next_step else "no other thread is left to run")
                + " that could wake it. Model the wake-up: the step of another thread that notifies must come "
                  f"before {w.name}'s next step (or the wait must be {w.name}'s last step, for a deadlock)")
        raise ScheduleError(f"{w.name} did not reach its next step after {after} (blocked on a real lock?)")

    def _await_park(self, w: _Worker, *, settle: bool) -> str | None:
        """None once ``w`` parks (or finishes) within the timeout; else where it waits inside a Condition.wait
        (``waiting_in``), or "" when it is blocked otherwise. With ``settle``, a thread seen inside the same wait
        twice, ``_WAIT_SETTLE`` apart, is taken as waiting at once rather than after the whole timeout."""
        import time
        end = time.monotonic() + self.timeout
        seen = None
        while True:
            if w.parked.wait(_WAIT_SETTLE):
                return None
            where = waiting_in(w.thread)
            if settle and where is not None and where == seen:
                return where
            seen = where
            if time.monotonic() >= end:
                return where or ""
    def run(self, schedule: list[tuple[str, str]], expect: dict[str, str] | None = None) -> dict[str, object]:
        """Run the workers in ``schedule`` order: a list of (worker, step) pairs.

        ``expect``: worker -> the step the counterexample has it take next, after its last step in ``schedule``
        (where the model leaves it). A worker that, released from its last scheduled step, ran through a line
        labelled with that step without stopping there and then finished, or stopped at another step, left the
        counterexample's path: ``ScheduleError`` (such a replay used to go on silently and
        report a failure other than the one modelled)."""
        self._install({n for n, _ in schedule} | set(expect or {}))
        try:
            if self.recorder is None:
                return self._run_schedule(schedule, expect)
            self.recorder.start()
            try:
                return self._run_schedule(schedule, expect)
            finally:
                self.recorder.stop()
        finally:
            self._uninstall()

    def _off_path(self, expect: dict[str, str] | None) -> None:
        """``ScheduleError`` for the first worker of ``expect`` that left the counterexample's path (``run``)."""
        import os
        for name, step in sorted((expect or {}).items()):
            w = self._everyone().get(name)
            if w is None or w.error is not None or w.waiting or not w.parked.is_set():
                continue                          # raised (the failure, maybe), waits, or still runs: no evidence
            if not w.finished and w.at == step:
                continue
            # evidence: a line labelled with that step, run in a call it made after its release (not the statement
            # it was released from, whose first line a statement over several lines runs again)
            called, ran = set(), None
            for e in w.passed:
                if e[0] is _CALL:
                    called.add(e[1])
                elif e[0] == step and e[1] in called:
                    ran = (e[1].co_filename, e[2])
                    break
            if ran is None:
                continue                          # it never reached that step's line anew: no evidence
            f, n = ran
            raise ScheduleError(
                f"the replay left the counterexample's path: the counterexample leaves {name} about to take step "
                f"{step!r} after its last step {w.last!r}, but on the real code it ran through the line labelled "
                f"{step!r} ({os.path.basename(f)}:{n}) without the scheduler stopping it there, and then "
                + ("finished" if w.finished else f"stopped at step {w.at!r}")
                + "; the replay is not the counterexample, so its check decides nothing")

    def _run_schedule(self, schedule: list[tuple[str, str]], expect: dict[str, str] | None = None) -> dict[str, object]:
        for w in self.workers.values():
            w.thread = threading.Thread(target=self._run, args=(w,), daemon=True, name=f"sched-{w.name}")
            w.thread.start()
        for w in self.workers.values():
            if not w.parked.wait(self.timeout):
                raise ScheduleError(f"thread {w.name} never reached a step marker")
        for i, (name, step) in enumerate(schedule):
            w = self._everyone().get(name)
            if w is None:
                raise ScheduleError(self._missing(name, "schedule"))
            if w.at == ENTRY and w.parked.is_set() and not w.finished:
                # a thread the code started, first named here: it runs from its start to this step
                self._release(w, None, next_step=step)
            if not w.parked.wait(self.timeout):
                if w.waiting:
                    raise ScheduleError(
                        f"schedule wants {name} at step {step!r}, but it is still waiting inside {w.waiting}: no "
                        f"step released since {w.last!r} woke it (the step that notifies must have a point before "
                        f"{name}'s step {step!r}, and leave the lock the wait needs)")
                raise ScheduleError(f"schedule wants {name} at step {step!r}, but it is still blocked")
            if w.finished or w.at != step:
                raise ScheduleError(f"schedule wants {name} at step {step!r}, but it is "
                                    f"{'finished' if w.finished else f'at {w.at!r}'}")
            self.log.append((name, step))
            # may it wait inside a Condition.wait after this step? Only if another thread's step comes before its
            # next one (or, with no next one, another thread is still to run): that step can wake it
            later = schedule[i + 1:]
            nxt = next((j for j, (n, _) in enumerate(later) if n == name), None)
            may_wait = (any(n != name for n, _ in later[:nxt]) if nxt is not None else
                        any(n != name for n, _ in later) or any(not o.finished for o in self._everyone().values()
                                                                if o is not w))
            self._release(w, step, may_wait=may_wait, next_step=later[nxt][1] if nxt is not None else None)
        self._off_path(expect)
        if self.recorder is not None:
            self.recorder.mark_schedule_end()     # pauses released from here on are past the counterexample
        # let every worker run to completion: release whichever is parked, until all finish
        # or none can move (then the rest are hung)
        import time
        while True:
            pending = [w for w in self._everyone().values() if not w.finished]
            if not pending:
                break
            ready = next((w for w in pending if w.parked.is_set()), None)
            if ready is not None:
                self._release(ready, ready.at) if self.grace is not None else self._finish_strict(ready)
                continue
            end = time.monotonic() + self.timeout
            while time.monotonic() < end and not any(w.parked.is_set() for w in pending):
                time.sleep(0.01)
            if not any(w.parked.is_set() for w in pending):
                raise Hang(sorted(w.name for w in pending), self.log, {w.name: w.last for w in pending})
        return self._results()

    def run_serial(self, order: list[str]) -> dict[str, object]:
        """Run each worker to completion before the next starts: the control that shows a
        failure depends on the interleaving. Workers wait at their first step until their turn. A thread the code
        starts that the order names runs as a whole call in its slot (the module docstring)."""
        self._install(order)
        try:
            return self._run_serial(order)
        finally:
            self._uninstall()

    def _run_serial(self, order: list[str]) -> dict[str, object]:
        for w in self.workers.values():
            w.thread = threading.Thread(target=self._run, args=(w,), daemon=True, name=f"sched-{w.name}")
            w.thread.start()
        for w in self.workers.values():
            if not w.parked.wait(self.timeout):
                raise ScheduleError(f"thread {w.name} never reached a step marker")
        for name in order:
            w = self._everyone().get(name)
            if w is None:
                raise ScheduleError(self._missing(name, f"serial order {', '.join(order)}"))
            while not w.finished:
                if not w.parked.wait(self.timeout):
                    raise Hang([name], self.log, {name: w.last})
                if w.finished:
                    break
                if w.at != ENTRY:
                    self.log.append((name, w.at))
                w.last = w.at
                w.passed = []
                w.parked.clear()
                w.go.set()
                if not w.parked.wait(self.timeout):
                    raise Hang([name], self.log, {name: w.last})
        return self._results()

    @property
    def errors(self) -> dict[str, BaseException]:
        """Worker name -> the exception it raised, for each worker that raised."""
        return {n: w.error for n, w in self.workers.items() if w.error is not None}

    def _results(self) -> dict[str, object]:
        for w in self.workers.values():
            w.thread.join(self.timeout)
            if w.error is not None and self.raise_errors:
                raise w.error
        for w in self.adopted.values():
            w.thread.join(self.timeout)
        return {n: (w.error if w.error is not None else w.result) for n, w in self._everyone().items()}

    def _finish_strict(self, w: _Worker) -> None:
        w.last = w.at
        w.waiting = None
        w.passed = []
        w.parked.clear()
        w.go.set()
        others = any(not o.finished for o in self._everyone().values() if o is not w)
        where = self._await_park(w, settle=others)
        if where is None:
            return
        if where and others:
            w.waiting = where          # another unfinished thread may wake it; if none does, the run hangs
            return
        raise ScheduleError(f"{w.name} did not finish" + (f": it waits inside {where}" if where else ""))


_PC_PAIR = re.compile(r"\"?(\w+)\"?\s*(?:\|->|:>)\s*\"?(\w+)\"?")
_TUPLE_ITEM = re.compile(r'"((?:[^"\\]|\\.)*)"|([^\s,]+)')


def pc_map(raw: str) -> dict[str, str]:
    """Thread -> pc label, from TLC's printed value of a per-thread program counter.

    TLC prints a function as ``(A :> "read" @@ B :> "write")`` (or ``1 :> "read"`` for a single
    thread), a function over a set of names as a record ``[A |-> "read", B |-> "write"]``, and a
    function whose domain is ``1..N`` as a tuple ``<<"read", "write">>``: the threads are then
    ``"1"`` .. ``"N"``, as TLC names them in an action's arguments (``Accept(2)``)."""
    raw = (raw or "").strip()
    if raw.startswith("<<") and raw.endswith(">>"):
        return {str(i): q or b
                for i, (q, b) in enumerate(_TUPLE_ITEM.findall(raw[2:-2]), start=1)}
    return dict(_PC_PAIR.findall(raw))


def schedule_from_trace(trace, *, pc_var: str = "pc", step_of: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """Turn a TLC counterexample into a schedule.

    Convention: the spec keeps a per-thread program counter ``pc`` (a function from thread
    to label, printed by TLC as ``(A :> "read" @@ B :> "read")``, as a record ``[A |-> "read"]``, or,
    over ``1..N``, as a tuple ``<<"read", "read">>``: ``pc_map``). At each step exactly one
    thread's pc changes; that thread performed the action named in the trace. The step
    run is the action's name, lower-cased, unless ``step_of`` maps it.
    """
    def pcs(values):
        return pc_map(values.get(pc_var, ""))

    out: list[tuple[str, str]] = []
    prev = None
    for state in trace:
        cur = pcs(state.values)
        if prev is not None and state.action not in ("Init", "Stuttering"):
            step = (step_of or {}).get(state.action, state.action.lower())
            if len(state.args) == 1:
                # TLC names the actor itself: <Read("A") ...>
                out.append((state.args[0], step))
            else:
                moved = [t for t in cur if cur[t] != prev.get(t)]
                if len(moved) != 1:
                    raise ScheduleError(f"step {state.index} ({state.action}) changed the pc of {moved or 'no'} "
                                        "thread(s); cannot attribute it to one thread")
                out.append((moved[0], step))
        prev = cur
    return out

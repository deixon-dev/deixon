"""Can CPython with the GIL produce the pauses a replay forced?

``DeterministicScheduler`` parks a thread at the boundary before a source line and runs other
threads meanwhile. A thread under the GIL cannot be switched out at an arbitrary boundary,
only where the interpreter checks for a switch request. A forced pause at a boundary GIL
CPython never switches at may be an interleaving that only a free-threaded build (or another
runtime) can produce. This module records what each thread executed during a replay
(``Recorder``, driven by the scheduler's tracer) and decides, for every forced pause, whether
an equivalent pause is reachable under the GIL (``analyse``).

Where GIL CPython 3.12-3.14 can switch a thread, and what this module relies on
--------------------------------------------------------------------------------
A thread drops the GIL only at an eval-breaker check (or inside a C call that releases it).
The checks are, in ``Python/bytecodes.c``:

* **RESUME** with ``oparg & 3 < 2`` — at function entry (also a property getter, ``__eq__`` or
  any Python code called implicitly) and on resumption after ``yield``; not after
  ``yield from``/``await``. Recorded as a synthetic RESUME at each traced ``call`` event (the
  tracer gets no opcode event for RESUME), at the instruction ``f_lasti`` names. A call of a
  Python callee (or of one ``sys.monitoring`` did not identify) whose entry was not recorded still
  counts a switch point at that entry: "unreachable" needs positive knowledge that no switch point
  lies between, never an unseen callee.
* **JUMP_BACKWARD** — a loop back-edge (not JUMP_BACKWARD_NO_INTERRUPT).
* **after a CALL / CALL_KW / CALL_FUNCTION_EX returns** when the callee is not a Python function:
  the check runs after the C callee returns, so its effect (``deque.append``) happens BEFORE
  the switch. A call of a Python function (or a bound method of one) is *inlined* — the
  interpreter pushes the frame without recursing and never runs the post-call check; the
  switch point is the callee's own RESUME. ``PY_RETURN_IS_SWITCH`` flips this.
* **inside a C call that may block** (lock acquire, sleep, socket/select/file I/O,
  ``_queue``): the GIL is released before the call's effect, so a switch just before the
  CALL is also counted for those (``_may_block``).
* thread start and thread exit.

Measured, not only read (scratch probe, ~4-5M samples per row, each of 3.12.13, 3.13.13,
3.14.6, ``sys.setswitchinterval(1e-6)``): a thread observing another between two adjacent
attribute stores: 0; right after a C call (``setattr``, ``deque.append``, effect visible):
>1M; at a function's or a property getter's RESUME: >1M; at an inner JUMP_BACKWARD: >2M;
right after a *Python* function returned: 0; right after a hot ``list.append`` (specialised
to CALL_LIST_APPEND, which skips the check): 0. Specialised forms that skip the check
(CALL_LIST_APPEND, CALL_LEN, CALL_ISINSTANCE, CALL_TYPE_1) are still counted as switch
points: a cold call site runs the generic CALL, which checks, so counting them can only make
a verdict more lenient (reachable), never a false "unreachable".

A free-threaded build with the GIL disabled (``sys._is_gil_enabled()`` False) can switch
anywhere: every pause is reachable and nothing is analysed. On 3.12 a ``settrace`` tracer
gets opcode events only if some frame set ``f_trace_opcodes`` before ``sys.settrace`` ran;
the scheduler primes that once at import (``scheduler._prime_opcode_events``). Were a thread
still to get no opcode events, the analysis says "uncertain" for its pauses rather than guess.

Python 2 (``switch_model="py2"``) switches threads between any two
bytecodes once its check interval elapses, so every instruction boundary is a switch point
and every recorded pause is reachable. The recording still runs on CPython 3.12-3.14 (the
replay's interpreter); only the switch rules change. Ask for it through
``reproduce(..., switch_model="py2")`` (or a deployment model whose ``python_runtime`` is
``cpython2-gil``); the default stays CPython 3.12-3.14's rules.

The rule
--------
For a pause of thread A at boundary b (index into A's executed instructions) during which
other threads ran: take the nearest switch point s <= b and the nearest s >= b. Moving the
pause to s reorders A's instructions between s and b with the other threads' accesses that
happened in between (in time). The move is harmless when no such pair *conflicts*: A writes
what another reads or writes, or A reads what another writes. The pause is
**reachable** if either side has no conflict, **unreachable** if both sides have a definite
conflict, **uncertain** otherwise (an item access whose container is unknown, a thread that
never reached another switch point, a recording that failed). The nearest switch point on a
side dominates the farther ones: a farther one moves a superset of instructions past a superset
of accesses. Put the other way: a pause is reachable from before only if a switch point lies
between A's *last* instruction that conflicts with what the others did during the pause and the
pause itself; a switch point before such an instruction does not count, since moving the others'
accesses there changes what that instruction sees (a loop that iterates a deque another thread
appends to raises "deque mutated during iteration" instead). A worker's instructions before its
first park (its prologue, before its first scheduled step) are not "the others" inside any pause:
they can always be ordered before the other thread parked. Each pause is judged
on its own; a schedule with several forced pauses is called
reachable when each one is, which does not prove they can all be moved at once.

The finding
-----------
The scheduler pauses threads at whole-line boundaries that TLC's trace chose. An unreachable
pause says that THIS counterexample's interleaving needs a switch the GIL cannot make; the real
failure may need a switch inside a line instead (right after ``time.time()`` returns, between a
check and a use: otherwise GIL-reachable races would be labelled "free-threaded only").
So an unreachable pause is judged a second time (``_finding``): the paused thread's *check* is its
last read, before the pause and after its own last write of it, of an item another thread writes
during the pause (an earlier read is superseded: a write landing before the re-read is seen); its *use* is its first access of that item after the pause. The finding
is unreachable (``gil_reachable`` False, "free-threaded only") only when some unreachable pause has
such pairs and none of their check-to-use spans holds a switch point, at instruction level, ends
included (``if not self.ready: return`` / ``self.ready = False``: no switch point). A switch point in
a span means another schedule can put the write there: ``gil_reachable`` None, uncertain (GIL), and
the pause's ``finding_reason`` names the switch point. Checked first, a *torn state*: for a pause
inside the counterexample (released by one of the schedule's own steps, ``Recorder.schedule_end``),
when the others read during it what the paused thread wrote before it, and no switch point lies
anywhere in the model's window of that pause, from the effect of the step just run (the last access
on its own line) to the thread's next access that conflicts with them or the effect of the step it is
parked at (a lock's ``is_acquired = False; node = None``), no schedule can pause the thread there:
unreachable. The whole window is asked, not only the write-to-access stretch: a loop
back-edge earlier in the same window lets a schedule pause there, without the torn state, and give
the same lost update. A pause after the thread's last scheduled step is past the counterexample, so
its later code proves nothing here (e.g. a ``clear_stats()``'s second store); its torn state
is kept as ``torn``, and the replay (``repro``) uses it only when TLC shows the failure needs that
pause. Every finding-level ``unreachable`` is also re-checked there: it stands only when TLC
finds no violation with the pauses it rests on ruled out (the necessity test). A pause with no pair and no torn state
decides nothing for the finding: uncertain, naming a check-to-use span of some thread with a switch
point in it when one exists. The trace's own verdict is kept: per pause ``verdict``, overall
``trace_gil_reachable``.

What an access is: attribute (STORE/DELETE/LOAD_ATTR incl. method loads, LOAD_SUPER_ATTR),
global (as an attribute of its module), item (STORE/DELETE_SUBSCR, BINARY_SUBSCR or
``BINARY_OP []``, slices, CONTAINS_OP, UNPACK_SEQUENCE/UNPACK_EX), iteration (GET_ITER, and every
FOR_ITER of that loop, read the iterated container in C: the iterable is resolved at GET_ITER and
carried to its loop's FOR_ITER), and the effect of a C call (a method of an object is
an item read or write of that object, by method name; ``setattr``/``getattr`` an attribute
access of any name; a C callable not classified reads its first argument, the only one
``sys.monitoring`` shows — so an effect on a later argument is missed, a lenient error).
The owner object's identity is resolved where the stack operand was pushed by a simple load
just before (LOAD_FAST*/LOAD_DEREF/LOAD_GLOBAL/LOAD_CONST, or a LOAD_ATTR of an instance or
module ``__dict__`` value): the value stack itself is not visible from Python. Attribute
accesses whose owners are both known and differ do not conflict; with an unknown owner they
conflict by name ("name-level"). Item accesses need both owners: otherwise "unknown".
Threads the scheduler does not run (a worker the code under test started) are not traced:
their accesses are not in the analysis, which can only make it more lenient.
"""

from __future__ import annotations

import builtins
import dis
import functools
import itertools
import os
import sys
import threading
import types

PY_RETURN_IS_SWITCH = False      # see the module docstring: measured 0 switches after a Python return
CALLS = frozenset({"CALL", "CALL_KW", "CALL_FUNCTION_EX"})
ATTR_READ = frozenset({"LOAD_ATTR", "LOAD_METHOD", "LOAD_SUPER_ATTR"})
ATTR_WRITE = frozenset({"STORE_ATTR", "DELETE_ATTR"})
GLOBAL_READ = frozenset({"LOAD_GLOBAL", "LOAD_NAME", "LOAD_FROM_DICT_OR_GLOBALS"})
GLOBAL_WRITE = frozenset({"STORE_GLOBAL", "DELETE_GLOBAL"})
ITEM_READ = frozenset({"BINARY_SUBSCR", "BINARY_SLICE"})
ITEM_WRITE = frozenset({"STORE_SUBSCR", "DELETE_SUBSCR", "STORE_SLICE"})
LOCAL_LOADS = frozenset({"LOAD_FAST", "LOAD_FAST_BORROW", "LOAD_FAST_CHECK", "LOAD_DEREF"})
PAIR_LOADS = frozenset({"LOAD_FAST_LOAD_FAST", "LOAD_FAST_BORROW_LOAD_FAST_BORROW"})
UNPACKS = frozenset({"UNPACK_SEQUENCE", "UNPACK_EX"})

READ_METHODS = frozenset({
    "get", "__getitem__", "__contains__", "__len__", "__iter__", "copy", "keys", "values", "items",
    "count", "index", "find", "rfind", "startswith", "endswith", "join", "format", "split", "rsplit",
    "strip", "lstrip", "rstrip", "lower", "upper", "encode", "decode", "replace", "partition",
    "qsize", "empty", "full", "locked", "is_set", "__eq__", "__ne__", "__hash__", "__repr__",
    "__str__", "__bool__", "__lt__", "__le__", "__gt__", "__ge__", "__format__", "__sizeof__",
    "fileno", "issubset", "issuperset", "isdisjoint", "union", "intersection", "difference",
    "isdigit", "isalpha", "isidentifier", "__reduce_ex__", "getsockname", "getpeername", "hex",
})
READ_FUNCS = frozenset({
    "len", "isinstance", "issubclass", "id", "hash", "repr", "iter", "sorted", "min", "max", "sum",
    "any", "all", "callable", "format", "ascii", "abs", "round", "ord", "chr", "vars", "dir",
})
NO_EFFECT_FUNCS = frozenset({
    "monotonic", "monotonic_ns", "time", "time_ns", "perf_counter", "perf_counter_ns", "get_ident",
    "get_native_ident", "getpid", "print", "locals", "globals", "urandom", "_getframe", "exc_info",
    "intern", "getrecursionlimit", "getswitchinterval",
})
BLOCKING_FUNCS = frozenset({"sleep", "select", "poll", "read", "write", "recv", "send", "waitpid"})
BLOCKING_METHODS = frozenset({
    "acquire", "acquire_lock", "__enter__", "wait", "join", "recv", "recv_into", "recvfrom",
    "send", "sendall", "sendto", "accept", "connect", "connect_ex", "select", "poll", "read",
    "readinto", "readline", "write", "flush", "get", "put", "sleep",
})
BLOCKING_MODULES = frozenset({"_thread", "socket", "_socket", "select", "_io", "io", "_ssl", "ssl",
                              "_queue", "_multiprocessing", "time"})
# cffi releases the GIL around every C call it makes, so any call through it may park the thread
# before its effect (e.g. a ``serialqueue_send`` through cffi). Modules whose callables are cffi
# handles (``lib = ffi.dlopen(..); lib.f`` is a ``_cffi_backend`` object; the library ``cffi.api``).
CFFI_MODULES = ("cffi", "_cffi_backend")

_MISSING = object()
_INSTRS: dict[types.CodeType, dict[int, dis.Instruction]] = {}


def _instr(code: types.CodeType, offset: int) -> dis.Instruction | None:
    table = _INSTRS.get(code)
    if table is None:
        table = _INSTRS[code] = {i.offset: i for i in dis.get_instructions(code)}
    return table.get(offset)


def _line(code, ins) -> int:
    pos = getattr(ins, "positions", None) if ins is not None else None
    return (pos.lineno if pos is not None and pos.lineno else None) or code.co_firstlineno


class Instr:
    """One executed instruction of one thread. ``acc``: the accesses it makes, as tuples
    (rw, space, name, owner id or None); rw is 'r', 'w' or '?' (unknown effect)."""
    __slots__ = ("seq", "code", "offset", "opname", "argval", "depth", "line", "acc", "call")

    def __init__(self, seq, code, offset, opname, argval, depth, line, acc=()):
        self.seq, self.code, self.offset, self.opname, self.argval = seq, code, offset, opname, argval
        self.depth, self.line, self.acc, self.call = depth, line, acc, None

    def where(self) -> str:
        return f"{os.path.basename(self.code.co_filename)}:{self.line}"


class Pause:
    __slots__ = ("index", "park", "release", "step", "file", "line")

    def __init__(self, index, park, step, file, line):
        self.index, self.park, self.release, self.step, self.file, self.line = index, park, None, step, file, line


class ThreadLog:
    def __init__(self, name: str):
        self.name = name
        self.instrs: list[Instr] = []
        self.pauses: list[Pause] = []
        self.depth = 0
        self.recent: dict[int, list[Instr]] = {}
        self.iter_pending: dict[int, int | None] = {}          # frame -> owner id its last GET_ITER read
        self.iter_owner: dict[tuple[int, int], int | None] = {}  # (frame, FOR_ITER offset) -> iterated owner
        self.finished = False
        self.opcodes = 0


class Recorder:
    """Per-thread instruction streams and pauses of one scheduler run. The scheduler's tracer
    calls ``on_call``/``on_opcode``/``on_return``/``on_park``/``on_release``; a
    ``sys.monitoring`` CALL hook names each call's callee (its kind and C effect)."""

    def __init__(self):
        self.seq = itertools.count()
        self.logs: dict[str, ThreadLog] = {}
        self.by_ident: dict[int, ThreadLog] = {}
        self.keep: list[object] = []         # owners whose id() an access names stay alive: no id reuse
        self._tool = None
        self.failed: str | None = None       # a recording error: the analysis then says uncertain
        # the sequence number at which the scheduler finished the schedule's own steps (``mark_schedule_end``): a
        # pause released before it is inside the counterexample; one released after it (a thread parked after its
        # last scheduled step, let run to completion) is not. None: not known
        self.schedule_end: int | None = None

    def mark_schedule_end(self) -> None:
        self.schedule_end = next(self.seq)

    def log(self, name: str) -> ThreadLog:
        return self.logs.setdefault(name, ThreadLog(name))

    def bind(self, log: ThreadLog) -> None:
        self.by_ident[threading.get_ident()] = log

    # -- sys.monitoring: what each CALL called ------------------------------------------
    def start(self) -> None:
        mon = getattr(sys, "monitoring", None)
        if mon is None or self._tool is not None:
            return
        for tool in (4, 3, 5, 1, 0):
            if mon.get_tool(tool) is None:
                mon.use_tool_id(tool, "dxshim-gil")
                mon.register_callback(tool, mon.events.CALL, self._on_call_event)
                mon.set_events(tool, mon.events.CALL)
                self._tool = tool
                return

    def stop(self) -> None:
        mon = getattr(sys, "monitoring", None)
        if mon is None or self._tool is None:
            return
        mon.set_events(self._tool, 0)
        mon.register_callback(self._tool, mon.events.CALL, None)
        mon.free_tool_id(self._tool)
        self._tool = None

    def _on_call_event(self, code, offset, callable_, arg0):
        log = self.by_ident.get(threading.get_ident())
        if log is None or not log.instrs:
            return None
        last = log.instrs[-1]
        if last.code is code and last.offset == offset and last.call is None and last.opname in CALLS:
            try:
                last.call, extra = self._classify(callable_, arg0)
            except Exception as exc:  # noqa: BLE001
                self.failed = self.failed or f"classifying a call: {type(exc).__name__}: {exc}"
                return None
            if extra:
                last.acc = tuple(last.acc) + tuple(extra)
        return None

    def _own(self, obj) -> int:
        self.keep.append(obj)
        return id(obj)

    def _classify(self, fn, arg0):
        """(call info, accesses) of a call. kind: 'py' (inlined Python function: no switch after it
        returns), 'c' (anything else). ``block``: the callee may release the GIL before its effect."""
        missing = getattr(getattr(sys, "monitoring", None), "MISSING", _MISSING)
        arg = None if arg0 is missing else arg0
        name = getattr(fn, "__qualname__", None) or getattr(fn, "__name__", None) or type(fn).__name__
        if isinstance(fn, types.FunctionType) or (isinstance(fn, types.MethodType)
                                                  and isinstance(fn.__func__, types.FunctionType)):
            return {"kind": "py", "name": name, "block": False}, ()
        if isinstance(fn, functools.partial):
            inner = fn.func
            return {"kind": "c", "name": f"partial({getattr(inner, '__qualname__', inner)})", "block": False}, \
                self._arg_read(arg)
        if isinstance(fn, type):
            if arg is not None and isinstance(arg, (list, dict, set, frozenset, tuple, bytearray)) or \
                    type(arg).__name__ == "deque":
                return {"kind": "c", "name": name, "block": False}, (("r", "item", None, self._own(arg)),)
            return {"kind": "c", "name": name, "block": False}, ()
        builtin = (types.BuiltinFunctionType, types.MethodDescriptorType, types.WrapperDescriptorType,
                   types.MethodWrapperType, types.ClassMethodDescriptorType)
        if isinstance(fn, builtin):
            short = getattr(fn, "__name__", name)
            bound = getattr(fn, "__self__", None)
            if isinstance(fn, (types.MethodDescriptorType, types.WrapperDescriptorType)):
                owner = arg
            elif bound is not None and not isinstance(bound, types.ModuleType):
                owner = bound
            else:
                owner = None
            if owner is not None:
                mod = type(owner).__module__
                block = short in BLOCKING_METHODS and (mod in BLOCKING_MODULES or "lock" in type(owner).__name__.lower())
                if short in ("__setattr__", "__delattr__"):
                    acc = ("w", "attr", "*", self._own(owner))
                elif short in ("__getattribute__", "__getattr__"):
                    acc = ("r", "attr", "*", self._own(owner))
                else:
                    acc = ("r" if short in READ_METHODS else "w", "item", None, self._own(owner))
                return {"kind": "c", "name": f"{type(owner).__name__}.{short}", "block": block}, (acc,)
            mod = getattr(fn, "__module__", None) or getattr(bound, "__name__", "")
            info = {"kind": "c", "name": f"{mod}.{short}" if mod and mod != "builtins" else short,
                    "block": short in BLOCKING_FUNCS and mod in ("time", "select", "os", "posix")}
            if short in ("setattr", "delattr"):
                return info, ((("w", "attr", "*", self._own(arg)),) if arg is not None else
                              (("?", "unknown", short, None),))
            if short in ("getattr", "hasattr"):
                return info, ((("r", "attr", "*", self._own(arg)),) if arg is not None else ())
            if short == "next":
                return info, ((("w", "item", None, self._own(arg)),) if arg is not None else ())
            if short in READ_FUNCS:
                return info, ((("r", "item", None, self._own(arg)),) if arg is not None and
                              not isinstance(arg, (str, int, float, bytes, type, types.ModuleType)) else ())
            if short in NO_EFFECT_FUNCS or info["block"]:
                return info, ()
            return info, self._arg_read(arg)
        if type(fn).__module__.split(".", 1)[0] in CFFI_MODULES:
            return {"kind": "c", "name": name, "block": True}, self._arg_read(arg)  # cffi: GIL released
        call = getattr(type(fn), "__call__", None)
        if isinstance(call, types.FunctionType):
            return {"kind": "c", "name": name, "block": False}, ()    # a Python __call__: traced
        return {"kind": "c", "name": name, "block": False}, self._arg_read(arg)

    def _arg_read(self, arg) -> tuple:
        """The modelled effect of a C callable not classified above: it reads its first argument
        (the only one sys.monitoring shows). A C function reaches only what it is passed; taking
        it as a read can miss a conflict (a lenient verdict), never invent one."""
        if arg is None or isinstance(arg, (str, int, float, bytes, bool, type, types.ModuleType,
                                           types.FunctionType, types.MethodType)):
            return ()
        return (("r", "item", None, self._own(arg)),)

    # -- the tracer's events -------------------------------------------------------------

    # The tracer's entry points never raise into the code under test: a recording error is kept
    # (``failed``) and the analysis reports every pause uncertain.
    def _guard(self, fn, *args):
        if self.failed is not None:
            return
        try:
            fn(*args)
        except Exception as exc:  # noqa: BLE001
            self.failed = f"{type(exc).__name__}: {exc}"

    def on_call(self, log, frame):
        self._guard(self._on_call, log, frame)

    def on_return(self, log, frame):
        self._guard(self._on_return, log, frame)

    def on_opcode(self, log, frame):
        self._guard(self._on_opcode, log, frame)

    def on_park(self, log, step, frame):
        self._guard(self._on_park, log, step, frame)

    def on_release(self, log):
        self._guard(self._on_release, log)

    def _on_call(self, log: ThreadLog, frame) -> None:
        log.depth += 1
        code = frame.f_code
        ins = _instr(code, frame.f_lasti)
        if ins is not None and ins.opname == "RESUME":
            log.instrs.append(Instr(next(self.seq), code, ins.offset, "RESUME", ins.arg or 0, log.depth,
                                    _line(code, ins)))

    def _on_return(self, log: ThreadLog, frame) -> None:
        log.depth -= 1
        log.recent.pop(id(frame), None)
        log.iter_pending.pop(id(frame), None)
        for key in [k for k in log.iter_owner if k[0] == id(frame)]:
            del log.iter_owner[key]

    def _on_opcode(self, log: ThreadLog, frame) -> None:
        code = frame.f_code
        ins = _instr(code, frame.f_lasti)
        if ins is None:
            return
        log.opcodes += 1
        op = ins.opname
        acc = ()
        if op in ATTR_READ or op in ATTR_WRITE:
            owner = _MISSING if op == "LOAD_SUPER_ATTR" else self._pushed(log, frame, 0)
            name = ins.argval if isinstance(ins.argval, str) else str(ins.argval)
            acc = (("w" if op in ATTR_WRITE else "r", "attr", name,
                    None if owner is _MISSING else self._own(owner)),)
        elif op in GLOBAL_READ or op in GLOBAL_WRITE:
            acc = (("w" if op in GLOBAL_WRITE else "r", "attr", ins.argval, self._module_id(frame, ins.argval, op)),)
        elif op in ITEM_READ or op in ITEM_WRITE or (op == "BINARY_OP" and ins.argrepr == "[]"):
            depth = {"STORE_SUBSCR": 1, "DELETE_SUBSCR": 1, "BINARY_SUBSCR": 1, "BINARY_OP": 1}.get(op)
            owner = self._pushed(log, frame, depth) if depth is not None else _MISSING
            acc = (("w" if op in ITEM_WRITE else "r", "item", None, None if owner is _MISSING else self._own(owner)),)
        elif op == "CONTAINS_OP" or op in UNPACKS:
            owner = self._pushed(log, frame, 0)
            acc = (("r", "item", None, None if owner is _MISSING else self._own(owner)),)
        elif op == "GET_ITER":
            # iterating a container reads it, in C, on every FOR_ITER: the iterable is resolved here
            # and carried to the loop's FOR_ITER, whose operand (the iterator) is not visible
            owner = self._pushed(log, frame, 0)
            oid = None if owner is _MISSING else self._own(owner)
            log.iter_pending[id(frame)] = oid
            acc = (("r", "item", None, oid),)
        elif op == "FOR_ITER":
            key = (id(frame), ins.offset)
            if id(frame) in log.iter_pending:
                log.iter_owner[key] = log.iter_pending.pop(id(frame))
            acc = (("r", "item", None, log.iter_owner.get(key)),)
        rec = Instr(next(self.seq), code, ins.offset, op, ins.argval, log.depth, _line(code, ins), acc)
        log.instrs.append(rec)
        recent = log.recent.setdefault(id(frame), [])
        recent.append(rec)
        if len(recent) > 6:
            del recent[0]

    def _on_park(self, log: ThreadLog, step: str, frame) -> None:
        log.pauses.append(Pause(len(log.instrs), next(self.seq), step, frame.f_code.co_filename, frame.f_lineno))

    def _on_release(self, log: ThreadLog) -> None:
        if log.pauses and log.pauses[-1].release is None:
            log.pauses[-1].release = next(self.seq)

    # -- operand identity ----------------------------------------------------------------
    def _module_id(self, frame, name, op):
        g = frame.f_globals
        if op in GLOBAL_READ and name not in g and hasattr(builtins, name):
            return self._own(builtins)
        mod = sys.modules.get(g.get("__name__"))
        return self._own(mod if mod is not None and getattr(mod, "__dict__", None) is g else g)

    def _pushed(self, log: ThreadLog, frame, depth: int):
        """The value ``depth`` below the top of ``frame``'s stack, if the instructions just
        before pushed it by simple loads; else _MISSING."""
        stack: list = []
        for ins in log.recent.get(id(frame), ()):
            op = ins.opname
            if op in LOCAL_LOADS:
                stack.append(_local(frame, ins.argval))
            elif op in PAIR_LOADS:
                stack.extend(_local(frame, n) for n in ins.argval)
            elif op == "STORE_FAST_LOAD_FAST":
                stack = stack[:-1] if stack else []
                stack.append(_local(frame, ins.argval[1]))
            elif op in ("LOAD_CONST", "LOAD_SMALL_INT"):
                stack.append(ins.argval)
            elif op == "LOAD_GLOBAL":
                g = frame.f_globals
                stack.append(g[ins.argval] if ins.argval in g else getattr(builtins, ins.argval, _MISSING))
            elif op == "LOAD_ATTR" and stack and not _method_load(_instr(ins.code, ins.offset)):
                owner = stack.pop()
                d = getattr(owner, "__dict__", None) if owner is not _MISSING else None
                stack.append(d.get(ins.argval, _MISSING) if isinstance(d, dict) else _MISSING)
            else:
                stack = []
        return stack[-1 - depth] if len(stack) > depth else _MISSING


def _method_load(ins) -> bool:
    """A LOAD_ATTR that pushes a method and self (``o.m(...)``), not the attribute's value."""
    return ins is None or "NULL|self" in (ins.argrepr or "")


def _local(frame, name):
    try:
        return frame.f_locals.get(name, _MISSING)
    except Exception:
        return _MISSING


# -- the analysis --------------------------------------------------------------------------

def interpreter() -> str:
    impl = sys.implementation.name
    gil = getattr(sys, "_is_gil_enabled", lambda: True)()
    return f"{impl} {sys.version.split()[0]} ({'GIL enabled' if gil else 'GIL disabled'})"


SWITCH_MODELS = ("cpython3", "py2")


def switch_points(log: ThreadLog, *, py_return_is_switch: bool = PY_RETURN_IS_SWITCH,
                  switch_model: str = "cpython3") -> list[tuple[int, str]]:
    """(index, description) of every point in the thread's stream where GIL CPython may switch
    it: index i lies between instruction i-1 and i. ``switch_model="py2"`` is Python 2's
    periodic switching: a switch may land between any two bytecodes, so every boundary counts."""
    if switch_model not in SWITCH_MODELS:
        raise ValueError(f"switch_model must be one of {SWITCH_MODELS}, got {switch_model!r}")
    ins = log.instrs
    out = [(0, "thread start")]
    if switch_model == "py2":
        out.extend((k + 1, f"Python 2: a switch may land between any two bytecodes "
                           f"(after {i.opname} at {i.where()})") for k, i in enumerate(ins))
        return out
    for k, i in enumerate(ins):
        if i.opname == "RESUME" and (int(i.argval or 0) & 3) < 2:
            out.append((k + 1, f"RESUME at entry to {i.code.co_qualname} ({i.where()})"))
        elif i.opname == "JUMP_BACKWARD":
            out.append((k + 1, f"JUMP_BACKWARD (loop back-edge) at {i.where()}"))
        elif i.opname in CALLS:
            call = i.call or {"kind": "c?", "name": "an unidentified callee", "block": False}
            if call.get("block"):
                out.append((k, f"inside the blocking call {call['name']} at {i.where()}, before its effect"))
            nxt = ins[k + 1] if k + 1 < len(ins) else None
            entered = nxt is not None and nxt.opname == "RESUME" and nxt.depth > i.depth
            if call["kind"] in ("py", "c?") and not entered:
                # a callee that is (or may be) Python code whose entry was not recorded: its RESUME is still
                # a switch point, before its effect. Refutation needs positive knowledge, so
                # an unseen entry is not taken as "no switch point"
                out.append((k + 1, f"entry to {'the Python callee ' + call['name'] if call['kind'] == 'py' else 'an unidentified callee'}"
                                   f" at {i.where()} (its RESUME was not recorded)"))
            if call["kind"] == "py" and not py_return_is_switch:
                continue
            j = next((m for m in range(k + 1, len(ins)) if ins[m].depth <= i.depth), len(ins))
            out.append((j, f"after the call to {call['name']} returns ({i.where()})"))
    if log.finished:
        out.append((len(ins), "thread end"))
    return sorted(out)


def _describe(thread, ins, acc) -> str:
    rw, space, name, _ = acc
    verb = {"r": "reads", "w": "writes", "?": "calls"}[rw]
    what = (f"attribute {name!r}" if space == "attr" and name != "*" else
            "an attribute (by name at run time)" if space == "attr" else
            "an item/contents of a container" if space == "item" else name)
    return f"{thread} {verb} {what} ({ins.opname} at {ins.where()})"


def _conflict(a, b) -> str | None:
    """'definite', 'unknown' or None for one access of A against one of another thread."""
    ra, sa, na, oa = a
    rb, sb, nb, ob = b
    if ra == "?" or rb == "?":
        return "unknown"
    if ra == "r" and rb == "r":
        return None
    if sa != sb:
        return None
    if sa == "attr":
        if na != nb and "*" not in (na, nb):
            return None
        if oa is not None and ob is not None:
            return "definite" if oa == ob else None
        return "definite"          # name-level: an owner unknown, the name matches
    if oa is not None and ob is not None:
        return "definite" if oa == ob else None
    return "unknown"


def _side(log, others, pause, lo, hi, forward):
    """Conflicts of moving A's instructions [lo, hi) past the other threads' accesses that
    happened, in time, on the other side of them. -> (status, detail)."""
    release = pause.release if pause.release is not None else float("inf")
    unknown = None
    span = log.instrs[lo:hi]
    # before the pause, name the conflicting instruction nearest the pause (the last one A ran)
    for a in (span if forward else reversed(span)):
        if not a.acc:
            continue
        for name, o in others:
            if not o.acc:
                continue
            if forward and not (pause.park < o.seq < a.seq):
                continue
            if not forward and not (a.seq < o.seq < release):
                continue
            for x in a.acc:
                for y in o.acc:
                    c = _conflict(x, y)
                    if c == "definite":
                        return "definite", f"{_describe(log.name, a, x)}, and {_describe(name, o, y)}"
                    if c == "unknown" and unknown is None:
                        unknown = f"{_describe(log.name, a, x)}, and {_describe(name, o, y)}"
    return ("unknown", unknown) if unknown else ("none", None)


def analyse(rec: Recorder, *, py_return_is_switch: bool = PY_RETURN_IS_SWITCH,
            switch_model: str = "cpython3") -> dict:
    """Per forced pause: reachable / unreachable / uncertain under the GIL, with the reason (the
    trace's verdict); an unreachable pause is also judged for the finding (``finding``,
    ``finding_reason``: ``_finding``). ``trace_gil_reachable``: False if any pause is unreachable,
    None if none is but some are uncertain, True otherwise. ``gil_reachable`` (the finding): the
    same, except that an unreachable trace gives False only when some unreachable pause is
    unreachable for the finding too, else None, with ``note`` saying why.
    ``switch_model="py2"`` judges with Python 2's switch rules; the record names
    the model used (``switch_model``)."""
    out = {"interpreter": interpreter(), "switch_model": switch_model, "pauses": []}
    gil = getattr(sys, "_is_gil_enabled", lambda: True)()
    supported = sys.implementation.name == "cpython" and (3, 12) <= sys.version_info[:2] <= (3, 14)
    traced = all(l.opcodes for l in rec.logs.values() if l.pauses) and rec.failed is None
    # a worker before its first point is not inside any pause: its prologue (before its
    # first park) precedes its first scheduled step, so it can always be ordered before another thread's
    # park; counting it as running inside the pause judges reachable pauses unreachable.
    first_park = {o.name: min((q.park for q in o.pauses), default=None) for o in rec.logs.values()}
    for log in rec.logs.values():
        pts = switch_points(log, py_return_is_switch=py_return_is_switch, switch_model=switch_model)
        for ordinal, p in enumerate(log.pauses):
            release = p.release if p.release is not None else float("inf")
            others = [(o.name, i) for o in rec.logs.values() if o is not log
                      for i in o.instrs if p.park < i.seq < release
                      and (first_park[o.name] is None or i.seq > first_park[o.name])]
            # ``ordinal``: the thread's park this is (0: its first): the replay maps the k-th park of a thread to its
            # k-th scheduled step, and so to the model's pc labels
            entry = {"thread": log.name, "step": p.step, "file": p.file, "line": p.line, "ordinal": ordinal}
            if not gil:
                entry.update(verdict="reachable", reason="free-threaded build with the GIL disabled: a thread "
                             "can be switched out at any point; not analysed")
            elif switch_model == "py2":
                entry.update(verdict="reachable", reason="Python 2 switches threads between any two bytecodes, "
                             "so every recorded pause is reachable; not analysed")
            elif not supported:
                entry.update(verdict="uncertain", reason=f"GIL switch points are known for CPython 3.12-3.14 only "
                             f"(this is {out['interpreter']})")
            elif rec.failed is not None:
                entry.update(verdict="uncertain", reason=f"recording the executed instructions failed ({rec.failed})")
            elif not traced:
                entry.update(verdict="uncertain", reason="the tracer received no opcode events on this interpreter, "
                             "so the executed instructions are unknown")
            elif not others:
                continue        # nobody ran while it was parked: not a forced interleaving
            else:
                entry.update(_judge(log, others, p, pts))
                if entry["verdict"] == "unreachable":
                    mid = rec.schedule_end is not None and p.release is not None and p.release < rec.schedule_end
                    entry.update(_finding(log, others, p, pts, rec.logs.values(), mid=mid))
            out["pauses"].append(entry)
    verdicts = [e["verdict"] for e in out["pauses"]]
    trace = False if "unreachable" in verdicts else (None if "uncertain" in verdicts else True)
    out["trace_gil_reachable"] = trace
    out["gil_reachable"] = trace
    if trace is False:
        # the trace's interleaving is GIL-unreachable; the FINDING is free-threaded only when some unreachable
        # pause's check-to-use spans are all call-free (module docstring, "The finding")
        fins = [e for e in out["pauses"] if e["verdict"] == "unreachable"]
        if any(e.get("finding") == "unreachable" for e in fins):
            out["gil_reachable"] = False
        else:
            out["gil_reachable"] = None
            why = next((e["finding_reason"] for e in fins if e.get("finding") == "reachable"), None) or \
                fins[0].get("finding_reason", "")
            out["note"] = (f"{TRACE_ONLY}; uncertain (GIL) for the finding: {why}")
    return out


TRACE_ONLY = ("this counterexample's interleaving needs a thread switch where CPython with the GIL cannot switch "
              "(its pauses are at whole-line step boundaries)")


def _same_item(x, z) -> bool:
    """Two accesses (rw, space, name, owner) of one item: an attribute by name (an unknown owner matches any), an
    item only with both owners known and equal."""
    if x[1] != z[1]:
        return False
    if x[1] == "attr":
        if x[2] != z[2] and "*" not in (x[2], z[2]):
            return False
        return x[3] is None or z[3] is None or x[3] == z[3]
    if x[1] == "item":
        return x[3] is not None and x[3] == z[3]
    return False


def _what(x) -> str:
    return (f"attribute {x[2]!r}" if x[1] == "attr" and x[2] != "*" else
            "an attribute (by name at run time)" if x[1] == "attr" else "an item of a container")


def _first_switch(pts, lo: int, hi: int):
    """The first switch point strictly after instruction ``lo`` and at or before ``hi`` (index i lies between
    instructions i-1 and i, so i == hi is just before ``hi`` runs)."""
    return next(((i, d) for i, d in pts if lo < i <= hi), None)


def _line_effect(ins, start: int, file: str, line: int) -> int | None:
    """The last instruction with an access on a step's own line, run from ``start`` (where the thread parked before
    that line) in the parked frame: where the step's effect is taken to be, as ``confirm`` takes a step's window to
    start at the access on its line. None when the line makes no access."""
    if start >= len(ins):
        return None
    base, last = ins[start].depth, None
    for k in range(start, len(ins)):
        i = ins[k]
        if i.depth > base:
            continue                    # a callee's instructions: the line's own effect is in the parked frame
        if i.line != line or i.code.co_filename != file:
            break
        if i.acc:
            last = k
    return last


def _torn(log, others, p, pts) -> str | None:
    """A pause where the other threads read, during the pause, something the paused thread wrote before it: they
    observe a state between its two effects (a lock's ``is_acquired = False; node = None``). No schedule under the GIL
    exposes that state when no switch point lies, at instruction level, anywhere in the model's window of this pause:
    from the effect of the step just run (the last access on its own line, or the write, if earlier) to the
    thread's first access after the pause that conflicts with them, or the effect of the step it is parked at, if
    later. The reason, else None.

    The whole window, not only the write to the next access: the model pauses the thread anywhere
    between its two steps' effects. A switch point earlier in that window lets a schedule pause it there, where the
    others do not see the torn state, and the failure may need only that (e.g. ``n = self.n``, then a loop
    with a back-edge and a yield, then the end-of-loop stores; the lost update needs an ``update()`` anywhere in
    the loop). The caller decides whether the failure needs the pause at all (``repro``: TLC re-checks the spec with
    it ruled out)."""
    ins = log.instrs
    reads = [y for _, o in others for y in o.acc if y[0] == "r"]
    theirs = [y for _, o in others for y in o.acc]
    # the write: the earliest the others read, in the step the thread ran just before this pause (from its previous
    # pause on); an earlier step's write is followed by that step's own switch points
    prev = max((q for q in log.pauses if q.index < p.index), key=lambda q: q.index, default=None)
    lo = prev.index if prev is not None else 0
    w = next((k for k in range(lo, p.index) for x in ins[k].acc
              if x[0] == "w" and any(_conflict(x, y) == "definite" for y in reads)), None)
    u = next((k for k in range(p.index, len(ins)) for x in ins[k].acc
              if any(_conflict(x, y) == "definite" for y in theirs)), None)
    if w is None or u is None:
        return None
    # the window: from the step just run's effect (unknown: from the start of that step, the widest) to the effect of
    # the step it is parked at
    eff = _line_effect(ins, prev.index, prev.file, prev.line) if prev is not None else None
    start = min(w, eff if eff is not None else lo)
    end = max(u, _line_effect(ins, p.index, p.file, p.line) or u)
    s = _first_switch(pts, start, end)
    if s is not None:
        return None
    return (f"the other threads read, during the pause, what {log.name} wrote at {ins[w].where()} ({ins[w].opname}), "
            f"and {log.name}'s next access that conflicts with them is at {ins[u].where()} ({ins[u].opname}); no "
            f"switch point lies anywhere from the effect of {log.name}'s step before the pause ({ins[start].where()}, "
            f"{ins[start].opname}) to that access or the effect of its next step ({ins[end].where()}, "
            f"{ins[end].opname}), at instruction level, so no schedule under the GIL pauses {log.name} between its "
            f"two steps, and none lets the others observe the state between {log.name}'s two effects")


def _finding(log, others, p, pts, logs=(), mid: bool = False) -> dict:
    """An unreachable pause judged for the finding, not the trace. The pause is at a whole-line
    boundary TLC chose; the failure may need a switch inside a line. First, a torn state (``_torn``, only for a
    pause inside the counterexample, ``mid``): unreachable. Else pairs: the paused thread's check (its last
    read, before the pause and after its own last write of it, of an item another thread writes during the pause)
    and its use (its first access of that item after the pause). ``unreachable`` only when every pair's span, check to
    use at instruction level, holds no switch point; ``reachable`` (another schedule can put the write inside the
    span) when one holds a switch point, which ``finding_reason`` names; ``uncertain`` when there is no pair. A torn
    state in a pause after the thread's last scheduled step decides nothing here; it is kept as ``torn`` for the
    replay, which uses it only when TLC shows the failure needs that pause."""
    ins = log.instrs
    torn = _torn(log, others, p, pts)
    if torn is not None and mid:
        return {"finding": "unreachable", "finding_reason": torn}
    # a torn state in a pause after the thread's last scheduled step proves nothing here; the replay
    # may still use it when TLC shows the failure needs that pause (``torn``)
    extra = {"torn": torn} if torn is not None else {}
    writes = [y for _, o in others for y in o.acc if y[0] == "w"]
    done, pairs = set(), []
    for ci in range(p.index - 1, -1, -1):          # the LAST read before the pause is the check the use relies on:
        for x in ins[ci].acc:                       # a write landing before a later re-read is seen by that re-read
            if x[0] != "r" or not any(_conflict(x, y) == "definite" for y in writes):
                continue
            key = (x[1], x[2], x[3])
            if key in done:
                continue
            done.add(key)
            if any(z[0] == "w" and _same_item(x, z) for k in range(ci + 1, p.index) for z in ins[k].acc):
                continue                    # the thread wrote it itself after reading it: not a stale check
            use = next((u for u in range(p.index, len(ins)) if any(_same_item(x, z) for z in ins[u].acc)), None)
            if use is not None:
                pairs.append((x, ci, use))
    if not pairs:
        alt = _other_schedule(log, others, list(logs) or [log])
        return {**extra, "finding": "uncertain",
                "finding_reason": f"{log.name} reads nothing before this pause that another thread writes during it and "
                                  "then uses it after it (no check-to-use span), so the pause's line-granular "
                                  "window does not decide whether the failure needs a switch the GIL cannot make"
                                  + (f"; another schedule is possible: {alt}" if alt else "")}
    spans = []
    for x, ci, ui in pairs:
        span = f"{_what(x)}: checked at {ins[ci].where()} ({ins[ci].opname}), used at {ins[ui].where()} ({ins[ui].opname})"
        s = _first_switch(pts, ci, ui)
        if s is not None:
            return {**extra, "finding": "reachable",
                    "finding_reason": f"{log.name}'s check-to-use span ({span}) holds a switch point at instruction "
                                      f"level: {s[1]}, so another schedule can put the other threads' write there"}
        spans.append(span)
    return {**extra, "finding": "unreachable",
            "finding_reason": f"no switch point anywhere in {log.name}'s check-to-use span"
                              f"{'s' if len(spans) > 1 else ''} ({'; '.join(spans)}), at instruction level, ends "
                              "included"}


def _other_schedule(log, others, logs) -> str | None:
    """For a pause with no check-to-use pair: a thread (this one or another) whose check-to-use span of an item the
    paused thread and the others conflict on holds a switch point, while some other thread writes that item: a
    switch there gives another schedule. A description, or None. ``logs``: every thread's log."""
    mine = [x for i in log.instrs for x in i.acc]
    theirs = [y for _, o in others for y in o.acc]
    items = []
    for x in mine:
        if any(_same_item(x, z) for z in items):
            continue
        if any(_conflict(x, y) == "definite" for y in theirs):
            items.append(x)
    for x in items[:8]:
        writers = {b.name for b in logs if any(z[0] == "w" and _same_item(x, z) for i in b.instrs for z in i.acc)}
        for b in logs:
            if not (writers - {b.name}):
                continue
            ins = b.instrs
            reads = [k for k, i in enumerate(ins) if any(z[0] == "r" and _same_item(x, z) for z in i.acc)]
            if not reads:
                continue
            pts = switch_points(b)
            for r in reads[:50]:
                u = next((k for k in range(r + 1, len(ins)) if any(_same_item(x, z) for z in ins[k].acc)), None)
                if u is None:
                    break
                s = _first_switch(pts, r, u)
                if s is not None:
                    return (f"{b.name}'s check of {_what(x)} at {ins[r].where()} and its use at {ins[u].where()} have "
                            f"a switch point between them: {s[1]}")
    return None


def _judge(log, others, p, pts) -> dict:
    back = max((s for s in pts if s[0] <= p.index), default=None)
    fwd = min((s for s in pts if s[0] >= p.index), default=None)
    sides = []
    if back is not None:
        st, why = _side(log, others, p, back[0], p.index, False)
        sides.append(("before", back, st, why))
    if fwd is not None:
        st, why = _side(log, others, p, p.index, fwd[0], True)
        sides.append(("after", fwd, st, why))
    for side, (idx, desc), st, why in sides:
        if st == "none":
            how = "the pause is itself at that point" if idx == p.index else \
                f"{log.name}'s instructions between it and the pause do not conflict with what the other threads did"
            return {"verdict": "reachable", "reason": f"switch point {side} the pause: {desc}; {how}"}
    parts = [f"{side}: the nearest switch point is {desc}, and in between {why}" for side, (_, desc), st, why in sides]
    if fwd is None:
        parts.append(f"after: {log.name} never reached another switch point (it did not finish)")
    if len(sides) == 2 and all(st == "definite" for *_, st, _ in sides):
        return {"verdict": "unreachable", "reason": "; ".join(parts)}
    return {"verdict": "uncertain", "reason": "; ".join(parts)}

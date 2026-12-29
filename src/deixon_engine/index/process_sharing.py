"""Process contexts, shared-memory objects and lifecycle facts. Facts and ranking only: nothing here refutes.

The concurrency facts (``index/concurrency.py``) treat a process as "not a context", which is right for plain Python
objects: a child gets a copy. It is wrong for what processes do share. A CLI's ``main`` that checks
its worker processes' ``exitcode`` before any could have exited; that check-then-act on the children is a race with
the children's exits, which no thread rule sees. This pass adds those facts, read statically like the rest (``ast``
and the bytecode already compiled; nothing is imported or run):

- **Process contexts.** ``multiprocessing.Process(target=f, args=..., kwargs=...)`` (also ``ctx.Process`` for a
  ``ctx = multiprocessing.get_context(...)``: a local, a module global, or a ``self`` attribute some method of the
  class binds to one) with a project target is a ``process`` context (``process:<target>``; several when a start
  lies in a loop or one target has several start sites). An ``os.fork()`` child is one too (``fork:<function>:<line>``):
  the branch the fork's result selects as the child's (``if pid == 0`` / ``if not pid`` bodies, the ``else`` of ``if
  pid`` / ``if pid != 0`` / ``if pid > 0``; no such test: everything after the fork), plus, when that branch does not
  end in ``sys.exit`` / ``os._exit`` / ``exec*`` / ``raise``, the rest of the forking function, and, when it may return,
  the code after each project call site of the forking function (the continuation up the stack, one level; said in the
  context's note). Process contexts are listed in ``ConcurrencyFacts.process_contexts``, never in ``contexts``: confirm,
  repro and the census read ``contexts`` and the thread rules pair them.
- **At-fork callbacks.** ``Process.start()`` is a fork site when the start method may be fork; ``before`` and
  ``after_in_parent`` callbacks stay call edges of every fork site, as the main facts have them; a callback registered only as
  ``after_in_child`` runs in the child: it is no call edge of the fork site, it is an entry of each fork child's process
  context (only the forking thread exists there).
- **The start method** is read where the code sets it: ``get_context("m")`` for a context's objects,
  ``multiprocessing.set_start_method("m")`` at the top level of a module or of the starting function before the start.
  Set only on some paths (under an ``if``, in another function), or never: the method is unknown, and that is a
  question ("which start method?"), never an assumption (macOS defaults to spawn, Linux to fork before 3.14 and
  forkserver from 3.14). ``os.fork()`` is always fork.
- **What is shared.** Explicit shared-memory objects: ``multiprocessing.Value`` / ``Array`` / ``RawValue`` /
  ``RawArray`` (also ``sharedctypes``), ``shared_memory.SharedMemory`` / ``ShareableList``, ``Manager()`` proxies
  (``m.dict()``, ``m.list()``, ``m.Value()``, ``m.Namespace()`` ...), ``multiprocessing`` ``Queue`` / ``Pipe``
  connections / ``Lock`` / ``Event`` / ``Semaphore`` ... -- when reachable from the start's arguments (as
  ``index/start_sharing.py`` reaches them: argument literals, starred unpacks, ``partial`` and lambda captures) under every start method; when reached
  only through a module global or a closure cell, only under fork (inherited; a question when the method is unknown;
  never under an explicit spawn or forkserver, where the child re-imports the module and builds its own). Plain objects
  are never shared across processes: listed under ``process_facts["not_shared"]`` with the reason. Of the shared
  objects, only shared-memory values and manager proxies are items that pair (``multiprocessing`` queues and their
  locks, events and semaphores are internally synchronized; a ``Connection`` is a per-process handle).
- **Accesses.** On a shared-memory value: ``v.value`` and a ``Structure`` field (any attribute but its methods), and
  subscripts of it or of such an attribute (``a[i]``, ``canteen.paths[lo:hi] = ...``): a load reads, a store writes,
  an augmented store does both. On a proxy: mutating methods, item stores and attribute stores write; other methods,
  subscripts and attribute loads read.
- **Lifecycle facts** (item ``<process object>:lifecycle``, or ``<forking function>.<pid>@<line>:lifecycle``): the
  child's exit is a write by the child (at each ``sys.exit`` / ``os._exit`` / ``raise SystemExit`` of its target and
  at the target's end; for a fork child, at the child branch's exit or end); ``exitcode`` and ``is_alive()`` are
  read-writes (they reap); ``join(timeout)`` is a blocking read; ``os.waitpid`` / ``os.wait*`` are read-writes, on the
  pid the fork returned, or an attribute it is stored into (``waitpid(-1)`` / ``waitpid(0)`` / ``os.wait()``: every
  child forked by a method of the same class, or by a function of the same module). A ``join()`` with no
  timeout and a blocking ``waitpid(pid, 0)`` observe the exit: they end the parent's concurrent stretch.
- **Ordering.** The starter's own uses count between the start (``p.start()``; the fork) and a ``join()`` with no
  timeout (``index/start_sharing.py``'s order); a fork child's branch is not the parent's. Functions nested in the starter, and project
  functions the starter hands a shared object to after the start (two levels), are the parent's side unordered.
- **Pairs** are a parent access against a child's, or two children's (two process contexts, or one started several
  times), with a write on one side. **The GIL does not apply:** every such candidate has ``gil`` "n/a (separate
  processes)"; the thread rules' windows are kept for reference in ``gil_note``. **Locks never drop a process
  candidate**: a lock in common (a ``threading.Lock``, a copy in the child; a name-matched lock; a module-global
  ``multiprocessing.Lock`` under spawn, a different object in the child; ``Value(lock=True)``, which locks each
  access, not a read-modify-write) only marks the candidate ``lock_question`` -- a lower rank and a question ("is
  `<lock>` one object in both processes, held around both accesses?").
- **Fork while other threads live**: a fork site (``os.fork()``, ``Process.start()`` that may fork) in a
  function that started a thread before it, or that a thread context reaches: a lock another thread held at the fork
  stays held in the child. A fact (``process_facts["fork_while_threads"]``) and a proposal signal on that start's
  candidates, never a verdict.

Kept apart, like ``index/start_sharing.py``'s: the accesses are ``_Fn.process_shared_accs`` (``functions[...]["process_shared"]``), never ``accesses``;
the candidates are ``ProcessCandidate``s; the contexts are not in ``contexts`` and not in the analysis' ``closures``.

Processes started the way process pools start them:

- **Context objects, followed.** A value *may be a multiprocessing context* when it is the ``multiprocessing`` module
  itself (the default context), a ``multiprocessing.get_context(...)`` result, a project function's result that is
  one (a ``get_context`` wrapper), an instance of a project ``BaseContext`` subclass, or a local, parameter, ``self``
  attribute or module global some path binds to one: a parameter through its default and through the arguments of
  every project call site (constructor calls too), an attribute through every ``self.<attr> = ...`` of its class.
  This is a project-wide fixpoint, built only when some module mentions ``multiprocessing``. ``<context>.Process(...)``
  is then a process start (``self._context.Process``, ``mp_context.Process`` for a parameter some caller binds to a
  context), and so is a call of a name bound to ``<context>.Process`` (``ForkProcess = get_context("fork").Process``).
  The start method is the context's (``get_context("m")``; the module or ``get_context()``: the default, read as
  before; a method the engine cannot read, or a non-standard one: "?", a question). A ``.Process(target=...)`` call on
  a receiver no path shows to be a context is not counted, and is listed under ``process_facts["unresolved"]``.
- **Targets passed through parameters.** A target that is a parameter of the starting function (or of a function it
  is nested in) is followed to the arguments of that function's project call sites, transitively up to three callers;
  ``args=`` / ``kwargs=`` follow along (a literal, the starter's ``*args`` / ``**kwargs``, or a parameter). Every
  project function found this way is the entry of its own process context, its arguments evaluated where they are
  written. A path that ends without one (no project call site, a value the engine cannot name, too deep) is no
  context: it is listed under ``process_facts["unresolved"]`` and asked ("which function does ... hold?"), never
  guessed.
- **Process subclasses.** A project class with ``multiprocessing.Process`` / ``BaseProcess`` / ``ForkProcess`` ... in
  its bases is a process class: constructing it is a process start (method: ``ForkProcess`` fork, ``SpawnProcess``
  spawn, ``ForkServerProcess`` forkserver, a literal ``_start_method``, else the default). The child runs the class's
  project ``run``; when no project class overrides ``run``, it runs the ``target`` given to the constructor or set in
  ``__init__`` (``super().__init__(target=...)``, followed to the constructor call's arguments).
- **Process objects held in attributes.** A process object a starter stores in ``self.<attr>`` (directly, as an item
  or element), or returns to a caller that stores it so, is that attribute's element: ``is_alive()``, ``exitcode``,
  ``join(timeout)`` and ``waitpid(p.pid)`` on it in any method of the class (and in the project functions those
  methods hand it to, one level) are lifecycle reads of the parent, unordered against the child's exit.

The safety rules above hold unchanged: nothing refutes, every pair has ``gil`` "n/a (separate processes)", and a lock
only lowers the rank and adds a question.

Starters that forward their arguments (a ``Server._start_task`` built on ``Process``): a ``Process(*args, **kwargs)``
given its starter's own ``*args`` / ``**kwargs`` takes, at each project call site of the starter, the ``target=`` (or
positional target) the site passes, with that site's ``args=`` / ``kwargs=``, followed further as a target parameter
is; a site passing none, or no site, is unresolved (asked). Class-body bindings (``_start_task =
multiprocessing.Process``, ``staticmethod(...)``, ``_mp_context = get_context(...)`` also inside a class-body ``if`` /
``try``) feed the context flow as ``self`` attributes of their class.

Decorator starts (``@spawn(name='worker_process', daemon=True) def worker_process(params, channel)``): a ``Process(target=...)`` that the concurrency facts' decorator evaluator (``concurrency._deco_starts``)
finds running a decorated function -- inside the decorator's wrapper or a launcher it calls -- has that function as
its child at each project call site of the decorated name, with that site's arguments bound to its parameters when
the wrapper passes its own ``*args`` on as ``args=``; no call site is unresolved (asked). Those sites are the start's
callers, so the launcher's target parameter, which no project code calls directly, is no longer listed as
unresolved once one is found. The decorated function's process object, returned through the wrapper, is not followed
into the caller's attributes (the holder rule above goes one level).

Not built (said so): ``ProcessPoolExecutor`` / ``Pool`` tasks, objects reached through attributes of objects other
than the starter's ``self``, a fork child's continuation beyond one caller, ``os.kill`` / ``terminate()`` as lifecycle
writes, a target returned by a project function (``target, args = helper(...)``), and confirm/replay with process steps.
Signal masks are ``index/signal_masks.py``'s.
"""

from __future__ import annotations

import ast
import re

from .concurrency import EMPTY, Context, _Acc, _class_body_values, _last_name, _span, _text
from .start_sharing import CALL_OPS, _Order, _PT, _Sites, _kw, _pos, _seq, _targets

# kinds of process-level objects
SHM, PROXY, MANAGER, MPSYNC, MPQUEUE, CONN, PROCESS, MPCTX = (
    "shm", "proxy", "manager", "mpsync", "mpqueue", "conn", "process", "mpctx")
MY_KINDS = {SHM, PROXY, MANAGER, MPSYNC, MPQUEUE, CONN, PROCESS, MPCTX}
SHARE_KINDS = {SHM, PROXY, MANAGER, MPSYNC, MPQUEUE, CONN}      # shared between processes when passed or inherited
PAIR_KINDS = {SHM, PROXY}                                       # items whose accesses pair
NA_GIL = "n/a (separate processes)"

_MP = {}
for _n in ("Value", "Array", "RawValue", "RawArray"):
    _MP[f"multiprocessing.{_n}"] = (SHM, 1)
    _MP[f"multiprocessing.sharedctypes.{_n}"] = (SHM, 1)
for _n in ("SharedMemory", "ShareableList"):
    _MP[f"multiprocessing.shared_memory.{_n}"] = (SHM, 1)
for _n in ("Lock", "RLock", "Event", "Semaphore", "BoundedSemaphore", "Condition", "Barrier"):
    _MP[f"multiprocessing.{_n}"] = (MPSYNC, 1)
    _MP[f"multiprocessing.synchronize.{_n}"] = (MPSYNC, 1)
for _n in ("Queue", "SimpleQueue", "JoinableQueue"):
    _MP[f"multiprocessing.{_n}"] = (MPQUEUE, 1)
    _MP[f"multiprocessing.queues.{_n}"] = (MPQUEUE, 1)
_MP["multiprocessing.Pipe"] = (CONN, 2)
_MP["multiprocessing.connection.Pipe"] = (CONN, 2)
_MP["multiprocessing.Process"] = (PROCESS, 1)
_MP["multiprocessing.context.Process"] = (PROCESS, 1)
_MP["multiprocessing.get_context"] = (MPCTX, 1)
_MP["multiprocessing.Manager"] = (MANAGER, 1)
_MP["multiprocessing.managers.SyncManager"] = (MANAGER, 1)
# a manager's methods
_MANAGER_METHODS = {"dict": PROXY, "list": PROXY, "Value": PROXY, "Array": PROXY, "Namespace": PROXY,
                    "Queue": MPQUEUE, "JoinableQueue": MPQUEUE, "Lock": MPSYNC, "RLock": MPSYNC, "Event": MPSYNC,
                    "Semaphore": MPSYNC, "BoundedSemaphore": MPSYNC, "Condition": MPSYNC, "Barrier": MPSYNC}
_SHM_METHODS = {"get_lock", "get_obj", "acquire", "release", "close", "unlink", "_length_", "_type_"}
_PROXY_WRITES = {"append", "extend", "insert", "pop", "popitem", "remove", "clear", "update", "setdefault", "sort",
                 "reverse", "set", "__setitem__", "__delitem__", "__iadd__"}
_FORKS = ("os.fork", "os.forkpty", "posix.fork")
_EXITS = ("sys.exit", "os._exit", "os.abort", "exit", "quit", "builtins.exit")
_WAITS_ANY = ("os.wait", "os.wait3", "posix.wait")
_WAITPID = ("os.waitpid", "os.wait4", "posix.waitpid")
# process classes (a project subclass of one is a process class) and the start method each implies
_PROC_BASES = {"multiprocessing.Process": "default", "multiprocessing.process.BaseProcess": "default",
               "multiprocessing.context.Process": "default", "multiprocessing.context.ForkProcess": "fork",
               "multiprocessing.context.SpawnProcess": "spawn",
               "multiprocessing.context.ForkServerProcess": "forkserver"}
_CTX_BASES = ("multiprocessing.context.BaseContext", "multiprocessing.context.DefaultContext")
_STD_METHODS = {"fork", "spawn", "forkserver", "default", "?"}
_FWD_DEPTH = 3                  # callers followed for a target passed through parameters


def _norm(ms: set[str]) -> set[str]:
    """Start methods the engine reasons about; any other name (a project's own context) is unknown: "?"."""
    return {m if m in _STD_METHODS else "?" for m in ms}


def _own(node):
    """The nodes of a function's own body, nested functions, classes and lambdas (and their bodies) excluded."""
    stack = list(node.body) if isinstance(getattr(node, "body", None), list) else [node.body]
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield n
        stack.extend(ast.iter_child_nodes(n))


def _is_exit_call(e, fn, n) -> bool:
    if not isinstance(n, ast.Call):
        return False
    en = e.ext_name(n.func, fn)
    return en in _EXITS or en.startswith("os.exec")


def _ends_process(e, fn, stmts) -> bool:
    """Does this block always leave the process (exit, exec, raise) at its end?"""
    if not stmts:
        return False
    s = stmts[-1]
    if isinstance(s, ast.Raise):
        return True
    if isinstance(s, (ast.Expr, ast.Return)) and isinstance(getattr(s, "value", None), ast.Call):
        en = e.ext_name(s.value.func, fn)
        return en in _EXITS or en.startswith("os.exec")
    if isinstance(s, ast.If):
        return _ends_process(e, fn, s.body) and _ends_process(e, fn, s.orelse)
    if isinstance(s, ast.Try):
        return _ends_process(e, fn, s.finalbody) or (_ends_process(e, fn, s.body) and all(
            _ends_process(e, fn, h.body) for h in s.handlers))
    return False


def _returns(stmts) -> bool:
    """May this block return (or fall off the function's end)? A ``return`` anywhere in it."""
    for s in stmts:
        for n in ast.walk(s):
            if isinstance(n, ast.Return):
                return True
    return False


def _lines(stmts) -> set[int]:
    out: set[int] = set()
    for s in stmts:
        out |= set(range(s.lineno, (s.end_lineno or s.lineno) + 1))
    return out


class _PPT(_PT):
    """The start-sharing points-to (``_PT``) with the process-level objects: ``multiprocessing`` constructors (also through a
    ``get_context`` context or a manager), module globals bound to one, and ``self`` attributes a class binds to a
    ``get_context`` context."""

    def __init__(self, eng, fn, sites, seeds, outer=None, world=None):
        super().__init__(eng, fn, sites, seeds, outer)
        self.w = world

    def name(self, n: str) -> set[str]:
        if self._own(n):
            return self.pts.get(n, set())
        if self.outer is not None:
            got = self.outer.name(n)
            if got:
                return got
        if self.w is not None and n not in self.fn.locals:
            g = self.w.globals.get(self.fn.f.dotted, {}).get(n)
            if g is not None and self.e.binder(self.fn, n) is None:
                return {g}
        return set()

    def alloc_kind(self, c: ast.Call):
        en = self.e.ext_name(c.func, self.fn)
        if en in _MP:
            return _MP[en]
        if isinstance(c.func, ast.Attribute):
            recv = {self.s.kind.get(x) for x in self.val(c.func.value)}
            if MPCTX in recv and f"multiprocessing.{c.func.attr}" in _MP:
                return _MP[f"multiprocessing.{c.func.attr}"]
            if MANAGER in recv and c.func.attr in _MANAGER_METHODS:
                return (_MANAGER_METHODS[c.func.attr], 1)
        if self.w is not None and self.w.flow is not None and self.w.flow.proc_methods(c.func, self.fn):
            return (PROCESS, 1)                 # <context>.Process(...), an alias of one, a process class
        return super().alloc_kind(c)

    def val(self, e, label=None):
        if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and self.fn.self_name \
                and e.value.id == self.fn.self_name and self.w is not None and self.fn.cls:
            s = self.w.class_ctx_site(self.fn.cls, e.attr)
            if s is not None:
                return {s}
        if isinstance(e, ast.Call):
            ak = self.alloc_kind(e)
            if ak is not None and ak[0] in MY_KINDS and ak[1] == 1:
                what = _last_name(e.func)
                lab = f"{self.fn.q}.{label}@{e.lineno}" if label else f"{self.fn.q}.<{what}@{e.lineno}>"
                sid = self._site(e, lab, ak[0])
                if ak[0] == MPCTX and self.w is not None:
                    self.w.ctx_method.setdefault(sid, set()).update(self.w.literal_method(e))
                elif self.w is not None:     # an object of a get_context context: its method
                    if isinstance(e.func, ast.Attribute):
                        for r in self.val(e.func.value):
                            if r in self.w.ctx_method:
                                self.w.obj_ctx.setdefault(sid, set()).update(self.w.ctx_method[r])
                    if ak[0] == PROCESS and self.w.flow is not None:
                        ms = self.w.flow.proc_methods(e.func, self.fn)
                        if ms and sid not in self.w.obj_ctx:
                            self.w.obj_ctx[sid] = set(ms)
                            self.w.obj_how[sid] = (f"`{_text(e.func)}`: a multiprocessing context or process class "
                                                   f"followed through the project, start method "
                                                   f"{', '.join(sorted(ms))}")
                return {sid}
        if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and self.fn.self_name \
                and e.value.id == self.fn.self_name and self.w is not None and self.fn.cls:
            h = self.w.holder_site(self.fn.cls, e.attr)     # an attribute that holds process objects
            if h is not None:
                return {h}
        return super().val(e, label)


def _bind_call(c: ast.Call, g, bound: bool) -> tuple[dict, list | None, dict | None]:
    """How a call ``c`` of project function ``g`` binds its parameters: (parameter -> argument expression, the
    expressions ``*args`` collects (None when a starred argument hides them), the keywords ``**kwargs`` collects
    (None when a ``**`` argument hides them)). ``bound``: the receiver fills the first positional parameter."""
    pos = list(g.positional)
    if bound and pos and g.kind in ("method", "classmethod", "property", "setter"):
        pos = pos[1:]
    params: dict = {}
    var: list | None = []
    for i, a in enumerate(c.args):
        if isinstance(a, ast.Starred):
            var = None
            break
        if i < len(pos):
            params[pos[i]] = a
        elif g.node.args.vararg is not None and var is not None:
            var.append(a)
    kvar: dict | None = {}
    for k in c.keywords:
        if k.arg is None:
            kvar = None
            continue
        if k.arg in g.params and k.arg not in (getattr(g.node.args.vararg, "arg", None),
                                              getattr(g.node.args.kwarg, "arg", None)):
            params[k.arg] = k.value
        elif g.node.args.kwarg is not None and kvar is not None:
            kvar[k.arg] = k.value
    return params, var, kvar


class _CtxFlow:
    """Which expressions may be a multiprocessing context (tag ("c", method)) or a process class (("p",
    method)), followed project-wide through locals, parameters (defaults and project call sites), ``self``
    attributes, function results and module globals to a fixpoint."""

    def __init__(self, w: "_World"):
        self.w, self.e = w, w.e
        e = self.e
        self.param: dict[tuple, set] = {}
        self.attr: dict[tuple, set] = {}
        self.ret: dict[str, set] = {}
        self.glob: dict[str, set] = {}
        self._res: dict[int, object] = {}
        self._pcls: dict[str, str | None] = {}
        sites = w.callsites_all()
        rets = {q: [n.value for n in _own(fn.node) if isinstance(n, ast.Return) and n.value is not None]
                for q, fn in e.fns.items()}
        for _ in range(12):
            before = self._size()
            for cq, cl in e.classes.items():      # a class-body binding (``_start_task = mp.Process``)
                for name, v in _class_body_values(cl.node):
                    if isinstance(v, ast.Call) and _last_name(v.func) == "staticmethod" and len(v.args) == 1:
                        v = v.args[0]
                    self._add(self.attr, (cq, name), self.ev(v, None, cl.f))
            for f in e.files.values():
                for name, vs in f.module_assigns.items():
                    for v in vs:
                        if v is not None:
                            self._add(self.glob, f"{f.dotted}.{name}", self.ev(v, None, f))
            for q, fn in e.fns.items():
                a = fn.node.args
                pos = a.posonlyargs + a.args
                for x, d in list(zip(pos[len(pos) - len(a.defaults):], a.defaults)) + [
                        (x, d) for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]:
                    outer = e.fns.get(fn.outer) if fn.outer else None
                    self._add(self.param, (q, x.arg), self.ev(d, outer, fn.f))
                if fn.cls and fn.self_name:
                    for t, v, _ in fn.attr_assigns:
                        if v is not None and isinstance(t.value, ast.Name) and t.value.id == fn.self_name:
                            self._add(self.attr, (fn.cls, t.attr), self.ev(v, fn))
                for v in rets[q]:
                    self._add(self.ret, q, self.ev(v, fn))
            for h, c, g, bound in sites:
                params, _, _ = _bind_call(c, g, bound)
                for p, x in params.items():
                    self._add(self.param, (g.q, p), self.ev(x, h))
            if self._size() == before:
                break

    def _size(self) -> int:
        return sum(len(v) for d in (self.param, self.attr, self.ret, self.glob) for v in d.values())

    @staticmethod
    def _add(d: dict, k, tags: set) -> None:
        if tags:
            d.setdefault(k, set()).update(tags)

    def _resolve(self, c: ast.Call, fn):
        if id(c) not in self._res:
            self._res[id(c)] = self.e.resolve_call(c, fn) if fn is not None else None
        return self._res[id(c)]

    def pclass_method(self, cq: str) -> str | None:
        """A project class's start method when it is a process class (a subclass of ``multiprocessing.Process`` /
        ``BaseProcess`` / ``ForkProcess`` ...), else None."""
        if cq in self._pcls:
            return self._pcls[cq]
        e, out = self.e, None
        self._pcls[cq] = None
        for x in e.mro(cq):
            hit = [_PROC_BASES[b] for b in e.classes[x].ext_bases if b in _PROC_BASES]
            if hit:
                out = hit[0]
                break
        if out is not None:
            for x in e.mro(cq):
                for name, v, _ in e.classes[x].class_values:
                    if name == "_start_method" and isinstance(v, ast.Constant) and isinstance(v.value, str):
                        out = v.value
                        break
                else:
                    continue
                break
            out = next(iter(_norm({out})))
        self._pcls[cq] = out
        return out

    def _ref_tags(self, r) -> set:
        if not r:
            return set()
        if r[0] in ("ext", "builtin"):
            if r[1] == "multiprocessing":
                return {("c", "default")}
            if r[1] in _PROC_BASES:
                return {("p", _PROC_BASES[r[1]])}
            return set()
        if r[0] == "class":
            m = self.pclass_method(r[1])
            return {("p", m)} if m else set()
        if r[0] == "global":
            return set(self.glob.get(r[1], set()))
        return set()

    def ev(self, x, fn, f=None, depth: int = 0) -> set:
        """The tags of expression ``x`` evaluated in ``fn`` (or at the top level of module ``f``)."""
        if x is None or depth > 6:
            return set()
        e = self.e
        f = f or (fn.f if fn is not None else None)
        if isinstance(x, ast.Name):
            g = e.binder(fn, x.id) if fn is not None else None
            if g is not None:
                out = set(self.param.get((g.q, x.id), set())) if x.id in g.params else set()
                for v in g.assigns.get(x.id, []):
                    if v is not x:
                        out |= self.ev(v, g, depth=depth + 1)
                return out
            return self._ref_tags(e.ref(x.id, fn, f))
        if isinstance(x, ast.Attribute):
            if fn is not None and fn.cls and fn.self_name and isinstance(x.value, ast.Name) \
                    and x.value.id == fn.self_name and e.binder(fn, x.value.id) is fn:
                out = set()
                for k in set(e.mro(fn.cls)) | e.subclasses(fn.cls) if fn.cls in e.classes else {fn.cls}:
                    out |= self.attr.get((k, x.attr), set())
                return out
            r = e.expr_ref(x, fn, f)
            if r is not None:
                return self._ref_tags(r)
            if x.attr == "Process":
                return {("p", t[1]) for t in self.ev(x.value, fn, f, depth + 1) if t[0] == "c"}
            return set()
        if isinstance(x, (ast.IfExp,)):
            return self.ev(x.body, fn, f, depth + 1) | self.ev(x.orelse, fn, f, depth + 1)
        if isinstance(x, ast.BoolOp):
            out = set()
            for v in x.values:
                out |= self.ev(v, fn, f, depth + 1)
            return out
        if isinstance(x, ast.Call):
            r = e.expr_ref(x.func, fn, f)
            if r and r[0] in ("ext", "builtin") and r[1] == "multiprocessing.get_context":
                return {("c", m) for m in _norm(_World.literal_method(x))}
            if isinstance(x.func, ast.Attribute) and x.func.attr == "get_context" and r is None:
                inner = {t for t in self.ev(x.func.value, fn, f, depth + 1) if t[0] == "c"}
                if inner:
                    return {("c", m) for m in _norm(_World.literal_method(x))} if x.args or x.keywords else inner
            res = self._resolve(x, fn) if fn is not None else None
            if res is None and r and r[0] == "func":
                return {t for t in self.ret.get(r[1], set())}
            if res is not None and res.status == "proj":
                if res.ctor:
                    cq = res.ctor
                    if cq in e.classes and any(b in _CTX_BASES for k in e.mro(cq) for b in e.classes[k].ext_bases):
                        ms = {v.value for k in e.mro(cq) for n, v, _ in e.classes[k].class_values
                              if n == "_name" and isinstance(v, ast.Constant) and isinstance(v.value, str)}
                        return {("c", m) for m in _norm(ms or {"?"})}
                    return set()
                out = set()
                for t in res.targets:
                    out |= self.ret.get(t, set())
                return out
            return set()
        return set()

    def proc_methods(self, func, fn) -> set[str]:
        """The start methods of a process created by calling ``func`` (empty: no process creation the flow shows).
        ``multiprocessing.Process`` itself is in ``_MP``."""
        if fn is None or self.e.ext_name(func, fn) in _MP:
            return set()
        return {t[1] for t in self.ev(func, fn) if t[0] == "p"}

    def proc_class(self, func, fn) -> str | None:
        """The project process class ``func`` names, if any."""
        if fn is None:
            return None
        r = self.e.expr_ref(func, fn)
        if r and r[0] == "class" and self.pclass_method(r[1]):
            return r[1]
        return None


class _World:
    """Project-wide: module globals bound to process-level objects, ``self`` attributes bound to ``get_context``,
    ``set_start_method`` calls, and every process start and fork site."""

    def __init__(self, an):
        self.an, self.e = an, an.e
        e = self.e
        self.sites = _Sites()
        self.ctx_method: dict[str, set[str]] = {}       # an mpctx site -> its start methods
        self.obj_ctx: dict[str, set[str]] = {}          # an object built through a context -> the context's methods
        self.obj_how: dict[str, str] = {}               # how such an object's method was read
        self.globals: dict[str, dict[str, str]] = {}    # module -> global name -> site
        self.cls_ctx: dict[tuple, str] = {}             # (class, attribute) -> mpctx site
        self.set_calls: list[tuple] = []                # (method, unconditional?, where, function or None, line)
        self.pts: dict[str, _PPT] = {}
        self.flow: _CtxFlow | None = None               # context values, followed project-wide
        self.holders: dict[tuple, str] = {}             # (class, attribute) -> a site holding process objects
        self.unresolved: list[dict] = []                # what the engine could not follow
        self._sites_by_fn: dict[str, list] | None = None
        # the person's answers to the start-method and target questions (``deploy/answers.py``: ``start_method:<fn>``,
        # ``process_target:<fn>[#<expr>]``), read only when some are stored; none: nothing below changes
        from ..deploy.answers import facts_answers
        self.answers = {k: v for k, v in facts_answers(getattr(e, "root", None)).items()
                        if k.startswith(("start_method:", "process_target:"))}
        if any("multiprocessing" in f.source for f in e.files.values()):
            self.flow = _CtxFlow(self)
        for rel in sorted(e.files):
            self._module(e.files[rel])
        for q in sorted(e.fns):
            fn = e.fns[q]
            for n in _own(fn.node):
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and fn.cls and fn.self_name and \
                        e.ext_name(n.value.func, fn) == "multiprocessing.get_context":
                    for t in n.targets:
                        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == fn.self_name:
                            sid = self.sites.new(f"{fn.cls}.{t.attr}", MPCTX)
                            self.ctx_method.setdefault(sid, set()).update(self.literal_method(n.value))
                            self.cls_ctx[(fn.cls, t.attr)] = sid
                if isinstance(n, ast.Call) and e.ext_name(n.func, fn) == "multiprocessing.set_start_method":
                    top = any(n is getattr(s, "value", None) for s in fn.node.body)
                    self.set_calls.append((self.literal_method(n, default=None), top, f"{fn.f.rel}:{n.lineno}", fn.q,
                                           n.lineno))
        self.starts: list[dict] = []
        self.forks: list[dict] = []
        for q in sorted(e.fns):
            self._find(e.fns[q])

    # -- module level
    def _module(self, f) -> None:
        g = self.globals.setdefault(f.dotted, {})

        def walk(stmts, uncond):
            for s in stmts:
                if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
                    r = self.e.expr_ref(s.value.func, None, f)
                    if r and r[0] in ("ext", "builtin") and r[1] == "multiprocessing.set_start_method":
                        self.set_calls.append((self.literal_method(s.value, default=None), uncond,
                                               f"{f.rel}:{s.lineno}", None, s.lineno))
                if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name) and \
                        isinstance(s.value, ast.Call):
                    k = self._mod_kind(s.value, f, g)
                    if k is not None:
                        sid = self.sites.new(f"{f.dotted}.{s.targets[0].id}", k)
                        g[s.targets[0].id] = sid
                        if k == MPCTX:
                            self.ctx_method.setdefault(sid, set()).update(self.literal_method(s.value))
                for field in ("body", "orelse", "finalbody"):
                    sub = getattr(s, field, None)
                    if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                        walk(sub, False)
                for h in getattr(s, "handlers", []) or []:
                    walk(h.body, False)
        walk(f.tree.body, True)

    def _mod_kind(self, c: ast.Call, f, g) -> str | None:
        r = self.e.expr_ref(c.func, None, f)
        if r and r[0] in ("ext", "builtin") and r[1] in _MP and _MP[r[1]][1] == 1:
            return _MP[r[1]][0]
        if isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name) and c.func.value.id in g:
            rk = self.sites.kind.get(g[c.func.value.id])
            if rk == MPCTX and f"multiprocessing.{c.func.attr}" in _MP:
                return _MP[f"multiprocessing.{c.func.attr}"][0]
            if rk == MANAGER and c.func.attr in _MANAGER_METHODS:
                return _MANAGER_METHODS[c.func.attr]
        return None

    @staticmethod
    def literal_method(c: ast.Call, default: str | None = "default") -> set[str]:
        a = c.args[0] if c.args else _kw(c, "method")
        if a is None or (isinstance(a, ast.Constant) and a.value is None):
            return {default} if default else {"?"}
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            return {a.value}
        return {"?"}

    @property
    def deco_pcalls(self) -> dict[int, list]:
        """Process starts inside a decorator's wrapper whose target is the decorated function: id(Process call)
        -> [(decorated function, the concurrency facts' record)]. Read after the contexts are built (an.deco)."""
        out: dict[int, list] = {}
        for q, recs in sorted(getattr(self.an, "deco", {}).items()):
            for r in recs:
                if r["kind"] == "process":
                    out.setdefault(id(r["pcall"]), []).append((q, r))
        return out

    # -- project call sites, targets through parameters, process objects held in attributes
    def callsites_all(self) -> list[tuple]:
        """Every resolved project call site: (caller, call node, callee, bound?)."""
        if self._sites_by_fn is None:
            e = self.e
            by: dict[str, list] = {}
            for q in sorted(e.fns):
                h = e.fns[q]
                recs = [r for r in h.calls if r[3] == "proj" and r[5] is not None and r[0]]
                if not recs:
                    continue
                nodes = {}
                for n in _own(h.node):
                    if isinstance(n, ast.Call):
                        nodes.setdefault(_span(n), n)
                for targets, line, held, status, text, span in recs:
                    c = nodes.get(span)
                    if c is None:
                        continue
                    res = None
                    for t in targets:
                        g = e.fns.get(t)
                        if g is None:
                            continue
                        if res is None:
                            res = e.resolve_call(c, h)
                        bound = bool(res.ctor) or (res.bound and isinstance(c.func, ast.Attribute))
                        if g.kind == "staticmethod":
                            bound = False
                        by.setdefault(t, []).append((h, c, g, bound))
            self._sites_by_fn = by
        return [x for q in sorted(self._sites_by_fn) for x in self._sites_by_fn[q]]

    def callsites(self, q: str) -> list[tuple]:
        self.callsites_all()
        out, seen = [], set()
        for x in self._sites_by_fn.get(q, []):
            if id(x[1]) not in seen:
                seen.add(id(x[1]))
                out.append(x)
        return out

    def holder_site(self, cls: str, attr: str) -> str | None:
        e = self.e
        for k in (e.mro(cls) if cls in e.classes else [cls]):
            if (k, attr) in self.holders:
                return self.holders[(k, attr)]
        return None

    @staticmethod
    def _spec_list(spec) -> list | None:
        return spec if isinstance(spec, list) else None

    def _args_spec(self, fn, a) -> object:
        """``args=`` of a start, as a spec followed through callers: [(expr, scope)], ("var", q) for the starter's
        ``*args``, ("param", q, name), or None (unknown)."""
        if a is None:
            return []
        s = _seq(a)
        if s is not None:
            return [(x, fn) for x in s] if not any(isinstance(x, ast.Starred) for x in s) else None
        if isinstance(a, ast.Name):
            g = self.e.binder(fn, a.id)
            if g is not None and a.id in g.params and not g.assigns.get(a.id):
                if g.node.args.vararg is not None and g.node.args.vararg.arg == a.id:
                    return ("var", g.q)
                return ("param", g.q, a.id)
        return None

    def _kws_spec(self, fn, k) -> object:
        if k is None:
            return {}
        if isinstance(k, ast.Dict):
            if any(kk is None for kk in k.keys):
                return None
            return {kk.value: (v, fn) for kk, v in zip(k.keys, k.values) if isinstance(kk, ast.Constant)
                    and isinstance(kk.value, str)}
        if isinstance(k, ast.Name):
            g = self.e.binder(fn, k.id)
            if g is not None and k.id in g.params and not g.assigns.get(k.id):
                if g.node.args.kwarg is not None and g.node.args.kwarg.arg == k.id:
                    return ("kvar", g.q)
                return ("param", g.q, k.id)
        return None

    def _through(self, spec, g, h, params, var, kvar, kw: bool = False):
        """A spec of ``g``'s, as written at one call site in ``h``."""
        if spec is None:
            return None
        if isinstance(spec, tuple):
            if spec[1] != g.q:
                return spec                    # a parameter of a function further out: unchanged
            if spec[0] == "var":
                return None if var is None else [(x, h) for x in var]
            if spec[0] == "kvar":
                return None if kvar is None else {k: (v, h) for k, v in kvar.items()}
            x = params.get(spec[2])
            if x is None:
                return None
            return self._kws_spec(h, x) if kw else self._args_spec(h, x)
        if isinstance(spec, list):
            out = []
            for x, sc in spec:
                if sc is g and isinstance(x, ast.Name) and x.id in g.params and x.id in params:
                    out.append((params[x.id], h))
                else:
                    out.append((x, sc))
            return out
        if isinstance(spec, dict):
            out = {}
            for k, (x, sc) in spec.items():
                if sc is g and isinstance(x, ast.Name) and x.id in g.params and x.id in params:
                    out[k] = (params[x.id], h)
                else:
                    out[k] = (x, sc)
            return out
        return None

    def forward(self, fn, t, aspec, kspec, depth: int = 0, chain: tuple = (), only: list | None = None):
        """The project functions a start's target ``t`` (written in ``fn``) may be, followed through
        parameters to project call sites. Returns ([(tg, chain, in_loop)], [unresolved dicts]); ``tg`` is
        ``_targets``' list with each bound argument as (parameter, expression, scope), and ``several`` (a call on
        the way lies in a loop, or a function on the way has several project call sites)."""
        e = self.e
        args = self._spec_list(aspec)
        kws = kspec if isinstance(kspec, dict) else {}
        tg = _targets(e, fn, t, [x for x, _ in args] if args is not None else [],
                      {k: x for k, (x, _) in kws.items()})
        if tg:
            scope = {id(x): sc for x, sc in (args or [])} | {id(x): sc for x, sc in kws.values()}
            out = [(gf, [(p, a, scope.get(id(a), fn)) for p, a in binds]) for gf, binds in tg]
            return [(out, chain, False, fn)], []
        if not isinstance(t, ast.Name):
            return [], [{"why": f"`{_text(t)}` is no project function and no parameter the engine follows",
                         "chain": list(chain)}]
        g = e.binder(fn, t.id)
        if g is None or t.id not in g.params or g.assigns.get(t.id):
            return [], [{"why": f"`{t.id}` is " + ("a local bound from a value the engine does not follow"
                                                   if g is not None else "no project function"),
                         "chain": list(chain)}]
        if depth >= _FWD_DEPTH:
            return [], [{"why": f"`{t.id}` is a parameter of {g.q}, followed {depth} callers deep (the limit)",
                         "chain": list(chain)}]
        sites = only if only is not None else self.callsites(g.q)
        if not sites:
            return [], [{"why": f"`{t.id}` is a parameter of {g.q}, which has no project call site the engine "
                                f"resolves", "chain": list(chain)}]
        found, unres = [], []
        for h, c, g2, bound in sites:
            params, var, kvar = _bind_call(c, g, bound)
            x = params.get(t.id)
            where = f"{h.f.rel}:{c.lineno} ({h.q})"
            if x is None:
                a = g.node.args
                pos = a.posonlyargs + a.args
                dflt = dict(zip([p.arg for p in pos[len(pos) - len(a.defaults):]], a.defaults))
                dflt.update({p.arg: d for p, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None})
                if t.id in dflt and _targets(e, g, dflt[t.id], [], {}):
                    x, h = dflt[t.id], g
                else:
                    unres.append({"why": f"`{t.id}` of {g.q}: the call at {where} passes no value the engine "
                                         f"reads", "chain": list(chain) + [where]})
                    continue
            na = self._through(aspec, g, h, params, var, kvar)
            nk = self._through(kspec, g, h, params, var, kvar, kw=True)
            f2, u2 = self.forward(h, x, na, nk, depth + 1, chain + (where,))
            loop = id(c) in h.loop_calls
            found += [(tg2, ch, sev or loop or len(sites) > 1, sc) for tg2, ch, sev, sc in f2]
            unres += u2
        return found, unres

    def init_target(self, cq: str, ctor: ast.Call, fn):
        """A process class's child code when no project class overrides ``run``: the ``target`` given to the
        constructor, or set in a project ``__init__`` (``super().__init__(target=...)``), followed to ``ctor``'s
        arguments. Returns (target expr, scope, aspec, kspec, init function or None)."""
        e = self.e
        t = _kw(ctor, "target") or _pos(ctor, 1)
        if t is not None:
            return t, fn, self._args_spec(fn, _kw(ctor, "args") or _pos(ctor, 3)), \
                self._kws_spec(fn, _kw(ctor, "kwargs") or _pos(ctor, 4)), None
        init_q = e.lookup(cq, "__init__")
        g = e.fns.get(init_q) if init_q else None
        if g is None:
            return None, fn, [], {}, None
        for n in _own(g.node):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "__init__"):
                continue
            sup = isinstance(n.func.value, ast.Call) and _last_name(n.func.value.func) == "super"
            off = 0 if sup else 1                      # Base.__init__(self, group, target, ...)
            tt = _kw(n, "target") or _pos(n, 1 + off)
            if tt is not None:
                return tt, g, self._args_spec(g, _kw(n, "args") or _pos(n, 3 + off)), \
                    self._kws_spec(g, _kw(n, "kwargs") or _pos(n, 4 + off)), g
        return None, fn, [], {}, None

    def class_ctx_site(self, cls: str, attr: str) -> str | None:
        for k in self.e.mro(cls) if cls in self.e.classes else [cls]:
            if (k, attr) in self.cls_ctx:
                return self.cls_ctx[(k, attr)]
        return None

    def pt(self, fn) -> _PPT:
        if fn.q not in self.pts:
            outer = self.pt(self.e.fns[fn.outer]) if fn.outer in self.e.fns else None
            seeds = {p: {self.sites.new(f"{fn.q}.{p}@param", "param")} for p in fn.params if p != fn.self_name}
            p = _PPT(self.e, fn, self.sites, seeds, outer=outer, world=self)
            self.pts[fn.q] = p
            p.run()
        return self.pts[fn.q]

    # -- start methods
    def method_of(self, site: str, fn, start_line: int) -> tuple[set[str], str]:
        """The start methods a process object may start under, and how that was read."""
        if site in self.obj_ctx and not (self.flow is not None and self.obj_ctx[site] & {"default"}):
            ms = self.obj_ctx[site]
            return set(ms), self.obj_how.get(site) or "get_context(" + ", ".join(sorted(ms)) + ")"
        if site in self.obj_ctx:            # a context that may be the default one follows set_start_method
            ms = self.obj_ctx[site] - {"default"}
            dm, dhow = self.method_of("", fn, start_line)
            return ms | dm, ((self.obj_how.get(site) or "context " + ", ".join(sorted(self.obj_ctx[site])))
                             + "; the default context: " + dhow)
        mod = [m for m, top, where, q, line in self.set_calls if q is None and top]
        own = [m for m, top, where, q, line in self.set_calls if q == fn.q and top and line < start_line]
        if mod or own:
            ms = set().union(*(mod + own))
            return ms, "set_start_method at the top level (" + ", ".join(
                where for m, top, where, q, line in self.set_calls if top and (q is None or (
                    q == fn.q and line < start_line))) + ")"
        if self.set_calls:
            ms = set().union(*(m for m, *_ in self.set_calls)) | {"default"}
            return ms, "set_start_method only on some paths (" + ", ".join(w for _, _, w, _, _ in self.set_calls) + ")"
        return {"default"}, "no set_start_method or get_context"

    # -- starts
    def _find(self, fn) -> None:
        e = self.e
        nodes = list(_own(fn.node))
        has = any(isinstance(n, ast.Call) and (e.ext_name(n.func, fn) in _MP or e.ext_name(n.func, fn) in _FORKS or
                                               isinstance(n.func, ast.Attribute) and n.func.attr == "Process" or
                                               self.flow is not None and self.flow.proc_methods(n.func, fn))
                  for n in nodes)
        if not has:
            return
        pt = self.pt(fn)
        loops = [(n.lineno, n.end_lineno or n.lineno) for n in nodes if isinstance(n, (ast.For, ast.AsyncFor,
                                                                                       ast.While))]
        in_loop = lambda line: any(lo <= line <= hi for lo, hi in loops)  # noqa: E731
        for n in nodes:
            if not isinstance(n, ast.Call):
                continue
            en = e.ext_name(n.func, fn)
            if en in _FORKS:
                self.forks.append(self._fork(fn, pt, n, nodes))
                continue
            ak = pt.alloc_kind(n)
            if ak is None or ak[0] != PROCESS:
                if isinstance(n.func, ast.Attribute) and n.func.attr == "Process" and _kw(n, "target") is not None \
                        and not e.ext_name(n.func, fn):
                    self.unresolved.append({"start": f"{fn.f.rel}:{n.lineno}", "function": fn.q, "what": "receiver",
                                            "object": _text(n.func), "why": (
                                                "a .Process(target=...) call on a receiver no path shows to be a "
                                                "multiprocessing context: not counted as a process start")})
                continue
            site = next(iter(pt.val(n, self._label(fn, n))), None)
            if site is None:
                continue
            starts = [c for c in nodes if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and
                      c.func.attr == "start" and (c.func.value is n or site in pt.val(c.func.value))]
            t = _kw(n, "target") or _pos(n, 1)
            a = _kw(n, "args") or _pos(n, 3)
            k = _kw(n, "kwargs") or _pos(n, 4)
            fwd = self._forwards(fn, n) if t is None else None
            args = [] if a is None else _seq(a)
            kws = {}
            if isinstance(k, ast.Dict):
                kws = {kk.value: v for kk, v in zip(k.keys, k.values) if isinstance(kk, ast.Constant)
                       and isinstance(kk.value, str)}
            methods, how = self.method_of(site, fn, n.lineno)
            ans = self.answers.get(f"start_method:{fn.q}")
            if ans is not None and ans.get("answer") in ("fork", "spawn", "forkserver"):
                from ..deploy.answers import answered_by
                methods, how = {ans["answer"]}, (f"{ans['answer']}, {answered_by(ans)} (start_method:{fn.q}; the code "
                                                 f"read: {how})")
            elif ans is not None and ans.get("answer") == "unknown":
                # unknown keeps the code-read methods (worst case); only the note says the person is unsure
                from ..deploy.answers import answered_by
                how = f"{how}; person unsure ({answered_by(ans)}, start_method:{fn.q})"
            pcls = self.flow.proc_class(n.func, fn) if self.flow is not None else None
            self.starts.append({"fn": fn, "call": n, "site": site, "start_calls": starts, "target": t,
                                "args": args, "kws": kws, "args_unknown": args is None,
                                "args_expr": a, "kwargs_expr": k, "cls": pcls, "fwd": fwd,
                                "several": in_loop(n.lineno) or any(in_loop(s.lineno) for s in starts),
                                "methods": methods, "method_how": how})

    def _forwards(self, fn, n: ast.Call) -> tuple | None:
        """A ``Process(*args, **kwargs)`` given the starter's own ``*args`` / ``**kwargs`` (a server's
        ``def _start_task(self, *args, **kwargs): return multiprocessing.Process(*args, **kwargs)``): the target is
        what the starter's callers pass. Returns (vararg name or None, kwarg name or None, the target's index in the
        ``*args`` the callers pass, or None)."""
        a = fn.node.args
        kw = a.kwarg.arg if a.kwarg is not None else None
        var = a.vararg.arg if a.vararg is not None else None
        fkw = kw if kw is not None and kw not in fn.assigns and any(
            k.arg is None and isinstance(k.value, ast.Name) and k.value.id == kw for k in n.keywords) else None
        star = [i for i, x in enumerate(n.args) if isinstance(x, ast.Starred)]
        fvar = var if var is not None and var not in fn.assigns and len(star) == 1 and star[0] <= 1 and isinstance(
            n.args[star[0]].value, ast.Name) and n.args[star[0]].value.id == var else None
        if fkw is None and fvar is None:
            return None
        return fvar, fkw, (1 - star[0]) if fvar is not None else None

    def _label(self, fn, n) -> str | None:
        for x in _own(fn.node):
            if isinstance(x, ast.Assign) and x.value is n and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name):
                return x.targets[0].id
        return None

    def _fork(self, fn, pt, c, nodes) -> dict:
        """An ``os.fork()`` site: the pid's name, the child's lines in ``fn``, whether it may return to callers."""
        pid, pid_text = None, None
        stmt = None
        for x in nodes:
            if isinstance(x, ast.Assign) and x.value is c:
                stmt = x
                t = x.targets[0]
                if isinstance(t, ast.Name):
                    pid = t.id
                elif isinstance(t, ast.Tuple) and t.elts and isinstance(t.elts[0], ast.Name):
                    pid = t.elts[0].id                      # pid, fd = os.forkpty()
                elif isinstance(t, ast.Attribute):
                    pid_text = _text(t)
        test_if, child, branch = None, None, None
        for x in nodes:
            if not isinstance(x, ast.If) or x.lineno < c.lineno:
                continue
            side = self._pid_test(x.test, pid, pid_text, c)
            if side is not None:
                test_if, branch = x, (x.body if side == "body" else x.orelse)
                break
        e = self.e
        if test_if is None:
            child = set(range(c.lineno, (fn.node.end_lineno or c.lineno) + 1))
            ends, rets = False, True
            exit_lines = [n.lineno for n in nodes if _is_exit_call(e, fn, n) and n.lineno >= c.lineno]
            how = "no test of the fork's result: every line after the fork"
            if not exit_lines:
                exit_lines = [fn.node.end_lineno or c.lineno]
        else:
            child = _lines(branch)
            ends = _ends_process(e, fn, branch)
            rets = _returns(branch)
            falls = not ends and not (branch and isinstance(branch[-1], ast.Return))
            if falls:
                child |= set(range((test_if.end_lineno or test_if.lineno) + 1, (fn.node.end_lineno or 0) + 1))
                rets = True
            exit_lines = [n.lineno for n in nodes if _is_exit_call(e, fn, n) and n.lineno in child]
            if not exit_lines:          # the branch's return (the child continues in the callers) or the function's end
                exit_lines = [max(_lines(branch))] if branch and (ends or isinstance(branch[-1], ast.Return)) \
                    else [fn.node.end_lineno or c.lineno]
            how = f"the child branch of the test at line {test_if.lineno}" + (
                ", then the rest of the function" if falls else "")
        stores = set()                                       # attributes the pid is stored into
        if pid:
            for x in nodes:
                if isinstance(x, ast.Assign) and isinstance(x.value, ast.Name) and x.value.id == pid:
                    for t in x.targets:
                        if isinstance(t, ast.Attribute):
                            stores.add(_text(t))
        if pid_text:
            stores.add(pid_text)
        return {"fn": fn, "call": c, "pid": pid, "stores": stores, "child": child, "test_if": test_if,
                "branch": branch, "returns": rets, "exit_lines": sorted(set(exit_lines)), "how": how,
                "site": f"{fn.q}.{pid or (pid_text or 'fork').split('.')[-1]}@{c.lineno}"}

    @staticmethod
    def _pid_test(t, pid, pid_text, call):
        """"body" when the test is true in the child, "orelse" when false in the child, None otherwise."""
        def is_pid(x):
            return (pid is not None and isinstance(x, ast.Name) and x.id == pid) or x is call or (
                pid_text is not None and isinstance(x, ast.Attribute) and _text(x) == pid_text)

        def zero(x):
            return isinstance(x, ast.Constant) and x.value == 0 and not isinstance(x.value, bool)
        if is_pid(t):
            return "orelse"
        if isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not) and is_pid(t.operand):
            return "body"
        if isinstance(t, ast.Compare) and len(t.ops) == 1:
            a, op, b = t.left, t.ops[0], t.comparators[0]
            if is_pid(b) and zero(a):
                a, b = b, a
                op = {ast.Gt: ast.Lt(), ast.Lt: ast.Gt()}.get(type(op), op)
            if is_pid(a) and zero(b):
                if isinstance(op, (ast.Eq, ast.Is)):
                    return "body"
                if isinstance(op, (ast.NotEq, ast.IsNot, ast.Gt)):
                    return "orelse"
        return None


def _reach_lines(an, fn, starts: list, stops: list) -> set | None:
    """Instruction indices reachable from ``starts`` without passing ``stops`` (``start_sharing._Order``'s walk)."""
    code = an.code(fn.q)
    if code is None:
        return None
    idx = lambda node: [k for k in code.pos.get(_span(node), ()) if code.ins[k].opname.startswith("CALL")]  # noqa
    srcs = [k for s in starts for k in idx(s)]
    if not srcs:
        return None
    stop = {k for s in stops for k in idx(s)}
    seen: set[int] = set()
    todo = [t for s in srcs for t in code.succ[s]]
    while todo:
        k = todo.pop()
        if k in seen or k in stop:
            continue
        seen.add(k)
        todo.extend(code.succ[k])
    return seen


def _concurrent(an, fn, reach, a, first_line) -> bool:
    if reach is None:
        return a.line > first_line
    code = an.code(fn.q)
    ks = code.find(a)
    cand = [ks] if ks is not None else [k for k in range(len(code.ins)) if code.line(k) == a.line]
    return any(k in reach for k in cand)


def _accesses(pt: _PPT, items: set[str], procs: set[str], lines: set | None = None) -> list[_Acc]:
    """The accesses of shared-memory / proxy ``items`` and of the lifecycle of the process objects ``procs`` in
    ``pt``'s function's own body (``lines``: only those lines)."""
    fn, e, kind = pt.fn, pt.e, pt.s.kind
    out: list[_Acc] = []
    nodes = list(_own(fn.node))
    funcs = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
    aug = {id(n.target) for n in nodes if isinstance(n, ast.AugAssign)}

    def add(state, rw, node, ops, via):
        if lines is not None and node.lineno not in lines:
            return
        out.append(_Acc(state, rw, node.lineno, _span(node), ops, fn.line_locks.get(node.lineno, EMPTY), via))

    def bases(x) -> set[str]:
        s = pt.val(x)
        if isinstance(x, ast.Attribute) and x.attr not in _SHM_METHODS:
            s = s | {y for y in pt.val(x.value) if kind.get(y) == SHM}
        return s
    for n in nodes:
        if isinstance(n, ast.Attribute) and id(n) not in funcs:
            if n.attr in _SHM_METHODS:
                continue
            vs = pt.val(n.value)
            for s in sorted(vs & items):
                if isinstance(n.ctx, ast.Load):
                    add(s, "read", n, ("LOAD_ATTR",), "attribute")
                else:
                    if id(n) in aug:
                        add(s, "read", n, ("LOAD_ATTR",), "attribute")
                    add(s, "write", n, ("STORE_ATTR", "DELETE_ATTR"), "attribute")
            if n.attr == "exitcode" and isinstance(n.ctx, ast.Load):
                for s in sorted(vs & procs):
                    add(f"{s}:lifecycle", "read", n, ("LOAD_ATTR",), "exitcode")
                    add(f"{s}:lifecycle", "write", n, ("LOAD_ATTR",), "exitcode")
        elif isinstance(n, ast.Subscript):
            for s in sorted(bases(n.value) & items):
                if isinstance(n.ctx, ast.Load):
                    add(s, "read", n, ("BINARY_SUBSCR", "BINARY_OP", "BINARY_SLICE"), "item")
                else:
                    if id(n) in aug:
                        add(s, "read", n, ("BINARY_SUBSCR", "BINARY_OP", "BINARY_SLICE"), "item")
                    add(s, "write", n, ("STORE_SUBSCR", "STORE_SLICE", "DELETE_SUBSCR"), "item")
        elif isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute):
                recv = pt.val(f.value)
                for s in sorted(recv & items):
                    if kind.get(s) == PROXY:
                        add(s, "write" if f.attr in _PROXY_WRITES else "read", n, CALL_OPS, f.attr)
                for s in sorted(recv & procs):
                    if f.attr == "is_alive":
                        add(f"{s}:lifecycle", "read", n, CALL_OPS, "is_alive")
                        add(f"{s}:lifecycle", "write", n, CALL_OPS, "is_alive")
                    elif f.attr == "join" and (n.args or _kw(n, "timeout") is not None):
                        add(f"{s}:lifecycle", "read", n, CALL_OPS, "join(timeout)")
            en = e.ext_name(f, fn)
            if en in _WAITPID and n.args and isinstance(n.args[0], ast.Attribute) and n.args[0].attr == "pid":
                for s in sorted(pt.val(n.args[0].value) & procs):
                    add(f"{s}:lifecycle", "read", n, CALL_OPS, "waitpid")
                    add(f"{s}:lifecycle", "write", n, CALL_OPS, "waitpid")
    return out


def _exit_accs(e, fn, state: str, lines: list[int] | None = None) -> list[_Acc]:
    """The child's exit, a write of ``state``: each exit call (``sys.exit`` / ``os._exit`` / ``raise SystemExit``) of
    ``fn``'s own body and its end (``lines``: at those lines of ``fn`` instead)."""
    out = []
    nodes = list(_own(fn.node))
    if lines is None:
        pts = [n for n in nodes if _is_exit_call(e, fn, n) or (isinstance(n, ast.Raise) and n.exc is not None and
                                                             _last_name(n.exc) == "SystemExit")]
        last = fn.node.body[-1]
        for n in pts:
            out.append(_Acc(state, "write", n.lineno, _span(n), CALL_OPS, fn.line_locks.get(n.lineno, EMPTY), "exit"))
        if not _ends_process(e, fn, fn.node.body):
            end = last.end_lineno or last.lineno
            out.append(_Acc(state, "write", end, (end, -1, end, -1), ("RETURN_VALUE", "RETURN_CONST"),
                            fn.line_locks.get(end, EMPTY), "exit (end of the target)"))
    else:
        for ln in lines:
            out.append(_Acc(state, "write", ln, (ln, -1, ln, -1), CALL_OPS, fn.line_locks.get(ln, EMPTY),
                            "exit (the child's)"))
    return out


# ---------------------------------------------------------------------------------- fork sites

def process_fork_sites(an) -> list[tuple]:
    """``Process.start()`` calls that may fork (fork sites, as the main facts have them): (function, line, locks held). Builds the project-wide
    view once (``an._process_sharing_world``)."""
    w = _World(an)
    an._process_sharing_world = w
    out = []
    for s in w.starts:
        if s["methods"] & {"fork", "default", "?"}:
            for c in s["start_calls"]:
                out.append((s["fn"], c.lineno, s["fn"].line_locks.get(c.lineno, EMPTY)))
    return sorted(set(out), key=lambda x: (x[0].q, x[1]))


def process_start_entries(e, w) -> tuple[list[str], set[str]]:
    """The project functions the World's process starts run: each start's variants (``_variants``: direct
    targets, targets followed through parameters to project call sites, decorated functions).
    Returns (entries in start order, entries some variant runs several of: a loop on the way, or several call
    sites). For consumers that never build full process contexts (the bug patterns' ``guard_entries``): the
    entries a process reaches. The person's ``process_target:`` answers are not applied (static)."""
    out: list[str] = []
    several: set[str] = set()
    for s in w.starts:
        found, _ = _variants(e, w, s)
        for v in found:
            for gf, _ in v["tg"]:
                if gf.q not in out:
                    out.append(gf.q)
                if v["several"]:
                    several.add(gf.q)
    return out, several


_HOLD_ADDERS = {"append": 0, "appendleft": 0, "add": 0, "insert": 1, "setdefault": 1}


class _HPT(_PPT):
    """Points-to for a method reading an attribute that holds process objects: a call that is given the holder
    (``dictionary_values(self.workers)``, a project helper or one the engine does not know) yields its elements."""

    def _call(self, c: ast.Call, label):
        got = super()._call(c, label)
        if c.args and self.e.ext_name(c.func, self.fn) in ("list", "tuple", "set", "frozenset", "sorted"):
            inner = self.elements(c.args[0])       # list(self.procs.values()): a copy holding the same objects
            for x in got:
                self._add(x, inner)
            return got
        if got or self.alloc_kind(c) is not None:
            return got
        held = set()
        for a in c.args:
            for x in self.val(a.value if isinstance(a, ast.Starred) else a):
                if self.s.kind.get(x) == "container" and x.startswith("~holder:"):
                    held.add(x)
        if not held:
            return got
        sid = self._anon(c, "view")
        self._add(sid, {y for x in held for y in self.s.elems.get(x, set())})
        return {sid}


def _stores_into_self(fn, is_obj) -> set[str]:
    """Attributes of ``fn``'s ``self`` a value is stored into: ``self.a = v``, ``self.a[k] = v``,
    ``self.a.append(v)`` / ``add`` / ``insert`` / ``setdefault``. ``is_obj(expr)``: is it the value?"""
    out: set[str] = set()
    if not (fn.cls and fn.self_name):
        return out

    def self_attr(x):
        if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == fn.self_name:
            return x.attr
        return None
    for n in _own(fn.node):
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None and is_obj(n.value):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                a = self_attr(t) or (self_attr(t.value) if isinstance(t, ast.Subscript) else None)
                if a:
                    out.add(a)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _HOLD_ADDERS:
            i = _HOLD_ADDERS[n.func.attr]
            a = self_attr(n.func.value)
            if a and len(n.args) > i and is_obj(n.args[i]):
                out.add(a)
    return out


def _holders(e, w, s) -> list[tuple]:
    """(class, attribute, caller) triples whose ``self.<attribute>`` holds the process object of start ``s``:
    stored by the starter (caller None), or by a caller of a starter that returns it (one level)."""
    fn, site = s["fn"], s["site"]
    pt = w.pt(fn)
    out = {(fn.cls, a, None) for a in _stores_into_self(fn, lambda x: site in pt.val(x))}
    if any(isinstance(n, ast.Return) and n.value is not None and site in pt.val(n.value) for n in _own(fn.node)):
        for h, c, g, bound in w.callsites(fn.q):
            names = set()
            for n in _own(h.node):
                if isinstance(n, ast.Assign) and n.value is c:
                    names |= {t.id for t in n.targets if isinstance(t, ast.Name)}
                elif isinstance(n, ast.AnnAssign) and n.value is c and isinstance(n.target, ast.Name):
                    names.add(n.target.id)
            direct = _stores_into_self(h, lambda x: x is c)
            named = _stores_into_self(h, lambda x: isinstance(x, ast.Name) and x.id in names) if names else set()
            out |= {(h.cls, a, h.q) for a in direct | named}
    return sorted((x for x in out if x[0]), key=lambda x: (x[0], x[1], x[2] or ""))


def _holder_aliases(e, holders: list[tuple]) -> list[tuple]:
    """``self.b = x.a`` in a method of another class, where ``x`` is typed as the class whose ``self.a`` holds
    process objects: ``self.b`` holds them too (one level; a manager object keeping its pool's process table)."""
    if not holders:
        return []
    out = []
    for q in sorted(e.fns):
        h = e.fns[q]
        if not (h.cls and h.self_name):
            continue
        for t, v, _ in h.attr_assigns:
            if v is None or not isinstance(v, ast.Attribute) or not (isinstance(t.value, ast.Name)
                                                                      and t.value.id == h.self_name):
                continue
            for cls, attr, via in holders:
                if v.attr != attr:
                    continue
                fams = set(e.mro(cls)) | e.subclasses(cls) if cls in e.classes else {cls}
                if e.types(v.value, h) & fams and (h.cls, t.attr, via) not in holders:
                    out.append((h.cls, t.attr, via))
    return sorted(set(out), key=lambda x: (x[0], x[1], x[2] or ""))


def _holder_accs(e, w, cls: str, procs: set[str]) -> list[tuple]:
    """The parent's lifecycle reads of the process objects ``procs`` held in an attribute of ``cls``: in every
    method of its hierarchy, and one level into the project functions such a method hands one to. [(function, _Acc)]"""
    out = []
    fams = set(e.mro(cls)) | e.subclasses(cls) if cls in e.classes else {cls}
    for q in sorted(e.fns):
        h = e.fns[q]
        owner = h.cls or (e.fns[h.outer].cls if h.outer in e.fns else None)
        if owner not in fams:
            continue
        hp = _HPT(e, h, w.sites, {}, outer=None, world=w)
        hp.run()
        out += [(q, a) for a in _accesses(hp, set(), procs)]
        for n in _own(h.node):
            if not isinstance(n, ast.Call):
                continue
            held = procs | getattr(w, "holder_sites", set())
            hits = [i for i, a in enumerate(n.args) if not isinstance(a, ast.Starred) and hp.val(a) & held]
            if not hits:
                continue
            res = e.resolve_call(n, h)
            if res.status != "proj":
                continue
            for q2 in res.targets:
                h2 = e.fns.get(q2)
                if h2 is None or h2.cls in fams:
                    continue
                params, _, _ = _bind_call(n, h2, bool(res.ctor) or (res.bound and isinstance(n.func, ast.Attribute)))
                seeds = {p: hp.val(x) & held for p, x in params.items() if hp.val(x) & held}
                if seeds:
                    p2 = _PPT(e, h2, w.sites, seeds, world=w)
                    p2.run()
                    out += [(q2, a) for a in _accesses(p2, set(), procs)]
    return out


def _variants(e, w, s) -> tuple[list[dict], list[dict]]:
    """The children one start may run: [{"tg": [(function, [(parameter, argument, scope)])], "how", "several",
    "scope"}], and the paths that end in no project function ([{"expr", "why", "chain"}]). A direct target is
    one variant (``how`` empty); following adds a process class's ``run``, a target set in ``__init__``, and targets
    followed through parameters to project call sites."""
    if id(s["call"]) in w.deco_pcalls:          # decorator starts
        dv, du = _deco_variants(e, w, s)
        v0, u0 = _variants_plain(e, w, s)
        return v0 + dv, du + ([] if dv else u0)
    return _variants_plain(e, w, s)


def _deco_variants(e, w, s) -> tuple[list[dict], list[dict]]:
    """The children of a Process(target=...) inside a decorator's wrapper (``@spawn(name=
    'worker_process', daemon=True) def worker_process(params, channel)``): the decorated function, at each project
    call site of its name, with that site's arguments bound to its parameters when the wrapper passes its own
    *args on as args=; no call site: unresolved (asked, never guessed). These are the start's callers, so the
    start's own target parameter, which no project code calls directly, is not listed as unresolved when one is
    found."""
    found, unres = [], []
    for q, r in w.deco_pcalls[id(s["call"])]:
        g = e.fns.get(q)
        if g is None:
            continue
        sites = w.callsites(q)
        if not sites:
            unres.append({"expr": s["call"].func, "chain": [], "why": (
                f"{q} is decorated {r['decorator']}, whose wrapper starts it as a process ({r['api']} in {r['in']}); "
                f"{q} has no project call site the engine resolves")})
            continue
        for h, c, g2, bound in sites:
            params, _, _ = _bind_call(c, g, bound)
            where = f"{h.f.rel}:{c.lineno} ({h.q})"
            binds = [(p, a, h) for p, a in params.items()] if r.get("args") else []
            found.append({"tg": [(g, binds)], "how": f"{q} decorated {r['decorator']}: its call at {where}",
                          "several": id(c) in h.loop_calls or len(sites) > 1, "scope": h, "callers": (h.q,)})
    return found, unres


def _variants_plain(e, w, s) -> tuple[list[dict], list[dict]]:
    fn = s["fn"]
    t = s["target"]
    cls = s.get("cls")
    if cls is not None:
        run_q = e.lookup(cls, "run")
        if run_q and run_q in e.fns and e.fns[run_q].cls and w.flow.pclass_method(e.fns[run_q].cls):
            return [{"tg": [(e.fns[run_q], [])], "how": f"{run_q} (the run() of process class {cls})",
                     "several": False, "scope": fn, "callers": ()}], []
        t2, sc, aspec, kspec, initfn = w.init_target(cls, s["call"], fn)
        if t2 is None:
            return [], [{"expr": s["call"].func, "chain": [], "why": (
                f"process class {cls} overrides no run() in the project and is given no target the engine reads")}]
        if initfn is None:
            found, unres = w.forward(fn, t2, aspec, kspec)
        else:
            found, unres = w.forward(initfn, t2, aspec, kspec, only=[(fn, s["call"], initfn, True)])
        how0 = f"the target of process class {cls}" + (f" (set in {initfn.q})" if initfn is not None else "")
        return ([{"tg": tg, "how": how0 + (" via " + " <- ".join(ch) if ch else ""), "several": sev, "scope": scope,
                  "callers": _callers(ch)} for tg, ch, sev, scope in found], [dict(u, expr=t2) for u in unres])
    if t is None and s.get("fwd") and w.flow is not None:
        return _forwarded_variants(e, w, s)
    if t is None:
        return [], []
    direct = _targets(e, fn, t, s["args"] or [], s["kws"])
    if direct:
        return [{"tg": [(gf, [(p, a, fn) for p, a in binds]) for gf, binds in direct], "how": "",
                 "several": s["several"], "scope": fn, "callers": ()}], []
    if w.flow is None:
        return [], []
    found, unres = w.forward(fn, t, w._args_spec(fn, s.get("args_expr")), w._kws_spec(fn, s.get("kwargs_expr")))
    return ([{"tg": tg, "how": f"target `{_text(t)}` followed through " + " <- ".join(ch), "several": sev,
              "scope": scope, "callers": _callers(ch)} for tg, ch, sev, scope in found],
            [dict(u, expr=t) for u in unres])


def _forwarded_variants(e, w, s) -> tuple[list[dict], list[dict]]:
    """The children of a ``Process(*args, **kwargs)`` that forwards its starter's own ``*args`` / ``**kwargs``:
    at each project call site of the starter, the ``target=`` (or the positional target) it passes, with that site's
    ``args=`` / ``kwargs=``, followed further as a target parameter is. A site that passes no target the
    engine reads, or no site at all, is unresolved (asked, never guessed)."""
    fn = s["fn"]
    var, kw, idx = s["fwd"]
    sites = w.callsites(fn.q)
    if not sites:
        return [], [{"expr": s["call"].func, "chain": [], "why": (
            f"the target is in the `*args`/`**kwargs` of {fn.q}, which has no project call site the engine "
            f"resolves")}]
    found, unres = [], []
    for h, c, g, bound in sites:
        params, pvar, pkvar = _bind_call(c, fn, bound)
        where = f"{h.f.rel}:{c.lineno} ({h.q})"
        x = a = k = None
        if kw is not None and pkvar is not None:
            x, a, k = pkvar.get("target"), pkvar.get("args"), pkvar.get("kwargs")
        if x is None and var is not None and pvar is not None and idx is not None and idx < len(pvar):
            x = pvar[idx]
            a = pvar[idx + 2] if idx + 2 < len(pvar) else a
            k = pvar[idx + 3] if idx + 3 < len(pvar) else k
        if x is None:
            unres.append({"expr": s["call"].func, "chain": [where], "why": (
                f"the call at {where} passes no `target` the engine reads through the `*args`/`**kwargs` of "
                f"{fn.q}")})
            continue
        f2, u2 = w.forward(h, x, w._args_spec(h, a), w._kws_spec(h, k), 1, (where,))
        loop = id(c) in h.loop_calls
        found += [{"tg": tg, "how": f"the target `{_text(x)}` passed through the `*args`/`**kwargs` of {fn.q}"
                   + (" via " + " <- ".join(ch) if ch else ""), "several": sev or loop or len(sites) > 1,
                   "scope": scope, "callers": _callers(ch)} for tg, ch, sev, scope in f2]
        unres += [dict(u, expr=x) for u in u2]
    return found, unres


def _callers(chain) -> tuple:
    """The functions of a forwarding chain ("file:line (function)" entries), nearest caller first."""
    return tuple(m.group(1) for m in (re.search(r"\(([^()]*)\)$", x) for x in chain) if m)


# ----------------------------------------------------------------------------- the pass

def _answered_targets(e, w, s) -> None:
    """The person's answer to "which function does the process started at ... run?" (``process_target:<starting
    function>#<target expr>``, else ``process_target:<starting function>``): a project function becomes the start's
    child (a variant, ``how`` naming the answer); any other name removes the question and leaves no child context
    (``not_shared`` says why)."""
    from ..deploy.answers import answered_by
    fn = s["fn"]
    keep = []
    for u in s["unres"]:
        ans = w.answers.get(f"process_target:{fn.q}#{_text(u['expr'])}") or w.answers.get(f"process_target:{fn.q}")
        if ans is None:
            keep.append(u)
            continue
        q = str(ans.get("answer", ""))
        g = e.fns.get(q)
        if g is not None:
            s["variants"].append({"tg": [(g, [])], "how": f"target {q}, {answered_by(ans)} (process_target:{fn.q})",
                                  "several": False, "scope": fn, "callers": ()})
        else:
            s.setdefault("answered_no_child", []).append(
                {"start": f"{fn.f.rel}:{s['call'].lineno}", "object": _text(u["expr"]),
                 "why": f"the target is {q}, {answered_by(ans)}: no project function, so no child context"})
    s["unres"] = keep


def process_sharing(an, ctxs: list) -> dict:
    """Run the process pass over the analysis ``an`` (contexts final). Fills ``_Fn.process_shared_accs`` (``_Acc.sharing`` = ("parent" |
    "child", process context ids)) and returns ``{"contexts": [Context], "items": {item: info}, "not_shared": [...],
    "questions": [...], "fork_while_threads": [...], "starts": {...}}``."""
    e = an.e
    w = getattr(an, "_process_sharing_world", None) or _World(an)
    for fn in e.fns.values():
        fn.process_shared_accs = []
    out = {"contexts": [], "items": {}, "not_shared": [], "method_questions": [], "fork_while_threads": [],
           "starts": []}
    if not w.starts and not w.forks:
        _unresolved_out(w, out)
        return out
    child_cbs = list(getattr(an, "at_fork_child", []))
    pctx: dict[str, Context] = {}
    extra: dict[str, dict] = {}                 # context id -> {"several", "methods", "fork_fn", "fork_lines"}
    accs: list[tuple] = []                      # (function q, _Acc, role, ctx id)
    items = out["items"]
    thread_fns = _thread_fns(an, ctxs)

    def item(s, kind, cid, how, inherited=False, question=""):
        d = items.setdefault(s, {"kind": kind, "contexts": set(), "how": set(), "inherited": inherited,
                                 "question": ""})
        d["contexts"].add(cid)
        d["how"].add(how)
        if question:
            d["question"] = question
        if not inherited:
            d["inherited"] = False

    def frontier(gf, gpt, reach, role, cid, items_, procs, first_lines=None):
        """Accesses of ``gf`` and the project functions it hands a shared object to (two levels)."""
        todo, done = [(gf, gpt, 0, first_lines)], set()
        while todo:
            h, hpt, d, lines = todo.pop()
            if (h.q, role, cid) in done:
                continue
            done.add((h.q, role, cid))
            for a in _accesses(hpt, items_, procs, lines):
                accs.append((h.q, a, role, cid))
            if d >= 2:
                continue
            for n in _own(h.node):
                if not isinstance(n, ast.Call) or (lines is not None and n.lineno not in lines):
                    continue
                res = e.resolve_call(n, h)
                if res.status != "proj":
                    continue
                for q2 in res.targets:
                    h2 = e.fns.get(q2)
                    if h2 is None or h2 is h:
                        continue
                    pos2 = list(h2.positional)
                    if res.bound and isinstance(n.func, ast.Attribute) and pos2 and h2.kind in ("method", "classmethod"):
                        pos2 = pos2[1:]
                    s2: dict[str, set[str]] = {}
                    for i, a in enumerate(n.args):
                        if isinstance(a, ast.Starred) or i >= len(pos2):
                            break
                        v = hpt.val(a)
                        if v & reach:
                            s2.setdefault(pos2[i], set()).update(v)
                    for kw in n.keywords:
                        if kw.arg in h2.params:
                            v = hpt.val(kw.value)
                            if v & reach:
                                s2.setdefault(kw.arg, set()).update(v)
                    if s2:
                        p2 = _PPT(e, h2, w.sites, s2, world=w)
                        p2.run()
                        todo.append((h2, p2, d + 1, None))

    # -- multiprocessing.Process starts
    by_target: dict[tuple, list] = {}
    for s in w.starts:
        s["variants"], s["unres"] = _variants(e, w, s)
        if w.answers and s["unres"]:
            _answered_targets(e, w, s)
        for v in s["variants"]:
            key = tuple(sorted({gf.q for gf, _ in v["tg"]}))
            if key:
                by_target.setdefault(key, []).append((s, v))
    for s in w.starts:                            # attributes that hold the process objects
        s["holders"] = _holders(e, w, s) if s["variants"] and w.flow is not None else []
        s["holders"] += _holder_aliases(e, s["holders"])
        for cls, attr, _ in s["holders"]:
            hs = w.sites.new(f"~holder:{cls}.{attr}", "container")
            w.holders[(cls, attr)] = hs
            w.sites.add_elems(hs, {s["site"]})
    w.holder_sites = set(w.holders.values())
    # following targets changed something here (several children per start, a class's run, holders): dedupe repeated facts
    w.r80_used = bool(w.holders) or any(v["how"] for s in w.starts for v in s["variants"])
    for key, svs in sorted(by_target.items()):
        cid = "process:" + ",".join(key)
        ss = [s for s, _ in svs]
        methods = set().union(*(s["methods"] for s in ss))
        may_fork = bool(methods & {"fork", "default", "?"})
        entries = list(key) + ([q for q in child_cbs if q in e.fns] if may_fork else [])
        ev = [x for x in dict.fromkeys(f"{s['fn'].f.rel}:{s['call'].lineno} ({_text(s['call'].func)}(target=...) in "
                                       f"{s['fn'].q})" for s in ss)]
        several = len(svs) > 1 or any(s["several"] or v["several"] for s, v in svs)
        vias = [v["how"] for _, v in svs if v["how"]]
        note = (f"a child process: start method {', '.join(sorted(methods))} "
                f"({'; '.join(sorted({s['method_how'] for s in ss}))})" + ("; started several times" if several else "")
                + (f"; at-fork after_in_child callbacks run here: {', '.join(child_cbs)}" if may_fork and child_cbs
                   else "") + (f"; followed: {'; '.join(dict.fromkeys(vias))}" if vias else ""))
        pctx[cid] = Context(cid, "process", "processes", entries, ev, note)
        extra[cid] = {"several": several, "methods": methods}
    for s in w.starts:
        fn, site = s["fn"], s["site"]
        methods = s["methods"]
        answered = (w.answers.get(f"start_method:{fn.q}") or {}).get("answer") in (
            "fork", "spawn", "forkserver", "unknown")
        certain = answered or (len(methods) == 1 and not methods & {"default", "?"})
        may_fork = bool(methods & {"fork", "default", "?"})
        where = f"{fn.f.rel}:{s['call'].lineno}"
        all_t = sorted({gf.q for v in s["variants"] for gf, _ in v["tg"]})
        rec = {"start": where, "function": fn.q, "object": site, "targets": all_t,
               "methods": sorted(methods), "how": s["method_how"], "several": s["several"],
               "start_calls": [c.lineno for c in s["start_calls"]]}
        vias = [{"targets": sorted({gf.q for gf, _ in v["tg"]}), "how": v["how"]} for v in s["variants"]
                if v["how"]]
        if vias:
            rec["via"] = vias                     # targets found through callers, a class's run, __init__
        out["starts"].append(rec)
        qtext = ""
        if not certain:
            # short enough for one form; how the engine read it stays in the start's ``how``
            qtext = (f"Which multiprocessing start method does `{fn.q}` run under at {where}? The code does not set "
                     "one on every path.")
            out["method_questions"].append({"text": qtext, "start": where, "states": [f"{site}:lifecycle"],
                                            "function": fn.q})
        for u in s["unres"]:                      # no context guessed; a question instead
            rec = {"start": where, "function": fn.q, "what": "target", "object": _text(u["expr"]),
                   "why": u["why"], "chain": u["chain"]}
            w.unresolved.append(rec)
            out["method_questions"].append({
                "kind": "target", "start": where, "states": [f"{site}:lifecycle"], "function": fn.q,
                "object": _text(u["expr"]),
                "text": (f"Which function does the process started at {where} (in `{fn.q}`) run? Its target "
                         f"`{_text(u['expr'])}` was followed " + (f"through {', '.join(u['chain'])} " if u["chain"]
                                                                  else "") + f"and {u['why']}. Until it is known, "
                         f"no child context is assumed for this path.")})
        out["not_shared"].extend(s.get("answered_no_child", []))
        if not s["variants"]:
            if (s["target"] is not None or s.get("cls")) and not s["unres"] and not s.get("answered_no_child"):
                out["not_shared"].append({"start": where, "object": _text(s["target"]) if s["target"] is not None
                                          else s["cls"],
                                          "why": "the target is no project function the engine resolves: no child "
                                                 "context"})
            continue
        spt = w.pt(fn)
        lifecycle = f"{site}:lifecycle"
        for var in s["variants"]:
            key = tuple(sorted({gf.q for gf, _ in var["tg"]}))
            cid = "process:" + ",".join(key)
            item(lifecycle, "lifecycle", cid, f"the child process started at {where} (its exit)")
            for gf, binds in var["tg"]:
                seeds: dict[str, set[str]] = {}
                reach_seeds: set[str] = set()
                for p, a, sc in binds:
                    v = w.pt(sc).val(a)
                    seeds.setdefault(p.lstrip("*"), set()).update(v)
                    reach_seeds |= v
                    kinds = {w.sites.kind.get(x) for x in v}
                    if not v or not kinds & SHARE_KINDS:
                        lit = isinstance(a, (ast.List, ast.Dict, ast.Set, ast.Tuple, ast.Constant))
                        why = ("a plain object: the child gets a copy (pickled under spawn or forkserver, "
                               "copy-on-write under fork), never shared" if v or lit
                               else "an object of unknown kind: no shared-memory object the engine sees, so a copy")
                        out["not_shared"].append({"start": where, "object": _text(a), "parameter": p, "why": why})
                outer = w.pt(e.fns[gf.outer]) if gf.outer in e.fns else None
                gpt = _PPT(e, gf, w.sites, seeds, outer=outer, world=w)
                gpt.run()
                reach: set[str] = set()
                todo = list(reach_seeds)
                while todo:
                    x = todo.pop()
                    if x in reach:
                        continue
                    reach.add(x)
                    todo.extend(w.sites.elems.get(x, ()))
                passed = {x for x in reach if w.sites.kind.get(x) in SHARE_KINDS}
                for x in sorted(passed):
                    item(x, w.sites.kind[x], cid, f"passed to {gf.q} at {where} (shared under every start method)")
                # inherited: module globals and closure cells the child uses, shared-memory objects only, fork only
                inh = _inherited(e, w, an, gf, outer)
                for name, x, via in sorted(inh):
                    k = w.sites.kind.get(x)
                    if k not in SHARE_KINDS:
                        out["not_shared"].append({"start": where, "object": name, "why": f"{via}: a plain object, the "
                                                  f"child's own copy"})
                        continue
                    if not may_fork:
                        out["not_shared"].append({"start": where, "object": name, "why": (
                            f"{via} under {', '.join(sorted(methods))}: the child re-imports the module and builds its "
                            f"own (a different object)")})
                        continue
                    item(x, k, cid, f"{via}, inherited by the child under fork ({where})", inherited=True,
                         question=qtext if not certain else "")
                    passed.add(x)
                    reach.add(x)
                pair_items = {x for x in passed if w.sites.kind.get(x) in PAIR_KINDS}
                # the child side: the target, what it hands a shared object to, and the exit
                if pair_items:
                    frontier(gf, gpt, reach, "child", cid, pair_items, set())
                    for x in pair_items:
                        if items[x]["inherited"]:
                            for q in sorted(an.closure(pctx[cid])[0]):
                                if q != gf.q:
                                    for a in _accesses(w.pt(e.fns[q]), {x}, set()):
                                        accs.append((q, a, "child", cid))
                for a in _exit_accs(e, gf, lifecycle):
                    accs.append((gf.q, a, "child", cid))
                # the parent side: the starter between the start and the join; functions nested in it; and what it hands
                # a shared object to after the start
                procs = {site}
                order = _Order(an, fn, spt, s["call"], {site}, {_text(t) for x in _own(fn.node)
                                                                if isinstance(x, ast.Assign) and x.value is s["call"]
                                                                for t in x.targets}, None)
                for a in _accesses(spt, pair_items, procs):
                    if order.concurrent(a):
                        accs.append((fn.q, a, "parent", cid))
                for q in sorted(e.fns):
                    h = e.fns[q]
                    if h is not fn and h is not gf and _under(e, h, fn.q):
                        for a in _accesses(w.pt(h), pair_items, procs):
                            accs.append((q, a, "parent", cid))
                if pair_items:
                    for n in _own(fn.node):
                        if not isinstance(n, ast.Call):
                            continue
                        probe = _Acc("", "read", n.lineno, _span(n), CALL_OPS, EMPTY, "")
                        if not order.concurrent(probe):
                            continue
                        res = e.resolve_call(n, fn)
                        if res.status != "proj":
                            continue
                        for q2 in res.targets:
                            h2 = e.fns.get(q2)
                            if h2 is None or h2 is gf or h2.outer == fn.q:
                                continue
                            pos2 = list(h2.positional)
                            if res.bound and isinstance(n.func, ast.Attribute) and pos2 and h2.kind in ("method",
                                                                                                        "classmethod"):
                                pos2 = pos2[1:]
                            s2 = {}
                            for i, a in enumerate(n.args):
                                if isinstance(a, ast.Starred) or i >= len(pos2):
                                    break
                                v = spt.val(a) & pair_items
                                if v:
                                    s2.setdefault(pos2[i], set()).update(v)
                            if s2:
                                p2 = _PPT(e, h2, w.sites, s2, world=w)
                                p2.run()
                                frontier(h2, p2, reach, "parent", cid, pair_items, set())
            # the parent's lifecycle reads where an attribute holds the process object (unordered)
            for cls, attr, via in s["holders"]:
                if via is not None and var["callers"] and var["callers"][0] != via:
                    continue                      # stored by a caller this child is not started through
                for q, a in _holder_accs(e, w, cls, {site}):
                    if q != fn.q:
                        accs.append((q, a, "parent", cid))
            # fork while other threads live
            if may_fork and s["start_calls"]:
                live = _threads_live(an, fn, min(c.lineno for c in s["start_calls"]), thread_fns)
                if live:
                    out["fork_while_threads"].append({"fork": f"{fn.f.rel}:{min(c.lineno for c in s['start_calls'])}",
                                                      "function": fn.q, "how": "Process.start() (may fork)",
                                                      "threads": live, "states": [lifecycle], "context": cid})

    # -- os.fork() sites
    for fk in w.forks:
        fn, c = fk["fn"], fk["call"]
        cid = f"fork:{fn.q}:{c.lineno}"
        where = f"{fn.f.rel}:{c.lineno}"
        child = fk["child"]
        cont = []
        if fk["returns"]:
            for q in sorted(e.fns):
                for targets, line, held, status, text, span in e.fns[q].calls:
                    if fn.q in targets and status == "proj" and span is not None:
                        cont.append((q, line))
        entries = sorted({g for targets, line, held, status, text, span in fn.calls if line in child and
                          status == "proj" for g in targets if g in e.fns} | {q for q in child_cbs if q in e.fns})
        note = (f"an os.fork() child: {fk['how']}" + (
            f"; it may return and continue in the callers of {fn.q}: " + ", ".join(f"{q}:{ln}" for q, ln in cont)
            if cont else "; it may return to callers outside the project" if fk["returns"] else "")
            + (f"; at-fork after_in_child callbacks run here: {', '.join(child_cbs)}" if child_cbs else ""))
        pctx[cid] = Context(cid, "process", "processes", entries, [f"{where} (os.fork() in {fn.q})"], note)
        extra[cid] = {"several": False, "methods": {"fork"}, "fork_fn": fn.q, "fork_lines": child,
                      "cont": cont}
        out["starts"].append({"start": where, "function": fn.q, "object": fk["site"], "targets": entries,
                              "methods": ["fork"], "how": "os.fork()", "several": False, "start_calls": [c.lineno],
                              "child": fk["how"]})
        lifecycle = f"{fk['site']}:lifecycle"
        item(lifecycle, "lifecycle", cid, f"the child forked at {where} (its exit)")
        for a in _exit_accs(e, fn, lifecycle, fk["exit_lines"]):
            accs.append((fn.q, a, "child", cid))
        pt = w.pt(fn)
        # inherited shared-memory objects: locals built before the fork, and module globals
        local = {x for x in w.sites.kind if x.startswith(fn.q + ".") and w.sites.kind[x] in PAIR_KINDS
                 and _site_line(x) < c.lineno}
        glob = {x for x in w.globals.get(fn.f.dotted, {}).values() if w.sites.kind.get(x) in PAIR_KINDS}
        shared = local | glob
        for x in sorted(shared):
            item(x, w.sites.kind[x], cid, f"inherited by the child forked at {where}", inherited=True)
        parent_lines = set(range(c.lineno, (fn.node.end_lineno or c.lineno) + 1)) - (
            _lines(fk["branch"]) if fk["branch"] is not None else set())
        stops = [n for n in _own(fn.node) if isinstance(n, ast.Call) and e.ext_name(n.func, fn) in _WAITPID
                 and n.args and fk["pid"] and isinstance(n.args[0], ast.Name) and n.args[0].id == fk["pid"]
                 and len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and n.args[1].value == 0]
        reach = _reach_lines(an, fn, [c], stops)
        if shared:
            for a in _accesses(pt, shared, set(), parent_lines):
                if _concurrent(an, fn, reach, a, c.lineno):
                    accs.append((fn.q, a, "parent", cid))
            frontier(fn, pt, shared, "child", cid, shared, set(), child)
        # the parent's waits on this child
        for q in sorted(e.fns):
            h = e.fns[q]
            for n in _own(h.node):
                if not isinstance(n, ast.Call):
                    continue
                en = e.ext_name(n.func, h)
                # a wait for any child reaps the children of the process that runs it: those forked by the same
                # class (a method of it), or by the same module's functions
                mine = (h.cls == fn.cls) if fn.cls else (h.cls is None and h.f is fn.f)
                hit = en in _WAITS_ANY and mine
                if en in _WAITPID and n.args:
                    a0 = n.args[0]
                    if isinstance(a0, ast.Constant) and isinstance(a0.value, int) and a0.value <= 0:
                        hit = mine
                    elif isinstance(a0, ast.UnaryOp) and isinstance(a0.op, ast.USub):
                        hit = mine
                    elif h is fn and fk["pid"] and isinstance(a0, ast.Name) and a0.id == fk["pid"]:
                        hit = n.lineno in parent_lines and n not in stops
                    elif isinstance(a0, ast.Attribute) and _text(a0) in fk["stores"] and (
                            h.cls == fn.cls or h is fn):
                        hit = True
                if hit and not (h is fn and n.lineno in child):
                    if h is fn and not _concurrent(an, fn, reach, _Acc("", "read", n.lineno, _span(n), CALL_OPS, EMPTY,
                                                                        ""), c.lineno):
                        continue
                    for rw in ("read", "write"):
                        accs.append((q, _Acc(lifecycle, rw, n.lineno, _span(n), CALL_OPS,
                                             h.line_locks.get(n.lineno, EMPTY), en.rsplit(".", 1)[-1]), "parent", cid))
        live = _threads_live(an, fn, c.lineno, thread_fns)
        if live:
            out["fork_while_threads"].append({"fork": where, "function": fn.q, "how": "os.fork()", "threads": live,
                                              "states": [lifecycle], "context": cid})
    # store: one _Acc per (function, state, rw, span, via, role), with the process contexts it belongs to
    merged: dict[tuple, _Acc] = {}
    for q, a, role, cid in accs:
        k = (q, a.state, a.rw, a.span, a.via, role)
        if k in merged:
            merged[k].sharing = (role, merged[k].sharing[1] | {cid})
        else:
            a.sharing = (role, frozenset([cid]))
            merged[k] = a
            e.fns[q].process_shared_accs.append(a)
    out["contexts"] = [pctx[k] for k in sorted(pctx)]
    out["extra"] = extra
    _unresolved_out(w, out)
    for v in items.values():
        v["contexts"], v["how"] = sorted(v["contexts"]), sorted(v["how"])
    return out


def _unresolved_out(w, out: dict) -> None:
    """What the engine could not follow, in ``out["unresolved"]`` and, so that the facts carry it, in
    ``not_shared`` (no child context for that path), marked ``unresolved``. Entries repeated by several children of
    one start are kept once."""
    if not getattr(w, "r80_used", False):
        out["unresolved"] = list(w.unresolved)
        for u in w.unresolved:
            out["not_shared"].append(_unres_entry(u))
        return
    for k in ("not_shared", "fork_while_threads", "method_questions"):
        seen, keep = set(), []
        for x in out.get(k, []):
            key = repr(sorted(x.items()))
            if key not in seen:
                seen.add(key)
                keep.append(x)
        out[k] = keep
    seen, keep = set(), []
    for x in w.unresolved:
        key = repr(sorted(x.items()))
        if key not in seen:
            seen.add(key)
            keep.append(x)
    w.unresolved[:] = keep
    out["unresolved"] = list(w.unresolved)
    for u in w.unresolved:
        out["not_shared"].append(_unres_entry(u))


def _unres_entry(u: dict) -> dict:
    return {"start": u["start"], "object": u["object"], "unresolved": u["what"],
            "why": f"unresolved {u['what']}: {u['why']}"
            + (f" (followed through {', '.join(u['chain'])})" if u.get("chain") else "") + ": no child context"}


def _site_line(sid: str) -> int:
    m = re.search(r"@(\d+)>?(\[\d\])?$", sid)
    return int(m.group(1)) if m else 0


def _under(e, h, q) -> bool:
    """Whether ``h`` is nested in the function ``q`` names, at any depth (strict: ``h`` itself never counts)."""
    g = e.fns.get(h.outer) if h.outer else None
    while g is not None:
        if g.q == q:
            return True
        g = e.fns.get(g.outer) if g.outer else None
    return False


def _inherited(e, w, an, gf, outer) -> set[tuple]:
    """(name, site, how) of the module globals and closure cells the target ``gf`` (and its callees, two levels) uses
    that hold a process-level object or a module-level mutable object."""
    out = set()
    seen = set()
    todo = [(gf, 0)]
    while todo:
        h, d = todo.pop()
        if h.q in seen:
            continue
        seen.add(h.q)
        g = w.globals.get(h.f.dotted, {})
        fstate = e.files[h.f.rel].state if h.f.rel in e.files else set()
        for n in _own(h.node):
            if isinstance(n, ast.Name) and n.id not in h.locals and e.binder(h, n.id) is None:
                if n.id in g:
                    out.add((f"{h.f.dotted}.{n.id}", g[n.id], f"module global {h.f.dotted}.{n.id}"))
                elif n.id in fstate:
                    out.add((f"{h.f.dotted}.{n.id}", "", f"module global {h.f.dotted}.{n.id}"))
            if d < 2 and isinstance(n, ast.Call):
                res = e.resolve_call(n, h)
                if res.status == "proj":
                    for q2 in res.targets:
                        if q2 in e.fns and e.fns[q2].f is h.f:
                            todo.append((e.fns[q2], d + 1))
    if outer is not None:
        loaded = {n.id for n in _own(gf.node) if isinstance(n, ast.Name)}
        for x in sorted(loaded):
            b = e.binder(gf, x)
            if b is not None and b is not gf:
                for s in w.pt(b).name(x):
                    out.add((f"{b.q}.{x}", s, f"closure cell {x} of {gf.q}"))
    return out


def _thread_fns(an, ctxs) -> dict[str, list[str]]:
    """function -> the thread contexts that reach it."""
    out: dict[str, list[str]] = {}
    for c in ctxs:
        if c.kind != "thread" or c.origin == "script":
            continue
        for q in an.closures.get(c.id, ({}, {}))[0]:
            out.setdefault(q, []).append(c.id)
    return out


def _threads_live(an, fn, line: int, thread_fns: dict) -> list[str]:
    """Threads that may be live at a fork in ``fn`` at ``line``: one ``fn`` started before it, or a thread context
    that reaches ``fn`` (the main thread is then live too)."""
    live = []
    for kind, model, targets, c, via, note in fn.starts:
        if kind == "thread" and c.lineno < line:
            live.append(f"{fn.f.rel}:{c.lineno} ({via} started before the fork)")
    for cid in thread_fns.get(fn.q, []):
        live.append(f"{cid} reaches {fn.q}")
    return sorted(set(live))

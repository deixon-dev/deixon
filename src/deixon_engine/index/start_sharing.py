"""Objects shared with a started thread or pool task, by reachability, ordered by start and join.

The concurrency facts (``index/concurrency.py``) name state by attribute and module global. An object a function
builds in a local and hands to a thread it starts (a CLI's pipe ``Connection``s in a fresh list literal given
to the log-watcher thread, closed by ``main`` before it joins the thread) is no state item there. This pass adds those
objects, read statically like the rest (``ast`` and the bytecode already compiled; nothing is imported or run):

- **What is shared.** For every thread start (``threading.Thread`` / ``Timer``, ``_thread.start_new_thread``,
  ``asyncio.to_thread``, ``x.submit``, ``x.map``, ``loop.run_in_executor``) in a project function (the *starter*):
  the objects reachable from the start's arguments -- ``args``, ``kwargs`` and the elements of list, tuple, set and
  dict literals, starred unpacks included; the closure cells of a target nested in the starter (``nonlocal`` too);
  ``functools.partial`` arguments and lambda captures (``lambda: f(buf)``). A bound-method target's receiver is the
  callee's ``self``: a project object's attributes are state items already (the attribute rules), so nothing is added
  for it. Each object keeps its own allocation site, named ``<starter>.<local>@<line>`` (``<starter>.<<call>@<line>>``
  when no local names it): the item is the element, not the container that carried it. A starter's parameter handed
  over is the item ``<starter>.<parameter>@param``; a closure cell is ``<starter>.<name>``.
- **Elements through library calls.** ``multiprocessing.connection.wait(L)``, ``select.select(r, w, x)``,
  ``selectors``' ``select()`` (the keys' ``fileobj`` and ``fd`` are the registered objects), ``select.poll().poll()``
  and ``queue.get()`` return elements that were passed in (registered, put); ``list``/``sorted``/``tuple``/
  ``itertools.chain``, comprehensions over a container and ``a + b`` keep them.
- **The I/O access table.** On a ``Connection``, socket or file object (``multiprocessing.Pipe``, ``socket.*``,
  ``open``, ``os.fdopen`` ...; an ``os.pipe`` fd through ``os.read``/``os.write``/``os.close``): ``close``, ``detach``
  and ``shutdown`` write its state; every other method (``recv*``, ``poll``, ``send*``, ``fileno``, ``read``,
  ``write``), the ``closed`` attribute, ``wait``/``select`` membership and ``selector.register`` read it (they raise,
  or misbehave, once it is closed). Containers: the mutating methods, item stores and deletes write; other methods,
  subscripts, iteration and ``len`` read. A parameter of unknown class: mutating methods and attribute or item stores
  write. A closure cell: rebinding it writes, loading it reads.
- **Ordering.** The starter's uses count only between the start (``t.start()``; the start call itself for a pool task)
  and the matching join on every path: from the start, along the function's control flow (loops and exception edges
  included), not through a ``t.join()`` with no timeout (``join(timeout)`` does not guarantee the thread ended), a
  ``f.result()`` with no timeout, ``concurrent.futures.wait(fs)`` with no timeout, ``pool.shutdown()`` with ``wait``
  not false, or the end of the ``with`` block of the executor; a join inside a ``for`` over the started threads (or
  futures) closes the whole loop. A start under ``await`` is joined at once. Uses before the start are construction.
- **Not shared.** Internally synchronized objects (``queue.Queue`` kinds and ``multiprocessing`` queues, ``Event``,
  ``Condition``, locks, ``Semaphore``, ``Barrier``, ``Value``/``Array``) are never items (their elements are
  followed); a project object is the attribute rules'; a read-only argument has no write on either side, and a
  parameter only rebound (``pipes = [...]``) is no access of the object. Two uses by the starter never pair (each run
  of the starter builds its own objects), nor does a starter's use with a context it is ordered against.
- **Pairs** go through the thread rules: no lock in common, a write on one side, the per-function windows and the
  windows across calls. The only relabel is toward "n/a": an I/O object's window verdict never reads "unreachable"
  (the GIL does not protect a file descriptor), it is "unknown" with a note. Nothing here removes or
  refutes another candidate: the items are new, their accesses are kept apart from the attribute accesses
  (``_Fn.start_shared_accs``, never in ``ConcurrencyFacts.functions[...]["accesses"]``, which confirm, repro and the census
  read), and they are listed in ``functions[...]["start_shared"]``.

Not built (said so): sibling threads of one start site and two tasks of one pool (one context; an allocation site
cannot tell one object handed to every task from a fresh one per task), uses in functions the starter calls after the
start, a library bound-method target's receiver (its accesses run in library code), ``as_completed`` loops.
"""

from __future__ import annotations

import ast

from .concurrency import EMPTY, _Acc, _last_name, _own_nodes, _span, _text

CALL_OPS = ("CALL", "CALL_KW", "CALL_FUNCTION_EX")
_ATTR_OPS = ("LOAD_ATTR",)
_SUB_LOAD = ("BINARY_SUBSCR", "BINARY_OP", "BINARY_SLICE")
_SUB_STORE = ("STORE_SUBSCR", "STORE_SLICE")
_ITER_OPS = ("GET_ITER", "FOR_ITER", "LOAD_FAST", "LOAD_FAST_BORROW", "LOAD_FAST_CHECK", "LOAD_DEREF", "LOAD_NAME")
_NAME_LOAD = ("LOAD_DEREF", "LOAD_FAST", "LOAD_FAST_BORROW", "LOAD_FAST_CHECK", "LOAD_FAST_LOAD_FAST",
              "LOAD_FAST_BORROW_LOAD_FAST_BORROW", "LOAD_CLOSURE", "LOAD_NAME", "LOAD_GLOBAL")
_NAME_STORE = ("STORE_DEREF", "STORE_FAST", "STORE_FAST_STORE_FAST", "STORE_FAST_LOAD_FAST", "STORE_NAME")

# allocation: library call -> (kind, arity); arity 2: a pair unpacked per position (``r, w = Pipe()``)
_ALLOC = {
    "multiprocessing.Pipe": ("io", 2), "multiprocessing.connection.Pipe": ("io", 2),
    "socket.socketpair": ("io", 2), "os.pipe": ("fd", 2), "os.openpty": ("fd", 2),
    "socket.socket": ("io", 1), "socket.create_connection": ("io", 1), "socket.create_server": ("io", 1),
    "socket.fromfd": ("io", 1), "open": ("io", 1), "builtins.open": ("io", 1), "io.open": ("io", 1),
    "io.FileIO": ("io", 1), "os.fdopen": ("io", 1), "os.open": ("fd", 1), "os.dup": ("fd", 1),
    "multiprocessing.connection.Client": ("io", 1), "multiprocessing.connection.Listener": ("io", 1),
    "ssl.wrap_socket": ("io", 1),
    "list": ("container", 1), "dict": ("container", 1), "set": ("container", 1), "bytearray": ("container", 1),
    "collections.deque": ("container", 1), "collections.defaultdict": ("container", 1),
    "collections.OrderedDict": ("container", 1), "collections.Counter": ("container", 1),
    "threading.Thread": ("thread", 1), "threading.Timer": ("thread", 1),
    "concurrent.futures.ThreadPoolExecutor": ("executor", 1), "concurrent.futures.ProcessPoolExecutor": ("executor", 1),
    "concurrent.futures.thread.ThreadPoolExecutor": ("executor", 1),
}
for _n in ("DefaultSelector", "SelectSelector", "PollSelector", "EpollSelector", "KqueueSelector", "DevpollSelector"):
    _ALLOC[f"selectors.{_n}"] = ("selector", 1)
for _n in ("poll", "epoll", "kqueue", "devpoll"):
    _ALLOC[f"select.{_n}"] = ("poller", 1)
for _n in ("Queue", "SimpleQueue", "LifoQueue", "PriorityQueue"):
    _ALLOC[f"queue.{_n}"] = ("queue", 1)
for _n in ("Queue", "SimpleQueue", "JoinableQueue"):
    _ALLOC[f"multiprocessing.{_n}"] = ("queue", 1)
    _ALLOC[f"multiprocessing.queues.{_n}"] = ("queue", 1)
_ALLOC["asyncio.Queue"] = ("queue", 1)
for _m in ("threading", "multiprocessing"):
    for _n in ("Event", "Condition", "Lock", "RLock", "Semaphore", "BoundedSemaphore", "Barrier", "Value", "Array",
               "RawValue", "RawArray"):
        _ALLOC[f"{_m}.{_n}"] = ("sync", 1)
_ALLOC["threading.local"] = ("sync", 1)

ITEM_KINDS = {"io", "fd", "container", "generic", "cell"}
IO_KINDS = {"io", "fd"}
_IO_WRITES = {"close", "detach", "shutdown"}
_CONTAINER_WRITES = {"append", "extend", "insert", "add", "update", "setdefault", "pop", "popitem", "remove",
                     "discard", "clear", "appendleft", "popleft", "extendleft", "rotate", "sort", "reverse",
                     "difference_update", "intersection_update", "symmetric_difference_update", "put",
                     "put_nowait", "get_nowait"}
# module functions on an fd or I/O object (argument 0): rw
_FD_FUNCS = {"os.close": "write", "os.read": "read", "os.write": "read", "os.fstat": "read", "os.dup": "read",
             "os.set_blocking": "read", "os.get_blocking": "read", "os.fsync": "read", "os.lseek": "read"}
_WAITS = {"multiprocessing.connection.wait", "select.select"}     # membership: every element of each list argument
_VIEWS = {"list", "sorted", "tuple", "reversed", "iter", "set", "frozenset", "itertools.chain", "enumerate",
          "itertools.islice", "copy.copy", "next"}
_GETTERS = {"get", "get_nowait", "pop", "popleft", "popitem"}
_ADDERS = {"append": 0, "appendleft": 0, "add": 0, "put": 0, "put_nowait": 0, "insert": 1, "setdefault": 1,
           "register": 0}


class _Sites:
    """Every allocation site the pass sees: kind, item name, and the element sites stored into it."""

    def __init__(self):
        self.kind: dict[str, str] = {}
        self.elems: dict[str, set[str]] = {}
        self.node_site: dict[tuple, str] = {}

    def new(self, sid: str, kind: str) -> str:
        if sid not in self.kind:
            self.kind[sid] = kind
            self.elems[sid] = set()
        return sid

    def add_elems(self, s: str, vals: set[str]) -> bool:
        cur = self.elems.setdefault(s, set())
        if vals - cur:
            cur |= vals
            return True
        return False


class _PT:
    """Flow-insensitive points-to of one function's locals over allocation sites (enough for ``a = X(); l.append(a);
    for x in l: ...``). ``outer``: the starter's analysis when this function is nested in it (closure names)."""

    def __init__(self, eng, fn, sites: _Sites, seeds: dict[str, set[str]], outer: "_PT | None" = None):
        self.e, self.fn, self.s, self.outer = eng, fn, sites, outer
        self.pts: dict[str, set[str]] = {k: set(v) for k, v in seeds.items()}
        self.nonlocals = {n for x in _own_nodes(fn.node) if isinstance(x, ast.Nonlocal) for n in x.names}
        self.changed = False

    # -- names
    def _own(self, name: str) -> bool:
        return name in self.fn.locals and name not in self.nonlocals and name not in self.fn.imports

    def name(self, n: str) -> set[str]:
        if self._own(n) or self.outer is None:
            return self.pts.get(n, set())
        return self.outer.name(n)

    def _bind(self, n: str, vals: set[str]) -> None:
        if not vals:
            return
        if not self._own(n) and self.outer is not None and n in self.nonlocals:
            self.outer._bind(n, vals)
            return
        cur = self.pts.setdefault(n, set())
        if vals - cur:
            cur |= vals
            self.changed = True

    def _add(self, s: str, vals: set[str]) -> None:
        if self.s.add_elems(s, vals):
            self.changed = True

    # -- values
    def elements(self, e) -> set[str]:
        out = set()
        for s in self.val(e):
            out |= self.s.elems.get(s, set())
        return out

    def _site(self, node, label: str, kind: str, pos: int = 0) -> str:
        key = (id(node), pos)
        if key in self.s.node_site:
            return self.s.node_site[key]
        sid = self.s.new(label, kind)
        self.s.node_site[key] = sid
        return sid

    def _anon(self, node, kind: str) -> str:
        if kind in ITEM_KINDS:
            what = {ast.List: "list", ast.Dict: "dict", ast.Set: "set"}.get(type(node)) or _last_name(
                getattr(node, "func", None)) or "obj"
            return self._site(node, f"{self.fn.q}.<{what}@{node.lineno}>", kind)
        return self._site(node, f"~{kind}:{self.fn.q}:{node.lineno}:{node.col_offset}", kind)

    def alloc_kind(self, c: ast.Call) -> tuple[str, int] | None:
        en = self.e.ext_name(c.func, self.fn)
        if en in _ALLOC:
            return _ALLOC[en]
        if isinstance(c.func, ast.Attribute):
            recv = {self.s.kind.get(x) for x in self.val(c.func.value)}
            if recv & IO_KINDS and c.func.attr == "accept":
                return ("io", 2)
            if recv & IO_KINDS and c.func.attr in ("makefile", "dup"):
                return ("io", 1)
            if "executor" in recv and c.func.attr == "submit":
                return ("future", 1)
        return None

    def val(self, e, label: str | None = None) -> set[str]:
        """The sites an expression may evaluate to. ``label``: the local an allocation is bound to."""
        if e is None:
            return set()
        if isinstance(e, ast.Name):
            return set(self.name(e.id))
        if isinstance(e, (ast.List, ast.Set, ast.Tuple)):
            kind = "tuple" if isinstance(e, ast.Tuple) else "container"
            sid = self._site(e, f"{self.fn.q}.{label}@{e.lineno}", kind) if label and kind != "tuple" \
                else self._anon(e, kind)
            vals = set()
            for x in e.elts:
                vals |= self.elements(x.value) if isinstance(x, ast.Starred) else self.val(x)
            self._add(sid, vals)
            return {sid}
        if isinstance(e, ast.Dict):
            sid = self._site(e, f"{self.fn.q}.{label}@{e.lineno}", "container") if label else self._anon(e, "container")
            vals = set()
            for k, v in zip(e.keys, e.values):
                vals |= self.elements(v) if k is None else self.val(v)
            self._add(sid, vals)
            return {sid}
        if isinstance(e, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            sid = self._anon(e, "view")
            g = e.generators[0] if e.generators else None
            if g is not None and isinstance(g.target, ast.Name) and isinstance(e.elt, ast.Name) \
                    and e.elt.id == g.target.id:
                self._add(sid, self.elements(g.iter))
            return {sid}
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
            sid = self._anon(e, "view")
            self._add(sid, self.elements(e.left) | self.elements(e.right))
            return {sid}
        if isinstance(e, ast.IfExp):
            return self.val(e.body, label) | self.val(e.orelse, label)
        if isinstance(e, ast.BoolOp):
            out = set()
            for v in e.values:
                out |= self.val(v, label)
            return out
        if isinstance(e, ast.NamedExpr):
            v = self.val(e.value, e.target.id)
            self._bind(e.target.id, v)
            return v
        if isinstance(e, ast.Await):
            return self.val(e.value, label)
        if isinstance(e, ast.Subscript):
            return self.elements(e.value)
        if isinstance(e, ast.Attribute):
            out = set()
            if e.attr in ("fileobj", "fd", "data"):
                for s in self.val(e.value):
                    if self.s.kind.get(s) == "key":
                        out |= self.s.elems.get(s, set())
            return out
        if isinstance(e, ast.Call):
            return self._call(e, label)
        return set()

    def _call(self, c: ast.Call, label: str | None) -> set[str]:
        en = self.e.ext_name(c.func, self.fn)
        f = c.func
        ak = self.alloc_kind(c)
        if ak is not None and ak[1] == 1:
            kind = ak[0]
            if label and kind in ITEM_KINDS | {"thread", "future", "executor", "selector", "poller", "queue"}:
                return {self._site(c, f"{self.fn.q}.{label}@{c.lineno}", kind)}
            return {self._anon(c, kind)}
        if ak is not None:                       # a pair: unpacked per position by the assignment
            sid = self._anon(c, "tuple")
            parts = {self._site(c, f"{self.fn.q}.<{_last_name(f)}@{c.lineno}>[{i}]", ak[0] if i == 0 or ak[0] != "io"
                                or _last_name(f) != "accept" else "generic", i + 1) for i in range(2)}
            self._add(sid, parts)
            return {sid}
        if en == "multiprocessing.connection.wait":
            sid = self._anon(c, "view")
            if c.args:
                self._add(sid, self.elements(c.args[0]))
            return {sid}
        if en == "select.select":
            sid = self._anon(c, "view")
            for i, a in enumerate(c.args[:3]):
                v = self._site(c, f"~view:{self.fn.q}:{c.lineno}:{c.col_offset}:{i}", "view", i + 1)
                self._add(v, self.elements(a))
                self._add(sid, {v})
            return {sid}
        if en == "next" and c.args:
            return self.elements(c.args[0])
        if en in ("enumerate", "zip"):
            sid = self._anon(c, "view")
            pair = self._site(c, f"~pair:{self.fn.q}:{c.lineno}:{c.col_offset}", "view", 1)
            for a in c.args[:1] if en == "enumerate" else c.args:
                self._add(pair, self.elements(a))
            self._add(sid, {pair})
            return {sid}
        if en in _VIEWS or en.rsplit(".", 1)[-1] in ("chain",) and en.startswith("itertools"):
            sid = self._anon(c, "view")
            for a in c.args:
                self._add(sid, self.elements(a.value if isinstance(a, ast.Starred) else a))
            return {sid}
        if isinstance(f, ast.Attribute):
            recv = self.val(f.value)
            kinds = {self.s.kind.get(x) for x in recv}
            if f.attr in ("select", "poll") and kinds & {"selector", "poller"}:
                sid = self._anon(c, "view")
                for s in recv:
                    k = self.s.kind.get(s)
                    if k == "selector":
                        key = self.s.new(f"~key:{s}", "key")
                        self._add(key, self.s.elems.get(s, set()))
                        pair = self.s.new(f"~pair:{s}", "view")
                        self._add(pair, {key})
                        self._add(sid, {pair})
                    elif k == "poller":
                        pair = self.s.new(f"~pair:{s}", "view")
                        self._add(pair, self.s.elems.get(s, set()))
                        self._add(sid, {pair})
                return {sid}
            if f.attr in _GETTERS:
                out = set()
                for s in recv:
                    out |= self.s.elems.get(s, set())
                return out
            if f.attr in ("values", "keys", "copy"):
                sid = self._anon(c, "view")
                self._add(sid, {x for s in recv for x in self.s.elems.get(s, set())})
                return {sid}
            if f.attr == "items":
                sid = self._anon(c, "view")
                pair = self._site(c, f"~pair:{self.fn.q}:{c.lineno}:{c.col_offset}", "view", 1)
                self._add(pair, {x for s in recv for x in self.s.elems.get(s, set())})
                self._add(sid, {pair})
                return {sid}
        return set()

    # -- statements
    def _assign(self, t, v) -> None:
        if isinstance(t, ast.Name):
            self._bind(t.id, self.val(v, t.id))
        elif isinstance(t, (ast.Tuple, ast.List)):
            names = [x.value if isinstance(x, ast.Starred) else x for x in t.elts]
            if isinstance(v, (ast.Tuple, ast.List)) and len(v.elts) == len(t.elts) and \
                    not any(isinstance(x, ast.Starred) for x in list(t.elts) + list(v.elts)):
                for a, b in zip(names, v.elts):
                    self._assign(a, b)
                return
            if isinstance(v, ast.Call):
                ak = self.alloc_kind(v)
                if ak is not None and ak[1] == 2 and len(names) == 2:
                    for i, a in enumerate(names):
                        if isinstance(a, ast.Name):
                            kind = ak[0] if i == 0 or _last_name(v.func) != "accept" else "generic"
                            self._bind(a.id, {self._site(v, f"{self.fn.q}.{a.id}@{v.lineno}", kind, i + 1)})
                    return
            inner = self.elements(v)
            for a in names:
                if isinstance(a, ast.Name):
                    self._bind(a.id, inner)
                elif isinstance(a, (ast.Tuple, ast.List)):
                    deeper = {x for s in inner for x in self.s.elems.get(s, set())}
                    for b in a.elts:
                        if isinstance(b, ast.Name):
                            self._bind(b.id, deeper)
        elif isinstance(t, ast.Subscript):
            vals = self.val(v)
            for s in self.val(t.value):
                self._add(s, vals)
        elif isinstance(t, ast.Starred):
            self._assign(t.value, v)

    def _for(self, target, it) -> None:
        inner = self.elements(it)
        if isinstance(target, ast.Name):
            self._bind(target.id, inner)
        elif isinstance(target, (ast.Tuple, ast.List)):
            deeper = {x for s in inner for x in self.s.elems.get(s, set())}
            for b in target.elts:
                if isinstance(b, ast.Name):
                    self._bind(b.id, deeper)

    def run(self) -> None:
        nodes = list(_own_nodes(self.fn.node))
        for _ in range(6):
            self.changed = False
            for n in nodes:
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        self._assign(t, n.value)
                elif isinstance(n, ast.AnnAssign) and n.value is not None:
                    self._assign(n.target, n.value)
                elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name):
                    for s in self.name(n.target.id):
                        if self.s.kind.get(s) == "container":
                            self._add(s, self.elements(n.value))
                elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
                    self._for(n.target, n.iter)
                elif isinstance(n, (ast.With, ast.AsyncWith)):
                    for it in n.items:
                        if isinstance(it.optional_vars, ast.Name):
                            self._bind(it.optional_vars.id, self.val(it.context_expr, it.optional_vars.id))
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                    m = n.func.attr
                    if m in _ADDERS and len(n.args) > _ADDERS[m]:
                        vals = self.val(n.args[_ADDERS[m]])
                        for s in self.val(n.func.value):
                            self._add(s, vals)
                    elif m == "extend" and n.args:
                        vals = self.elements(n.args[0])
                        for s in self.val(n.func.value):
                            self._add(s, vals)
            if not self.changed:
                break

    # -- accesses
    def accesses(self, items: set[str], cells: set[str], cell_key) -> list[_Acc]:
        """The accesses of ``items`` (sites) and of the closure ``cells`` (names) in this function's own body."""
        fn, e, kind = self.fn, self.e, self.s.kind
        out: list[_Acc] = []
        funcs = {id(n.func) for n in _own_nodes(fn.node) if isinstance(n, ast.Call)}

        def add(state, rw, node, ops, via):
            out.append(_Acc(state, rw, node.lineno, _span(node), ops, fn.line_locks.get(node.lineno, EMPTY), via))

        def method_rw(k, m) -> str | None:
            if k in IO_KINDS:
                return "write" if m in _IO_WRITES else "read"
            if k == "container":
                return "write" if m in _CONTAINER_WRITES or m in ("__setitem__", "__delitem__") else "read"
            if k == "generic":
                return "write" if m in _CONTAINER_WRITES else "read"
            return None

        for n in _own_nodes(fn.node):
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Attribute):
                    for s in sorted(self.val(f.value) & items):
                        rw = method_rw(kind[s], f.attr)
                        if rw:
                            add(s, rw, n, CALL_OPS, f.attr)
                    if f.attr == "register" and n.args:     # a selector registering it calls its fileno()
                        rk = {kind.get(x) for x in self.val(f.value)}
                        if rk & {"selector", "poller"}:
                            for s in sorted(self.val(n.args[0]) & items):
                                if kind[s] in IO_KINDS:
                                    add(s, "read", n, CALL_OPS, "register")
                en = e.ext_name(f, fn)
                if en in _FD_FUNCS and n.args:
                    for s in sorted(self.val(n.args[0]) & items):
                        if kind[s] in IO_KINDS:
                            add(s, _FD_FUNCS[en], n, CALL_OPS, en.rsplit(".", 1)[-1])
                elif en in _WAITS:
                    for a in n.args[:3] if en == "select.select" else n.args[:1]:
                        for s in sorted(self.elements(a) & items):
                            if kind[s] in IO_KINDS:
                                add(s, "read", n, CALL_OPS, "wait")
                elif en == "len" and n.args:
                    for s in sorted(self.val(n.args[0]) & items):
                        if kind[s] in ("container", "generic"):
                            add(s, "read", n, CALL_OPS, "len")
            elif isinstance(n, ast.Attribute) and id(n) not in funcs:
                for s in sorted(self.val(n.value) & items):
                    k = kind[s]
                    if isinstance(n.ctx, ast.Load) and k in ("io", "generic"):
                        add(s, "read", n, _ATTR_OPS, "attribute")
                    elif isinstance(n.ctx, (ast.Store, ast.Del)) and k in ("io", "generic"):
                        add(s, "write", n, ("STORE_ATTR", "DELETE_ATTR"), "attribute")
            elif isinstance(n, ast.Subscript):
                for s in sorted(self.val(n.value) & items):
                    if kind[s] not in ("container", "generic"):
                        continue
                    if isinstance(n.ctx, ast.Load):
                        add(s, "read", n, _SUB_LOAD, "item")
                    else:
                        add(s, "write", n, _SUB_STORE + ("DELETE_SUBSCR",), "item")
            elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
                for s in sorted(self.val(n.iter) & items):
                    if kind[s] in ("container", "generic", "io"):
                        add(s, "read", n.iter, _ITER_OPS, "iter")
            elif isinstance(n, ast.Name) and n.id in cells:
                key = cell_key(n.id)
                if isinstance(n.ctx, ast.Load):
                    add(key, "read", n, _NAME_LOAD, "cell")
                else:
                    add(key, "write", n, _NAME_STORE, "cell")
        return out


# ----------------------------------------------------------------------------- starts

def _kw(c: ast.Call, name: str):
    return next((k.value for k in c.keywords if k.arg == name), None)


def _pos(c: ast.Call, i: int):
    return c.args[i] if i < len(c.args) and not any(isinstance(a, ast.Starred) for a in c.args[:i + 1]) else None


def _seq(e) -> list | None:
    """The elements of an ``args=`` tuple or list literal; None when it is not one."""
    if isinstance(e, (ast.Tuple, ast.List)):
        return list(e.elts)
    return None


def _start_shape(eng, fn, c: ast.Call):
    """(target expression, positional argument expressions, keyword name -> expression, map iterables) of a thread
    start, or None when the arguments cannot be read (``args=a``)."""
    en = eng.ext_name(c.func, fn)
    last = _last_name(c.func)
    attr = isinstance(c.func, ast.Attribute)
    if en in ("threading.Thread", "threading.Timer"):
        if en == "threading.Thread":
            t, a, k = _kw(c, "target") or _pos(c, 1), _kw(c, "args") or _pos(c, 2), _kw(c, "kwargs") or _pos(c, 3)
        else:
            t, a, k = _kw(c, "function") or _pos(c, 1), _kw(c, "args") or _pos(c, 2), _kw(c, "kwargs") or _pos(c, 3)
        args = [] if a is None else _seq(a)
        if args is None:
            return None
        kws = {}
        if isinstance(k, ast.Dict):
            kws = {kk.value: v for kk, v in zip(k.keys, k.values) if isinstance(kk, ast.Constant)
                   and isinstance(kk.value, str)}
        return t, args, kws, []
    if en.endswith("start_new_thread") or en == "_thread.start_new":
        args = _seq(_pos(c, 1)) if _pos(c, 1) is not None else []
        return (_pos(c, 0), args, {}, []) if args is not None else None
    if en == "asyncio.to_thread" or (attr and last == "submit"):
        return c.args[0] if c.args else None, list(c.args[1:]), {k.arg: k.value for k in c.keywords if k.arg}, []
    if attr and last == "map":
        return c.args[0] if c.args else None, [], {}, list(c.args[1:])
    if attr and last == "run_in_executor":
        return (c.args[1] if len(c.args) > 1 else None), list(c.args[2:]), {}, []
    return None


def _targets(eng, fn, t, args, kws):
    """[(project function, [(parameter, argument expression)], closure?)] for a start's target: a function, a bound
    or unbound method, ``functools.partial(f, *a, **k)``, a lambda whose body calls ``f(...)``."""
    if t is None:
        return []
    if isinstance(t, ast.Call) and _last_name(t.func) == "partial" and t.args:
        return _targets(eng, fn, t.args[0], list(t.args[1:]) + list(args),
                        {**{k.arg: k.value for k in t.keywords if k.arg}, **kws})
    if isinstance(t, ast.Lambda):
        if t.args.args or t.args.vararg or t.args.kwonlyargs or not isinstance(t.body, ast.Call):
            return []
        b = t.body
        return _targets(eng, fn, b.func, list(b.args), {k.arg: k.value for k in b.keywords if k.arg})
    out = []
    for g in eng.func_refs(t, fn):
        gf = eng.fns.get(g)
        if gf is None:
            continue
        pos = list(gf.positional)
        bound = isinstance(t, ast.Attribute) and eng.expr_ref(t, fn) is None and gf.kind in ("method", "classmethod")
        if bound and pos:
            pos = pos[1:]
        binds = []
        for i, a in enumerate(args):
            if isinstance(a, ast.Starred):
                break
            if i < len(pos):
                binds.append((pos[i], a))
            elif gf.node.args.vararg is not None:
                binds.append(("*" + gf.node.args.vararg.arg, a))
        for k, v in kws.items():
            if k in gf.params:
                binds.append((k, v))
        out.append((gf, binds))
    return out


def _in_await(fn, c) -> bool:
    for n in _own_nodes(fn.node):
        if isinstance(n, ast.Await) and n.value is c:
            return True
    return False


class _Order:
    """May-happen-in-parallel of the starter's own instructions with one start: reachable from the start along the
    control flow (back edges and exception edges included) without passing a matching join."""

    def __init__(self, an, fn, pt: _PT, c: ast.Call, thread_sites: set[str], texts: set[str], pool_recv):
        self.code = an.code(fn.q)
        self.fn, self.pt = fn, pt
        nodes = list(_own_nodes(fn.node))
        self.awaited = _in_await(fn, c)
        starts, joins, blocks = [], [], []
        limit = None
        if thread_sites or texts:
            for n in nodes:
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and (
                        pt.val(n.func.value) & thread_sites or _text(n.func.value) in texts):
                    if n.func.attr == "start":
                        starts.append(n)
                    elif n.func.attr in ("join", "result") and not n.args and _kw(n, "timeout") is None:
                        joins.append(n)
        if not starts:
            starts.append(c)                       # a pool task, or a thread started elsewhere: from here
        if pool_recv is not None:
            pr = pt.val(pool_recv)
            ptext = _text(pool_recv)
            for n in nodes:
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "shutdown" and \
                        (pt.val(n.func.value) & pr or _text(n.func.value) == ptext):
                    w = _kw(n, "wait") if _kw(n, "wait") is not None else (n.args[0] if n.args else None)
                    if not (isinstance(w, ast.Constant) and w.value in (False, 0) and w.value is not None):
                        joins.append(n)
                elif isinstance(n, (ast.With, ast.AsyncWith)):
                    for it in n.items:
                        if isinstance(it.optional_vars, ast.Name) and isinstance(pool_recv, ast.Name) and \
                                it.optional_vars.id == pool_recv.id and n.lineno <= c.lineno <= (n.end_lineno or n.lineno):
                            limit = (n.lineno, n.end_lineno or n.lineno)
        if thread_sites:
            for n in nodes:
                if isinstance(n, ast.Call) and eng_name(pt, n) == "concurrent.futures.wait" and n.args and \
                        _kw(n, "timeout") is None and len(n.args) < 2 and pt.elements(n.args[0]) & thread_sites:
                    joins.append(n)
        # a join inside a ``for`` over the started threads (futures) closes the whole loop
        for n in nodes:
            if isinstance(n, (ast.For, ast.AsyncFor)) and pt.elements(n.iter) & thread_sites and \
                    any(isinstance(s, ast.Expr) and any(s.value is j for j in joins) for s in n.body):
                blocks.append((n.lineno, n.end_lineno or n.lineno))
        self.limit = limit
        self.start_lines = [s.lineno for s in starts] or [c.lineno]
        self.join_lines = [j.lineno for j in joins]
        self.blocks = blocks
        self.reach: set[int] | None = None
        code = self.code
        idx = lambda node: [k for k in code.pos.get(_span(node), ()) if code.ins[k].opname.startswith("CALL")]  # noqa: E731
        srcs = [k for s in starts for k in idx(s)] if code is not None else []
        if srcs and not self.awaited:            # else by line (no bytecode, or the start's call not matched)
            stop = {k for j in joins for k in idx(j)}
            for lo, hi in blocks:
                stop |= {k for k in range(len(code.ins)) if lo <= code.line(k) <= hi}
            seen: set[int] = set()
            todo = [t for s in srcs for t in code.succ[s]]
            while todo:
                k = todo.pop()
                if k in seen or k in stop:
                    continue
                seen.add(k)
                todo.extend(code.succ[k])
            self.reach = seen

    def concurrent(self, a: _Acc) -> bool:
        if self.awaited:
            return False
        if self.limit is not None and not (self.limit[0] <= a.line <= self.limit[1]):
            return False
        if self.reach is None:                     # no bytecode: by line, conservatively
            first = min(self.start_lines)
            if a.line <= first:
                return False
            return not any(first < j <= a.line for j in self.join_lines) and \
                not any(lo <= a.line for lo, hi in self.blocks)
        code = self.code
        ks = code.find(a)
        cand = [ks] if ks is not None else [k for k in range(len(code.ins)) if code.line(k) == a.line]
        return any(k in self.reach for k in cand)


def eng_name(pt: _PT, c: ast.Call) -> str:
    return pt.e.ext_name(c.func, pt.fn)


# ----------------------------------------------------------------------------- the pass

def start_sharing(an) -> dict:
    """Run the start-sharing pass over the analysis ``an`` (``concurrency._Analysis``, contexts final): fill ``_Fn.start_shared_accs`` with
    the accesses of objects shared with started threads and pool tasks (``_Acc.sharing`` = (role, context ids)) and return
    ``{item: {"kind", "starts": [...], "how": [...]}}``."""
    e = an.e
    sites = _Sites()
    items: dict[str, dict] = {}
    start_ctx = getattr(an, "_start_ctx", {})
    ctx_ids = {c.id for c in getattr(an, "_ctxs", [])}
    work = []
    for fq in sorted(e.fns):
        fn = e.fns[fq]
        for kind, model, targets, c, via, note in fn.starts:
            if kind != "thread" or model != "threads":
                continue
            cid = start_ctx.get(id(c))
            if cid is None or cid not in ctx_ids:
                ev = f"{fn.f.rel}:{c.lineno} ("
                cid = next((x.id for x in an._ctxs if x.kind == "thread" and any(s.startswith(ev) and fq in s
                                                                                 for s in x.evidence)), None)
            if cid is None:
                continue
            shape = _start_shape(e, fn, c)
            if shape is None:
                continue
            work.append((fn, c, cid, shape))
    if not work:
        return items
    pts: dict[str, _PT] = {}

    def starter_pt(fn) -> _PT:
        if fn.q not in pts:
            seeds = {p: {sites.new(f"{fn.q}.{p}@param", "param")} for p in fn.params if p != fn.self_name}
            pts[fn.q] = _PT(e, fn, sites, seeds)
        return pts[fn.q]

    for fn, *_ in work:
        starter_pt(fn).run()
    # parameters of the starter: a project object is the attribute rules'; a sync object is not shared
    for fn, *_ in work:
        for p in fn.params:
            sid = f"{fn.q}.{p}@param"
            if sid not in sites.kind:
                continue
            try:
                ts = e.types(ast.Name(id=p, ctx=ast.Load(), lineno=fn.node.lineno, col_offset=0), fn)
            except Exception:  # noqa: BLE001
                ts = frozenset()
            names = {t[4:].rsplit(".", 1)[-1] for t in ts if t.startswith("ext:")}
            if any(t in e.classes for t in ts) or names & {"Event", "Condition", "Lock", "RLock", "Semaphore",
                                                            "BoundedSemaphore", "Barrier", "Queue", "SimpleQueue",
                                                            "LifoQueue", "PriorityQueue", "JoinableQueue", "Value",
                                                            "Array", "int", "str", "float", "bool", "bytes", "tuple",
                                                            "frozenset", "NoneType"}:
                sites.kind[sid] = "skip"
            elif names & {"Connection", "socket", "SocketType", "TextIOWrapper", "BufferedReader", "BufferedWriter",
                          "FileIO", "IO", "TextIO", "BinaryIO"}:
                sites.kind[sid] = "io"
            elif ts:
                sites.kind[sid] = "container" if names & {"list", "dict", "set", "deque", "defaultdict",
                                                            "OrderedDict", "Counter", "bytearray"} else "generic"
            else:
                sites.kind[sid] = "generic"
    starter_accs: dict[str, list] = {}
    callee: dict[tuple, list] = {}            # (function, ctx) -> accesses
    for fn, c, cid, (t, args, kws, iterables) in work:
        spt = starter_pt(fn)
        tg = _targets(e, fn, t, args, kws)
        if iterables and t is not None:
            tg = []
            for g in e.func_refs(t, fn):
                gf = e.fns.get(g)
                if gf is not None:
                    pos = list(gf.positional)
                    tg.append((gf, [(pos[i], ("elements", it)) for i, it in enumerate(iterables) if i < len(pos)]))
        if not tg:
            continue
        reach_seeds: set[str] = set()
        for gf, binds in tg:
            seeds: dict[str, set[str]] = {}
            for p, a in binds:
                if isinstance(a, tuple):
                    v = spt.elements(a[1])
                else:
                    v = spt.val(a)
                if p.startswith("*"):
                    vs = sites.new(f"~varargs:{gf.q}:{c.lineno}", "view")
                    sites.add_elems(vs, v)
                    seeds.setdefault(p[1:], set()).add(vs)
                else:
                    seeds.setdefault(p, set()).update(v)
                reach_seeds |= v
            nested = gf.outer == fn.q
            gpt = _PT(e, gf, sites, seeds, outer=spt if nested else None)
            gpt.run()
            spt.run()
            cells: set[str] = set()
            if nested:
                loaded = {n.id for n in _own_nodes(gf.node) if isinstance(n, ast.Name)}
                free = {x for x in loaded if not gpt._own(x)}
                for x in sorted(free | gpt.nonlocals):
                    b = e.binder(fn, x)
                    if b is fn and x != fn.self_name:
                        cells.add(x)
                        reach_seeds |= spt.name(x)
            # the objects reachable from what the start hands over
            reach: set[str] = set()
            todo = list(reach_seeds)
            while todo:
                s = todo.pop()
                if s in reach:
                    continue
                reach.add(s)
                todo.extend(sites.elems.get(s, ()))
            shared = {s for s in reach if sites.kind.get(s) in ITEM_KINDS}
            if not shared and not cells:
                continue
            cell_key = lambda name, fq=fn.q: f"{fq}.{name}"  # noqa: E731
            for s in shared:
                items.setdefault(s, {"kind": sites.kind[s], "starts": set(), "how": set()})
                items[s]["starts"].add(f"{fn.f.rel}:{c.lineno}")
            for x in cells:
                k = cell_key(x)
                items.setdefault(k, {"kind": "cell", "starts": set(), "how": set()})
                items[k]["starts"].add(f"{fn.f.rel}:{c.lineno}")
                items[k]["how"].add(f"closure cell {x} of {gf.q}")
            # the started side: the target, and project functions it hands a shared object to (two levels)
            frontier = [(gf, gpt, 0)]
            done = set()
            while frontier:
                h, hpt, d = frontier.pop()
                if (h.q, cid) in done:
                    continue
                done.add((h.q, cid))
                accs = hpt.accesses(shared, cells if h is gf else set(), cell_key)
                callee.setdefault((h.q, cid), []).extend(accs)
                if d >= 2:
                    continue
                for n in _own_nodes(h.node):
                    if not isinstance(n, ast.Call):
                        continue
                    res = e.resolve_call(n, h)
                    if res.status != "proj":
                        continue
                    for q2 in res.targets:
                        h2 = e.fns.get(q2)
                        if h2 is None or h2 is h:
                            continue
                        pos2 = list(h2.positional)
                        if res.bound and isinstance(n.func, ast.Attribute) and pos2 and h2.kind in ("method",
                                                                                                    "classmethod"):
                            pos2 = pos2[1:]
                        s2: dict[str, set[str]] = {}
                        for i, a in enumerate(n.args):
                            if isinstance(a, ast.Starred) or i >= len(pos2):
                                break
                            v = hpt.val(a)
                            if v & reach:
                                s2.setdefault(pos2[i], set()).update(v)
                        for k in n.keywords:
                            if k.arg in h2.params:
                                v = hpt.val(k.value)
                                if v & reach:
                                    s2.setdefault(k.arg, set()).update(v)
                        if s2:
                            p2 = _PT(e, h2, sites, s2)
                            p2.run()
                            frontier.append((h2, p2, d + 1))
            for s in shared:
                items[s]["how"].add(f"reachable from the arguments of {gf.q}")
            # the starter's side, between the start and the matching join
            tsites = set()
            pool_recv = None
            for n in _own_nodes(fn.node):
                if isinstance(n, ast.Assign) and n.value is c:
                    for tt in n.targets:
                        tsites |= spt.val(tt) if isinstance(tt, ast.Name) else set()
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.value is c \
                        and n.func.attr == "start":
                    tsites.add("~inline")
            texts = set()
            for n in _own_nodes(fn.node):
                if isinstance(n, ast.Assign) and n.value is c:
                    texts |= {_text(tt) for tt in n.targets if isinstance(tt, (ast.Name, ast.Attribute))}
            if isinstance(c.func, ast.Attribute) and _last_name(c.func) in ("submit", "map", "run_in_executor"):
                pool_recv = c.func.value if _last_name(c.func) != "run_in_executor" else (c.args[0] if c.args else None)
                tsites |= {s for s in spt.val(c) if sites.kind.get(s) == "future"}
            if "~inline" in tsites:
                tsites, texts = set(), set()
            order = _Order(an, fn, spt, c, tsites, texts, pool_recv)
            for a in spt.accesses(shared, cells, cell_key):
                if order.concurrent(a):
                    starter_accs.setdefault(fn.q, []).append((a, cid))
    # store: one _Acc per (state, rw, span, via, role), with the contexts it belongs to
    for fn in e.fns.values():
        fn.start_shared_accs = []
    merged: dict[tuple, _Acc] = {}
    for q, xs in sorted(starter_accs.items()):
        for a, cid in xs:
            k = (q, a.state, a.rw, a.span, a.via, "starter")
            if k in merged:
                merged[k].sharing = ("starter", merged[k].sharing[1] | {cid})
            else:
                a.sharing = ("starter", frozenset([cid]))
                merged[k] = a
                e.fns[q].start_shared_accs.append(a)
    for (q, cid), xs in sorted(callee.items()):
        for a in xs:
            k = (q, a.state, a.rw, a.span, a.via, "callee")
            if k in merged:
                merged[k].sharing = ("callee", merged[k].sharing[1] | {cid})
            else:
                a.sharing = ("callee", frozenset([cid]))
                merged[k] = a
                e.fns[q].start_shared_accs.append(a)
    for v in items.values():
        v["starts"], v["how"] = sorted(v["starts"]), sorted(v["how"])
    return items



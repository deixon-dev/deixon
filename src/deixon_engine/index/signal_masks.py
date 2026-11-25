"""Signal-delivery facts and one tightly gated rank signal. Facts and ranking only: nothing here makes a candidate, a verdict or a
refutation.

Picture a ``__main__.main`` that installs signal handlers, starts a log-watcher thread with the signals
unblocked, and then waits for its workers in ``os.waitpid(pid, 0)``. A process-directed signal may go to any thread
that does not block it; a Python handler runs only in the main thread, and only when the main thread runs bytecode.
If the watcher thread takes the signal, the main thread stays parked in ``waitpid`` and the handler (which forwards
the signal to the workers) never runs. The fix blocks the signals before starting the threads and unblocks them
after (block -> start -> unblock: the threads inherit the blocked mask). This pass reads that, statically like the
rest (``ast`` and the bytecode already compiled; nothing is imported or run):

- **The mask along paths**. In every function, an abstract interpreter over the statements follows the
  set of possible masks (each a set of blocked signal names, ``ALL``, or ``?`` unknown): ``signal.pthread_sigmask``
  ``SIG_BLOCK`` adds, ``SIG_UNBLOCK`` removes, ``SIG_SETMASK`` sets (a literal set, or a mask saved from an earlier
  ``old = pthread_sigmask(...)`` call); branches join, loops iterate to a fixpoint, ``return``/``raise`` end a path.
  ``if hasattr(signal, "pthread_sigmask"):`` is a platform guard: its body is taken (a platform without it has no
  POSIX masks). A project call whose callee changes the mask applies the callee's effect (three levels).
- **Inheritance.** A function's entry mask is the join of the masks at its project call sites and, for a thread
  target, at its start sites (a new thread inherits its creator's mask); a function with neither (an entry point, a
  callback) starts unblocked. Iterated to a fixpoint over the project.
- **Start sites recorded** (``signal_facts["starts"]``): the mask in effect at each ``Thread.start()`` (the
  ``start()`` call of a ``Thread``/``Timer`` the function builds, else the start the engine recorded: a pool submit,
  ``start_new_thread``), each ``start()`` of a project ``Thread`` subclass, each *library thread* (``start()`` on an
  object of a library class named ``*Thread``/``*Observer``/``*Timer``, directly or through a local bound to such a
  class: watchdog's observer; it gets the mask at the library call site), each ``Process.start()`` and each
  ``os.fork()``. A thread start with the signals unblocked while the project installs handlers
  (``signal.signal(sig, handler)``, not ``SIG_IGN``/``SIG_DFL``) is a fact (``unblocked_with_handlers``). A process or
  fork child started with the signals blocked inherits them blocked (a fact: it ignores them until it unblocks).
- **The rank signal** (``signal_facts["waits"]``) needs all of:
  1. an *unbounded* blocking call in a function that may run on the main thread (no thread context reaches it):
     ``os.waitpid(pid, 0)`` / ``os.wait4(pid, 0)`` / ``os.wait()`` / ``os.wait3(0)``, ``signal.pause()``,
     ``select.select(r, w, x)`` with no timeout, ``x.join()`` / ``x.wait()`` / ``x.result()`` with no timeout, and
     the engine's blocking calls with no timeout (lock ``acquire()``, queue ``get``/``put``, executor ``shutdown``).
     ``join(timeout)``, ``select(timeout)`` and ``time.sleep`` wake the main thread, so a handler still runs: no
     signal;
  2. a handler installed before it: in that function on a path to the wait, in a project function it calls on such a
     path, or at a module's top level;
  3. a thread that may receive a handled signal live at the wait: started in that function on a path to the wait
     that passes no ``join()`` (no timeout) of it, or in a project function it calls on such a path (one level), or
     started by such a thread (its context's closure; inheritance decides its mask), whose mask at its start leaves
     a handled signal unblocked. An unknown mask does not fire.

  The signal attaches (``survey/slices.py``) only to an existing race proposal on a candidate whose pairs touch the
  waiting function and whose contexts include a receiving thread's: it never makes a proposal alone. Weight: the project-loop
  no-window factor (0.5). Label: "not confirmable, platform-dependent: ..." (on Linux a ``kill(2)`` signal
  is in practice delivered to the main thread unless it blocks it; FreeBSD/macOS may pick another thread, so a Linux
  run that fails to reproduce is no evidence of absence).

Kept apart: nothing here touches accesses, contexts, candidates or questions (which confirm, repro and the census
read); the output is ``ConcurrencyFacts.signal_facts`` only, absent when the project neither installs a handler nor
calls ``pthread_sigmask``.

Not built (said so): a caller's mask beyond the project's own call sites (a function called from library code starts
unblocked); threads a library starts inside a call that is not a ``start()`` on a thread-named object (broker
clients); ``signal.pthread_kill`` / ``signal.sigwait`` / ``signal.set_wakeup_fd`` (a wakeup fd lets a blocked
``select`` on it wake, which is not read); socket ``recv``/``accept`` as unbounded waits; masks per path of a callee
beyond three levels.
"""

from __future__ import annotations

import ast
import re

from .concurrency import _last_name, _own_nodes, _span, _text

ALL = "ALL"
UNKNOWN = "?"
_EMPTY = frozenset()
_FORKS = ("os.fork", "os.forkpty", "posix.fork")
_LIB_THREAD = re.compile(r"(Thread|Observer|Timer)$")
_NOT_HANDLERS = {"signal.SIG_IGN", "signal.SIG_DFL", "signal.Handlers.SIG_IGN", "signal.Handlers.SIG_DFL"}
_WINDOWS_ONLY = {"SIGBREAK", "CTRL_C_EVENT", "CTRL_BREAK_EVENT"}   # no POSIX mask applies to them
_BLOCKING_OPS = {"join", "wait", "acquire", "queue-get", "queue-put", "result", "shutdown", "select"}
LABEL = ("not confirmable, platform-dependent: on Linux a kill(2) signal is in practice delivered to the main thread "
         "unless it blocks it; FreeBSD/macOS may pick another thread")


def _covers(mask: frozenset, handled: frozenset) -> bool:
    return ALL in mask or (UNKNOWN not in handled and handled <= mask)


def may_receive(masks, handled: frozenset) -> bool:
    """Some possible mask leaves a handled signal unblocked (an unknown mask never counts)."""
    return any(UNKNOWN not in m and not _covers(m, handled) for m in masks)


def _status(masks, handled: frozenset) -> str:
    """How the signals stand at a start: "blocked" (every possible mask blocks every handled signal), "unblocked"
    (some possible mask leaves one unblocked), "unknown" (only unknown masks leave one open); with no handler
    installed: "nothing blocked" or "some signals blocked"."""
    if not masks:
        return "unreachable"
    if not handled:
        return "nothing blocked" if all(not m for m in masks) else "some signals blocked"
    if all(_covers(m, handled) for m in masks):
        return "blocked"
    return "unblocked" if may_receive(masks, handled) else "unknown"


def _show(masks) -> list[str]:
    return sorted("{" + ", ".join(sorted(m)) + "}" if m else "{} (nothing blocked)" for m in masks)


class _Masks:
    """The abstract interpreter: per function, the possible masks before each call it makes."""

    def __init__(self, an):
        self.an, self.e = an, an.e
        self.at: dict[int, set] = {}              # id(call node) -> masks before it
        self.entry: dict[str, set] = {}
        self.changes: dict[str, bool] = {}        # function -> does it (or a callee, 3 levels) change the mask
        self.memo: dict[tuple, frozenset] = {}

    # -- expressions
    def sigs(self, fn, x, loops) -> frozenset:
        """The signal names an expression denotes: a set/list/tuple literal (starred too), ``valid_signals()``,
        ``range(1, NSIG)`` (``ALL``), ``set()``; ``?`` otherwise."""
        e = self.e
        if x is None:
            return frozenset([UNKNOWN])
        if isinstance(x, (ast.Set, ast.List, ast.Tuple)):
            out = set()
            for y in x.elts:
                out |= self.sigs(fn, y.value if isinstance(y, ast.Starred) else y, loops)
            return frozenset(out)
        if isinstance(x, ast.Call):
            en = e.ext_name(x.func, fn) if fn is not None else ""
            if en == "signal.valid_signals" or (en == "range" and any(
                    isinstance(a, ast.Attribute) and a.attr == "NSIG" for a in x.args)):
                return frozenset([ALL])
            if en in ("set", "frozenset", "list", "tuple") or _last_name(x.func) in ("set", "frozenset"):
                return self.sigs(fn, x.args[0], loops) if x.args else _EMPTY
            if _last_name(x.func) == "getattr" and len(x.args) >= 2 and isinstance(x.args[1], ast.Constant) and \
                    str(x.args[1].value).startswith("SIG"):
                return _EMPTY if x.args[1].value in _WINDOWS_ONLY else frozenset([x.args[1].value])
            return frozenset([UNKNOWN])
        if isinstance(x, ast.Name) and x.id in loops:
            return loops[x.id]
        if isinstance(x, ast.Name) and fn is not None and x.id not in fn.locals and e.binder(fn, x.id) is None:
            v = self._module_value(fn, x.id)          # ``SIGS = {signal.SIGINT, ...}`` at a module's top level
            if v is not None:
                return self.sigs(fn, v, {})
        if isinstance(x, (ast.Attribute, ast.Name)):
            en = e.ext_name(x, fn) if fn is not None else ""
            if not en and isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == "signal":
                en = "signal." + x.attr
            n = en.rsplit(".", 1)[-1]
            if en.startswith("signal.") and n.startswith("SIG") and not n.startswith("SIG_"):
                return _EMPTY if n in _WINDOWS_ONLY else frozenset([n])
        return frozenset([UNKNOWN])

    def _module_value(self, fn, name: str):
        """The value of a module-level ``name = <literal>`` (bound once) in ``fn``'s file, else None."""
        tree = getattr(self.e.files.get(fn.f.rel), "tree", None)
        vals = [s.value for s in (tree.body if tree is not None else []) if isinstance(s, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == name for t in s.targets)]
        return vals[0] if len(vals) == 1 and isinstance(vals[0], (ast.Set, ast.List, ast.Tuple, ast.Call)) else None

    def _loop_vars(self, fn) -> dict:
        """``for sig in (SIGINT, SIGTERM):``: the loop variable's signals."""
        out = {}
        for n in _own_nodes(fn.node):
            if isinstance(n, ast.For) and isinstance(n.target, ast.Name) and isinstance(n.iter, (ast.Tuple, ast.List,
                                                                                                  ast.Set)):
                out[n.target.id] = self.sigs(fn, n.iter, {})
        return out

    def is_sigmask(self, fn, c) -> bool:
        return isinstance(c, ast.Call) and (self.e.ext_name(c.func, fn) == "signal.pthread_sigmask" or (
            isinstance(c.func, ast.Attribute) and c.func.attr == "pthread_sigmask"
            and isinstance(c.func.value, ast.Name) and c.func.value.id == "signal"))

    def apply(self, fn, c, S: frozenset, saved: dict, loops) -> frozenset:
        how = c.args[0] if c.args else next((k.value for k in c.keywords if k.arg == "how"), None)
        arg = c.args[1] if len(c.args) > 1 else next((k.value for k in c.keywords if k.arg == "mask"), None)
        hn = (self.e.ext_name(how, fn) or (f"signal.{how.attr}" if isinstance(how, ast.Attribute) else "")) \
            .rsplit(".", 1)[-1] if how is not None else ""
        if hn == "SIG_SETMASK" and isinstance(arg, ast.Name) and arg.id in saved:
            return frozenset(saved[arg.id])
        sg = self.sigs(fn, arg, loops)
        out = set()
        for m in S:
            if hn == "SIG_BLOCK":
                out.add(frozenset(m | sg))
            elif hn == "SIG_UNBLOCK":
                out.add(_EMPTY if (UNKNOWN in sg or ALL in sg) else frozenset(m - sg) if ALL not in m
                        else frozenset([UNKNOWN]))
            elif hn == "SIG_SETMASK":
                out.add(sg)
            else:
                out.add(frozenset([UNKNOWN]))
        return frozenset(out)

    # -- statements
    def run(self, fn, S: frozenset, depth: int = 0) -> frozenset:
        loops = self._loop_vars(fn)
        saved: dict[str, frozenset] = {}
        return self.block(fn, fn.node.body, S, saved, loops, depth)

    def calls_in(self, node):
        """The calls of one statement's own expressions, in evaluation order (inner calls first)."""
        out = []
        stack = [node]
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)) and n is not node:
                continue
            if isinstance(n, ast.stmt) and n is not node:
                continue
            if isinstance(n, ast.Call):
                out.append(n)
            stack.extend(ast.iter_child_nodes(n))
        return sorted(out, key=lambda c: (c.end_lineno or 0, c.end_col_offset or 0))

    def exprs(self, fn, node, S, saved, loops, depth) -> frozenset:
        for c in self.calls_in(node):
            if not S:
                break
            self.at.setdefault(id(c), set()).update(S)
            if self.is_sigmask(fn, c):
                before = S
                S = self.apply(fn, c, S, saved, loops)
                if isinstance(node, ast.Assign) and node.value is c:
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            saved[t.id] = before
                continue
            res = self.e.resolve_call(c, fn)
            if res.status == "proj":
                outs = set()
                hit = False
                for q in res.targets:
                    g = self.e.fns.get(q)
                    if g is None:
                        continue
                    self.entry.setdefault(q, set()).update(S)
                    if depth < 3 and self.changes.get(q):
                        hit = True
                        outs |= self.summary(g, S, depth + 1)
                if hit:
                    S = frozenset(outs) or S
        return S

    def summary(self, g, S, depth) -> frozenset:
        k = (g.q, S)
        if k not in self.memo:
            self.memo[k] = S                          # recursion: unchanged
            self.memo[k] = self.run(g, S, depth) or S
        return self.memo[k]

    def block(self, fn, stmts, S, saved, loops, depth) -> frozenset:
        for s in stmts:
            if not S:
                return S
            S = self.stmt(fn, s, S, saved, loops, depth)
        return S

    def _platform_guard(self, fn, t) -> bool:
        return isinstance(t, ast.Call) and _last_name(t.func) == "hasattr" and len(t.args) == 2 and \
            isinstance(t.args[1], ast.Constant) and t.args[1].value == "pthread_sigmask"

    def stmt(self, fn, s, S, saved, loops, depth) -> frozenset:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return S
        if isinstance(s, ast.If):
            S = self.exprs(fn, s.test, S, saved, loops, depth)
            a = self.block(fn, s.body, S, saved, loops, depth)
            if self._platform_guard(fn, s.test):
                return a
            return a | self.block(fn, s.orelse, S, saved, loops, depth)
        if isinstance(s, (ast.For, ast.AsyncFor, ast.While)):
            head = s.iter if isinstance(s, (ast.For, ast.AsyncFor)) else s.test
            H = self.exprs(fn, head, S, saved, loops, depth)
            seen = set(H)
            for _ in range(6):
                B = self.block(fn, s.body, frozenset(seen), saved, loops, depth)
                B = self.exprs(fn, head, B, saved, loops, depth) if isinstance(s, ast.While) else B
                if B <= seen:
                    break
                seen |= B
            return frozenset(seen) | self.block(fn, s.orelse, frozenset(seen), saved, loops, depth)
        if isinstance(s, (ast.With, ast.AsyncWith)):
            for it in s.items:
                S = self.exprs(fn, it.context_expr, S, saved, loops, depth)
            return self.block(fn, s.body, S, saved, loops, depth)
        if isinstance(s, ast.Try) or type(s).__name__ == "TryStar":
            B = self.block(fn, s.body, S, saved, loops, depth)
            out = self.block(fn, s.orelse, B, saved, loops, depth) if s.orelse else B
            for h in s.handlers:
                out = out | self.block(fn, h.body, S | B, saved, loops, depth)
            if s.finalbody:
                fin = self.block(fn, s.finalbody, out | S | B, saved, loops, depth)
                return fin if out else frozenset()
            return out
        if isinstance(s, ast.Match):
            S = self.exprs(fn, s.subject, S, saved, loops, depth)
            out = S
            for case in s.cases:
                out = out | self.block(fn, case.body, S, saved, loops, depth)
            return out
        S2 = self.exprs(fn, s, S, saved, loops, depth)
        if isinstance(s, (ast.Return, ast.Raise)):
            return frozenset()
        return S2

    # -- the project
    def solve(self) -> None:
        e = self.e
        sm = {q for q, fn in e.fns.items() if any(self.is_sigmask(fn, n) for n in _own_nodes(fn.node))}
        self.changes = {q: True for q in sm}
        for _ in range(3):                       # callers of mask-changing functions change it too (3 levels)
            more = {q for q, fn in e.fns.items() for targets, line, held, status, text, span in fn.calls
                    if status == "proj" and any(t in self.changes for t in targets)}
            if more <= set(self.changes):
                break
            self.changes.update({q: True for q in more})
        called = {t for fn in e.fns.values() for targets, line, held, status, text, span in fn.calls
                  if status == "proj" for t in targets if t != fn.q}
        started = {t for fn in e.fns.values() for kind, model, targets, c, via, note in fn.starts
                   for x in targets for t in e.func_refs(x, fn)}
        self.entry = {q: ({_EMPTY} if q not in called and q not in started else set()) for q in e.fns}
        start_targets: dict[int, list[str]] = {}
        for fn in e.fns.values():
            for kind, model, targets, c, via, note in fn.starts:
                if kind == "thread" and model == "threads":
                    start_targets.setdefault(id(c), []).extend(q for x in targets for q in e.func_refs(x, fn))
        self._fix(start_targets)
        for q in e.fns:                            # reached by no call the walk followed (module code, cycles): roots
            if not self.entry.get(q):
                self.entry[q] = {_EMPTY}
        self._fix(start_targets)

    def _fix(self, start_targets) -> None:
        e = self.e
        prev = None
        for _ in range(8):
            for q in sorted(e.fns):
                if self.entry.get(q):
                    self.run(e.fns[q], frozenset(self.entry[q]))
            # a thread target inherits the mask at its start (the start() call when the function makes one)
            for fn in e.fns.values():
                for kind, model, targets, c, via, note in fn.starts:
                    for site in start_nodes(e, fn, c):
                        for q in start_targets.get(id(c), []):
                            self.entry.setdefault(q, set()).update(self.at.get(id(site), set()))
            snap = {q: frozenset(v) for q, v in self.entry.items()}
            if snap == prev:
                break
            prev = snap
            self.at = {}
            self.memo = {}
        for q in sorted(e.fns):                    # the final pass records the masks at every call
            if self.entry.get(q):
                self.run(e.fns[q], frozenset(self.entry[q]))

    def masks(self, node) -> frozenset:
        return frozenset(self.at.get(id(node), set()))


def start_nodes(e, fn, c) -> list:
    """The ``start()`` calls that start the thread built by ``c`` in ``fn`` (``t = Thread(...); t.start()``,
    ``Thread(...).start()``, ``self.t = ...; self.t.start()``); ``[c]`` when there is none (a pool submit, a start
    elsewhere)."""
    texts = set()
    nodes = list(_own_nodes(fn.node))
    for n in nodes:
        if isinstance(n, ast.Assign) and n.value is c:
            texts |= {_text(t) for t in n.targets if isinstance(t, (ast.Name, ast.Attribute))}
    out = [n for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "start"
           and (n.func.value is c or _text(n.func.value) in texts)]
    return out or [c]


def _no_timeout(c: ast.Call, pos: int = 0) -> bool:
    t = next((k.value for k in c.keywords if k.arg == "timeout"), None)
    if t is None and len(c.args) > pos:
        t = c.args[pos]
    return t is None or (isinstance(t, ast.Constant) and t.value is None)


def _reach(an, fn, starts: list, stops: list) -> set | None:
    from .process_sharing import _reach_lines
    return _reach_lines(an, fn, starts, stops)


def _reaches(an, fn, src, dst, stops=()) -> bool:
    """Can ``dst`` (a call node) run after ``src`` (a call node) in ``fn`` without passing ``stops``?"""
    r = _reach(an, fn, [src], list(stops))
    code = an.code(fn.q)
    if r is None or code is None:
        return dst.lineno > src.lineno and not any(src.lineno < s.lineno <= dst.lineno for s in stops)
    ks = [k for k in code.pos.get(_span(dst), ()) if code.ins[k].opname.startswith("CALL")]
    return any(k in r for k in ks)


class _Finder:
    def __init__(self, an, ctxs):
        self.an, self.e = an, an.e
        self.ctxs = ctxs
        e = self.e
        self.thread_subclasses = {k for k in e.classes if any(
            b == "threading.Thread" for c in e.mro(k) if c in e.classes for b in e.classes[c].ext_bases)}

    def lib_thread(self, fn, recv) -> str:
        e = self.e
        try:
            ts = e.types(recv, fn)
        except Exception:  # noqa: BLE001
            ts = frozenset()
        for t in sorted(ts):
            if t.startswith("ext:") and _LIB_THREAD.search(t[4:]) and t[4:] not in ("threading.Thread",
                                                                                  "threading.Timer"):
                return t[4:]
        if not isinstance(recv, ast.Name):
            return ""
        nodes = list(_own_nodes(fn.node))
        for n in nodes:
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == recv.id for t in n.targets) and \
                    isinstance(n.value, ast.Call):
                f = n.value.func
                en = e.ext_name(f, fn)
                if en and _LIB_THREAD.search(en) and en not in ("threading.Thread", "threading.Timer"):
                    return en
                if isinstance(f, ast.Name):
                    for m in nodes:
                        if isinstance(m, ast.Assign) and any(isinstance(t, ast.Name) and t.id == f.id
                                                             for t in m.targets):
                            vals = [m.value.body, m.value.orelse] if isinstance(m.value, ast.IfExp) else [m.value]
                            for v in vals:
                                en = e.ext_name(v, fn)
                                if en and _LIB_THREAD.search(en):
                                    return en
        return ""


def signal_masks(an, ctxs: list) -> dict:
    """Run the signal-mask pass over the analysis ``an`` (contexts final). Returns ``{"handlers", "starts", "waits"}`` or ``{}`` when
    the project neither installs a handler nor calls ``pthread_sigmask``."""
    e = an.e
    M = _Masks(an)
    handlers = []                                 # (function or None, call node, signals, handler text, file:line)
    any_mask = False
    for q in sorted(e.fns):
        fn = e.fns[q]
        loops = None
        for n in _own_nodes(fn.node):
            if not isinstance(n, ast.Call):
                continue
            en = e.ext_name(n.func, fn)
            if M.is_sigmask(fn, n):
                any_mask = True
            if en == "signal.signal" and len(n.args) >= 2:
                h = e.ext_name(n.args[1], fn)
                if h in _NOT_HANDLERS:
                    continue
                if loops is None:
                    loops = M._loop_vars(fn)
                sg = M.sigs(fn, n.args[0], loops)
                if sg:                                # SIGBREAK and the like: Windows only, no mask applies
                    handlers.append((fn, n, sg, _text(n.args[1]), f"{fn.f.rel}:{n.lineno}"))
    for rel in sorted(e.files):
        f = e.files[rel]
        for s in f.tree.body:
            if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
                r = e.expr_ref(s.value.func, None, f)
                if r and r[0] in ("ext", "builtin") and r[1] == "signal.signal" and len(s.value.args) >= 2:
                    hr = e.expr_ref(s.value.args[1], None, f)
                    if hr and hr[0] in ("ext", "builtin") and hr[1] in _NOT_HANDLERS:
                        continue
                    sg = M.sigs(None, s.value.args[0], {})
                    if sg:
                        handlers.append((None, s.value, sg, _text(s.value.args[1]), f"{rel}:{s.lineno}"))
    if not handlers and not any_mask:
        return {}
    if any_mask:
        M.solve()
    handled_all = frozenset().union(*(h[2] for h in handlers)) if handlers else _EMPTY

    def masks_at(node):
        return M.masks(node) if any_mask else frozenset([_EMPTY])

    F = _Finder(an, ctxs)
    start_ctx = getattr(an, "_start_ctx", {})
    thread_ctx = {c.id for c in ctxs if c.kind == "thread"}
    # -- start sites
    starts = []                                   # dicts; "_node", "_fn" kept for the waits below
    seen = set()
    for q in sorted(e.fns):
        fn = e.fns[q]
        for kind, model, targets, c, via, note in fn.starts:
            if kind != "thread" or model != "threads":
                continue
            cid = start_ctx.get(id(c))
            for site in start_nodes(e, fn, c):
                if id(site) in seen:
                    continue
                seen.add(id(site))
                starts.append({"kind": "thread", "_fn": fn, "_node": site, "_ctor": c, "context": cid or "",
                               "via": via})
        for n in _own_nodes(fn.node):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "start"
                    and not n.args) or id(n) in seen:
                continue
            try:
                ts = e.types(n.func.value, fn)
            except Exception:  # noqa: BLE001
                ts = frozenset()
            sub = sorted(t for t in ts if t in F.thread_subclasses)
            if sub:
                seen.add(id(n))
                cid = next((x.id for x in ctxs if x.kind == "thread" and any(
                    en.startswith(f"{k}.") for k in sub for en in x.entries)), "")
                starts.append({"kind": "thread", "_fn": fn, "_node": n, "_ctor": None, "context": cid,
                               "via": f"{sub[0]}.start() (a Thread subclass)"})
                continue
            lib = F.lib_thread(fn, n.func.value)
            if lib:
                seen.add(id(n))
                starts.append({"kind": "library thread", "_fn": fn, "_node": n, "_ctor": None, "context": "",
                               "via": f"{_text(n.func)}() ({lib}: a library thread, by its class name)"})
    w = getattr(an, "_process_sharing_world", None)
    if w is None:
        from .process_sharing import _World
        w = _World(an)
    for s in w.starts:
        for c in s["start_calls"]:
            if id(c) not in seen:
                seen.add(id(c))
                starts.append({"kind": "process", "_fn": s["fn"], "_node": c, "_ctor": s["call"], "context": "",
                               "via": f"{_text(c.func)}() (multiprocessing.Process)"})
    for fk in w.forks:
        c = fk["call"]
        if id(c) not in seen:
            seen.add(id(c))
            starts.append({"kind": "fork", "_fn": fk["fn"], "_node": c, "_ctor": None, "context": "",
                           "via": "os.fork()"})
    mod_handled = frozenset().union(*(h[2] for h in handlers if h[0] is None)) if handlers else _EMPTY
    for s in starts:
        fn, node = s["_fn"], s["_node"]
        ms = masks_at(node)
        # the signals that matter at a start: those the starting function (or a module's top level) installs a
        # handler for; else every handled signal of the project, and then only "no block at all" is a fact
        local = mod_handled.union(*(h[2] for h in handlers if h[0] is fn))
        s["start"] = f"{fn.f.rel}:{node.lineno}"
        s["function"] = fn.q
        s["mask"] = _show(ms)
        s["_masks"] = ms
        s["status"] = _status(ms, local or handled_all)
        s["handled"] = sorted(local or handled_all)
        facts = []
        if s["kind"] in ("thread", "library thread") and handlers and (
                may_receive(ms, local) if local else any(not m for m in ms)):
            facts.append("unblocked_with_handlers")
        if s["kind"] in ("process", "fork") and any(m and UNKNOWN not in m for m in ms):
            facts.append("child_inherits_blocked")
        s["facts"] = facts
    # -- the waits
    on_thread = set()
    for c in ctxs:
        if c.id in thread_ctx:
            on_thread |= set(an.closures.get(c.id, ({}, {}))[0])
    by_fn: dict[str, list] = {}
    for s in starts:
        by_fn.setdefault(s["function"], []).append(s)
    by_ctx_fns: dict[str, list] = {}               # thread context -> starts inside its closure (descendants)
    for cid in thread_ctx:
        fns = set(an.closures.get(cid, ({}, {}))[0])
        by_ctx_fns[cid] = [s for s in starts if s["function"] in fns and s["kind"] in ("thread", "library thread")]
    waits = []
    for q in sorted(e.fns):
        fn = e.fns[q]
        if q in on_thread or fn.is_async:        # off the main thread, or awaiting (not a C call)
            continue
        ws = _unbounded_waits(e, fn)
        if not ws:
            continue
        nodes = list(_own_nodes(fn.node))
        mod_handlers = [h for h in handlers if h[0] is None]
        for wnode, wtext in sorted(ws, key=lambda x: (x[0].lineno, x[0].col_offset)):
            # 2. a handler installed before the wait
            hs = [h for h in handlers if h[0] is fn and _reaches(an, fn, h[1], wnode)] + mod_handlers
            callee_calls = []
            for n in nodes:
                if isinstance(n, ast.Call) and n is not wnode and _reaches(an, fn, n, wnode):
                    res = e.resolve_call(n, fn)
                    if res.status == "proj":
                        callee_calls.append((n, [t for t in res.targets if t in e.fns]))
            for n, tg in callee_calls:
                hs += [h for h in handlers if h[0] is not None and h[0].q in tg]
            if not hs:
                continue
            handled = frozenset().union(*(h[2] for h in hs))
            # 3. receivers live at the wait
            recv = []
            for s in by_fn.get(q, []):
                if s["kind"] not in ("thread", "library thread"):
                    continue
                joins = _joins_of(fn, s, nodes)
                if _reaches(an, fn, s["_node"], wnode, joins):
                    recv.append((s, "started here"))
            for n, tg in callee_calls:
                for t in tg:
                    for s in by_fn.get(t, []):
                        if s["kind"] in ("thread", "library thread"):
                            recv.append((s, f"started in {t}, called at line {n.lineno}"))
            more = []
            for s, how in recv:
                if s["context"]:
                    for d in by_ctx_fns.get(s["context"], []):
                        if d is not s:
                            more.append((d, f"started by the thread {s['context']}"))
            recv += more
            hits = [(s, how) for s, how in recv if may_receive(s["_masks"], handled)]
            if not hits:
                continue
            ctx_ids = sorted({s["context"] for s, _ in hits if s["context"]})
            lib = any(s["kind"] == "library thread" for s, _ in hits)
            where = f"{fn.f.rel}:{wnode.lineno}"
            hnames = ", ".join(sorted(handled))
            waits.append({
                "wait": where, "function": q, "call": wtext, "handled": sorted(handled),
                "handlers": sorted({h[4] for h in hs}),
                "receivers": [f"{s['start']} ({s['kind']}, {s['via']}; mask at the start: {', '.join(s['mask'])}; "
                              f"{how})" for s, how in hits],
                "contexts": ctx_ids, "library": lib, "label": LABEL,
                "question": (f"On FreeBSD/macOS, can a {hnames} sent to the process be delivered to a thread other "
                             f"than the main one while `{q}` waits in `{wtext}` at {where}? The handler runs only in "
                             f"the main thread, and only once that call returns."),
            })
    out_starts = [{k: v for k, v in s.items() if not k.startswith("_")} for s in starts]
    out_starts.sort(key=lambda s: (s["start"], s["kind"]))
    return {"handlers": [{"where": h[4], "function": h[0].q if h[0] is not None else "<module>",
                          "signals": sorted(h[2]), "handler": h[3]} for h in handlers],
            "starts": out_starts, "waits": waits, "label": LABEL}


def _joins_of(fn, s, nodes) -> list:
    """``join()`` calls with no timeout on the started thread (by the text it is bound to)."""
    texts = set()
    c = s.get("_ctor")
    node = s["_node"]
    if isinstance(node.func, ast.Attribute):
        texts.add(_text(node.func.value))
    if c is not None:
        for n in nodes:
            if isinstance(n, ast.Assign) and n.value is c:
                texts |= {_text(t) for t in n.targets}
    return [n for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "join" and _text(n.func.value) in texts and _no_timeout(n)]


def _unbounded_waits(e, fn) -> list[tuple]:
    """(call node, text) of the unbounded blocking calls in ``fn``'s own body."""
    out = []
    blocking = {b["line"]: b for b in fn.blocking if not b["timeout"] and b["op"] in _BLOCKING_OPS}
    for n in _own_nodes(fn.node):
        if not isinstance(n, ast.Call):
            continue
        en = e.ext_name(n.func, fn)
        t = _text(n)
        if en in ("os.waitpid", "os.wait4", "posix.waitpid"):
            o = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "options"), None)
            if isinstance(o, ast.Constant) and o.value == 0:
                out.append((n, t))
        elif en in ("os.wait", "posix.wait") or (en == "os.wait3" and n.args and isinstance(n.args[0], ast.Constant)
                                                  and n.args[0].value == 0):
            out.append((n, t))
        elif en == "signal.pause":
            out.append((n, t))
        elif en == "select.select":
            if len(n.args) < 4 and _no_timeout(n, 3):
                out.append((n, t))
        elif isinstance(n.func, ast.Attribute) and n.func.attr in ("join", "wait", "result") and not en:
            if not n.args and _no_timeout(n):
                out.append((n, t))
        elif n.lineno in blocking and blocking[n.lineno]["call"] == _text(n.func):
            out.append((n, t))
    return out

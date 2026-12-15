"""The confirmation questions as a query interface.

``confirm.py`` asks the code, for each step of a counterexample, where it may run, which locks it holds, whether the
runtime can switch between two steps, and what the step's code writes or calls. These are those questions, named
once, so a language answers them without the confirmer knowing how:

- **reachability:** ``contexts(f)``, the execution contexts that reach function ``f``; ``one_thread(c)``, whether
  context ``c`` is provably one thread (True), several (False), or unknown (None);
- **locks:** ``entry_locks(f, c)``, the locks held on every path into ``f`` from ``c``; ``region_locks(f)``, the
  locks taken inside ``f``'s region (``f`` and every function it reaches over resolved calls);
- **an interleaving point:** ``interleaving_point(a, b)``, whether the runtime can switch out of a step of ``a``
  before a step of ``b``, with the reason;
- **effects:** ``writes(f, state)``, the sites in ``f``'s region writing ``state``; ``makes_call(f, call)``, whether
  the region makes ``call``, and how the match was made; ``unresolved_calls(f)``, the calls the region makes that no
  target is known for;
- **value flow** (``flows(a, b)``) and **path guards** (``guards(f, line)``): answered for both languages,
  through calls at most three deep; a flow across a call is never answered "no", and Python follows calls
  within the class only.

Every answer that rests on an assumption says so. ``JavaQueries`` answers them from the dxfacts raw layer
(``facts/raw.py``); ``PythonQueries`` from the Python engine. ``confirm.py`` asks its reachability through
``PythonQueries``; its other checks ask questions finer than these (locks held on every path between two lines,
bytecode switch windows, region accesses between two locations, untyped receivers, generator consumption) and still
ask the engine directly, until the interface states them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

JMM = ("Java memory model: no interpreter lock, so any two statements of different threads may interleave; a located "
       "step (@at) is read between its location and the next, an unlocated one over its whole functions")

NMM = ("Node memory model: worker threads preempt freely on separate heaps (only SharedArrayBuffers and "
       "workerData cross them); the main thread is one cooperative loop that interleaves only at awaits and "
       "deferred callbacks, which the candidate's node-loop windows name; a located step below is the line to read")
GMM = ("Go memory model: no interpreter lock, so any two statements of different goroutines may interleave; a located "
       "step (@at) is read between its location and the next, an unlocated one over its whole functions")
LMM = ("Lean memory model: no interpreter lock, so any two statements of different Tasks may interleave; a located "
       "step (@at) is read between its location and the next, an unlocated one over its whole functions")


from .index.guards import (Flow, Guard, flows_between, flows_over, flows_through_call,  # noqa: E402
                           flows_through_chain, guards_at, unique_chain, CHAIN_DEPTH)


@dataclass
class Site:
    function: str
    file: str
    line: int


@dataclass
class CallMatch:
    made: bool
    how: str = ""                                   # "resolved" | "by method name on an unresolved receiver" | ""
    sites: list[Site] = field(default_factory=list)


class CodeQueries(Protocol):
    language: str

    def is_function(self, f: str) -> bool: ...
    def contexts(self, f: str) -> set[str]: ...
    def one_thread(self, context: str) -> bool | None: ...
    def entry_locks(self, f: str, context: str) -> frozenset: ...
    def region_locks(self, f: str) -> set[str]: ...
    def held_at(self, f: str, line: int) -> tuple[frozenset, frozenset]: ...
    def function_at(self, file: str, line: int) -> str | None: ...
    def interleaving_point(self, a: str, b: str) -> tuple[bool, str]: ...
    def writes(self, f: str, state: str) -> list[Site]: ...
    def reads(self, f: str, state: str) -> list[Site]: ...      # region reads, for read-before-write shapes
    def makes_call(self, f: str, call: str) -> CallMatch: ...
    def unresolved_calls(self, f: str) -> list[Site]: ...
    def is_lock(self, state: str) -> bool: ...
    def flows(self, a: Site, b: Site) -> Flow: ...           # Python and Java
    def guards(self, f: str, line: int) -> list[Guard]: ...


_QUEUES = {"BlockingQueue", "BlockingDeque", "TransferQueue", "LinkedBlockingQueue", "ArrayBlockingQueue",
           "LinkedBlockingDeque", "PriorityBlockingQueue", "DelayQueue", "SynchronousQueue", "LinkedTransferQueue"}
_FUTURES = {"Future", "FutureTask", "CompletableFuture", "ForkJoinTask", "ScheduledFuture", "RunnableFuture"}
#: blocking library calls with no timeout: (receiver types by simple name, "*" any), method, argument counts.
#: A timed form (wait(ms), await(t, unit), get(t, unit), poll, offer, tryAcquire) returns, so it is not listed.
BLOCKING = [({"*"}, "wait", {0}), ({"Thread"}, "join", {0}),
            ({"Condition"}, "await", {0}), ({"Condition"}, "awaitUninterruptibly", {0}),
            ({"CountDownLatch", "CyclicBarrier"}, "await", {0}), ({"Phaser"}, "awaitAdvance", {1}),
            ({"Semaphore"}, "acquire", {0, 1}), ({"Semaphore"}, "acquireUninterruptibly", {0, 1}),
            (_QUEUES, "take", {0}), (_QUEUES, "put", {1}), (_FUTURES, "get", {0}),
            ({"CompletableFuture", "ForkJoinTask"}, "join", {0}), ({"Exchanger"}, "exchange", {1}),
            ({"LockSupport"}, "park", {0, 1})]
#: on an unresolved receiver, these method names block by name alone (an assumption)
NAME_ONLY = {"wait": {0}, "join": {0}, "await": {0}, "take": {0}, "park": {0, 1}}
#: waits with a timeout, same shape as ``BLOCKING``. Alone they return; inside a loop that re-tests its condition
#: they block while the condition holds (``JavaQueries.blocking_at``, case ``timed``).
TIMED = [({"*"}, "wait", {1, 2}), ({"Thread"}, "join", {1, 2}), ({"Thread"}, "sleep", {1, 2}),
         ({"Condition"}, "await", {2}), ({"Condition"}, "awaitNanos", {1}), ({"Condition"}, "awaitUntil", {1}),
         ({"CountDownLatch", "CyclicBarrier"}, "await", {2}), ({"Semaphore"}, "tryAcquire", {2, 3}),
         (_QUEUES, "poll", {2}), (_QUEUES, "offer", {3}), (_FUTURES, "get", {2}),
         ({"LockSupport"}, "parkNanos", {1, 2}), ({"LockSupport"}, "parkUntil", {1, 2}),
         ({"ExecutorService", "ThreadPoolExecutor", "ScheduledExecutorService", "ScheduledThreadPoolExecutor",
           "ForkJoinPool"}, "awaitTermination", {2})]
#: on an unresolved receiver, these timed forms wait by name alone (an assumption)
TIMED_NAME_ONLY = {"wait": {1, 2}, "await": {2}, "awaitNanos": {1}, "sleep": {1}, "poll": {2}, "parkNanos": {1, 2},
                   "awaitTermination": {2}}


def _argc(text: str, method: str) -> int | None:
    """The number of arguments of the call ``text`` makes to ``method`` (its last such call)."""
    i = text.rfind(method + "(")
    if i < 0:
        return None
    depth, n, empty = 0, 1, True
    for ch in text[i + len(method) + 1:]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                return 0 if empty else n
            depth -= 1
        elif ch == "," and depth == 0:
            n += 1
        if not ch.isspace():
            empty = False
    return None


def _blocking_call(c: dict) -> str | None:
    """A raw call row that blocks with no timeout: None, or "" (by its receiver's type), or the assumption
    (by method name on an unresolved receiver)."""
    m = c.get("method")
    n = _argc(c.get("text", ""), m) if m else None
    if m is None or n is None:
        return None
    rtype = (c.get("rtype") or "").rsplit(".", 1)[-1].split("<", 1)[0]
    for types, method, counts in BLOCKING:
        if m == method and n in counts and ("*" in types or rtype in types):
            return ""
    if not rtype and n in NAME_ONLY.get(m, ()):
        return f"{c['text']} blocks by its method name: its receiver's type is not resolved"
    return None


def _timed_wait(c: dict) -> str | None:
    """A raw call row that waits with a timeout: None, or "" (by its receiver's type), or the assumption (by
    method name on an unresolved receiver)."""
    m = c.get("method")
    n = _argc(c.get("text", ""), m) if m else None
    if m is None or n is None:
        return None
    rtype = (c.get("rtype") or "").rsplit(".", 1)[-1].split("<", 1)[0]
    for types, method, counts in TIMED:
        if m == method and n in counts and ("*" in types or rtype in types):
            return ""
    if not rtype and n in TIMED_NAME_ONLY.get(m, ()):
        return f"{c['text']} waits with a timeout by its method name: its receiver's type is not resolved"
    return None


class JavaQueries:
    """The queries answered from a Java tree's raw facts."""
    language = "java"

    def __init__(self, root: str | Path, raw: dict | None = None, built: tuple | None = None):
        from .facts.raw import _Build, _Raw
        from .index.java import extract
        self.root = Path(root)
        if built is not None:                    # the caller's _Raw and _Build, not built again
            self.r, self.b = built
        else:
            self.r = _Raw(raw if raw is not None else extract(self.root), self.root)
            self.b = _Build(self.r)
        self.ctx = {c.id: c for c in self.b.ctxs}
        self._region: dict[str, list[str]] = {}
        self._locks = {n for f in self.r.fns.values() for a in f["acquires"] for n in self.lock_names(a)}
        self._sources: dict[str, list[str]] = {}
        self._local_sites: dict[str, list[tuple[str, int]]] | None = None

    def _locals(self) -> dict[str, list[tuple[str, int]]]:
        """Each method local -> its assignments (``facts.raw.java_locals``), built once."""
        if self._local_sites is None:
            from .facts.raw import java_locals
            self._local_sites = java_locals(self.r)
        return self._local_sites

    def is_function(self, f: str) -> bool:
        return self.name(f) in self.r.fns

    @staticmethod
    def name(f: str) -> str:
        """A function as the facts name it: a cited synthetic method's ``#`` read back as ``@``."""
        return f.replace("#", "@") if "$" in f else f

    def contexts(self, f: str) -> set[str]:
        return {cid for cid, (entry, _) in self.b.closures.items() if f in entry}

    def one_thread(self, context: str) -> bool | None:
        c = self.ctx.get(context)
        if c is None or context == "caller":
            return False if context == "caller" else None
        if c.workers == 1:
            return True                              # a one-worker executor, or a library's callback thread
        return None                                  # a start site may run in a loop: not provably one thread

    PERIODIC = ("scheduleWithFixedDelay", "scheduleAtFixedRate")

    def periodic_task(self, context: str) -> str | None:
        """The task class of a context whose every start schedules a new object of it with fixed delay or rate
        (``scheduleWithFixedDelay(new HouseKeeper(), …)``): one scheduled task per object, whose runs the JDK never
        overlaps. None for any other context."""
        import re
        if not context.startswith("pool:"):
            return None
        targets = context[5:].split(",")
        if len(targets) != 1:
            return None
        ss = [s for s in self.r.raw.get("starts", ()) if s.get("kind") == "pool"
              and tuple(self.r.dispatch(s.get("targets", []))) == (targets[0],)]
        cls = targets[0].rsplit(".", 1)[0]
        simple = re.escape(cls.rsplit(".", 1)[-1])
        ok = bool(ss) and all(s.get("api") in self.PERIODIC and re.search(rf"\bnew\s+{simple}\s*\(", s.get("text", ""))
                              for s in ss)
        return cls if ok else None

    _SIZED = (r"newFixedThreadPool\s*\(\s*(\d+)\s*[,)]", r"newScheduledThreadPool\s*\(\s*(\d+)\s*[,)]",
              r"new\s+(?:java\.util\.concurrent\.)?ThreadPoolExecutor\s*\(\s*\d+\s*,\s*(\d+)\s*,",
              r"new\s+(?:java\.util\.concurrent\.)?ScheduledThreadPoolExecutor\s*\(\s*(\d+)\s*[,)]")
    _MANY = r"newCachedThreadPool\s*\(|newWorkStealingPool\s*\(|ForkJoinPool\s*\.\s*commonPool\s*\("
    _COMMON = ("runAsync", "supplyAsync")

    def _executor_size(self, s: dict):
        """The size of the executor one start submits to: an int, "many", or None (unknown)."""
        import re
        if s.get("api") in self._COMMON and s.get("executor") is None and _argc(s.get("text", ""), s["api"]) == 1:
            return "many"                                 # CompletableFuture.runAsync(task): the common pool
        key = s.get("executor")
        if not key:
            return None
        cls, _, name = key.rpartition(".")
        f = next((x for c in self.r.raw.get("classes", ()) if c["name"] == cls
                  for x in c.get("fields", ()) if x["name"] == name), None)
        if f is None:
            return None
        vals = ([f["init"]] if f.get("init") else []) + [v for v in f.get("assigned", ()) if v != "null"]
        got = set()
        for v in vals:
            n = next((int(m.group(1)) for r in self._SIZED if (m := re.search(r, v))), None)
            got.add(n if n is not None else ("many" if re.search(self._MANY, v) else None))
        return got.pop() if len(got) == 1 else None

    def pool_starts(self, context: str) -> list[dict]:
        """The start rows of a pool context."""
        if not context.startswith("pool:"):
            return []
        targets = tuple(context[5:].split(","))
        return [s for s in self.r.raw.get("starts", ()) if s.get("kind") == "pool"
                and tuple(self.r.dispatch(s.get("targets", []))) == targets]

    def pool_size(self, context: str) -> list:
        """Per start of a pool context, its executor's size (an int, "many", or None for unknown)."""
        return [self._executor_size(s) for s in self.pool_starts(context)]

    def entry_locks(self, f: str, context: str) -> frozenset:
        entry = self.b.closures.get(context, ({}, {}))[0]
        return frozenset(entry.get(f, frozenset()))

    def region(self, f: str) -> list[str]:
        """``f`` and every function it reaches over resolved calls (virtual dispatch included)."""
        if f not in self._region:
            # membership through a set (a region of thousands of functions would scan the visit list per
            # target); ``seen`` keeps the exact visit order, which ordered Site lists observe
            seen, known, work = [], set(), [f]
            while work:
                q = work.pop()
                if q in known or q not in self.r.fns:
                    continue
                known.add(q)
                seen.append(q)
                for c in self.r.fns[q]["calls"]:
                    work += [g for g in self.r.call_targets(c) if g not in known]
            self._region[f] = seen
        return self._region[f]

    def function_at(self, file: str, line: int) -> str | None:
        """The innermost project function of ``file`` whose lines hold ``line``. A lambda that starts on the line
        itself does not own it while another function holds it too: the line starts in the enclosing code, as
        ``stateTransition(HALF_OPEN, s -> new HalfOpenState(..))`` runs in its method, not in its lambda."""
        hits = [(f["end"] - f["start"], q) for q, f in self.r.fns.items()
                if f["file"] == file and f["start"] <= line <= f["end"]]
        outer = [h for h in hits if f"$lambda@{line}:" not in h[1]]
        return min(outer or hits)[1] if hits else None

    def held_at(self, f: str, line: int, before: bool = False) -> tuple[frozenset, frozenset]:
        """(the locks surely held at ``line`` of ``f``, the locks perhaps held there): held on entry from every
        context reaching ``f``, or inside an acquisition span of ``f`` that holds the line. A span whose release is
        unknown (``end`` 0) and starts at or before the line gives "perhaps".

        ``before``: a thread parked just before ``line`` runs, so a lock the line itself acquires is not held
        yet. Without it, the line is taken as run (a step at that location takes the lock)."""
        ctxs = self.contexts(f)
        entry = frozenset.intersection(*[self.entry_locks(f, c) for c in ctxs]) if ctxs else frozenset()
        sure = set(entry)
        maybe = set()
        for a in self.r.fns[f]["acquires"] if f in self.r.fns else []:
            end = a.get("end") or 0
            if before and a["line"] == line:
                continue
            if end and a["line"] <= line <= end:
                sure.add(a["lock"])
            elif not end and a["line"] <= line:
                maybe.add(a["lock"])
        return frozenset(sure), frozenset(maybe - sure)

    def region_locks(self, f: str) -> set[str]:
        return {n for q in self.region(f) for a in self.r.fns[q]["acquires"] for n in self.lock_names(a)}

    def lock_names(self, a: dict) -> set[str]:
        """The names an acquire answers to when a tag is matched. ``synchronized (c)`` on a local or parameter is
        keyed by its name (``monitor:c``); with a project type recorded it is also ``monitor:<Type>``, the form a spec
        tags (lock identity in the lock checks and lock-order edges stays the key)."""
        on, t = a.get("on"), a.get("type")
        if on and on != "this" and a["lock"] == f"monitor:{on}" and t in self.r.classes:
            return {a["lock"], f"monitor:{t}"}
        return {a["lock"]}

    def interleaving_point(self, a: str, b: str) -> tuple[bool, str]:
        return True, JMM

    def writes(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        out = [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
               if a["state"] == state and a["rw"] == "write"]
        if state in self._locals():                   # a local's assignments are its writes
            inside = set(region)
            out += [Site(q, self.r.fns[q]["file"], line) for q, line in self._locals()[state] if q in inside]
        return out

    def reads(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        return [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
                if a["state"] == state and a["rw"] == "read"]

    def makes_call(self, f: str, call: str) -> CallMatch:
        method = call.rsplit(".", 1)[-1]
        cls = call.rsplit(".", 1)[0]
        fam = {cls} | self.r.subclasses(cls) if cls in self.r.classes else {cls}
        named = [f"{k}.{method}" for k in fam]
        resolved, by_name = [], []
        for q in self.region(f):
            for c in self.r.fns[q]["calls"]:
                ts = self.r.call_targets(c)
                site = Site(q, self.r.fns[q]["file"], c["line"])
                if any(t in named or t == call for t in ts):
                    resolved.append(site)
                elif not ts and c.get("method") == method:
                    by_name.append(site)
        if resolved:
            return CallMatch(True, "resolved", resolved)
        if by_name:
            return CallMatch(True, "by method name on an unresolved receiver", by_name)
        return CallMatch(False)

    def unresolved_calls(self, f: str) -> list[Site]:
        return [Site(q, self.r.fns[q]["file"], c["line"]) for q in self.region(f) for c in self.r.fns[q]["calls"]
                if c["status"] == "unresolved"]

    def is_lock(self, state: str) -> bool:
        return self.lock_id(state) in self._locks

    def lock_id(self, ref: str) -> str:
        """The facts' lock id a ``@code`` reference names. A ``synchronized (lockField)`` lock is named by the field
        itself (``Walker.syncKey``), so the documented ``monitor:<Class>.<field>`` form maps to the field."""
        if ref.startswith("monitor:") and ref not in self._locks and ref[len("monitor:"):] in self._locks:
            return ref[len("monitor:"):]
        return ref

    def window(self, segs: list[tuple[str, int, int]]) -> dict:
        """What the segments run, each (function, first line, line after the last): the fields written
        (state -> sites), the locks taken or released, and the calls with no known target. A project call made on a
        segment line brings its whole region."""
        writes: dict[str, list[Site]] = {}
        locks: set[str] = set()
        unresolved: list[Site] = []
        called: list[str] = []
        for f, lo, hi in segs:
            g = self.r.fns.get(f)
            if g is None:
                continue
            for a in g["accesses"]:
                if a["rw"] == "write" and lo <= a["line"] < hi:
                    writes.setdefault(a["state"], []).append(Site(f, g["file"], a["line"]))
            for a in g["acquires"]:
                if lo <= a["line"] < hi or lo <= (a.get("end") or 0) < hi:
                    locks |= self.lock_names(a)
            for c in g["calls"]:
                if lo <= c["line"] < hi:
                    if c["status"] == "unresolved":
                        unresolved.append(Site(f, g["file"], c["line"]))
                    called += self.r.call_targets(c)
        reached: set[str] = set()
        for t in called:
            for q in self.region(t):
                reached.add(q)
                g = self.r.fns[q]
                for a in g["accesses"]:
                    if a["rw"] == "write":
                        writes.setdefault(a["state"], []).append(Site(q, g["file"], a["line"]))
                locks |= {n for a in g["acquires"] for n in self.lock_names(a)}
                unresolved += [Site(q, g["file"], c["line"]) for c in g["calls"] if c["status"] == "unresolved"]
        # a local assigned on a segment line, or anywhere in a function a segment calls
        for name, sites in self._locals().items():
            for q, line in sites:
                if q in reached or any(q == f and lo <= line < hi for f, lo, hi in segs):
                    writes.setdefault(name, []).append(Site(q, self.r.fns[q]["file"], line))
        return {"writes": writes, "locks": locks, "unresolved": unresolved}

    def span(self, f: str) -> tuple[int, int] | None:
        g = self.r.fns.get(f)
        return (g["start"], g["end"]) if g else None

    def _line(self, file: str, line: int) -> str:
        if file not in self._sources:
            try:
                self._sources[file] = (self.root / file).read_text(errors="replace").splitlines()
            except OSError:
                self._sources[file] = []
        src = self._sources[file]
        return src[line - 1] if 0 < line <= len(src) else ""

    def blocking_at(self, f: str, line: int, _seen: frozenset = frozenset()) -> dict | None:
        """What ``f`` blocks in at ``line``, untimed, or None: ``{"how", "what", "lock", "assumption"}``.

        - ``lock``: a ``synchronized`` block or ``lock()``/``lockInterruptibly()`` acquiring there (``lock`` is its
          key); a ``tryLock`` on the line returns, so it is not one;
        - ``call``: a blocking library call with no timeout (``BLOCKING``), by the receiver's type, or by method name
          on an unresolved receiver (``NAME_ONLY``, recorded as an assumption);
        - ``via``: a call into the project there whose region (``region``) makes either, anywhere;
        - ``timed``: a wait with a timeout (``TIMED``) inside a loop of its own function (``loop_at``): it blocks
          while the loop's condition holds, an assumption the answer carries. Through a project call, the callee's
          own timed wait in its own loop counts the same way (``via``)."""
        g = self.r.fns.get(f)
        if g is None:
            return None
        if "tryLock(" not in self._line(g["file"], line):
            for a in g["acquires"]:
                if a["line"] == line:
                    return {"how": "lock", "what": f"enters {a['lock']}", "lock": a["lock"], "assumption": None}
        for c in g["calls"]:
            if c["line"] != line:
                continue
            hit = _blocking_call(c)
            if hit is not None:
                return {"how": "call", "what": c["text"], "lock": None, "assumption": hit}
            timed = self._timed_in_loop(f, c)
            if timed is not None:
                return {"how": "timed", "what": c["text"], "lock": None, "assumption": timed}
            for t in self.r.call_targets(c) if c.get("status") == "proj" else []:
                for q in self.region(t):
                    if q in _seen:
                        continue
                    for a in self.r.fns[q]["acquires"]:
                        if "tryLock(" not in self._line(self.r.fns[q]["file"], a["line"]):
                            return {"how": "via", "what": f"{c['text']} -> {q} enters {a['lock']}", "lock": a["lock"],
                                    "assumption": None}
                    for d in self.r.fns[q]["calls"]:
                        if (hit := _blocking_call(d)) is not None:
                            return {"how": "via", "what": f"{c['text']} -> {q}: {d['text']}", "lock": None,
                                    "assumption": hit}
                        if (timed := self._timed_in_loop(q, d)) is not None:
                            return {"how": "via", "what": f"{c['text']} -> {q}: {d['text']}", "lock": None,
                                    "assumption": timed}
        return None

    def loop_at(self, f: str, line: int) -> Guard | None:
        """The innermost ``while`` or ``for`` loop of ``f`` whose body holds ``line`` (its test's own line is not
        in it)."""
        return next((x for x in self.guards(f, line) if x.kind in ("while", "for") and x.line != line), None)

    def _timed_in_loop(self, f: str, c: dict) -> str | None:
        """The assumption under which the call row ``c`` of ``f`` blocks, a timed wait in a loop of ``f``; or
        None."""
        hit = _timed_wait(c)
        if hit is None:
            return None
        loop = self.loop_at(f, c["line"])
        if loop is None:
            return None
        where = f"{self.r.fns[f]['file']}:{c['line']}"
        return (f"{c['text']} at {where} waits with a timeout inside the {loop.kind} loop at line {loop.line} "
                f"({loop.text}): it is taken to block while the loop's condition holds; an exit inside the loop (a "
                "deadline, a break, a return) is not checked" + (f"; {hit}" if hit else ""))

    def guards(self, f: str, line: int) -> list[Guard]:
        """The extractor's guard rows of ``f``'s file whose test lies within ``f`` and whose governed lines hold
        ``line``, innermost (the shortest governed range) first."""
        g = self.r.fns.get(self.name(f))
        if g is None:
            return []
        rows = [x for x in (self.r.raw.get("guards") or {}).get(g["file"], [])
                if g["start"] <= x["line"] <= g["end"] and x["gov"][0] <= line <= x["gov"][1]]
        rows.sort(key=lambda x: (x["gov"][1] - x["gov"][0], -x["line"]))
        return [Guard(self.name(f), x["line"], x["end"], x["kind"], x["polarity"], x["text"], list(x["reads"]),
                      list(x["calls"])) for x in rows]

    def flows(self, a: Site, b: Site) -> Flow:
        """Does the value read at ``a`` reach the write at ``b`` (``index.guards.flows_over`` on the extractor's
        ``defs`` rows of the function)? The state is the field written at ``b``, by its names ``x`` and ``this.x``."""
        g = self.r.fns.get(self.name(b.function))
        if g is None:
            return Flow("unknown", why=f"no function {b.function} in the facts")
        fields = [x["state"].rsplit(".", 1)[-1] for x in g["accesses"] if x["rw"] in ("write", "rw")
                  and x["line"] == b.line]
        if a.function != b.function:
            return self._flows_through_call(a, b, g, fields)
        rows = self._def_rows(g)
        if not fields:                        # a setter called on the line writes its field from the argument
            c = self._accessor_call(g, b.line, "set", row=True)
            if c is None:
                return Flow("unknown", why=f"the facts record no field write on line {b.line} of {b.function}")
            fld, text = c
            arg = text[text.find("(") + 1:text.rfind(")")]
            inner = self._accessor_call(g, b.line, "get")
            reads = [inner] if inner and re.fullmatch(r"\s*[\w.]+\(\s*\)\s*", arg) else \
                [w for w in re.findall(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*", arg)
                 if w not in ("true", "false", "null", "this", "new")]
            calls = [] if inner and reads == [inner] else re.findall(r"([A-Za-z_$][\w$.]*)\s*\(", arg)
            rows.append((b.line, [fld], reads, calls, True))
            rows.sort(key=lambda r: r[0])
            fields = [fld]
        return flows_over(rows, a.line, b.line, {fields[0], "this." + fields[0]})

    def _def_rows(self, g: dict, returners: bool = True, depth: int = 1, seen: frozenset = frozenset(),
                  subs: set | None = None) -> list[tuple]:
        """The flow rows of function ``g`` from the extractor's ``defs``, a getter call read as its field, and with
        ``returners`` a returner call too, at returner ``depth`` (down to ``CHAIN_DEPTH``; ``seen`` the
        returners above, ``subs`` collects the fields substituted)."""
        rows = []
        for d in (self.r.raw.get("defs") or {}).get(g["file"], []):
            if not g["start"] <= d["line"] <= g["end"]:
                continue
            got = self._accessor_call(g, d["line"], "ret" if returners else "get", depth=depth, seen=seen) \
                if len(d["calls"]) == 1 and not d["reads"] else None
            if got and subs is not None:
                subs.add(got)
            rows.append((d["line"], d["names"], [got] if got else d["reads"], [] if got else d["calls"], d["straight"]))
        return rows

    def _flows_through_call(self, a: Site, b: Site, g: dict, fields: list[str]) -> Flow:
        """The read in ``a``'s function, the write in ``g`` (``b``'s), carried by an argument of the one call
        between them (``index.guards.flows_through_call``), from the extractor's ``params`` and ``args`` rows."""
        ga = self.r.fns.get(self.name(a.function))
        if ga is None or not fields:
            return Flow("unknown", why="the read and the write are in different functions, and no call joins them")
        callee = self.name(b.function)
        states = {s for x in ga["accesses"] if x["line"] == a.line and x["rw"] in ("read", "rw")
                  for f in [x["state"].rsplit(".", 1)[-1]] for s in (f, "this." + f)}
        if not states:                 # a local defined on the line by a returner's call reads its field
            states = {s for d in (self.r.raw.get("defs") or {}).get(ga["file"], [])
                      if d["line"] == a.line and len(d["calls"]) == 1 and not d["reads"]
                      for f in [self._accessor_call(ga, a.line, "ret")] if f for s in (f, "this." + f)}
        if not states:
            return Flow("unknown", why=f"the facts record no field read on line {a.line} of {a.function}")
        params = self._params(g)
        if params is None:
            return Flow("unknown", why=f"no parameter row for {b.function}")
        written = {fields[0], "this." + fields[0]}
        if not any(callee in self.r.call_targets(c) for c in ga["calls"]):
            # a chain of calls down to the write's function
            mids = unique_chain(self.name(a.function), callee,
                                lambda f: [t for c in self.r.fns[f]["calls"] for t in self.r.call_targets(c)
                                           if t in self.r.fns] if f in self.r.fns else [])
            if mids is None:
                return Flow("unknown", why=f"the read and the write are in different functions, and no one chain of "
                                           f"at most three calls joins {a.function} to {b.function}")
            frames = [self.r.fns[m] for m in mids]
            middles = []
            for m, gm, nxt in zip(mids, frames, mids[1:] + [callee]):
                pm = self._params(gm)
                if pm is None:
                    return Flow("unknown", why=f"no parameter row for {m}")
                middles.append({"rows": self._def_rows(gm), "start": gm["start"], "params": pm,
                                "calls": self._calls_to(gm, nxt)})
            return flows_through_chain(self._def_rows(ga), a.line, states, self._calls_to(ga, mids[0]), middles,
                                       {"rows": self._def_rows(g), "start": g["start"], "params": params,
                                        "write_line": b.line, "written": written})
        return flows_through_call(self._def_rows(ga), a.line, states, self._calls_to(ga, callee), self._def_rows(g),
                                  g["start"], params, b.line, written)

    def _params(self, g: dict) -> list[str] | None:
        """The parameter names of function ``g``, from the innermost ``params`` row holding its range."""
        ps = [r for r in (self.r.raw.get("params") or {}).get(g["file"], [])
              if r["line"] <= g["start"] and r["end"] >= g["end"]]
        return max(ps, key=lambda r: r["line"])["names"] if ps else None

    def _calls_to(self, g: dict, callee: str) -> list[tuple]:
        """``g``'s calls by ``callee``'s method name, ``(line, [(reads, calls) per argument])``."""
        method = callee.rsplit(".", 1)[-1]
        return [(r["line"], [(x["reads"], x["calls"]) for x in r["args"]])
                for r in (self.r.raw.get("args") or {}).get(g["file"], [])
                if r["method"] == method and g["start"] <= r["line"] <= g["end"]]

    def _accessor(self, f: str, kind: str) -> str | None:
        """The field a project getter reads (exactly one read access, no write, no call, and one return
        reading it), or a setter writes (exactly one write access, nothing else, no call); None otherwise."""
        g = self.r.fns.get(f)
        if g is None or g["calls"] or len(g["accesses"]) != 1:
            return None
        a = g["accesses"][0]
        fld = a["state"].rsplit(".", 1)[-1]
        if kind == "get" and a["rw"] == "read":
            # and its one return reads the field itself (``int v = this.x; return 5;`` reads x, returns no read)
            rets = self._returns(g)
            return fld if len(rets) == 1 and not rets[0]["calls"] and \
                {fld, "this." + fld} & set(rets[0]["reads"]) else None
        if kind == "set" and a["rw"] == "write":
            return fld
        return None

    def _returns(self, g: dict) -> list[dict]:
        """The extractor's ``returns`` rows of function ``g``."""
        return [r for r in (self.r.raw.get("returns") or {}).get(g["file"], []) if g["start"] <= r["line"] <= g["end"]]

    def _returner(self, f: str, depth: int = 1, seen: frozenset = frozenset()) -> str | None:
        """The field whose read a project function returns: a getter, or one ``return`` of a value that the flow
        algorithm shows to carry a read of exactly one field; None otherwise. At returner ``depth`` below
        ``CHAIN_DEPTH`` its rows (and a ``return`` of one call) read a further returner's call as that one's field."""
        key = (f, depth, seen)
        cache = self.__dict__.setdefault("_returner_cache", {})
        if key in cache:
            return cache[key]
        cache[key] = None                       # a cycle reached while computing it reads as no returner
        g = self.r.fns.get(f)
        if g is None:
            return None
        rets = self._returns(g)
        if len(rets) != 1:
            return None
        ret = rets[0]
        deeper = depth < CHAIN_DEPTH
        subs: set = set()
        rows = self._def_rows(g, returners=deeper, depth=depth + 1, seen=seen | {f}, subs=subs)
        reads, calls = ret["reads"], ret["calls"]
        if deeper and not reads and len(calls) == 1:          # ``return readInner();``
            got = self._accessor_call(g, ret["line"], "ret", depth=depth + 1, seen=seen | {f})
            if got:
                reads, calls = [got], []
                subs.add(got)
        rows = sorted(rows + [(ret["line"], ["@ret"], reads, calls, True)], key=lambda r: r[0])
        fields = sorted({x["state"].rsplit(".", 1)[-1] for x in g["accesses"] if x["rw"] in ("read", "rw")} |
                        {x.split(".", 1)[-1] if x.startswith("this.") else x for x in subs})
        hits = [fl for fl in fields
                if flows_over(rows, g["start"], ret["line"], {fl, "this." + fl}, written={"@ret"}).answer == "yes"]
        cache[key] = hits[0] if len(hits) == 1 else None
        return cache[key]

    def _accessor_call(self, g: dict, line: int, kind: str, row: bool = False, depth: int = 1,
                       seen: frozenset = frozenset()):
        """The field of a getter (or setter) a call on ``line`` of ``g`` targets; with ``row``, (field, the call's
        text). ``ret``: a returner's (at ``depth``, never one in ``seen``)."""
        for c in g["calls"]:
            if c["line"] != line:
                continue
            for t in self.r.call_targets(c):
                if kind == "ret" and t in seen:
                    continue
                fld = self._returner(t, depth, seen) if kind == "ret" else self._accessor(t, kind)
                if fld:
                    return (fld, c["text"]) if row else fld
        return None


class NodeQueries:
    """The queries answered from a Node tree's raw facts: ``GoQueries``' shape over the shared ``_Raw`` /
    ``_Build`` layer. Workers are the thread contexts (``Worker`` starts; the main thread is ``caller``);
    locks are always empty (Node has none: every lock answer is "no lock held", stated not inferred);
    ``pool_size`` is empty (no pools); ``flows`` is unknown (the extractor reads no data
    flow — flows only add branch notes, never move verdicts); ``guards`` are the
    path-guard rows. Blocking is ``Atomics.wait`` (timed or not: which form the site
    is, is not checked)."""

    language = "node"

    def __init__(self, root: str | Path, raw: dict | None = None, built: tuple | None = None):
        from .facts.raw import _Build, _Raw
        from .index.node import extract
        self.root = Path(root)
        if built is not None:
            self.r, self.b = built
        else:
            self.r = _Raw(raw if raw is not None else extract(self.root), self.root)
            self.b = _Build(self.r)
        self.ctx = {c.id: c for c in self.b.ctxs}
        self._region: dict[str, list[str]] = {}
        self._locks: set[str] = set()           # Node has no locks, so no lock is ever named
        self._sources: dict[str, list[str]] = {}

    def is_function(self, f: str) -> bool:
        return self.name(f) in self.r.fns

    @staticmethod
    def name(f: str) -> str:
        """A function as the facts name it: a proposer's ``#<line>`` suffix dropped — unless the ``#`` starts
        the last dotted segment (a private ``#method``, kept whole: no line suffix looks like that)."""
        head, dot, last = f.rpartition(".")
        if "#" in last and not last.startswith("#"):
            last = last.split("#", 1)[0]
        return head + dot + last if dot else last

    def contexts(self, f: str) -> set[str]:
        return {cid for cid, (entry, _) in self.b.closures.items() if f in entry}

    def one_thread(self, context: str) -> bool | None:
        c = self.ctx.get(context)
        if c is None or context == "caller":
            return False if context == "caller" else None
        return None                             # a Worker site may run in a loop: not provably one thread

    def entry_locks(self, f: str, context: str) -> frozenset:
        entry = self.b.closures.get(context, ({}, {}))[0]
        return frozenset(entry.get(f, frozenset()))

    def region(self, f: str) -> list[str]:
        """``f`` and every function it reaches over resolved calls."""
        if f not in self._region:
            seen, known, work = [], set(), [f]
            while work:
                q = work.pop()
                if q in known or q not in self.r.fns:
                    continue
                known.add(q)
                seen.append(q)
                for c in self.r.fns[q]["calls"]:
                    work += [g for g in self.r.call_targets(c) if g not in known]
            self._region[f] = seen
        return self._region[f]

    def function_at(self, file: str, line: int) -> str | None:
        hits = [(f["start"], f["end"], q) for q, f in self.r.fns.items()
                if f["file"] == file and f["start"] <= line <= f["end"]]
        if not hits:
            return None
        if len(hits) > 1:                       # an arrow starting on the line doesn't own it (the segment rule)
            outer = [h for h in hits if not re.search(r"\$\d+$", h[2])]
            if outer:
                hits = outer
        return min(hits, key=lambda h: (h[1] - h[0], h[0]))[2]

    def held_at(self, f: str, line: int, before: bool = False) -> tuple[frozenset, frozenset]:
        ctxs = self.contexts(f)
        entry = frozenset.intersection(*[self.entry_locks(f, c) for c in ctxs]) if ctxs else frozenset()
        return entry, frozenset()               # Node has no acquisitions: nothing further is ever held

    def region_locks(self, f: str) -> set[str]:
        return set()

    def lock_names(self, a: dict) -> set[str]:
        return set()

    def interleaving_point(self, a: str, b: str) -> tuple[bool, str]:
        return True, NMM

    def writes(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        return [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
                if a["state"] == state and a["rw"] == "write"]

    def reads(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        return [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
                if a["state"] == state and a["rw"] == "read"]

    def makes_call(self, f: str, call: str) -> CallMatch:
        method = call.rsplit(".", 1)[-1]
        resolved, by_name = [], []
        for q in self.region(f):
            for c in self.r.fns[q]["calls"]:
                ts = self.r.call_targets(c)
                site = Site(q, self.r.fns[q]["file"], c["line"])
                if any(t == call for t in ts):
                    resolved.append(site)
                elif not ts and c.get("method") == method:
                    by_name.append(site)
        if resolved:
            return CallMatch(True, "resolved", resolved)
        if by_name:
            return CallMatch(True, "by method name on an unresolved receiver", by_name)
        return CallMatch(False)

    def unresolved_calls(self, f: str) -> list[Site]:
        return [Site(q, self.r.fns[q]["file"], c["line"]) for q in self.region(f)
                for c in self.r.fns[q]["calls"] if c.get("status") == "unresolved"]

    def is_lock(self, state: str) -> bool:
        return False

    def window(self, segs: list[tuple[str, int, int]]) -> dict:
        """What the segments run, each (function, first line, line after the last): the states written
        (state -> sites), the locks taken or released (never any: Node has none), and the calls with no
        known target. A project call made on a segment line brings its whole region."""
        writes: dict[str, list[Site]] = {}
        unresolved: list[Site] = []
        called: list[str] = []
        for f, lo, hi in segs:
            g = self.r.fns.get(f)
            if g is None:
                continue
            for a in g["accesses"]:
                if a["rw"] == "write" and lo <= a["line"] < hi:
                    writes.setdefault(a["state"], []).append(Site(f, g["file"], a["line"]))
            for c in g["calls"]:
                if lo <= c["line"] < hi:
                    if c["status"] == "unresolved":
                        unresolved.append(Site(f, g["file"], c["line"]))
                    called += self.r.call_targets(c)
        reached: set[str] = set()
        for t in called:
            for q in self.region(t):
                reached.add(q)
                g = self.r.fns[q]
                for a in g["accesses"]:
                    if a["rw"] == "write":
                        writes.setdefault(a["state"], []).append(Site(q, g["file"], a["line"]))
                unresolved += [Site(q, g["file"], c["line"]) for c in g["calls"] if c["status"] == "unresolved"]
        return {"writes": writes, "locks": set(), "unresolved": unresolved}

    def span(self, f: str) -> tuple[int, int] | None:
        g = self.r.fns.get(f)
        return (g["start"], g["end"]) if g else None

    def pool_starts(self, context: str) -> list[dict]:
        return []

    def pool_size(self, context: str) -> list:
        return []

    def _line(self, f: str, line: int) -> str:
        g = self.r.fns.get(f, {})
        rel = g.get("file", "")
        if rel not in self._sources:
            try:
                self._sources[rel] = (self.root / rel).read_text(errors="replace").splitlines()
            except OSError:
                self._sources[rel] = []
        lines = self._sources[rel]
        return lines[line - 1].strip() if 0 < line <= len(lines) else ""

    def source_line(self, f: str, line: int) -> str:
        """One stripped source line of ``f`` (public wrapper)."""
        return self._line(f, line)

    def _waitops_of(self, f: str) -> list[dict]:
        return [o for o in self.r.raw.get("shared", {}).get("ops", []) if o.get("function") == f]

    def blocking_at(self, f: str, line: int, _seen: frozenset = frozenset()) -> dict | None:
        for o in self._waitops_of(f):
            if o.get("line") == line and o.get("blocking"):
                return {"how": "call",
                        "what": f"Atomics.{o.get('op')} at {o.get('file')}:{o.get('line')}",
                        "lock": None,
                        "assumption": "Atomics.wait blocks until notified (with a timeout it returns instead: "
                                      "which form this site is, is not checked)"}
        g = self.r.fns.get(f, {})
        for c in g.get("calls", []):
            if c["line"] != line:
                continue
            for t in c.get("targets", []):
                for q in self.region(t):
                    if q in _seen:
                        continue
                    for o in self._waitops_of(q):
                        if o.get("blocking"):
                            return {"how": "via",
                                    "what": f"{c.get('text', '')} -> {q}: Atomics.{o.get('op')} at "
                                            f"{o.get('file')}:{o.get('line')}",
                                    "lock": None,
                                    "assumption": "Atomics.wait blocks until notified (with a timeout it returns "
                                                  "instead: which form this site is, is not checked)"}
        return None

    def guards(self, f: str, line: int) -> list[Guard]:
        """The extractor's guard rows of ``f``'s file whose test lies within ``f`` and whose governed
        lines hold ``line``, innermost (the shortest governed range) first (JavaQueries' shape)."""
        g = self.r.fns.get(self.name(f))
        if g is None:
            return []
        rows = [x for x in (self.r.raw.get("guards") or {}).get(g["file"], [])
                if g["start"] <= x["line"] <= g["end"] and x["gov"][0] <= line <= x["gov"][1]]
        rows.sort(key=lambda x: (x["gov"][1] - x["gov"][0], -x["line"]))
        return [Guard(self.name(f), x["line"], x["end"], x["kind"], x["polarity"], x["text"],
                      list(x["reads"]), list(x["calls"]), x.get("group"), x.get("comm", ""))
                for x in rows]

    def write_sites(self, state: str) -> list[Site]:
        """Every write of ``state`` in the tree (all functions, sorted)."""
        out = [Site(q, f["file"], a["line"]) for q, f in self.r.fns.items() for a in f["accesses"]
               if a["state"] == state and a["rw"] in ("write", "rw")]
        out.sort(key=lambda s: (s.file, s.line, s.function))
        return out

    def callers(self, f: str) -> list[Site]:
        """Resolved call sites targeting ``f`` (caller fn, file, line), sorted."""
        want = self.name(f)
        out = []
        for q, g in self.r.fns.items():
            for c in g["calls"]:
                if want in self.r.call_targets(c):
                    out.append(Site(q, g["file"], c["line"]))
        out.sort(key=lambda s: (s.file, s.line, s.function))
        return out

    def deferred_edges(self) -> list[dict]:
        """The raw deferred edges (kind/method/callback/scheduler/line/file)."""
        return list(self.r.raw.get("deferred", []) or [])

    def awaits(self, f: str) -> list[int]:
        """The await lines of ``f`` (suspension points of a loop task), sorted."""
        return sorted(self.r.fns.get(self.name(f), {}).get("awaits", []))

    def flows(self, a: Site, b: Site) -> Flow:
        return Flow("unknown", "the extractor reads no data flow")


class GoQueries:
    """The queries answered from a Go tree's raw facts: ``JavaQueries``' shape over the shared ``_Raw`` /
    ``_Build`` layer. Goroutines are the contexts (``go`` starts); ``pool_size`` is empty (no pools);
    ``flows`` is unknown (flows only add branch notes, never move verdicts);
    ``guards`` are the select-arm rows (if/switch not yet)."""

    language = "go"

    def __init__(self, root: str | Path, raw: dict | None = None, built: tuple | None = None):
        from .facts.raw import _Build, _Raw
        from .index.go import extract
        self.root = Path(root)
        if built is not None:
            self.r, self.b = built
        else:
            self.r = _Raw(raw if raw is not None else extract(self.root), self.root)
            self.b = _Build(self.r)
        self.ctx = {c.id: c for c in self.b.ctxs}
        self._region: dict[str, list[str]] = {}
        self._locks = {a["lock"] for f in self.r.fns.values() for a in f["acquires"]}
        self._sources: dict[str, list[str]] = {}

    def is_function(self, f: str) -> bool:
        return self.name(f) in self.r.fns

    @staticmethod
    def name(f: str) -> str:
        """A function as the facts name it: a cited literal's ``#`` read back as ``@`` (an ``@`` ends a tag, so
        specs cite ``Run$func#7:6``), else the proposer's ``#<line>`` suffix dropped (no Go name holds ``#``)."""
        return f.replace("#", "@") if "$" in f else f.split("#", 1)[0]

    def contexts(self, f: str) -> set[str]:
        return {cid for cid, (entry, _) in self.b.closures.items() if f in entry}

    def one_thread(self, context: str) -> bool | None:
        c = self.ctx.get(context)
        if c is None or context == "caller":
            return False if context == "caller" else None
        if c.workers == 1:
            return True
        return None                                  # a `go` site may run in a loop: not provably one goroutine

    def entry_locks(self, f: str, context: str) -> frozenset:
        entry = self.b.closures.get(context, ({}, {}))[0]
        return frozenset(entry.get(f, frozenset()))

    def region(self, f: str) -> list[str]:
        """``f`` and every function it reaches over resolved calls."""
        if f not in self._region:
            seen, known, work = [], set(), [f]
            while work:
                q = work.pop()
                if q in known or q not in self.r.fns:
                    continue
                known.add(q)
                seen.append(q)
                for c in self.r.fns[q]["calls"]:
                    work += [g for g in self.r.call_targets(c) if g not in known]
            self._region[f] = seen
        return self._region[f]

    def function_at(self, file: str, line: int) -> str | None:
        """The innermost project function of ``file`` whose lines hold ``line``. A literal starting on the line
        itself does not own it while another function holds it too (the segment rule, Go's ``$func@`` spelling)."""
        hits = [(f["end"] - f["start"], q) for q, f in self.r.fns.items()
                if f["file"] == file and f["start"] <= line <= f["end"]]
        outer = [h for h in hits if f"$func@{line}:" not in h[1]]
        return min(outer or hits)[1] if hits else None

    def held_at(self, f: str, line: int, before: bool = False) -> tuple[frozenset, frozenset]:
        """(The locks surely held at ``line`` of ``f``, the locks perhaps held there): held on entry from every
        context reaching ``f``, or inside an acquisition span of ``f`` that holds the line. ``before``: a goroutine
        parked just before ``line`` runs, so a lock the line itself acquires is not held yet."""
        ctxs = self.contexts(f)
        entry = frozenset.intersection(*[self.entry_locks(f, c) for c in ctxs]) if ctxs else frozenset()
        sure = set(entry)
        maybe = set()
        for a in self.r.fns[f]["acquires"] if f in self.r.fns else []:
            end = a.get("end") or 0
            if before and a["line"] == line:
                continue
            if end and a["line"] <= line <= end:
                sure.add(a["lock"])
            elif not end and a["line"] <= line:
                maybe.add(a["lock"])
        return frozenset(sure), frozenset(maybe - sure)

    def region_locks(self, f: str) -> set[str]:
        return {a["lock"] for q in self.region(f) for a in self.r.fns[q]["acquires"]}

    def lock_names(self, a: dict) -> set[str]:
        """A Go lock answers to its one name (``mutex:Struct.mu``): no Java-style aliasing."""
        return {a["lock"]}

    def interleaving_point(self, a: str, b: str) -> tuple[bool, str]:
        return True, GMM

    def writes(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        return [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
                if a["state"] == state and a["rw"] == "write"]

    def reads(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        return [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
                if a["state"] == state and a["rw"] == "read"]

    def makes_call(self, f: str, call: str) -> CallMatch:
        method = call.rsplit(".", 1)[-1]
        resolved, by_name = [], []
        for q in self.region(f):
            for c in self.r.fns[q]["calls"]:
                ts = self.r.call_targets(c)
                site = Site(q, self.r.fns[q]["file"], c["line"])
                if any(t == call for t in ts):
                    resolved.append(site)
                elif not ts and c.get("method") == method:
                    by_name.append(site)
        if resolved:
            return CallMatch(True, "resolved", resolved)
        if by_name:
            return CallMatch(True, "by method name on an unresolved receiver", by_name)
        return CallMatch(False)

    def unresolved_calls(self, f: str) -> list[Site]:
        return [Site(q, self.r.fns[q]["file"], c["line"]) for q in self.region(f) for c in self.r.fns[q]["calls"]
                if c["status"] == "unresolved"]

    def is_lock(self, state: str) -> bool:
        return self.lock_id(state) in self._locks

    def lock_candidates(self, ref: str) -> set[str]:
        """Every facts lock id a ``@code`` reference could name. None for a reference that is not a mutex, one for an
        exact id, and the locks whose holder ends in the reference's holder. More than one is the case the
        confirmation must call uncertain: the name does not say which lock the step means."""
        if not ref.startswith("mutex:"):
            return set()
        if ref in self._locks:
            return {ref}
        holder = ref[len("mutex:"):]
        return {lid for lid in self._locks
                if lid.startswith("mutex:") and lid[len("mutex:"):].endswith("." + holder)}

    def lock_id(self, ref: str) -> str:
        """The facts' lock id a ``@code`` reference names. A Go mutex is named by its holder, and the facts keep the
        package a struct field or package variable lives in (``mutex:lib.Pool.mu``); a ``mutex:<holder>`` written
        without that prefix (``mutex:Pool.mu``, the form the skill documents) names the one lock id that ends in
        ``.<holder>``. An id written in full is that lock, whatever else ends in its holder (``mutex:gate`` is not
        ``mutex:other.gate``). Ambiguous (two such locks) or unknown: ``ref``."""
        hits = self.lock_candidates(ref)
        return hits.pop() if len(hits) == 1 else ref

    def window(self, segs: list[tuple[str, int, int]]) -> dict:
        """What the segments run, each (function, first line, line after the last): the states written
        (state -> sites), the locks taken or released, and the calls with no known target. A project call made on a
        segment line brings its whole region."""
        writes: dict[str, list[Site]] = {}
        locks: set[str] = set()
        unresolved: list[Site] = []
        called: list[str] = []
        for f, lo, hi in segs:
            g = self.r.fns.get(f)
            if g is None:
                continue
            for a in g["accesses"]:
                if a["rw"] == "write" and lo <= a["line"] < hi:
                    writes.setdefault(a["state"], []).append(Site(f, g["file"], a["line"]))
            for a in g["acquires"]:
                if lo <= a["line"] < hi or lo <= (a.get("end") or 0) < hi:
                    locks |= self.lock_names(a)
            for c in g["calls"]:
                if lo <= c["line"] < hi:
                    if c["status"] == "unresolved":
                        unresolved.append(Site(f, g["file"], c["line"]))
                    called += self.r.call_targets(c)
        reached: set[str] = set()
        for t in called:
            for q in self.region(t):
                reached.add(q)
                g = self.r.fns[q]
                for a in g["accesses"]:
                    if a["rw"] == "write":
                        writes.setdefault(a["state"], []).append(Site(q, g["file"], a["line"]))
                locks |= {a["lock"] for a in g["acquires"]}
                unresolved += [Site(q, g["file"], c["line"]) for c in g["calls"] if c["status"] == "unresolved"]
        return {"writes": writes, "locks": locks, "unresolved": unresolved}

    def span(self, f: str) -> tuple[int, int] | None:
        g = self.r.fns.get(f)
        return (g["start"], g["end"]) if g else None

    def pool_starts(self, context: str) -> list[dict]:
        """Go has no pools (goroutines start bare): always empty."""
        return []

    def pool_size(self, context: str) -> list:
        """Go has no pools: always empty."""
        return []

    def _line(self, file: str, line: int) -> str:
        if file not in self._sources:
            try:
                self._sources[file] = (self.root / file).read_text(errors="replace").splitlines()
            except OSError:
                self._sources[file] = []
        src = self._sources[file]
        return src[line - 1] if 0 < line <= len(src) else ""

    def _chanops_at(self, f: str, line: int) -> list[dict]:
        """The extractor's channel rows of ``f`` on ``line`` (send/recv/select/close with its value)."""
        return [o for o in self._chanops_of(f) if o.get("line") == line]

    def _chanops_of(self, f: str) -> list[dict]:
        """The extractor's channel rows of ``f``."""
        return [o for o in self.r.raw.get("channels", {}).get("ops", []) if o.get("function") == f]

    @staticmethod
    def _chan_assumption(o: dict) -> str:
        return (f"channel {o['kind']} blocks unless the channel is closed or has room (buffered room, "
                "a ready peer, a timeout arm: not checked)")

    @staticmethod
    def _select_assumption() -> str:
        return ("a select with no default arm blocks until a case is ready, unless the channels are closed "
                "or a timeout arm fires (not checked)")

    def blocking_at(self, f: str, line: int, _seen: frozenset = frozenset()) -> dict | None:
        """What ``f`` blocks in at ``line``, or None: ``{"how", "what", "lock", "assumption"}``.

        - ``lock``: a mutex acquisition there (``TryLock`` returns, so it is not one);
        - ``call``: a channel send/recv, a default-less select, or a ``WaitGroup.Wait`` — each with the stated
          assumption (a closed or roomy channel, a bare counter: not checked);
        - ``via``: a call into the project there whose region makes any of those.
        A select with a default arm never blocks, so it is None (sound)."""
        g = self.r.fns.get(f)
        if g is None:
            return None
        if "TryLock(" not in self._line(g["file"], line):
            for a in g["acquires"]:
                if a["line"] == line:
                    return {"how": "lock", "what": f"enters {a['lock']}", "lock": a["lock"], "assumption": None}
        for o in self._chanops_at(f, line):
            if o.get("kind") in ("send", "recv"):
                return {"how": "call", "what": f"channel {o['kind']} {o.get('value', '?')}", "lock": None,
                        "assumption": self._chan_assumption(o)}
            if o.get("kind") == "select" and not o.get("default"):
                return {"how": "call", "what": "select with no default arm", "lock": None,
                        "assumption": self._select_assumption()}
        for c in g["calls"]:
            if c["line"] != line:
                continue
            if c.get("method") == "Wait" and (c.get("rtype") or "").rsplit(".", 1)[-1] == "WaitGroup":
                return {"how": "call", "what": c["text"], "lock": None,
                        "assumption": f"{c['text']} blocks while the WaitGroup counter is positive (not checked)"}
            for t in self.r.call_targets(c) if c.get("status") == "proj" else []:
                for q in self.region(t):
                    if q in _seen:
                        continue
                    for a in self.r.fns[q]["acquires"]:
                        if "TryLock(" not in self._line(self.r.fns[q]["file"], a["line"]):
                            return {"how": "via", "what": f"{c['text']} -> {q} enters {a['lock']}",
                                    "lock": a["lock"], "assumption": None}
                    for o in self._chanops_of(q):
                        if o.get("kind") in ("send", "recv"):
                            return {"how": "via",
                                    "what": f"{c['text']} -> {q}: channel {o['kind']} {o.get('value', '?')}",
                                    "lock": None, "assumption": self._chan_assumption(o)}
                        if o.get("kind") == "select" and not o.get("default"):
                            return {"how": "via", "what": f"{c['text']} -> {q}: select with no default arm",
                                    "lock": None, "assumption": self._select_assumption()}
                    for d in self.r.fns[q]["calls"]:
                        if d.get("method") == "Wait" and (d.get("rtype") or "").rsplit(".", 1)[-1] == "WaitGroup":
                            return {"how": "via", "what": f"{c['text']} -> {q}: {d['text']}", "lock": None,
                                    "assumption": (f"{d['text']} blocks while the WaitGroup counter is positive "
                                                   "(not checked)")}
        return None

    def guards(self, f: str, line: int) -> list[Guard]:
        """Select guard rows of ``f``'s file governing ``line``, innermost first (if/switch
        guards are not read yet)."""
        g = self.r.fns.get(self.name(f))
        if g is None:
            return []
        rows = [x for x in (self.r.raw.get("guards") or {}).get(g["file"], [])
                if g["start"] <= x["line"] <= g["end"] and x["gov"][0] <= line <= x["gov"][1]]
        rows.sort(key=lambda x: (x["gov"][1] - x["gov"][0], -x["line"]))
        return [Guard(self.name(f), x["line"], x["end"], x["kind"], x["polarity"], x["text"],
                      list(x["reads"]), list(x["calls"]), x.get("group"), x.get("comm", ""))
                for x in rows]

    def chanops(self, f: str) -> list[dict]:
        """The extractor's channel rows of ``f`` (public wrapper)."""
        return self._chanops_of(f)

    def select_arms(self, f: str, group: int) -> list[Guard]:
        """Every arm row of one select statement (any gov)."""
        g = self.r.fns.get(self.name(f))
        if g is None:
            return []
        rows = [x for x in (self.r.raw.get("guards") or {}).get(g["file"], [])
                if x.get("group") == group]
        return [Guard(self.name(f), x["line"], x["end"], x["kind"], x["polarity"], x["text"],
                      list(x["reads"]), list(x["calls"]), x.get("group"), x.get("comm", ""))
                for x in rows]

    def flows(self, a: Site, b: Site) -> Flow:
        """Unknown — the extractor reads no defs. Flows only add branch notes, never move verdicts."""
        return Flow("unknown", why="the Go extractor reads no value-flow rows")


class LeanQueries:
    """The queries answered from a Lean tree's raw facts: ``GoQueries``' shape over the shared ``_Raw`` /
    ``_Build`` layer. Tasks are the contexts (``task`` starts); ``pool_size`` is empty (no pools);
    ``blocking_at`` answers task joins (``task_joins`` rows) by function; ``flows`` is unknown
    (flows only add branch notes, never move verdicts); ``guards`` are empty (match/if not yet).
    Access rows are declaration-granular, so windows span whole declarations and degrade gracefully."""

    language = "lean"

    def __init__(self, root: str | Path, raw: dict | None = None, built: tuple | None = None):
        from .facts.raw import _Build, _Raw
        from .index.lean import extract
        self.root = Path(root)
        if built is not None:
            self.r, self.b = built
        else:
            self.r = _Raw(raw if raw is not None else extract(self.root), self.root)
            self.b = _Build(self.r)
        self.ctx = {c.id: c for c in self.b.ctxs}
        self._region: dict[str, list[str]] = {}
        self._locks = {a["lock"] for f in self.r.fns.values() for a in f["acquires"]}
        self._sources: dict[str, list[str]] = {}

    def is_function(self, f: str) -> bool:
        return self.name(f) in self.r.fns

    @staticmethod
    def name(f: str) -> str:
        """A function as the facts name it: the proposer's ``#<line>`` suffix dropped (no Lean name
        holds ``#``)."""
        return f.split("#", 1)[0]

    def contexts(self, f: str) -> set[str]:
        return {cid for cid, (entry, _) in self.b.closures.items() if f in entry}

    def one_thread(self, context: str) -> bool | None:
        c = self.ctx.get(context)
        if c is None or context == "caller":
            return False if context == "caller" else None
        if c.workers == 1:
            return True
        return None                                  # a Task site may run in a loop: not provably one task

    def entry_locks(self, f: str, context: str) -> frozenset:
        entry = self.b.closures.get(context, ({}, {}))[0]
        return frozenset(entry.get(f, frozenset()))

    def region(self, f: str) -> list[str]:
        """``f`` and every function it reaches over resolved calls."""
        if f not in self._region:
            seen, known, work = [], set(), [f]
            while work:
                q = work.pop()
                if q in known or q not in self.r.fns:
                    continue
                known.add(q)
                seen.append(q)
                for c in self.r.fns[q]["calls"]:
                    work += [g for g in self.r.call_targets(c) if g not in known]
            self._region[f] = seen
        return self._region[f]

    def function_at(self, file: str, line: int) -> str | None:
        """The innermost project function of ``file`` whose lines hold ``line``."""
        hits = [(f["end"] - f["start"], q) for q, f in self.r.fns.items()
                if f["file"] == file and f["start"] <= line <= f["end"]]
        return min(hits)[1] if hits else None

    def held_at(self, f: str, line: int, before: bool = False) -> tuple[frozenset, frozenset]:
        """(The locks surely held at ``line`` of ``f``, the locks perhaps held there): held on entry from every
        context reaching ``f``, or inside an acquisition span of ``f`` that holds the line (the Lean extractor
        emits no acquisitions in v0, so entry only)."""
        ctxs = self.contexts(f)
        entry = frozenset.intersection(*[self.entry_locks(f, c) for c in ctxs]) if ctxs else frozenset()
        sure = set(entry)
        maybe = set()
        for a in self.r.fns[f]["acquires"] if f in self.r.fns else []:
            end = a.get("end") or 0
            if before and a["line"] == line:
                continue
            if end and a["line"] <= line <= end:
                sure.add(a["lock"])
            elif not end and a["line"] <= line:
                maybe.add(a["lock"])
        return frozenset(sure), frozenset(maybe - sure)

    def region_locks(self, f: str) -> set[str]:
        return {a["lock"] for q in self.region(f) for a in self.r.fns[q]["acquires"]}

    def lock_names(self, a: dict) -> set[str]:
        """A Lean lock answers to its one name: no aliasing."""
        return {a["lock"]}

    def interleaving_point(self, a: str, b: str) -> tuple[bool, str]:
        return True, LMM

    def writes(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        return [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
                if a["state"] == state and a["rw"] == "write"]

    def reads(self, f: str, state: str) -> list[Site]:
        region = self.region(f)
        return [Site(q, self.r.fns[q]["file"], a["line"]) for q in region for a in self.r.fns[q]["accesses"]
                if a["state"] == state and a["rw"] == "read"]

    def makes_call(self, f: str, call: str) -> CallMatch:
        method = call.rsplit(".", 1)[-1]
        resolved, by_name = [], []
        for q in self.region(f):
            for c in self.r.fns[q]["calls"]:
                ts = self.r.call_targets(c)
                site = Site(q, self.r.fns[q]["file"], c["line"])
                if any(t == call for t in ts):
                    resolved.append(site)
                elif not ts and c.get("method") == method:
                    by_name.append(site)
        if resolved:
            return CallMatch(True, "resolved", resolved)
        if by_name:
            return CallMatch(True, "by method name on an unresolved receiver", by_name)
        return CallMatch(False)

    def unresolved_calls(self, f: str) -> list[Site]:
        return [Site(q, self.r.fns[q]["file"], c["line"]) for q in self.region(f) for c in self.r.fns[q]["calls"]
                if c["status"] == "unresolved"]

    def is_lock(self, state: str) -> bool:
        return state in self._locks

    def window(self, segs: list[tuple[str, int, int]]) -> dict:
        """What the segments run, each (function, first line, line after the last): the states written
        (state -> sites), the locks taken or released, and the calls with no known target. A project call made on a
        segment line brings its whole region. Segments widen to their function: access rows are
        declaration-granular, so a line window could never meet them; matching is same-function
        (disclosed in ``LIMITS["lean"]``)."""
        wide = []
        for f, lo, hi in segs:
            g = self.r.fns.get(f)
            wide.append((f, g["start"], g["end"] + 1) if g else (f, lo, hi))
        segs = wide
        writes: dict[str, list[Site]] = {}
        locks: set[str] = set()
        unresolved: list[Site] = []
        called: list[str] = []
        for f, lo, hi in segs:
            g = self.r.fns.get(f)
            if g is None:
                continue
            for a in g["accesses"]:
                if a["rw"] == "write" and lo <= a["line"] < hi:
                    writes.setdefault(a["state"], []).append(Site(f, g["file"], a["line"]))
            for a in g["acquires"]:
                if lo <= a["line"] < hi or lo <= (a.get("end") or 0) < hi:
                    locks |= self.lock_names(a)
            for c in g["calls"]:
                if lo <= c["line"] < hi:
                    if c["status"] == "unresolved":
                        unresolved.append(Site(f, g["file"], c["line"]))
                    called += self.r.call_targets(c)
        reached: set[str] = set()
        for t in called:
            for q in self.region(t):
                reached.add(q)
                g = self.r.fns[q]
                for a in g["accesses"]:
                    if a["rw"] == "write":
                        writes.setdefault(a["state"], []).append(Site(q, g["file"], a["line"]))
                locks |= {a["lock"] for a in g["acquires"]}
                unresolved += [Site(q, g["file"], c["line"]) for c in g["calls"] if c["status"] == "unresolved"]
        return {"writes": writes, "locks": locks, "unresolved": unresolved}

    def span(self, f: str) -> tuple[int, int] | None:
        g = self.r.fns.get(f)
        return (g["start"], g["end"]) if g else None

    def pool_starts(self, context: str) -> list[dict]:
        """Lean has no pools (tasks start bare): always empty."""
        return []


    def pool_size(self, context: str) -> list:
        """Lean has no pools: always empty."""
        return []

    def _line(self, file: str, line: int) -> str:
        if file not in self._sources:
            try:
                self._sources[file] = (self.root / file).read_text(errors="replace").splitlines()
            except OSError:
                self._sources[file] = []
        src = self._sources[file]
        return src[line - 1] if 0 < line <= len(src) else ""

    def _joinops_of(self, f: str) -> list[dict]:
        """The extractor's task-join rows of ``f`` (``Task.get``, ``IO.wait``, ``IO.waitAny``)."""
        return [o for o in self.r.raw.get("task_joins", []) if o.get("function") == f]

    @staticmethod
    def _join_assumption(f: str, line: int) -> str:
        return ("a task join blocks until its task finishes (returns at once on a finished task: not checked); "
                f"rows are declaration-granular, so the join is in {f}, not necessarily at line {line} "
                "(not checked)")

    def blocking_at(self, f: str, line: int, _seen: frozenset = frozenset()) -> dict | None:
        """What ``f`` blocks in, or None: ``{"how", "what", "lock", "assumption"}``.

        - ``call``: a task join in ``f`` (``Task.get``, ``IO.wait``, ``IO.waitAny``);
        - ``via``: a project call in ``f`` whose region joins.
        Rows are declaration-granular (see ``window``), so joins match by function, never by line; the
        assumption records both that and the finished-task return."""
        name = self.name(f)
        for j in self._joinops_of(name):
            return {"how": "call", "what": f"{j['text']} {j.get('value', '?')} in {name}", "lock": None,
                    "assumption": self._join_assumption(name, line)}
        g = self.r.fns.get(name)
        if g is None:
            return None
        for c in g["calls"]:
            for t in self.r.call_targets(c) if c.get("status") == "proj" else []:
                for q in self.region(t):
                    if q in _seen:
                        continue
                    for j in self._joinops_of(q):
                        return {"how": "via", "what": f"{c['text']} -> {q}: {j['text']} {j.get('value', '?')}",
                                "lock": None, "assumption": self._join_assumption(q, line)}
        return None

    def guards(self, f: str, line: int) -> list[Guard]:
        """Empty in v0: match/if guards are not read yet."""
        return []

    def flows(self, a: Site, b: Site) -> Flow:
        """Unknown — the extractor reads no defs. Flows only add branch notes, never move verdicts."""
        return Flow("unknown", why="the Lean extractor reads no value-flow rows")


class PythonQueries:
    """The queries answered from the Python engine: ``code`` is ``confirm._Code`` (the index, the facts and their
    engine). ``interleaving_point`` is not answered here: ``confirm.py``'s bytecode switch analysis decides it."""
    language = "python"

    def __init__(self, code):
        self.code, self.facts = code, code.facts

    def is_function(self, f: str) -> bool:
        return f in self.code.fns

    def contexts(self, f: str) -> set[str]:
        return set(self.facts.contexts_reaching(f))

    def one_thread(self, context: str) -> bool | None:
        from .confirm import _started_once
        ctx = self.facts.context(context)
        if ctx is None:
            return None
        return True if _started_once(self.code, ctx)[0] else None

    def entry_locks(self, f: str, context: str) -> frozenset:
        return frozenset(self.facts.contexts_reaching(f).get(context, frozenset()))

    def region(self, f: str) -> list[str]:
        return [f] + sorted(self.code.callees(f) - {f})

    def region_locks(self, f: str) -> set[str]:
        return {a[0] if isinstance(a, tuple) else a for q in self.region(f) for a in self.facts.acquisitions(q)}

    def held_at(self, f: str, line: int) -> tuple[frozenset, frozenset]:
        ctxs = self.contexts(f)
        entry = frozenset.intersection(*[self.entry_locks(f, c) for c in ctxs]) if ctxs else frozenset()
        return frozenset(entry | self.facts.locks_at(f, line)), frozenset()

    def function_at(self, file: str, line: int) -> str | None:
        return self.facts.function_at(file, line)

    def interleaving_point(self, a: str, b: str) -> tuple[bool | None, str]:
        return None, "decided by confirm.py's bytecode switch analysis (the GIL's switch points), not this interface"

    def writes(self, f: str, state: str) -> list[Site]:
        fns = self.code.fns
        return [Site(q, fns[q].get("file", ""), a["line"]) for q in self.region(f) for a in self.code.accesses(q)
                if a["state"] == state and a["rw"] == "write"]

    def reads(self, f: str, state: str) -> list[Site]:
        fns = self.code.fns
        return [Site(q, fns[q].get("file", ""), a["line"]) for q in self.region(f) for a in self.code.accesses(q)
                if a["state"] == state and a["rw"] == "read"]

    def makes_call(self, f: str, call: str) -> CallMatch:
        method = call.rsplit(".", 1)[-1]
        resolved, by_name = [], []
        for q in self.region(f):
            for c in self.code.fns.get(q, {}).get("calls", []):
                site = Site(q, self.code.fns[q].get("file", ""), c["line"])
                if call in c["targets"]:
                    resolved.append(site)
                elif not c["targets"] and str(c.get("text", "")).rstrip(")").split("(")[0].endswith("." + method):
                    by_name.append(site)
        if resolved:
            return CallMatch(True, "resolved", resolved)
        if by_name:
            return CallMatch(True, "by method name on an unresolved receiver", by_name)
        return CallMatch(False)

    def unresolved_calls(self, f: str) -> list[Site]:
        return [Site(q, self.code.fns[q].get("file", ""), c["line"]) for q in self.region(f)
                for c in self.code.fns.get(q, {}).get("calls", []) if c["status"] == "unresolved"]

    def is_lock(self, state: str) -> bool:
        from .confirm import _is_lock
        cls, _, attr = state.rpartition(".")
        return bool(cls) and _is_lock(self.code, {cls}, attr)

    def _fn_node(self, f: str):
        """``f``'s def node and its file's source, from the index; None when the index has no such def."""
        import ast
        index = self.code.index
        sym = index.symbols.get(f)
        if sym is None or sym.kind not in ("function", "method"):
            return None
        tree = index.source_ast(sym.file)
        name = f.rsplit(".", 1)[-1]
        node = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.name == name and sym.start <= n.lineno <= sym.end), None)
        if node is None:
            return None
        try:
            src = (Path(index.root) / sym.file).read_text(errors="replace")
        except OSError:
            src = None
        return node, src

    def flows(self, a: Site, b: Site) -> Flow:
        """Does the value read at ``a`` reach the write at ``b`` (``index.guards.flows_between``)? Within one
        function only; ``b``'s state is the state written there."""
        got = self._fn_node(b.function)
        if got is None:
            return Flow("unknown", why=f"no definition of {b.function} in the index")
        import ast
        from .index.guards import accessors, returners
        fn = got[0]
        cls = next((n for n in ast.walk(self.code.index.source_ast(self.code.index.symbols[b.function].file))
                    if isinstance(n, ast.ClassDef) and any(isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                                                           and m.name == fn.name and m.lineno == fn.lineno
                                                           for m in n.body)), None)
        getters, setters = accessors(cls) if cls is not None else ({}, {})
        if cls is not None:
            getters = {**returners(cls), **getters}       # a returner's call reads its field, as a getter's
        states = [x["state"] for x in self.code.accesses(b.function) if x["rw"] == "write" and x["line"] == b.line]
        if a.function != b.function:
            return self._flows_through_call(a, b, fn, states, getters, setters)
        if not states:                         # a setter called on the line writes its field
            line_calls = [n for n in ast.walk(got[0]) if isinstance(n, ast.Call) and getattr(n, "lineno", 0) == b.line
                          and isinstance(n.func, ast.Attribute) and n.func.attr in setters]
            if not line_calls:
                return Flow("unknown", why=f"the facts record no write on line {b.line} of {b.function}")
            return flows_between(got[0], a.line, b.line, setters[line_calls[0].func.attr], getters, setters)
        return flows_between(got[0], a.line, b.line, "self." + states[0].rsplit(".", 1)[-1], getters, setters)

    def _flows_through_call(self, a: Site, b: Site, fn_b, states: list[str], getters, setters) -> Flow:
        """The read in ``a``'s function, the write in ``fn_b``, carried by an argument of the one ``self.m(...)``
        call between them (``index.guards.flows_through_call``)."""
        import ast
        from .index.guards import _calls, _reads, flow_rows
        from .index.guards import _self_call as _self_call_name
        got = self._fn_node(a.function)
        if got is None or not states:
            return Flow("unknown", why="the read and the write are in different functions, and no call joins them")
        fn_a = got[0]

        def self_calls(fn, method):
            return [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "self" and n.func.attr == method]

        def calls_to(fn, method):
            found = self_calls(fn, method)
            if any(n.keywords or any(isinstance(x, ast.Starred) for x in n.args) for n in found):
                return None
            return [(n.lineno, [(_reads(x), _calls(x)) for x in n.args]) for n in found]
        method = b.function.rsplit(".", 1)[-1]
        params = [x.arg for x in fn_b.args.args][1:]
        reads = {"self." + x["state"].rsplit(".", 1)[-1] for x in self.code.accesses(a.function)
                 if x["rw"] in ("read", "rw") and x["line"] == a.line}
        if not reads:                  # a local defined on the line by a returner's call reads its field
            reads = {getters[m] for n in ast.walk(fn_a) if isinstance(n, ast.Assign) and n.lineno == a.line
                     for m in [_self_call_name(n.value)] if m in getters}
        if not reads:
            return Flow("unknown", why=f"the facts record no read on line {a.line} of {a.function}")
        written = {"self." + states[0].rsplit(".", 1)[-1]}
        if not self_calls(fn_a, method):
            # a chain of ``self.m(...)`` calls within the class, down to the write's function
            cls = b.function.rsplit(".", 1)[0]
            if a.function.rsplit(".", 1)[0] != cls:
                return Flow("unknown", why="the read and the write are in different classes")

            def callees(f):
                got_f = self._fn_node(f)
                return [f"{cls}.{n.func.attr}" for n in ast.walk(got_f[0]) if got_f is not None and
                        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                        and n.func.value.id == "self" and self._fn_node(f"{cls}.{n.func.attr}") is not None] \
                    if got_f is not None else []
            mids = unique_chain(a.function, b.function, callees)
            if mids is None:
                return Flow("unknown", why=f"no one chain of at most three calls joins {a.function} to {b.function}")
            middles = []
            for m, nxt in zip(mids, mids[1:] + [b.function]):
                fm = self._fn_node(m)[0]
                cs = calls_to(fm, nxt.rsplit(".", 1)[-1])
                if cs is None:
                    return Flow("unknown", why=f"a call in {m} passes keyword or starred arguments")
                middles.append({"rows": flow_rows(fm, getters, setters), "start": fm.lineno,
                                "params": [x.arg for x in fm.args.args][1:], "calls": cs})
            first = calls_to(fn_a, mids[0].rsplit(".", 1)[-1])
            if first is None:
                return Flow("unknown", why=f"a call in {a.function} passes keyword or starred arguments")
            return flows_through_chain(flow_rows(fn_a, getters, setters), a.line, reads, first, middles,
                                       {"rows": flow_rows(fn_b, getters, setters), "start": fn_b.lineno,
                                        "params": params, "write_line": b.line, "written": written})
        calls = calls_to(fn_a, method)
        if calls is None:
            return Flow("unknown", why=f"a call to {method} passes keyword or starred arguments")
        return flows_through_call(flow_rows(fn_a, getters, setters), a.line, reads, calls,
                                  flow_rows(fn_b, getters, setters), fn_b.lineno, params, b.line, written)

    def guards(self, f: str, line: int) -> list[Guard]:
        """The branch tests deciding whether ``line`` of ``f`` runs, innermost first (``index.guards``)."""
        got = self._fn_node(f)
        return guards_at(got[0], line, name=f, src=got[1]) if got is not None else []


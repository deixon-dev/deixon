"""dxfacts, the raw layer: what a language's extractor emits,
turned into the output layer (``contract.Inputs``) by code that knows no language.

A raw document (``dxfacts_raw`` 1) has ``files`` (path, package, parse error), ``classes`` (name, file, module, kind,
lines, public, bases, fields), ``functions`` (q, class, file, module, kind, lines, public, static, digest; their
``calls`` with resolved targets and the locks held at the call, ``accesses`` with state key, read/write, via, the
locks held, receiver, and the sync / volatile / final / static / construction flags, and ``acquires``), ``starts``
(kind ``thread`` or ``pool``, target functions, the starting function, line, text, workers) and ``imports``.
Version 2 adds ``vars`` (Go package-level variables: name, package, file, line, type, public) and the
v2 row keys the Python emitter fills (see ``pyemit``); ``READ_VERSIONS`` reads both.

What this module adds, the same for every language:

- **dispatch**: a call of ``C.m`` also reaches ``D.m`` of every project subclass ``D`` of ``C`` that defines ``m``;
- **contexts**: ``caller`` (every public function), one thread context per distinct set of start targets, a pool
  context (``handoff`` "pool", ``workers`` 1 when every start says so) per executor target set;
- **closures**: per context the functions it reaches over call edges, each with its entry lockset, the
  intersection over the call sites of (the caller's entry lockset | the locks held at the site);
- **pairing**: two accesses of one state item conflict when they are in different contexts, at least one writes,
  their locksets (entry | held) do not intersect, and they are not both internally synchronised (nor a
  synchronised call against a plain load of the field holding the object), nor two single accesses
  of a ``volatile`` field outside any read-then-write. Construction and ``final``
  accesses are not live. Within a pool context of several workers, and among the caller's accesses, the pairs of
  the Python engine's ``_caller_pairs``: writes, the reads of read-then-writes, and iterations;
- **candidates** as the Python engine forms them (``cross-context``; else ``caller-read-then-write`` or
  ``caller-caller`` with a sharing question), sampled and scored with the same rules;
- the **index** (packages as modules, one module symbol per file unless a class has that name, classes and
  functions as symbols, bundles from ``_package_bundles``), and the ``_derived`` tables the output layer defines.

The memory model is the language's: ``gil`` is "reachable" for every candidate (no interpreter lock: any
interleaving is possible), with that said in ``gil_note``.

Parity with the Python engine: candidates, questions, contexts, functions, intent, mro,
subclasses, containers, handoffs and the index are populated for Java as for Python. Four gaps are by design:
``state_aliases`` / ``may_aliases`` are the Python engine's internal fixpoint with no external consumer;
``assumption`` carries the GIL text but ``confirm`` only reads it for CPython runtimes (the extractor always emits
``"language": "java"``, so Java facts never take the ``unknown`` branch); ``unresolved_accesses`` is hardcoded 0
with no consumer outside one Python calibration script; ``asyncio`` / ``ctypes`` / process fields are Python-only
concepts. Two gaps are closable follow-ups, each a behavior change to be measured on its own: ``docstring_claims`` is
always empty (the extractor emits no doc comments, while ``claims_thread_safety`` would apply to them as-is) and
``blocking_transitive`` is always empty (no transitive closure over the Java ``blocking`` rows yet), so the
waits ranking signal beyond one call edge and caller-claim evidence are Python-only today.
"""
from __future__ import annotations

import hashlib
import re
import sys
import time
from pathlib import Path

from .. import memguard, progress
from ..index.concurrency import Access, Candidate, ConcurrencyFacts, Context, Question, Window
from ..index.python import CodeIndex, Module, Symbol, _package_bundles
from ..index.structure import go_structural, java_structural, lean_structural
from ..review.preconditions import java_preconditions
from .contract import Inputs, _dec

RAW_VERSION = 1
#: raw documents this engine reads. v1 is what the Java/Go
#: extractors emit; v2 (additive keys) is what the Python emitter emits.
#: Every v2-only key is read with a default, so v1 documents behave
#: byte-identically with or without this tuple. v3 is what the Lean
#: text reader emits (same shape, weak grade via ``provenance``): its
#: own version so older engines refuse it rather than misread weak
#: facts as full.
READ_VERSIONS = (1, 2, 3)
#: distinct values kept per top-level ``resolve`` call (a fixed constant, never an environment knob: precision must
#: not vary from one run to the next). Inner calls are path-sensitive (``seen``), so no exact memoization bounds
#: them; past this many values the answer degrades to "?" (unknown), the direction that misses nothing,
#: and the call is counted in ``_Raw.resolve_caps`` (reported, never silent).
MAX_RESOLVE_VALUES = 5000
#: call rows one chain walk may visit before it fails closed (tails B2, §3.2 clause 4: the step budget beside
#: the bound — a fixed constant, never an environment knob; fixtures visit dozens, so exhaustion means a hostile
#: shape, and the walk refuses it rather than running on).
_CHAIN_BUDGET = 100000
GIL_NOTE = {"java": "Java has no interpreter lock: the memory model allows any interleaving between the two "
                    "accesses unless a lock, a volatile or another happens-before edge orders them",
             "go": "Go has no interpreter lock: the memory model allows any interleaving between the two accesses "
                   "unless a lock, a channel operation or another happens-before edge orders them",
             "node": "Node has no interpreter lock: worker threads run on separate heaps (only SharedArrayBuffers "
                     "and workerData cross them); the main thread is one cooperative event loop",
             "lean": "Lean has no interpreter lock: Tasks run on multiple OS threads, so any interleaving between "
                    "the two accesses is possible unless a Task join, an atomic or another happens-before edge "
                    "orders them"}
LIMITS = {"java": [
    "v0: overloaded methods are merged into one function per name and class",
    "v0: no happens-before edges (Thread.start/join, executor submit/get, latches), no allocation sites, no "
    "final-field or volatile piggybacking; volatile accesses are recorded and still paired",
    "v0: lambdas, anonymous classes and method references are synthetic functions reached only from where "
    "they are created or started",
    "v0: reflection and dependency injection are not seen; state outside Java fields is invisible",
], "go": [
    "v0: no channel/select facts and no happens-before edges; channel-ordered pairs may be missed or "
    "over-reported until the channel rows land",
    "v0: no guards, no preconditions",
    "v0: func literals are synthetic functions reached only from where they are created or started",
    "v0: interfaces, generics, reflection, cgo and build-tagged files are not seen",
    "v0: package-level var initialisers are not walked; access receivers are unknown (no ownership)",
], "node": [
    "v0: race pairing is scoped to what workers really share (separate heaps; one cooperative main loop)",
    "v0: process starts (child_process/cluster) form no contexts; worker entries resolve file-to-$init only",
    "v0: no happens-before edges; promise chains beyond .then and callbacks other than timers, "
    "event handlers (.on/.once/addListener) and error-first callbacks are not modeled (the last two are "
    "deferral edges)",
    "v0: computed require()/import() specifiers, eval and generated code are not seen",
], "lean": [
    "v0: call/access/start rows are declaration-granular (elaborated terms carry no spans); "
    "confirm windows widen to whole functions",
    "v0: ref identity is spelling-based (the s-expression of the ref argument), not aliasing",
    "v0: join rows are unpaired (no happens-before edges); proof-term edges included (erasure unmodeled)",
    "v0: private declarations, recursors and quotients are not modeled",
    "v0: structural track is structures-only (parent-link + invariant-doc); co-write needs update attribution",
    "v0: calls name project targets only (no unresolved-call rows, so no unknown-call uncertainty)",
]}
#: appended to the Lean limits when the facts were read as text (weak
#: grade): proposes only, and every weakness that shapes reading them
LEAN_TEXT_LIMITS = [
    "text-weak: proposes only; confirmation and absence claims need elaborated (person-exported) facts",
    "text-weak: names resolve by spelling (shadowing conflates, generated code invisible)",
    "text-weak: ref identity is the receiver-name spelling; joins are not rows; `variable` Ref binders apply file-wide; Ref types with parentheses are missed in `(...)` binders only",
    "text-weak: trust lists spot words (never absence); sorry outside named declarations is unattributed, no transitive users",
    "text-weak: nested where-definitions are missed; lines with antiquotations (`$x`, `$(...)`) are skipped as macro templates; string interpolation with quotes may mis-split spans",
    "text-weak: same-name declarations across files shadow (last file wins); shadowed rows counted",
    "text-weak: spawn targets resolve to the action head on the same line (closures miss)",
    "text-weak: calls/accesses/spawns come from named declaration spans only; anonymous blocks, metacommands and `#...` lines contribute trust spots, not edges",
]
#: source suffix per raw language, for ``_index`` dotted names
_SUFFIX = {"java": (".java",), "go": (".go",),
           "node": (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"),
           "lean": (".lean",)}
_PRIO = {"thread": 0, "caller": 2, "callback": 3}
# library interfaces whose methods the library calls on its own thread, by knowledge: type (or type prefix, for
# nested ones) -> the methods (None: every method of the implementing class)
CALLBACK_TYPES = {"org.apache.zookeeper.Watcher": ("process",), "org.apache.zookeeper.AsyncCallback.": ("processResult",),
                  "java.util.EventListener": None}
CALLBACK_SUFFIXES = ("Listener", "Callback", "Watcher")      # by name, confidence "structure+name"
#: The pinned JDK SAM table (§3 condition 2; each row sourced to the JDK javadoc): a declared parameter type ->
#: the SAM's method name. The Walker prerequisite (§3A.0) carries the same six for shape elimination; each row
#: has its placing fixture. A custom functional interface is not here and fails closed.
PINNED_SAMS = {"java.lang.Runnable": "run", "java.util.function.Supplier": "get",
               "java.util.concurrent.Callable": "call", "java.util.function.Consumer": "accept",
               "java.util.function.Function": "apply", "java.util.function.Predicate": "test"}
#: The pinned ext-carrier table (tails A1): a library (``rtype``, ``method``) the JDK contract proves runs its
#: argument synchronously, on the spot, before returning -> (arity, body index, SAM type, SAM method). All rows
#: are arity 1 with the body at index 0; each row carries its contract sentence verbatim, and its placing
#: fixture. Anything this table does not name fails closed to today's refusal.
PINNED_EXT_CARRIERS = {
    # "If a value is present, performs the given action with the value, otherwise does nothing."
    ("java.util.Optional", "ifPresent"): (1, 0, "java.util.function.Consumer", "accept"),
    # "If a value is present, returns the value, otherwise returns the result produced by the supplying function."
    ("java.util.Optional", "orElseGet"): (1, 0, "java.util.function.Supplier", "get"),
    # "If a value is present, returns the value, otherwise throws an exception produced by the exception
    # supplying function."
    ("java.util.Optional", "orElseThrow"): (1, 0, "java.util.function.Supplier", "get"),
}


def _resolve_sam_type(t: str, imports: list) -> str | None:
    """The pinned SAM type ``t`` names, or None. The match is qualified-first; as-written only with import
    resolution, never bare simple-name equality.

    The spelling is written in the carrier target's declaration, so ``imports`` are the target's file's: a
    single-type import names it exactly, else the SAM package's on-demand import does — the tree compiles, so no
    other package the file imports declares the same simple name beside it, and a project type of that name would
    have been qualified at emission. A bare name with no matching import matches nothing.
    """
    if t in PINNED_SAMS:
        return t
    if not t or "." in t:
        return None
    single = [im.removeprefix("static ") for im in imports if not im.endswith(".*")]
    for pinned in PINNED_SAMS:
        if pinned.rsplit(".", 1)[-1] != t:
            continue
        if pinned in single:
            return pinned
        pkg = pinned.rsplit(".", 1)[0]
        if f"{pkg}.*" in imports and not any(s.rsplit(".", 1)[-1] == t for s in single):
            return pinned
    return None


#: The public methods of ``java.lang.Object`` as (name, arity) pairs: a member with one of these signatures does
#: not count toward an interface's abstract total (JLS 9.8, the functional-interface rule). The rows carry arity,
#: not parameter types, so the match is name-plus-arity — the tightest the rows allow.
_OBJECT_METHODS = frozenset({("equals", 1), ("getClass", 0), ("hashCode", 0), ("notify", 0),
                             ("notifyAll", 0), ("toString", 0), ("wait", 0), ("wait", 1), ("wait", 2)})


def _resolve_project_sam(type: str, model) -> tuple | None:
    """The (sam_type, sam_method) pair for a project-declared SAM type, or None.

    A project type proves single iff ALL of these hold: (1) it is an interface in the project's classes — classes,
    enums and annotations fail closed; (2) the abstract member *names* — non-static abstract members of the
    interface closure, ``_OBJECT_METHODS`` signatures aside — are exactly one (zero proves nothing, two or more is
    ambiguity); (3) each abstract member row's own span holds exactly one Guards ``params`` row, counted as a list,
    so merged overloads fail the count while an override in a subinterface (two rows, two spans, one name) still
    proves single; (4) every base in the closure is a project interface or a pinned SAM (contributing its table
    method) — a non-pinned library ancestor fails closed.

    Residual: overloads merge into one row with last-wins flags, so an abstract overload sharing its name with a
    later bodied or static overload is hidden from the count. Reaching it needs a lambda bound to a multi-abstract
    interface — a tree that does not compile — under the standing compilability premise.
    """
    cls = model.classes.get(type)
    if cls is None or cls.get("kind") != "interface":
        return None
    params = model.raw.get("params", {}) or {}
    names: set[str] = set()
    seen: set[str] = set()
    stack = [type]
    while stack:
        t = stack.pop()
        if t in seen:
            continue
        seen.add(t)
        if t in PINNED_SAMS:
            names.add(PINNED_SAMS[t])
            continue
        base = model.classes.get(t)
        if base is None or base.get("kind") != "interface":
            return None
        stack.extend(base.get("bases") or [])
        for q, f in model.fns.items():
            if f.get("class") != t or not f.get("abstract") or f.get("static"):
                continue
            rows = [r for r in params.get(f.get("file") or "", [])
                    if f.get("start", 0) <= (r.get("line") or 0) <= f.get("end", 0)]
            if len(rows) != 1:
                return None
            name = q.rsplit(".", 1)[-1]
            if (name, len(rows[0].get("names") or [])) not in _OBJECT_METHODS:
                names.add(name)
    if len(names) != 1:
        return None
    return (type, next(iter(names)))


def _split_qualified(key: str) -> tuple[str, str | None]:
    """A side-table key into (merged key, qualifier): split on ``/``, never ``.``. The one qualifier parser;
    every qualified join below reads through it, so no ``.``-split site ever sees a qualified key."""
    merged, sep, qualifier = key.partition("/")
    return (merged, "/" + qualifier) if sep else (key, None)


def _recv_is_param(recv, want: str) -> bool:
    """The receiver is the receiving parameter alone: the extractor records a parameter receiver as the local's
    values, so ``want`` is the values' only entry — a bare ``param:`` string where one ever occurs, else the
    ``local`` dict holding exactly it. One entry means never reassigned (a reassigned parameter reads ``"?"``),
    and whether the parameter escapes is not asked: a carrier that invokes inline *and* hands the parameter on
    still ran the body at the carrier line.
    """
    if recv == want:
        return True
    return isinstance(recv, dict) and recv.get("values") == [want]


def callback_type(t: str, project: set) -> tuple | None:
    """(the methods it calls, None for all; confidence) when ``t`` is a library callback type, else None."""
    if not t or t in project:
        return None
    for k, ms in CALLBACK_TYPES.items():
        if t == k or (k.endswith(".") and t.startswith(k)):
            return ms, "knowledge"
    simple = t.rsplit(".", 1)[-1]
    if "." in t and simple.endswith(CALLBACK_SUFFIXES):
        return None, "structure+name"
    return None


def library_package(t: str) -> str:
    """``org.apache.zookeeper.AsyncCallback.StringCallback`` -> ``org.apache.zookeeper``: the dotted prefix before
    the first capitalised segment."""
    out = []
    for part in t.split("."):
        if part[:1].isupper():
            break
        out.append(part)
    return ".".join(out) or t


class RawError(ValueError):
    pass


CONTAINER_TYPES = frozenset({"java.util.Collection", "java.util.Map"})


class _Raw:
    def __init__(self, raw: dict, root: Path):
        if raw.get("dxfacts_raw") not in READ_VERSIONS:
            raise RawError(f"dxfacts_raw version {raw.get('dxfacts_raw')!r}: this engine reads versions {READ_VERSIONS}")
        self.raw, self.root, self.lang = raw, root, raw.get("language", "")
        self.fns = {f["q"]: f for f in raw["functions"]}
        self.overload_rows = {f["q"]: f for f in raw.get("overload_rows", [])}
        self.classes = {c["name"]: c for c in raw["classes"]}
        self._cha: dict[tuple, list] = {}
        self._stores: dict | None = None
        self._at: dict[str, dict] = {}
        self._narrow: dict[int, list | None] = {}
        self._sites: dict | None = None
        self._resolved: dict[str, list[str]] = {}   # resolve's top-level answers
        self.resolve_calls = 0                      # top-level resolve computations (memo misses)
        self.resolve_caps = 0                       # of those, capped at MAX_RESOLVE_VALUES
        self._tsubs: dict[str, set[str]] = {}       # subclasses' answers (as _cha keeps dispatch's)
        self._dispatch: dict[tuple, list[str]] = {}  # dispatch's answers per target tuple
        self._fresh: dict[str, bool] = {}           # fresh's answers
        self._pub: dict[str, bool] = {}
        self.subs: dict[str, set] = {c: set() for c in self.classes}
        for c in self.classes.values():
            for b in c["bases"]:
                if b in self.classes:
                    self.subs[b].add(c["name"])

    # -- class hierarchy ------------------------------------------------------------------------------------
    def mro(self, c: str) -> list[str]:
        out, work = [], [c]
        while work:
            k = work.pop(0)
            if k in out or k not in self.classes:
                continue
            out.append(k)
            work += self.classes[k]["bases"]
        return out

    def subclasses(self, c: str) -> set[str]:
        # kept (on a large tree, closures re-walked this per call site per visit); the hierarchy never
        # changes once read, and every caller reads the answer without mutating it (as with _cha/_narrow)
        if c not in self._tsubs:
            out, work = set(), list(self.subs.get(c, ()))
            while work:
                k = work.pop()
                if k not in out:
                    out.add(k)
                    work += self.subs.get(k, ())
            self._tsubs[c] = out
        return self._tsubs[c]

    def containers(self) -> list[str]:
        """The project container classes, those whose bases or library ancestors include
        ``java.util.Collection`` or ``java.util.Map``, with their project subclasses; sorted."""
        direct = {c for c, row in self.classes.items()
                  if CONTAINER_TYPES & (set(row["bases"]) | set(row.get("lib_ancestors", ())))}
        out = set(direct)
        for c in direct:
            out |= self.subclasses(c)
        return sorted(out)

    def implementers(self, rtype: str, ancestors: bool = False) -> set[str]:
        """Project classes extending or implementing the library type ``rtype`` (also when a base was left
        unqualified: its simple name matches), with their subclasses. With ``ancestors`` (for factory values
        only), also through a library base's own supertypes (``BlockingDeque`` is a ``Deque``); call dispatch keeps
        the direct bases only."""
        simple = rtype.rsplit(".", 1)[-1]
        direct = {c for c, row in self.classes.items()
                  if any(b == rtype or (b not in self.classes and b.rsplit(".", 1)[-1] == simple) for b in row["bases"])
                  or (ancestors and rtype in row.get("lib_ancestors", ()))}
        out = set(direct)
        for c in direct:
            out |= self.subclasses(c)
        return out

    def call_targets(self, call: dict) -> list[str]:
        """A call's project targets: its resolved targets with virtual dispatch, or, for a call of a library
        type's method (``rtype``), that method in every project class implementing the type (class-hierarchy
        analysis: ``task.run()`` on a ``Runnable`` reaches every project ``run``)."""
        if call["status"] in ("proj", "arg"):
            return self.dispatch(call["targets"])
        rtype, m = call.get("rtype"), call.get("method")
        if call["status"] == "ext" and self.library_receiver(call.get("recv")):
            return []                             # a library-made object runs no project method
        if call["status"] == "ext" and m:
            narrowed = self.narrowed(call)
            if narrowed is not None:
                return narrowed
        if call["status"] == "ext" and rtype and m and rtype != "java.lang.Object":
            hits = self._cha.get((rtype, m))
            if hits is None:
                hits = sorted(f"{c}.{m}" for c in self.implementers(rtype) if f"{c}.{m}" in self.fns)
                self._cha[(rtype, m)] = hits
            return hits
        return []

    def narrowed(self, call: dict) -> list[str] | None:
        """A library-typed call through a local or a field whose every value (resolved) is a project object of a
        known class: the method found up each class's chain, not every implementer's. None when any value has no
        class, or any class has no such method."""
        k = id(call)
        if k in self._narrow:
            return self._narrow[k]
        self._narrow[k] = None                    # a cycle narrows nothing
        rv, m = call.get("recv"), call["method"]
        if isinstance(rv, dict) and "local" in rv:
            vs = [x for v in rv.get("values", []) for x in self.resolve(v)]
        elif isinstance(rv, list) and len(rv) == 1:
            vs = self._stores_now().get(rv[0], [])
        else:
            return None
        vs = [v for v in vs if v != "null"]
        classes = set()
        for v in vs:
            if self.library_made(v):
                continue                          # a library object runs no project method
            cs = self.classes_of(v)
            if not cs:
                return None
            classes |= cs
        out = set()
        for c in classes:
            hit = next((f"{k2}.{m}" for k2 in self.mro(c) if f"{k2}.{m}" in self.fns), None)
            if hit is None:
                return None
            out.add(hit)
        res = sorted(out) if classes else None
        self._narrow[k] = res
        return res

    def classes_of(self, v: str) -> set[str]:
        """The project classes a value is surely an object of: ``new:C@…``, or a call of a function returning only
        new objects of known classes. Empty when unknown."""
        if v.startswith("new:"):
            c = v[4:].split("@", 1)[0]
            return {c} if c in self.classes else set()
        if v.startswith("call:"):
            f = self.fns.get(v[5:], {})
            return set(f.get("returns_new_classes") or ()) if f.get("returns_new") else set()
        return set()

    def is_entry(self, q: str) -> bool:
        f = self.fns[q]
        return bool(f["public"] and f["kind"] in ("method", "constructor"))

    def call_sites(self) -> dict[str, list]:
        """Function -> the project calls that reach it (with dispatch), each with its ``args``."""
        if self._sites is None:
            self._sites = {}
            for f in self.fns.values():
                for c in f["calls"]:
                    if c["status"] == "proj":
                        for g in self.dispatch(c["targets"]):
                            self._sites.setdefault(g, []).append(c)
        return self._sites

    def resolve(self, v: str, depth: int = 0, seen: frozenset = frozenset(),
                _budget: list[int] | None = None) -> list[str]:
        """A ``param:<function>#<i>`` value is what the function's call sites pass as argument i (resolved in
        turn); "?" for a caller-context entry's parameter, a function with no call site, a cycle, or beyond depth 6.
        Any other value is itself."""
        if not v.startswith("param:"):
            return [v]
        if depth == 0 and not seen:
            # a top-level answer depends on v alone (the facts don't change once read); recomputing it cost
            # hundreds of millions of calls on a large tree
            if v not in self._resolved:
                self.resolve_calls += 1
                budget = [MAX_RESOLVE_VALUES]
                self._resolved[v] = self._resolve(v, depth, seen, budget)
                if budget[0] <= 0:
                    self.resolve_caps += 1
            return list(self._resolved[v])
        return self._resolve(v, depth, seen, _budget)

    def _resolve(self, v: str, depth: int, seen: frozenset, budget: list[int] | None = None) -> list[str]:
        q, _, i = v[6:].rpartition("#")
        if depth > 6 or v in seen or q not in self.fns or self.is_entry(q):
            return ["?"]
        if budget is not None and budget[0] <= 0:
            return ["?"]
        sites = self.call_sites().get(q, [])
        if not sites:
            return ["?"]
        # distinct values, first-seen order (thousands of megamorphic call sites repeated the same
        # values millions of times down depth 6 and spiked past 4 GB; every consumer reduces answers to a
        # set, so duplicates decide nothing downstream). Sites passing the same argument share the identical
        # inner context, so each distinct argument is visited once. The budget bounds distinct values per
        # top-level call; overflow stops with "?" marking the truncation (counted in resolve_caps).
        out: list[str] = []
        known: set[str] = set()
        argvals: list[str] = []
        for c in sites:
            args = c.get("args")
            argvals.append(args[int(i)] if args is not None and int(i) < len(args) else "?")
        for a in dict.fromkeys(argvals):
            for x in self.resolve(a, depth + 1, seen | {v}, budget):
                if x not in known:
                    known.add(x)
                    out.append(x)
                    if budget is not None:
                        budget[0] -= 1
                        if budget[0] <= 0:
                            if "?" not in known:
                                known.add("?")
                                out.append("?")
                            return out
        return out

    def _stores_now(self) -> dict:
        if self._stores is None:
            self._stores = self.stores()
        return self._stores

    def dispatch(self, targets) -> list[str]:
        """The targets plus every project subclass's override (virtual dispatch)."""
        key = tuple(targets)
        if key not in self._dispatch:
            out = set()
            for t in key:
                out.add(t)
                cls, _, m = t.rpartition(".")
                if cls in self.classes and not m.startswith("<"):
                    out |= {f"{d}.{m}" for d in self.subclasses(cls) if f"{d}.{m}" in self.fns}
            self._dispatch[key] = sorted(t for t in out if t in self.fns)
        return self._dispatch[key]

    def _dispatch_qualified(self, target: str, qualifier: str) -> list[str]:
        """The qualified bind plus every override carrying the qualifier — the side-table row where the
        subclass overrides this signature, else the merged row (override sets differ per signature, so a
        subclass overriding another spelling still vetoes, as merged). A missing base row falls back to the
        merged target, as a null ``qtarget`` would."""
        base = target + qualifier
        out = [base] if base in self.overload_rows else [target]
        cls, _, m = target.rpartition(".")
        if cls in self.classes and not m.startswith("<"):
            for d in sorted(self.subclasses(cls)):
                dq = f"{d}.{m}{qualifier}"
                if dq in self.overload_rows:
                    out.append(dq)
                elif f"{d}.{m}" in self.fns:
                    out.append(f"{d}.{m}")
        return sorted(set(out))

    def _join_calls(self, t: str, qualified: bool) -> list:
        """The calls the INLINE rule reads for target ``t``: its side-table row when the site is qualified
        (a merged-fallback override reads its merged row), else its merged row."""
        if qualified:
            row = self.overload_rows.get(t)
            if row is not None:
                return row.get("calls", [])
        return (self.fns.get(t) or {}).get("calls", [])

    # -- contexts and closures ------------------------------------------------------------------------------
    def contexts(self) -> list[Context]:
        if self.lang == "python":            # placed (caller/thread formation is native judgment)
            return _dec(self.raw["placed"]["contexts"])
        groups: dict[tuple, list] = {}
        for s in self.raw["starts"]:
            targets = tuple(self.dispatch(s["targets"]))
            if targets:
                groups.setdefault((s["kind"], targets), []).append(s)
        out = []
        for (kind, targets), ss in sorted(groups.items()):
            pool = kind == "pool"
            cid = ("pool:" if pool else "thread:") + ",".join(targets)
            ev = sorted({f"{s['file']}:{s['line']} ({s['text']})" for s in ss})
            workers = 1 if pool and all(s.get("workers") == 1 for s in ss) else None
            out.append(Context(cid, "thread", "threads", list(targets), ev, handoff="pool" if pool else "",
                               workers=workers, origin=""))
        for pkg, (entries, ev) in sorted(self.callbacks().items()):
            out.append(Context(f"callback:{pkg}", "callback", "threads", sorted(entries), sorted(ev)[:20],
                               note="callbacks a library runs on its own thread (one thread per library "
                                    "package)", workers=1, origin=""))
        entries = sorted(q for q, f in self.fns.items() if f["public"] and f["kind"] in ("method", "constructor"))
        out.append(Context("caller", "caller", "threads", entries, [], note="every public method of a public class"))
        return out

    def callbacks(self) -> dict[str, tuple]:
        """Library package -> (callback entries, evidence). An entry is a project method implementing a callback
        type's method: of a named class with the type among its bases (or a subclass of one), of an anonymous class
        of the type, or a lambda or method reference passed where a project method's parameter has the type."""
        if self.lang == "node":               # no emitter/listener model here; Java's Listener-name
            return {}                         # knowledge must not mint callback contexts on JS heritage
        if hasattr(self, "_callbacks"):
            return self._callbacks
        project = set(self.classes)
        out: dict[str, tuple] = {}

        def add(t, fns, why, functional=False):
            ct = callback_type(t, project)
            if ct is None:
                return
            names, conf = ct
            # a lambda or method reference implements the interface's one method, whatever it is called
            hits = [q for q in fns if q in self.fns and (functional or names is None or q.rsplit(".", 1)[-1] in names)
                    and not q.rsplit(".", 1)[-1].startswith("<") and not self.fns[q].get("static")]
            if hits:
                e, ev = out.setdefault(library_package(t), (set(), set()))
                e.update(hits)
                ev.add(f"{why} ({t}, {conf})")
        for c, row in self.classes.items():
            for b in row["bases"]:
                if b not in project and callback_type(b, project):
                    for k in {c} | self.subclasses(c):
                        add(b, [q for q, f in self.fns.items() if f["class"] == k and q.rsplit(".", 1)[0] == k],
                            f"{k} implements it")
        for q, f in self.fns.items():
            if f.get("anon_type"):
                add(f["anon_type"], [q], f"an anonymous class in {q.split('$anon')[0]}")
        for t in self.raw.get("typed_args", []):
            add(t["type"], t["targets"], f"passed at {t['function']}:{t['line']}", functional=True)
        for row in self.overload_rows.values():
            for t in row.get("typed_args", []):
                add(t["type"], t["targets"], f"passed at {t['function']}:{t['line']}", functional=True)
        self._callbacks = out
        return out

    def is_callback_entry(self, q: str) -> bool:
        return any(q in e for e, _ in self.callbacks().values())

    def placed_bodies(self) -> list[dict]:
        """Every (handed body, carrier call) pair the INLINE rule places: each ``{"function", "line" (the
        argument's own), "body", "carrier_line", "carrier", "dispatch", "sam", "type"}``, sorted.

        A handed body B, paired to carrier call C in function F, is placed at C's line iff every resolved target
        T of C satisfies INLINE: (1) exactly one argument position of C carries a handed body — C may take N
        arguments, and the ``typed_args`` rows for (F, the argument's line, B) agree on one index; (2) those rows
        name a pinned-or-proved-single SAM type, targets-led; (3) T's own calls hold a call of the SAM method whose
        receiver is the receiving parameter alone at the bound index (``param:<T>#<i>``); (4) all of
        ``dispatch(C.targets)`` satisfy it. A proved-single project interface is an interface whose closure holds
        exactly one abstract member name, ``Object`` signatures aside, with each abstract member's own span holding
        exactly one declaration row (``_resolve_project_sam``). A missing
        ``args`` key, an empty target set, a resolved carrier with no function row, a disagreement the
        ``typed_args`` rows do not settle to one type or one index, and two carriers claiming one row all fail
        closed. Java only: no other language models a lambda target as a function with ``typed_args`` rows.

        At a site whose call row carries a ``qtarget`` the join reads the side table only: the dispatch carries
        the qualifier (an override without this signature's row still vetoes, on its merged row), the type comes
        from the side-table ``typed_args`` copies, and the entry's ``dispatch`` names the qualified rows read.
        The entry's ``carrier`` stays merged, so the sentence is unchanged. A null ``qtarget`` reads merged, as
        before. A multi-argument call whose row carries a ``qtarget`` reads that overload's side-table rows; a
        merged-only multi-argument call proceeds on the merged rows only when exactly one side-table row carries
        the key, and fails closed on two or more (the merged union cannot attribute the index) or on none.
        Single-argument calls read exactly as before.

        Where the origin proves everything but invocation, a forwarding chain from its resolved set may prove the
        rest (tails B2): the body is placed at the origin's line iff a chain C=T0 → … → Tn (n ≥ 1) proves
        synchronous forwarding end to end — every hop a ``proj`` call forwarding the received parameter itself,
        every hop call read through the rule above (multi-argument hops qtarget-bound or single-overload), every
        dispatch member proving (a storing override vetoes), at most 2 hops, no repeats. The entry keeps the
        placed shape with the origin carrier and an additive ``"chain"`` field naming the hops (merged keys,
        level by level); the sentence is the direct rule's. A chain never unplaces a direct entry — a standing
        chain entry yields to a direct entry instead — and two chain origins claiming one body contest to
        neither — a contested body is named unplaced, never double-placed.

        The pairing is the consumer's own (``security.facts._pairs_with_their_call``): the call whose span of
        source holds the body's place, so the carrier this names is the carrier the refusal would name. It is
        imported where it is used — this module cannot take it at the top, since the security reader sits above
        the facts layer, not below it.

        A library carrier call takes a separate branch, never the numbered rule above: where C's ``status`` is
        ``"ext"`` and (``rtype``, ``method``) names a ``PINNED_EXT_CARRIERS`` row, B is placed at C's line iff the
        Guards ``args`` join proves the row's arity — exactly one per-file entry for (file, line, method) with a
        one-element list — and the pairing binds exactly one body naming a function row. The entry keeps the
        placed shape with ``carrier`` the qualified ``rtype.method`` and ``dispatch`` empty: no project targets
        exist. Anything the join cannot prove — no entry, two entries for one call, a second paired body —
        fails closed to today's refusal.
        """
        if self.lang != "java":
            return []
        from ..security.facts import _pairs_with_their_call
        typed = self.raw.get("typed_args", [])
        guard_args = self.raw.get("args", {}) or {}
        imports = self.raw.get("imports", {}) or {}
        seen: dict[tuple, dict | None] = {}
        for q, f in sorted(self.fns.items()):
            calls = f.get("calls", [])
            if not any(c.get("status") == "arg" for c in calls):
                continue
            pairs = list(_pairs_with_their_call(self.root, f.get("file") or "", calls))
            for arg, owner in pairs:
                if (owner.get("status") != "proj" or not owner.get("args")
                        or not owner.get("targets")):
                    continue
                qt = owner.get("qtarget")
                merged_qt, qualifier = _split_qualified(qt) if qt is not None else (None, None)
                qualified = (qualifier is not None and len(owner["targets"]) == 1
                             and merged_qt == owner["targets"][0])
                if qualified:
                    targets = self._dispatch_qualified(owner["targets"][0], qualifier)
                    typed_here = [t for row in self.overload_rows.values()
                                  for t in row.get("typed_args", [])]
                else:
                    if len(owner.get("args") or []) != 1:
                        merged = owner["targets"][0] if len(owner["targets"]) == 1 else None
                        if merged is None or sum(1 for k in self.overload_rows
                                                 if _split_qualified(k)[0] == merged) != 1:
                            continue      # two or more side-table rows (or none): the union cannot attribute
                    targets = self.dispatch(owner["targets"])
                    typed_here = typed
                if not targets:
                    continue
                carrier = owner["targets"][0]
                if carrier not in self.fns:
                    continue      # the resolved target names no function: an override alone proves nothing
                timps = imports.get((self.fns.get(carrier) or {}).get("file") or "", [])
                for body in arg.get("targets") or []:
                    if body not in self.fns:
                        continue
                    types = {t.get("type") for t in typed_here if t.get("function") == q
                             and t.get("line") == arg.get("line") and body in (t.get("targets") or [])}
                    if len(types) != 1:
                        continue
                    indexes = {t.get("index") for t in typed_here if t.get("function") == q
                               and t.get("line") == arg.get("line") and body in (t.get("targets") or [])}
                    if len(indexes) != 1:
                        continue      # one body at two positions: the proof binds neither
                    type0 = next(iter(types)) or ""
                    index = next(iter(indexes))
                    sam = _resolve_sam_type(type0, timps)
                    if sam is not None:
                        sam_type, sam_method = sam, PINNED_SAMS[sam]
                    else:
                        pair = _resolve_project_sam(type0, self)
                        if pair is None:
                            continue
                        sam_type, sam_method = pair
                    key = (q, arg.get("line"), body)
                    if not all(any(c.get("method") == sam_method
                                   and _recv_is_param(c.get("recv"), f"param:{_split_qualified(t)[0]}#{index}")
                                   for c in self._join_calls(t, qualified)) for t in targets):
                        # B2 (§3.2): the origin proves everything but invocation — a forwarding chain
                        # from its resolved set may prove the rest. A direct entry stands (B2 never
                        # unplaces); two chain origins claiming one body contest to neither.
                        hit = seen.get(key)
                        if hit is None or "chain" in hit:
                            levels = self._prove_chain(targets, index, qualified, sam_method)
                            if levels is not None:
                                hops = [m for level in levels for m in level]
                                entry = {"function": q, "line": arg.get("line"), "body": body,
                                         "carrier_line": owner.get("line"), "carrier": carrier,
                                         "dispatch": sorted({u for level in [targets, *levels] for u in level}),
                                         "sam": sam_method, "type": sam_type,
                                         "chain": [_split_qualified(m)[0] for m in hops]}
                                if key in seen and seen[key] != entry:
                                    seen[key] = None
                                else:
                                    seen[key] = entry
                        continue
                    entry = {"function": q, "line": arg.get("line"), "body": body,
                             "carrier_line": owner.get("line"), "carrier": carrier, "dispatch": targets,
                             "sam": sam_method, "type": sam_type}
                    if key in seen and seen[key] != entry:
                        prev = seen[key]
                        if prev is not None and "chain" in prev:
                            seen[key] = entry     # a standing chain entry yields to the direct entry
                        else:
                            seen[key] = None      # two carriers claim one row: placed by neither
                    else:
                        seen[key] = entry
            claimed: set[int] = set()
            for _, owner in pairs:
                if owner.get("status") != "ext" or id(owner) in claimed:
                    continue
                claimed.add(id(owner))
                row = PINNED_EXT_CARRIERS.get((owner.get("rtype"), owner.get("method")))
                if row is None:
                    continue
                arity, _index, sam_type, sam_method = row
                owned = [(a, b) for a, o in pairs if o is owner
                         for b in (a.get("targets") or []) if b in self.fns]
                if len(owned) != 1:
                    continue      # no body, or a second paired body: today's refusal
                entries = [e for e in guard_args.get(f.get("file") or "", [])
                           if e.get("line") == owner.get("line") and e.get("method") == owner.get("method")]
                if len(entries) != 1 or len(entries[0].get("args") or []) != arity:
                    continue      # the join miss or ambiguity fails closed
                arg0, body = owned[0]
                entry = {"function": q, "line": arg0.get("line"), "body": body,
                         "carrier_line": owner.get("line"),
                         "carrier": f"{owner['rtype']}.{owner['method']}", "dispatch": [],
                         "sam": sam_method, "type": sam_type}
                key = (q, arg0.get("line"), body)
                if key in seen and seen[key] != entry:
                    seen[key] = None      # two carriers claim one row: placed by neither
                else:
                    seen[key] = entry
        return sorted((e for e in seen.values() if e is not None),
                      key=lambda e: (e["function"], e["line"], e["body"]))

    def _prove_chain(self, start: list[str], index: int, qualified: bool, sam_method: str) -> list | None:
        """The chain levels [S1] or [S1, S2] a body threads from its origin's resolved set, or None.

        Tails-B design §3.2, breadth-first (the first placement is the shortest proof): every member of
        each level forwards through a gate-passing hop row (clauses 1, 5, 6); a level whose every member
        terminally proves the threaded SAM on its arrived parameter (clause 2) places the chain iff it is
        S1 or S2 (clause 3: the bound gates placement, not exploration). A repeat anywhere ends the chain
        unplaced, and a step budget backstops hostile shapes (clause 4: the guard and the budget are the
        walk's two terminators — ``_chain_guard`` carries both, so dropping it strands cyclic walks).
        Arrival/qualifier disagreements fail closed.
        """
        seen = set(start)
        arrival = {t: index for t in start}
        qual_at = {t: qualified for t in start}
        budget = [_CHAIN_BUDGET]
        levels: list[list[str]] = []
        cur = sorted(start)
        depth = 0
        while True:
            nxt: dict[str, tuple] = {}
            for t in cur:
                links = self._chain_links(t, arrival[t], qual_at[t], budget)
                if not links:
                    return None
                for (j, targets, nq) in links:
                    for u in targets:
                        if u in nxt and nxt[u] != (j, nq):
                            return None      # two arrivals disagree: fail closed
                        nxt[u] = (j, nq)
            if self._chain_guard(set(nxt), seen, budget):
                return None
            depth += 1
            cur = sorted(nxt)
            for u, (j, nq) in nxt.items():
                arrival[u] = j
                qual_at[u] = nq
            seen |= set(nxt)
            levels.append(cur)
            if depth <= 2 and all(self._chain_terminal(t, arrival[t], qual_at[t], sam_method) for t in cur):
                return levels

    @staticmethod
    def _chain_guard(nxt: set[str], seen: set[str], budget: list[int]) -> bool:
        """Whether the walk ends unplaced here: a target repeats, or the step budget is spent (§3.2
        clause 4 — the guard and the budget are one check, the walk's terminator pair)."""
        return budget[0] <= 0 or not nxt.isdisjoint(seen)

    def _chain_links(self, t: str, k: int, qualified: bool, budget: list[int]) -> list:
        """(position, targets, qualified) per forwarding row of ``t``: a ``proj`` call whose ``args[j]``
        is the received parameter itself (``param:<t>#<k>``, exactly — clause 1). Each row passes the B1
        read gate (clause 5: multi-argument hops qtarget-bound or single-overload; single-argument hops
        read as the direct rule does); rows the gate refuses are not links."""
        want = f"param:{_split_qualified(t)[0]}#{k}"
        out = []
        for c in self._join_calls(t, qualified):
            budget[0] -= 1
            if c.get("status") != "proj" or not c.get("args") or not c.get("targets"):
                continue
            for j, a in enumerate(c["args"]):
                if a == want:
                    break
            else:
                continue
            qt = c.get("qtarget")
            merged_qt, qualifier = _split_qualified(qt) if qt is not None else (None, None)
            c_qualified = (qualifier is not None and len(c["targets"]) == 1
                           and merged_qt == c["targets"][0])
            if c_qualified:
                targets = self._dispatch_qualified(c["targets"][0], qualifier)
            else:
                if len(c.get("args") or []) != 1:
                    merged = c["targets"][0] if len(c["targets"]) == 1 else None
                    if merged is None or sum(1 for kk in self.overload_rows
                                             if _split_qualified(kk)[0] == merged) != 1:
                        continue
                targets = self.dispatch(c["targets"])
            if not targets:
                continue
            out.append((j, targets, c_qualified))
        return out

    def _chain_terminal(self, t: str, j: int, qualified: bool, sam_method: str) -> bool:
        """Whether ``t`` terminally proves the threaded SAM on its arrived parameter (clause 2): B1's
        per-parameter invocation proof, with the threaded method."""
        want = f"param:{_split_qualified(t)[0]}#{j}"
        return any(c.get("method") == sam_method and _recv_is_param(c.get("recv"), want)
                   for c in self._join_calls(t, qualified))

    def closure(self, ctx: Context) -> tuple[dict, dict]:
        entry = {q: frozenset() for q in ctx.entries if q in self.fns}
        parent: dict[str, tuple] = {}
        work = sorted(entry)
        _n = 0
        while work:
            q = work.pop()
            _n += 1
            if _n % 1024 == 0:
                memguard.check()    # refuse a crossed memory ceiling here, on the main thread
            base = entry[q]
            for c in self.fns[q]["calls"]:
                targets = self.call_targets(c)
                if c["status"] == "arg":
                    targets = [g for g in targets if not self.is_callback_entry(g)]   # runs on the library's thread
                if not targets:
                    continue
                new = base | frozenset(c["held"])
                for g in targets:
                    if g in ctx.entries:
                        continue
                    old = entry.get(g)
                    nl = new if old is None else (old & new)
                    if nl != old:
                        entry[g] = nl
                        work.append(g)
                    parent.setdefault(g, (q, c["line"]))
        return entry, parent

    def owner_closure(self, ctx: Context) -> dict[tuple, frozenset]:
        """Owner paths: the nodes ``(function, owner)`` ``ctx`` reaches, owner a field's state key or "?"
        (any object), each with its entry lockset. An entry's receiver is "?"; ``this.m()`` keeps the caller's
        owner; a call through a field (or a local bound to one) gives the field's key; any other call gives "?"."""
        locks = {(q, "?"): frozenset() for q in ctx.entries if q in self.fns}
        work = sorted(locks)
        _n = 0
        while work:
            node = work.pop()
            _n += 1
            if _n % 1024 == 0:
                memguard.check()    # refuse a crossed memory ceiling here, on the main thread
            q, t = node
            base = locks[node]
            for c in self.fns[q]["calls"]:
                targets = self.call_targets(c)
                if c["status"] == "arg":
                    targets = [g for g in targets if not self.is_callback_entry(g)]   # runs on the library's thread
                if not targets:
                    continue
                new = base | frozenset(c["held"])
                nts = tuple(sorted(self.call_owner(q, c, t, targets)))
                for g in targets:
                    for nt in nts:
                        ng = (g, nt)
                        if nt == "?" and g in ctx.entries:
                            continue              # the entry's own node: nothing held
                        old = locks.get(ng)
                        nl = new if old is None else (old & new)
                        if nl != old:
                            locks[ng] = nl
                            work.append(ng)
        return locks

    _FRESH = ("fresh:", "fresh-read:")

    def call_owner(self, q: str, c: dict, t: str, targets: list) -> set[str]:
        """The owners a call from node ``(q, t)`` gives its targets: a temporary owner for a fluent chain on a
        fresh object, and
        for an anonymous class or lambda ``q`` creates (the creating node's ``fresh`` owner, which it captures), else
        ``owner_of``'s."""
        rv = c.get("recv")
        if isinstance(rv, dict) and "temp" in rv:
            return {self.temp_owner(q, c)}
        if c["status"] == "arg" and t.startswith(self._FRESH) and all(g.startswith(q + "$") for g in targets):
            return {t}
        return self.owner_of(rv, t)

    def temp_owner(self, q: str, c: dict) -> str:
        """A chain ``root().a().b()`` on a fresh root whose calls between return ``this`` (or an anonymous class
        capturing it), and whose object is not kept after the chain. Its calls before the first that hands ``this`` on
        are ``fresh:`` (confined: they happen before the hand-off), that call is ``fresh-read:`` (its reads confined,
        its writes not), and later ones "?"."""
        rv = c["recv"]
        if not self.fresh(rv.get("root", "?")):
            return "?"
        at = self._at.get(q)
        if at is None:
            at = self._at[q] = {x["at"]: x for x in self.fns[q]["calls"] if "at" in x}
        chain = [at.get(a) for a in rv["via"]] + [c]
        if any(x is None for x in chain):
            return "?"
        for x in chain[:-1]:
            ts = [g for g in self.call_targets(x) if not self.fns[g].get("abstract")]
            if not ts or not all(self.fns[g].get("returns_self") for g in ts):
                return "?"
        if rv.get("used"):
            tops = [x for x in self.fns[q]["calls"] if isinstance(x.get("recv"), dict) and x["recv"].get("temp") == rv["temp"]]
            top = max(tops, key=lambda x: len(x["recv"]["via"]))
            ts = [g for g in self.call_targets(top) if not self.fns[g].get("abstract")]
            if not ts or all(self.fns[g].get("returns_self") for g in ts):
                return "?"                        # the object itself is kept after the chain
        for i, x in enumerate(chain):
            if any(self.publishes(g) for g in self.call_targets(x)):
                p = len(chain) - 1
                return "fresh:" + rv["temp"] if p < i else "fresh-read:" + rv["temp"] if p == i else "?"
        return "fresh:" + rv["temp"]

    def bodies(self, q: str) -> list[str]:
        """``q`` and its overrides (dispatch) that have a body: what a call of ``q`` may run."""
        return [g for g in self.dispatch([q]) if not self.fns[g].get("abstract")] if q in self.fns else []

    def publishes(self, q: str) -> bool:
        """``q`` hands its object on, itself or through a ``this.`` call or an anonymous class or lambda it
        creates."""
        if q in self._pub:
            return self._pub[q]
        self._pub[q] = False                      # a cycle adds nothing
        f = self.fns[q]
        out = bool(f.get("publishes_self"))
        for c in f["calls"]:
            if out:
                break
            ts = self.call_targets(c)
            if c.get("recv") == "self" or (c["status"] == "arg" and ts and all(g.startswith(q + "$") for g in ts)):
                out = any(self.publishes(g) for g in ts)
        self._pub[q] = out
        return out

    def cha_targets(self, v: str) -> list[str]:
        """The project functions a ``cha:<library type>#<method>`` value may call: the method in every project
        class implementing the type."""
        rtype, _, m = v[4:].partition("@")[0].rpartition("#")
        return sorted(f"{c}.{m}" for c in self.implementers(rtype, ancestors=True) if f"{c}.{m}" in self.fns)

    _VIEWS = {"iterator", "listIterator", "descendingIterator", "spliterator", "stream", "parallelStream",
              "entrySet", "keySet", "values", "navigableKeySet", "descendingKeySet", "descendingMap", "subList",
              "headMap", "tailMap", "subMap", "headSet", "tailSet", "subSet"}

    def library_made(self, v: str, depth: int = 0) -> bool:
        """A value that is surely a library object: a ``new`` of a library class, or a *view* (an iterator, an
        entry set, a stream ...) of a library-made object that no project class implements
        (``TASK_MAP.entrySet().iterator()`` on a ``new ConcurrentHashMap``). An element a library method returns
        (``ref.get()``, ``it.next()``) may be a project object, so it is not."""
        if v.startswith("param:"):
            vs = [x for x in self.resolve(v) if x != "null"]
            return bool(vs) and all(self.library_made(x, depth + 1) for x in vs)
        if v.startswith("libnew:"):
            return True
        if not v.startswith("cha:") or depth > 8:
            return False
        head, _, recv = v.partition("@")
        if head.rpartition("#")[2] not in self._VIEWS:   # on a library-made receiver, a view is library code
            return False
        if recv.startswith("field:"):
            if self._stores is None:
                self._stores = self.stores()
            vs = [x for x in self._stores.get(recv[6:], []) if x != "null"]
            return bool(vs) and all(self.library_made(x, depth + 1) for x in vs)
        if recv.startswith("(") and recv.endswith(")"):
            return self.library_made(recv[1:-1], depth + 1)
        return False

    def library_receiver(self, rv) -> bool:
        """A receiver whose every value is library-made: a local (all its assignments), or a field (all its
        non-null stores). A parameter, an unknown receiver or a mix is not."""
        if isinstance(rv, dict):
            vs = [v for v in rv.get("values", []) if v != "null"]
        elif isinstance(rv, list) and len(rv) == 1:
            if self._stores is None:
                self._stores = self.stores()
            vs = [v for v in self._stores.get(rv[0], []) if v != "null"]
        else:
            return False
        return bool(vs) and all(self.library_made(v) for v in vs)

    def fresh(self, v: str) -> bool:
        """A value the project builds anew each time: a ``new`` of a project class, or a call of functions that
        each return one (resolved, or every project implementation of a library type's method). A parameter is
        fresh when every value its call sites pass is; a library-made value is left out, as narrowed dispatch
        leaves it out, since it runs no project method (at least one project value must remain)."""
        if v not in self._fresh:                  # it reads v and unchanging facts only
            self._fresh[v] = self._fresh_now(v)
        return self._fresh[v]

    def _fresh_now(self, v: str) -> bool:
        if v.startswith("param:"):
            vs = [x for x in self.resolve(v) if x != "null" and not self.library_made(x)]
            return bool(vs) and all(self.fresh(x) for x in vs)
        if v.startswith("new:"):
            return True
        if v.startswith("call:"):
            ts = self.bodies(v[5:])               # a call of an interface method: its implementations
            return bool(ts) and all(self.fns[t].get("returns_new") for t in ts)
        if v.startswith("cha:"):
            ts = self.cha_targets(v)
            return bool(ts) and all(self.fns[t].get("returns_new") for t in ts)
        return False

    def owner_of(self, rv, t: str) -> set[str]:
        """The owners an access or call receiver gives: its node's for ``this``, a field's key, ``fresh:<local>`` for a
        local whose every value is fresh and that never escapes (confined to the run that made it), else "?"."""
        if rv == "self":
            return {t}
        if isinstance(rv, list) and rv:
            return set(rv)
        if isinstance(rv, dict) and rv.get("values"):
            # a local whose every value (resolved) is one field's: that field's owner, as for ``x = this.f``
            vs = {x for v in rv["values"] for x in self.resolve(v) if x != "null"}
            if len(vs) == 1 and next(iter(vs)).startswith("field:"):
                return {next(iter(vs))[len("field:"):]}
        if isinstance(rv, dict) and rv.get("values") and not rv.get("escapes") \
                and all(self.fresh(v) for v in rv["values"] if v != "null"):
            return {"fresh:" + rv["local"]}
        return {"?"}

    def stores(self) -> dict[str, list]:
        """Field key -> how each store into it makes its value (``new:``, ``call:``, ``null``, ``?``)."""
        out: dict[str, list] = {}
        for f in self.fns.values():
            for a in f["accesses"]:
                if a["rw"] == "write" and a["via"] == "attribute":
                    out.setdefault(a["state"], []).extend(self.resolve(a.get("value", "?")))   # parameters resolved
        return out

    @staticmethod
    def path(parent: dict, q: str) -> list[str]:
        out, seen, cur = [], set(), q
        while cur in parent and cur not in seen:
            seen.add(cur)
            p, line = parent[cur]
            out.append(f"{p}:{line}")
            cur = p
        return list(reversed(out))


def _quiet(a: dict, b: dict) -> bool:
    if a["sync"] and b["sync"]:
        return True
    return (a["sync"] and not b["sync"] and b["rw"] == "read" and b["via"] == "attribute") or \
        (b["sync"] and not a["sync"] and a["rw"] == "read" and a["via"] == "attribute")


def _key(x) -> tuple:
    """One access in one context, whatever owner node reached it (owner nodes repeat an access per owner)."""
    return (x[0].id, x[2], x[1]["line"], x[1]["rw"], x[1]["via"], tuple(sorted(x[3])), id(x[1]))


def _dedup(xs: list) -> list:
    seen, out = set(), []
    for x in xs:
        k = _key(x)
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def _order(x) -> tuple:
    return (x[0].id, x[2], x[1]["line"], x[1]["rw"], len(x[3]), sorted(x[3]))


def _rmw(xs: list) -> list[tuple]:
    """(read, write) pairs of one function: a read of the item and a write at the same or a later line."""
    out = []
    for r in xs:
        if r[1]["rw"] != "read":
            continue
        for w in xs:
            if w[1]["rw"] == "write" and w[2] == r[2] and w[1]["line"] >= r[1]["line"] and not (r[3] & w[3]):
                out.append((r, w))
    return out


def _rmw_ids(xs: list) -> set[int]:
    """The accesses (by ``id``) that are a read or a write of a read-then-write in their own function."""
    return {id(a[1]) for p in _rmw(xs) for a in p}


def _volatile_safe(x, y, rmw: set[int]) -> bool:
    """Two single accesses of a ``volatile`` field are ordered and atomic (the memory model): not a race, unless
    either is part of a read-then-write in its function (``count++``, a check-then-set), which still loses updates.
    Item and iteration accesses are the contents', which ``volatile`` does not protect."""
    return (x[1].get("volatile") and y[1].get("volatile") and x[1]["via"] == "attribute" and y[1]["via"] == "attribute"
            and id(x[1]) not in rmw and id(y[1]) not in rmw)


def _node_shared(state: str) -> bool:
    """State shared across worker heaps: an extractor SAB key (``<module>.sab.<line>``) or a workerData
    key (``wd:...``). The ``\\.sab\\.\\d+$`` shape (not a substring) keeps a module named ``sab`` out."""
    return state.startswith("wd:") or re.search(r"\.sab\.\d+$", state) is not None


def _caller_pairs(xs: list) -> list[tuple]:
    """The Python engine's ``_caller_pairs``: pairs among the writes, the reads of read-then-writes and the
    iterations of one context's accesses, when there is a read-then-write, two writer functions or an iteration."""
    if not xs:
        return []
    rmw = _rmw(xs)
    writers = {x[2] for x in xs if x[1]["rw"] == "write" and not x[1]["sync"]}
    iters = [x for x in xs if x[1]["via"] == "iter"]
    if not rmw and len(writers) < 2 and not iters:
        return []
    rmw_reads = {id(r[1]) for r, _ in rmw}
    rmw_all = _rmw_ids(xs)
    sides = [x for x in xs if x[1]["rw"] == "write" or id(x[1]) in rmw_reads or x[1]["via"] == "iter"]
    out = []
    for i, x in enumerate(sides):
        for y in sides[i:]:
            if x[1] is y[1] or (x[1]["rw"] != "write" and y[1]["rw"] != "write"):
                continue
            if _quiet(x[1], y[1]) or x[3] & y[3] or _volatile_safe(x, y, rmw_all):
                continue
            if x[1]["rw"] == "write" and y[1]["rw"] == "write":
                r, w = sorted((x, y), key=_order)
            else:
                r, w = (x, y) if x[1]["rw"] == "read" else (y, x)
            out.append((r, w))
    return out


class _Build:
    def __init__(self, r: _Raw):
        self.r = r
        self.ctxs = r.contexts()
        self.by_id = {c.id: c for c in self.ctxs}
        self.closures = {}
        for i, c in enumerate(self.ctxs):
            self.closures[c.id] = r.closure(c)
            progress.fraction("build", i + 1, 2 * len(self.ctxs))
        if self.r.lang != "python":          # placed contexts keep native reach
            for c in self.ctxs:             # (raw closures differ off-by-reachability; convergence must close it)
                c.reach = len(self.closures[c.id][0])
        else:                               # ... and the merged-access pairing input is never consumed
            self.raw = {}                   # (candidates are placed), so skip its construction: on rows
            self.sites = {}                 # shaped for placement it can only crash, never help.
            return
        # one raw access per (context, access): its owner nodes merged, the lockset their intersection (the function's
        # entry lockset, as before owners), the owners their union. Splitting an access per owner node's lockset (as
        # the Python engine does) multiplied the accesses a candidate reports and moved scores
        merged: dict[tuple, list] = {}
        for j, c in enumerate(self.ctxs):
            _, parent = self.closures[c.id]
            for (q, t), base in sorted(r.owner_closure(c).items()):
                for a in r.fns[q]["accesses"]:
                    owners = r.owner_of(a.get("recv"), t)
                    if t.startswith("fresh-read:") and a.get("recv") == "self":
                        # the call that hands the object on: its reads are confined, its writes not
                        owners = {"fresh:" + t[len("fresh-read:"):]} if a["rw"] == "read" else {"?"}
                    k = (c.id, q, id(a))
                    locks = base | frozenset(a["held"])
                    # the lockset is the non-fresh owner nodes' intersection when there are any; a fresh node
                    # is confined (it never pairs), so its locks neither make nor unmake a pair
                    fresh = all(o.startswith("fresh:") for o in owners)
                    if k in merged:
                        m = merged[k]
                        m[5] |= owners
                        if fresh:
                            m[6] &= locks
                        else:
                            m[3] = locks if m[7] else m[3] & locks
                            m[7] = False
                    else:
                        merged[k] = [c, a, q, locks, parent, owners, locks, fresh]
            progress.fraction("build", len(self.ctxs) + j + 1, 2 * len(self.ctxs))
        raw: dict[str, list] = {}
        for v in merged.values():
            lk = v[6] if v[7] else v[3]           # every node fresh: their intersection; else the non-fresh nodes'
            raw.setdefault(v[1]["state"], []).append((v[0], v[1], v[2], frozenset(lk), v[4], frozenset(v[5])))
        self.raw = raw
        self.sites: dict[str, frozenset | None] = {}
        for k, vs in r.stores().items():
            objs = [v for v in vs if v != "null"]
            ok = bool(objs) and all(r.fresh(v) or (v.startswith("self:") and v[5:] in r.classes) for v in objs)
            # a cha: value's sites are the project functions it may call; this, an object of its class
            self.sites[k] = frozenset(x for v in objs for x in (["call:" + t for t in r.cha_targets(v)]
                                                                 if v.startswith("cha:") else ["class:" + v[5:]]
                                                                 if v.startswith("self:") else [v])) if ok else None

    def meet(self, a: frozenset, b: frozenset) -> bool:
        """Two owned fields' sites may hold one object: a common site, or a ``class:C`` against a site of ``C``,
        a subclass or a superclass of it."""
        if a & b:
            return True
        r = self.r

        def cls(s):
            return r.classes_of(s) if not s.startswith("class:") else {s[6:]}
        for x, y in ((a, b), (b, a)):
            for s in x:
                if not s.startswith("class:"):
                    continue
                c = s[6:]
                kin = {c} | r.subclasses(c) | {k for k in r.classes if c in r.subclasses(k)}
                if any(cls(t) & kin or (t.startswith("call:") and not cls(t)) for t in y):
                    return True
        return False

    def owned(self, k: str) -> bool:
        """Every object field ``k`` may hold is built by project code at a known site."""
        return self.sites.get(k) is not None

    def pair_kind(self, x, y) -> str | None:
        """The ``_pair_kind`` of owner paths for two accesses of different contexts:
        "hard" (owners that may hold one object; an
        unknown receiver outside the caller context; unknown on both sides), "escaped" (the caller using some object
        directly against an owner holding only objects the project builds: a race only if code takes the object out
        of its owner), or None (two owned keys whose sites never meet: not one object)."""
        kind = None
        for a in x[5]:
            for b in y[5]:
                if a.startswith("fresh:") or b.startswith("fresh:"):
                    continue                      # an object confined to one run of one function
                if a != "?" and b != "?":
                    if a == b or not (self.owned(a) and self.owned(b)) or self.meet(self.sites[a], self.sites[b]):
                        return "hard"
                    continue
                if a == "?" and b == "?":
                    return "hard"
                u, k = (x, b) if a == "?" else (y, a)
                if u[0].id == "caller" and self.owned(k):
                    kind = "escaped"
                else:
                    return "hard"
        return kind

    def access(self, x, with_path: bool = True) -> Access:
        c, a, q, locks, parent = x[:5]
        f = self.r.fns[q]
        return Access(a["state"], a["rw"], q, f["file"], a["line"], sorted(locks), a["via"], context=c.id,
                      path=_Raw.path(parent, q) if with_path else [])

    def sample(self, pairs: list, n: int = 6) -> list[list[Access]]:
        ranked = sorted(pairs, key=lambda p: (p[0][2] == p[1][2] and p[0][1]["line"] == p[1][1]["line"],
                                              min(_PRIO[p[0][0].kind], _PRIO[p[1][0].kind]),
                                              max(_PRIO[p[0][0].kind], _PRIO[p[1][0].kind]),
                                              p[0][1]["sync"] or p[1][1]["sync"], p[0][2] == p[1][2],
                                              p[0][1]["via"] != "iter" and p[1][1]["via"] != "iter",
                                              p[0][2], p[0][1]["line"], p[1][2], p[1][1]["line"],
                                              _order(p[0]), _order(p[1])))
        out, seen = [], set()
        for p in ranked:
            k = (p[0][2], p[0][1]["line"], p[1][2], p[1][1]["line"])
            if k not in seen:
                seen.add(k)
                out.append([self.access(p[0]), self.access(p[1])])
                if len(out) >= n:
                    break
        return out

    def _node_gate_cpairs(self, cpairs: list) -> list:
        """Caller pairs admitted on one cooperative loop, with await evidence: same-function pairs keep an
        await (inclusively) between the accesses' lines; different-function pairs keep awaits on both sides.
        Returns (read, write, {"rlines": [...], "wlines": [...]}) triples (``sample`` reads [0]/[1] only)."""
        out = []
        for r, w in cpairs:
            rq, wq = r[2], w[2]
            raws = sorted(self.r.fns[rq]["awaits"])
            waws = sorted(self.r.fns[wq]["awaits"])
            if rq == wq:
                lo, hi = sorted((r[1]["line"], w[1]["line"]))
                between = [a for a in raws if lo <= a <= hi]
                if not between:
                    continue
                out.append((r, w, {"rlines": between, "wlines": between}))
            elif raws and waws:
                out.append((r, w, {"rlines": raws, "wlines": waws}))
        return out

    def _node_deferrals(self) -> tuple[list, dict]:
        """Validated deferral edges + each callback's transitive closure (cap 500) over call targets."""
        edges = [e for e in self.r.raw.get("deferred", []) or []
                 if isinstance(e, dict) and e.get("callback") in self.r.fns]
        closures: dict[str, set] = {}
        for e in edges:
            cb = e["callback"]
            if cb in closures:
                continue
            seen, todo = {cb}, [cb]
            while todo and len(seen) < 500:
                q = todo.pop(0)
                for c in self.r.fns.get(q, {}).get("calls", []):
                    for t in self.r.call_targets(c):
                        if t not in seen:
                            seen.add(t)
                            todo.append(t)
            closures[cb] = seen
        return edges, closures

    def _node_deferral_pairs(self, xs: list, edges: list, closures: dict, state: str = "") -> list:
        """(read, write, info) triples for the stale-precondition shape: a deferral callback's closure
        reads state that loop work writes before it fires. Write/write (last-wins, ordered) and the
        scheduler's own accesses (ordered before its callback fires) never pair.

        Captured bindings (via ``closure``) pair under the await gate, not the deferral rule above: the
        binder's write admits only with an await of the binder strictly between the edge line and
        the write line (binder == scheduler; a sync scheduler is deterministic). A nested
        scheduler's lines are incomparable, so any await in the binder admits (``positional`` False)."""
        out = []
        binder = state.rsplit(".", 1)[0] if state else ""
        baws = sorted(self.r.fns.get(binder, {}).get("awaits", [])) if binder else []
        for e in edges:
            closed = closures.get(e["callback"], set())
            sched = e.get("scheduler", "?")
            a = [x for x in xs if x[2] in closed and x[1]["rw"] == "read"
                 and x[1].get("via") != "closure"]         # closure state pairs below only
            b = [x for x in xs if x[2] not in closed and x[2] != sched and x[1]["rw"] == "write"
                 and x[1].get("via") != "closure"]
            info = {"rlines": [], "wlines": [],
                    "deferred": {"kind": e.get("kind", "?"), "line": e.get("line", 0), "scheduler": sched}}
            for x in a:
                for y in b:
                    if _quiet(x[1], y[1]) or x[3] & y[3] or _volatile_safe(x, y, set()):
                        continue
                    out.append((x, y, dict(info)))
            if binder and baws:
                eline = e.get("line", 0)
                ca = [x for x in xs if x[1].get("via") == "closure" and x[2] in closed
                      and x[1]["rw"] == "read"]
                if not ca:
                    continue
                positional = binder == sched
                if positional:
                    cb = [x for x in xs if x[1].get("via") == "closure" and x[2] == binder
                          and x[1]["rw"] == "write" and x[1]["line"] > eline
                          and any(eline < w < x[1]["line"] for w in baws)]
                else:
                    cb = [x for x in xs if x[1].get("via") == "closure" and x[2] == binder
                          and x[1]["rw"] == "write"]
                for x in ca:
                    for y in cb:
                        if _quiet(x[1], y[1]) or x[3] & y[3] or _volatile_safe(x, y, set()):
                            continue
                        gate = next((w for w in baws if eline < w < y[1]["line"]),
                                    baws[0] if not positional else 0)
                        cinfo = {"rlines": [], "wlines": [],
                                 "deferred": {"kind": e.get("kind", "?"), "line": eline,
                                              "scheduler": sched, "closure": True,
                                              "positional": positional, "await": gate}}
                        out.append((x, y, cinfo))
        return out

    def _node_windows(self, cpairs: list) -> list:
        """``node-loop`` windows for gated caller pairs (first 12): same-function pairs span the accesses
        with the awaits between; different-function pairs get one window per side naming the other side's
        access (the ``_span_windows`` across-calls precedent), the reason carrying the await lines."""
        out = []
        for r, w, info in cpairs:
            rq, wq = r[2], w[2]
            first = f"{r[1]['rw']} {r[1]['state']} at line {r[1]['line']}"
            second = f"{w[1]['rw']} {w[1]['state']} at line {w[1]['line']}"
            dd = info.get("deferred")
            if dd is not None and dd.get("closure"):    # the callback may fire mid-sequence
                what = {"timer": "timer", "then": ".then"}.get(dd["kind"], dd["kind"])
                if dd.get("positional", True):
                    reason = (f"captured binding: {what} at line {dd['line']} in {dd['scheduler']} fires later; "
                              f"it suspends at await line {dd['await']} between the schedule and the write — "
                              f"the callback may fire mid-sequence")
                else:
                    reason = (f"captured binding: {what} at line {dd['line']} in nested {dd['scheduler']} fires later; "
                              f"the binder suspends at await line {dd['await']} — order unknown")
                out.append(Window(rq, self.r.fns[rq]["file"], first, second, "node-loop", True, reason))
                out.append(Window(wq, self.r.fns[wq]["file"], second, first, "node-loop", True, reason))
                continue
            if dd is not None:                  # deferred evidence (always across functions)
                what = {"timer": "timer", "then": ".then"}.get(dd["kind"], dd["kind"])
                out.append(Window(rq, self.r.fns[rq]["file"], first, second, "node-loop", True,
                                  f"deferred: {what} at line {dd['line']} in {dd['scheduler']} fires later; "
                                  f"loop work interleaves before it"))
                out.append(Window(wq, self.r.fns[wq]["file"], second, first, "node-loop", True,
                                  f"deferred: {what} at line {dd['line']} in {dd['scheduler']} fires later; "
                                  f"loop work interleaves before it"))
                continue
            if rq == wq:
                if r[1]["line"] > w[1]["line"]:
                    first, second = second, first   # execution order, not pair order
                lines = ", ".join(str(a) for a in info["rlines"])
                out.append(Window(rq, self.r.fns[rq]["file"], first, second, "node-loop", True,
                                  f"an await at line {lines} suspends the loop between them"))
            else:
                rl = ", ".join(str(a) for a in info["rlines"])
                wl = ", ".join(str(a) for a in info["wlines"])
                out.append(Window(rq, self.r.fns[rq]["file"], first, second, "node-loop", True,
                                  f"across calls: the write is {wq}'s; re-entrancy through awaits at {rl}"))
                out.append(Window(wq, self.r.fns[wq]["file"], second, first, "node-loop", True,
                                  f"across calls: the read is {rq}'s; re-entrancy through awaits at {wl}"))
        return out[:12]

    def candidate(self, state: str, kind: str, pairs: list, live: list) -> Candidate:
        ctx_ids = sorted({x[0].id for p in pairs for x in p[:2]})  # node caller triples carry info at [2]
        involved = [x for x in live if x[0].id in ctx_ids]
        common = frozenset.intersection(*[x[3] for x in involved]) if involved else frozenset()
        wl = [x[3] for x in involved if x[1]["rw"] == "write"]
        wcommon = frozenset.intersection(*wl) if wl else frozenset()
        accs, seen = [], set()
        for x in sorted(involved, key=_order):
            k = (x[0].id, x[2], x[1]["line"], x[1]["rw"], tuple(sorted(x[3])))
            if k not in seen:
                seen.add(k)
                accs.append(self.access(x, with_path=False))
        notes = []
        if kind != "caller-caller" and all(p[0][2] == p[1][2] and p[0][1]["line"] == p[1][1]["line"] for p in pairs):
            notes.append("every conflicting pair is the same code reached from two contexts")
        if all(p[0][1]["sync"] or p[1][1]["sync"] for p in pairs):
            notes.append("every conflicting pair involves an internally synchronised call on one side")
        if wcommon and not common:
            notes.append(f"every write holds {', '.join(sorted(wcommon))}; only unlocked reads lack it")
        if any(x[1].get("volatile") for p in pairs for x in p[:2]):
            notes.append("a side is a volatile field: each access is atomic, a read-then-write is not")
        return Candidate(state=state, kind=kind, contexts=ctx_ids, pairs=self.sample(pairs), accesses=accs[:20],
                         common_lockset=sorted(common), windows=[], gil="reachable",
                         gil_note=GIL_NOTE.get(self.r.lang, ""),
                         depends_on_sharing=kind != "cross-context" and self.r.lang != "node",
                         notes=notes, write_lockset=sorted(wcommon))

    def score(self, c: Candidate) -> None:
        s = 4 if c.kind == "cross-context" and not c.owner_only else 0
        kinds = {self.by_id[x].kind for x in c.contexts if x != "caller"}
        s += 2 if "thread" in kinds else 1 if kinds else 0
        s += 3                                     # gil "reachable": the memory model allows the interleaving
        if any(not (p[0].via == "sync" or p[1].via == "sync") for p in c.pairs):
            s += 1
        if "every conflicting pair is the same code reached from two contexts" in c.notes:
            s -= 2
        if c.caller_caller and c.kind != "cross-context":
            s += 1
        c.score = s

    def candidates(self) -> tuple[list[Candidate], list[Question]]:
        if self.r.lang == "python":           # placed (pairing/windows are native judgment)
            return _dec(self.r.raw["placed"]["candidates"]), _dec(self.r.raw["placed"]["questions"])
        node = self.r.lang == "node"          # heap-aware pairing (SAB/wd-only across contexts, await-gated
                                              # on the loop)
        out, questions = [], []
        dedges, dclosures = self._node_deferrals() if node else ([], {})
        states = sorted(self.raw.items())
        for _i, (state, accs) in enumerate(states):
            if _i % 500 == 0:
                progress.fraction("candidates", _i, len(states))
            memguard.check()        # refuse a crossed memory ceiling here, on the main thread
            live = [x for x in accs if not x[1]["construction"] and not x[1]["final"]]
            if not any(x[1]["rw"] == "write" for x in live):
                continue
            by_ctx: dict[str, list] = {}
            for x in live:
                by_ctx.setdefault(x[0].id, []).append(x)
            ids = sorted(by_ctx)
            # within one context owners do not matter: one access per (function, line, rw, via, locks).
            # an access whose every owner is fresh is confined to the call that made its object: no pair in its context
            flat = {cid: _dedup([x for x in xs if not (x[5] and all(o.startswith("fresh:") for o in x[5]))])
                    for cid, xs in by_ctx.items()}
            rmw = {cid: _rmw_ids(xs) for cid, xs in flat.items()}
            kinds: dict[tuple, tuple] = {}
            for i, c1 in enumerate(ids):
                for c2 in ids[i + 1:]:
                    if node and not _node_shared(state):
                        continue                # separate heaps pair nothing but SAB/workerData
                    for x in by_ctx[c1]:
                        for y in by_ctx[c2]:
                            if x[1]["rw"] != "write" and y[1]["rw"] != "write":
                                continue
                            if _quiet(x[1], y[1]) or x[3] & y[3]:
                                continue
                            if _volatile_safe(x, y, rmw[c1] | rmw[c2]):
                                continue          # ordered by the volatile, and atomic
                            k = self.pair_kind(x, y)
                            if k is None:
                                continue          # two owners that never hold one object
                            pk = (_key(x), _key(y))
                            if pk not in kinds or (k == "hard" and kinds[pk][0] != "hard"):
                                kinds[pk] = (k, x, y)     # one pair per two accesses: hard wins over escaped
            pairs = [(x, y) for k, x, y in kinds.values() if k == "hard"]
            escaped = [(x, y) for k, x, y in kinds.values() if k == "escaped"]
            pooled = []
            for cid in ids:
                cx = self.by_id[cid]
                if cx.handoff == "pool" and cx.workers != 1:
                    pooled += _caller_pairs(flat[cid])
            pairs += pooled
            cpairs = _caller_pairs(flat.get("caller", []))
            if node:
                cpairs = self._node_gate_cpairs(cpairs)
                cpairs = cpairs + self._node_deferral_pairs(flat.get("caller", []), dedges, dclosures, state)
            if pairs:
                c = self.candidate(state, "cross-context", pairs, live)
                if pooled:
                    c.notes.append("two workers of one executor (several workers) conflict on this item")
                if escaped:
                    c.owners = sorted({o for p in escaped for x in p for o in x[5] if o != "?"})
                    c.notes.append(f"{len(escaped)} more pair(s) need an object used outside its owner "
                                   f"({', '.join(c.owners)}): not counted")
            elif escaped:
                c = self.candidate(state, "cross-context", escaped, live)
                c.owners = sorted({o for p in escaped for x in p for o in x[5] if o != "?"})
                c.owner_only = c.depends_on_sharing = True
                c.notes.append(f"owner: every pair has, on one side, an object held by its owner "
                               f"({', '.join(c.owners)}) that the project builds itself, and on the other the caller "
                               f"using such an object directly: this races only if code uses an owner's object "
                               f"outside it")
            elif cpairs:
                kind = "caller-read-then-write" if _rmw(flat["caller"]) else "caller-caller"
                c = self.candidate(state, kind, cpairs, live)
            else:
                continue
            if cpairs:
                c.caller_caller = True
                c.caller_pairs = self.sample(cpairs)
                c.caller_gil = "reachable"
                if node:
                    c.windows = self._node_windows(cpairs)
                    if c.kind == "cross-context":
                        c.notes.append("caller-vs-caller: the loop also re-enters on this item through awaits "
                                       "(caller_pairs); that part needs no second thread")
                elif c.kind == "cross-context":
                    c.notes.append("caller-vs-caller: two user threads in the caller context also conflict on this "
                                   "item (caller_pairs); that part depends on one object being shared between them")
            if c.depends_on_sharing:
                owner = state.rsplit(".", 1)[0]
                qid = f"Q{len(questions) + 1}"
                text = (f"Is a `{owner}` object that belongs to {', '.join(c.owners)} used outside it, by another "
                        f"thread?" if c.owner_only else f"Is one `{owner}` object used by several threads at once?")
                ev = [f"{state}: {p[0].function} {p[0].rw}s at {p[0].file}:{p[0].line}, {p[1].function} "
                      f"{p[1].rw}s at line {p[1].line} (locks in common: none)" for p in c.pairs[:3]]
                questions.append(Question(qid, text, owner, [state], ev))
                c.question = qid
            self.score(c)
            out.append(c)
        out.sort(key=lambda c: (-c.score, c.state))
        return out, questions

    def functions(self) -> dict:
        out = {}
        if self.r.lang == "python":           # native shapes, formatted from the rows
            for q, f in sorted(self.r.fns.items()):
                det = {"file": f["file"], "line": f["start"], "async": f["async"],
                       "entry_locks": list(f["entry_locks"]),
                       "calls": [{"line": c["line"], "targets": list(c["targets"]), "status": c["status"],
                                  "text": c["text"], "locks": list(c["held"])} for c in f["calls"]],
                       "accesses": [{"state": a["state"], "rw": a["rw"], "line": a["line"],
                                     "locks": list(a["held"]),
                                     "locks_with_entry": list(a["locks_with_entry"]),
                                     "via": a["via"], **({"name": a["name"]} if a.get("name") else {})}
                                    for a in f["accesses"]],
                       "acquires": [dict(x) for x in f["acquires"]],
                       "switch_points": [list(x) for x in f["switch_points"]],
                       "handoffs": [dict(x) for x in f["handoffs"]],
                       "blocking": [dict(x) for x in f["blocking"]],
                       "blocks_via": list(f["blocks_via"])}
                if f.get("start_shared"):
                    det["start_shared"] = [dict(x) for x in f["start_shared"]]
                if f.get("process_shared"):
                    det["process_shared"] = [dict(x) for x in f["process_shared"]]
                out[q] = det
            return out
        # Java names its own blocking waits; through callees (every call edge) they are blocks_via, the
        # Python rule: one row per callee and call line with the callee's own blocking ops. No transitive closure:
        # blocking beyond one call edge is a follow-up.
        bf = {t: {b.get("op") for b in (ff.get("blocking") or [])}
              for t, ff in self.r.fns.items() if ff.get("blocking")}
        for q, f in sorted(self.r.fns.items()):
            out[q] = {"file": f["file"], "line": f["start"], "end": f.get("end"), "async": False,
                      "entry_locks": [],
                      "throws": f.get("throws", False), "throw_lines": f.get("throw_lines", []),
                      "tries": f.get("tries", []),
                      "calls": [{"line": c["line"], "targets": self.r.call_targets(c),
                                 "status": "proj" if c["status"] == "ext" and self.r.call_targets(c) else c["status"],
                                 "text": c["text"], "locks": c["held"],
                                 **({"method": c["method"]} if "method" in c else {})}
                                for c in f["calls"]],
                      "accesses": [{"state": a["state"], "rw": a["rw"], "line": a["line"], "locks": a["held"],
                                    "locks_with_entry": a["held"], "final": a.get("final", False),
                                    "static": a.get("static", False),
                                    "via": "construction" if a["construction"] else a["via"]} for a in f["accesses"]],
                      "acquires": f["acquires"], "switch_points": [], "handoffs": [],
                      "blocking": [dict(x) for x in f.get("blocking", [])],
                      "blocks_via": [{"line": line, "callee": t, "ops": sorted(bf[t])}
                                     for t, line in sorted({(t, c["line"]) for c in f["calls"]
                                                            for t in self.r.call_targets(c) if t in bf and t != q},
                                                           key=lambda x: (x[1], x[0]))]}
        return out

    def handoffs(self) -> dict:
        out: dict[str, list] = {}
        ctx_of = {}
        for c in self.ctxs:
            if c.id != "caller":
                ctx_of[tuple(c.entries)] = c.id
        for s in self.r.raw["starts"]:
            targets = tuple(self.r.dispatch(s["targets"]))
            if targets:
                out.setdefault(s["function"], []).append({
                    "line": s["line"], "targets": list(targets), "api": s.get("api", ""), "kind": s["kind"],
                    "contexts": [ctx_of.get(targets, "")], "locks": [], "confidence": "type",
                    "executor": s.get("executor")})   # the field submitted to (airtight-single check)
        return out

    def intent(self) -> dict[str, str]:
        """A class shows thread-safety intent when one of its methods takes a lock or is synchronized, one of its
        fields holds a synchronised object, or one of its methods starts a context."""
        out: dict[str, str] = {}
        for q, f in sorted(self.r.fns.items()):
            cls = f["class"]
            if cls in out:
                continue
            if f["synchronized"]:
                out[cls] = f"{q} is synchronized"
            elif f["acquires"]:
                out[cls] = f"{q} takes {f['acquires'][0]['lock']}"
        for s in self.r.raw["starts"]:
            cls = self.r.fns.get(s["function"], {}).get("class")
            if cls and cls not in out and s["kind"] in ("thread", "pool"):
                out[cls] = f"{s['function']} starts a {'pool task' if s['kind'] == 'pool' else 'thread'}"
        for c in self.r.classes.values():
            if c["name"] in out or self.r.lang == "node":
                continue                        # Java's Lock-name knowledge is meaningless on TS field types
            for fd in c["fields"]:
                t = fd["type"]
                if t.startswith("java.util.concurrent.") and not t.startswith("java.util.concurrent.locks.") \
                        or "Lock" in t.rsplit(".", 1)[-1]:
                    out[c["name"]] = f"{c['name']}.{fd['name']} holds a {t.rsplit('.', 1)[-1]}"
                    break
        return out


def _index(r: _Raw, root: Path) -> CodeIndex:
    if r.lang == "python":                # placed (module-graph formation is native judgment)
        parts = _dec(r.raw["index"])
        index = CodeIndex(root, parts["modules"], parts["imports"], parts["bundles"], parts["symbols"],
                          parts["sites"], parts["external"], dotted=parts["dotted"],
                          absolute_import=parts["absolute_import"], py2_files=parts["py2_files"],
                          language="python", django_models=parts.get("django_models", {}),
                          sqla_models=parts.get("sqla_models", {}))
        index.__dict__["_py2_texts"] = parts["py2_texts"]
        if parts["members"] is not None:  # native members() cache, when analysis populated it
            index.__dict__["_members"] = parts["members"]
        return index
    modules: dict[str, Module] = {}
    dotted: dict[str, str] = {}
    module_of: dict[str, str] = {}
    lines: dict[str, int] = {}
    for f in r.raw["files"]:
        rel, pkg = f["path"], f["package"] or "(default)"
        base = rel.rsplit("/", 1)[-1]
        for s in _SUFFIX.get(r.lang, (".java",)):   # node strips one of several suffixes
            base = base.removesuffix(s)
        d = f"{f['package']}.{base}" if f["package"] else base
        dotted[rel] = d
        module_of[d] = pkg
        m = modules.setdefault(pkg, Module(pkg, rel.rsplit("/", 1)[0] if "/" in rel else "."))
        m.files.append(rel)
        try:
            lines[rel] = (root / rel).read_text(errors="replace").count("\n") + 1
        except OSError:
            lines[rel] = 0
    for m in modules.values():
        m.files.sort()
        if r.lang == "node":
            # node qualified names carry the file stem (src.index.Pool), so the depth rule below
            # misses every class; a name is module-level when stripping its last segment recovers the
            # file's dotted stem, and module-level exported functions join the classes (Go and Java
            # list classes only, but a node module's operations include its exported functions).
            m.exported = sorted({c["name"].rsplit(".", 1)[-1] for c in r.classes.values()
                                 if c["public"] and c["file"] in m.files
                                 and c["name"].rsplit(".", 1)[0] == dotted.get(c["file"], "")}
                                | {q.rsplit(".", 1)[-1] for q, f in r.fns.items()
                                   if f["public"] and f["file"] in m.files and "$" not in q
                                   and q.rsplit(".", 1)[0] == dotted.get(f["file"], "")})
        else:
            m.exported = sorted(c["name"].rsplit(".", 1)[-1] for c in r.classes.values()
                                if c["public"] and c["file"] in m.files and c["name"].count(".") ==
                                (m.name.count(".") + 1 if m.name != "(default)" else 0))
    symbols: dict[str, Symbol] = {}
    for c in r.classes.values():
        symbols[c["name"]] = Symbol(c["name"], "class", module_of.get(dotted.get(c["file"], ""), ""), c["file"],
                                    c["start"], c["end"], c.get("digest", ""))
    for q, f in r.fns.items():
        symbols[q] = Symbol(q, "method", module_of.get(dotted.get(f["file"], ""), ""), f["file"], f["start"], f["end"],
                            f["digest"])
    if r.lang == "lean":
        # Lean access states (ref spellings like `VAR(r)`) are index symbols, so `@code` can cite the
        # state a variable models (the TLA lint resolves refs through the index): first site wins.
        for q in sorted(r.fns):
            f = r.fns[q]
            for a in f["accesses"]:
                s = a.get("state") or ""
                if s and s not in symbols:
                    symbols[s] = Symbol(s, "attribute", module_of.get(dotted.get(f["file"], ""), ""),
                                        f["file"], a["line"], a["line"], "")
    for rel, d in dotted.items():
        if d not in symbols:
            text = ""
            try:
                text = (root / rel).read_text(errors="replace")
            except OSError:
                pass
            symbols[d] = Symbol(d, "module", module_of[d], rel, 1, lines[rel],
                                hashlib.sha256(text.encode()).hexdigest()[:16])
    # file graph: a file uses the files of the project classes its functions call and whose state they touch
    cls_file = {c["name"]: dotted[c["file"]] for c in r.classes.values() if c["file"] in dotted}
    file_graph: dict[str, set] = {d: set() for d in dotted.values()}

    def owner_class(name: str) -> str | None:
        while name and name not in cls_file:
            name = name.rpartition(".")[0]
        return name or None
    for q, f in r.fns.items():
        src = dotted.get(f["file"])
        if src is None:
            continue
        for c in f["calls"]:
            for t in c["targets"]:
                k = owner_class(t.rpartition(".")[0])
                if k and cls_file[k] != src:
                    file_graph[src].add(cls_file[k])
        for a in f["accesses"]:
            k = owner_class(a["state"].rpartition(".")[0])
            if k and cls_file[k] != src:
                file_graph[src].add(cls_file[k])
    for rel, ims in r.raw["imports"].items():
        src = dotted.get(rel)
        for im in ims:
            k = owner_class(im.removeprefix("static ").removesuffix(".*"))
            if src and k and cls_file[k] != src:
                file_graph[src].add(cls_file[k])
    imports: dict[str, set] = {m: set() for m in modules}
    for src, dsts in file_graph.items():
        for d in dsts:
            if module_of[d] != module_of[src]:
                imports[module_of[src]].add(module_of[d])
    external: dict[str, set] = {m: set() for m in modules}
    for rel, ims in r.raw["imports"].items():
        for im in ims:
            name = im.removeprefix("static ").removesuffix(".*")
            if owner_class(name) is None and rel in dotted:
                external[module_of[dotted[rel]]].add(name.split(".")[0])
    bundles = _package_bundles(sorted(modules), {d: sorted(v) for d, v in file_graph.items()}, module_of)
    index = CodeIndex(root, dict(sorted(modules.items())), {m: sorted(v) for m, v in sorted(imports.items())}, bundles,
                      dict(sorted(symbols.items())), [], {m: sorted(v) for m, v in sorted(external.items())},
                      dotted=dict(sorted(dotted.items())), language=r.lang)
    index.__dict__["_members"] = _members(r, module_of, dotted, root)
    return index


def java_locals(r: _Raw) -> dict[str, list[tuple[str, int]]]:
    """Each method local as ``<function>.<name>`` -> its assignments (function, line). A local is a bare name a
    ``defs`` row assigns, inside the innermost function whose lines hold the row (a lambda's local is the lambda's),
    that is not a field of that function's class."""
    by_file: dict[str, list] = {}
    for q, f in r.fns.items():
        by_file.setdefault(f["file"], []).append((q, f))
    out: dict[str, list[tuple[str, int]]] = {}
    for file, rows in (r.raw.get("defs") or {}).items():
        fns = by_file.get(file, [])
        for d in rows:
            inner = min(((q, f) for q, f in fns if f["start"] <= d["line"] <= f["end"]),
                        key=lambda x: x[1]["end"] - x[1]["start"], default=None)
            if inner is None:
                continue
            q = inner[0]
            fields = {fd["name"] for fd in (r.classes.get(q.rsplit(".", 1)[0]) or {}).get("fields", [])}
            for n in d["names"]:
                if "." not in n and n not in fields:
                    out.setdefault(f"{q}.{n}", []).append((q, d["line"]))
    return out


def _members(r: _Raw, module_of: dict, dotted: dict, root: Path) -> dict[str, Symbol]:
    """Each field ``<class>.<field>`` as an ``attribute`` symbol at its declaration line, so a spec variable's
    ``@code`` resolves for Java state and lock fields (``CodeIndex.members`` finds Python's by parsing the source)."""
    from ..index.python import _digest
    out: dict[str, Symbol] = {}
    texts: dict[str, list[str]] = {}
    for c in r.classes.values():
        rel = c["file"]
        if rel not in texts:
            try:
                texts[rel] = (root / rel).read_text(errors="replace").splitlines()
            except OSError:
                texts[rel] = []
        for fd in c["fields"]:
            ln = fd.get("line") or c["start"]
            src = texts[rel][ln - 1] if 0 < ln <= len(texts[rel]) else ""
            q = f"{c['name']}.{fd['name']}"
            out[q] = Symbol(q, "attribute", module_of.get(dotted.get(rel, ""), ""), rel, ln, ln, _digest(src))
    # each method local, at its first assignment, so ``@code <function>.<local>`` resolves
    for name, sites in java_locals(r).items():
        if name in out:
            continue
        q, ln = sites[0][0], min(line for _, line in sites)
        rel = r.fns[q]["file"]
        if rel not in texts:
            try:
                texts[rel] = (root / rel).read_text(errors="replace").splitlines()
            except OSError:
                texts[rel] = []
        src = texts[rel][ln - 1] if 0 < ln <= len(texts[rel]) else ""
        out[name] = Symbol(name, "local", module_of.get(dotted.get(rel, ""), ""), rel, ln, ln, _digest(src))
    if r.lang in ("go", "node"):                   # package-level vars as global symbols, so
        for v in r.raw.get("vars", []) or []:     # @code pkg.Var resolves (malformed rows skipped)
            if not (isinstance(v, dict) and v.get("name") and v.get("file") and v.get("line")):
                continue
            rel = v["file"]
            if rel not in texts:
                try:
                    texts[rel] = (root / rel).read_text(errors="replace").splitlines()
                except OSError:
                    texts[rel] = []
            ln = v["line"]
            src = texts[rel][ln - 1] if 0 < ln <= len(texts[rel]) else ""
            out[v["name"]] = Symbol(v["name"], "global", module_of.get(dotted.get(rel, ""), ""),
                                    rel, ln, ln, _digest(src))
    return dict(sorted(out.items()))


def _contracts(raw: dict) -> list[dict]:
    """Stated thread-safety contracts (Java JCIP, Go doc phrases) normalized to
    ``{target, on, kind, value, phrase, file, line}``, sorted; malformed rows skipped, a missing
    key (raw v1) means none. Polarity and text live in ``survey/slices.py`` (semantics); this is
    carriage."""
    out = []
    for c in raw.get("contracts", []) or []:
        if not (isinstance(c, dict) and c.get("target") and c.get("on") and c.get("kind")):
            continue
        out.append({"target": c["target"], "on": c["on"], "kind": c["kind"],
                    "value": c.get("value") or "", "phrase": c.get("phrase") or "",
                    "file": c.get("file") or "", "line": c.get("line") or 0})
    return sorted(out, key=lambda c: (c["target"], c["kind"], c["line"]))


def inputs_from_raw(raw: dict, root: str | Path) -> Inputs:
    """The output layer for a raw document of the tree at ``root``."""
    t0 = time.perf_counter()
    root = Path(root).resolve()
    r = _Raw(raw, root)
    b = _Build(r)
    progress.complete_stage("build")
    cands, questions = b.candidates()
    progress.complete_stage("candidates")
    calls = dict(raw.get("calls", {}))
    calls.setdefault("top_unresolved", [])
    if r.lang == "python":                # placed judgments + shared env/static text
        from ..index.concurrency import ASSUMPTION, LIMITS as PY_LIMITS
        env = raw["env"]
        facts = ConcurrencyFacts(str(root), None, env["interpreter"], env["switch_analysis"], b.ctxs,
                                 cands, questions, _dec(raw["placed"]["calls"]),
                                 _dec(raw["placed"]["unresolved_accesses"]), 0.0, list(PY_LIMITS),
                                 runtime=env["runtime"], assumption=ASSUMPTION, functions=b.functions())
        for k in ("state_aliases", "may_aliases", "ctypes_targets", "script_files", "asyncio_only",
                  "project_loops", "loop_candidates", "process_contexts", "process_facts",
                  "signal_facts", "deployment", "processes"):
            setattr(facts, k, _dec(raw["placed"][k]))
        facts._derived = _dec(raw["placed"]["derived"])
        facts._question_subjects = _dec(raw["placed"]["question_subjects"])
    else:
        lims = list(LIMITS.get(r.lang, []))
        if raw.get("provenance", {}).get("reader") == "lean-text":
            lims += list(LEAN_TEXT_LIMITS)
        facts = ConcurrencyFacts(str(root), None, raw.get("language", ""), f"none: {r.lang} (no interpreter lock)",
                                 b.ctxs, cands, questions, calls, 0, round(time.perf_counter() - t0, 3),
                                 lims, runtime=r.lang or "unknown", functions=b.functions())
    fc: dict[str, set] = {}
    for cid, (entry, _) in b.closures.items():
        for q in entry:
            fc.setdefault(q, set()).add(cid)
    if r.lang == "java":
        structural, preconditions = java_structural(raw, root), java_preconditions(raw, root)
    elif r.lang == "go":                              # structural lands; preconditions stay empty
        structural, preconditions = go_structural(raw, root), {}
    elif r.lang == "lean":                          # structural lands; preconditions stay empty
        structural, preconditions = lean_structural(raw, root), {}
    elif r.lang == "python":              # native _derived shape exactly (union deferred)
        structural, preconditions = None, None
    else:
        structural, preconditions = {}, {}
    if r.lang != "python":
        facts._derived = {
            "function_contexts": {q: sorted(v) for q, v in sorted(fc.items())},
            "intent": b.intent(),
            "mro": {c: r.mro(c) for c in sorted(r.classes)},
            "subclasses": {c: sorted(r.subclasses(c)) for c in sorted(r.classes)},
            "containers": r.containers(),
            "docstring_claims": {},
            "handoffs": b.handoffs(), "blocking": {}, "blocking_transitive": {},
            "placed_bodies": r.placed_bodies(),
            "contexts": sorted(b.ctxs, key=lambda c: c.id),
            "structural": structural,                 # the structural track's candidates
            "preconditions": preconditions,           # methods whose doc states a precondition
            "contracts": _contracts(raw),             # stated thread-safety contracts, normalized
        }
        if "provenance" in raw:                       # no default: absence is engine-direct, and the
            facts._derived["provenance"] = raw["provenance"]    # V2 differential gate compares _derived exactly
        elif "lean_trust" in raw:                     # ...unless the weak shape attests the grade
            from ..index.lean_text import is_weak_raw
            if is_weak_raw(raw):                      # stripped mark, weak shape: still weak
                facts._derived["provenance"] = {"reader": "lean-text"}
    index = _index(r, root)
    if r.lang == "python":                # transcribed (computed natively in the emitter)
        risk = _dec(raw["placed"]["risk"])
    else:
        risk = _risk(index, cands, b)
    if r.resolve_caps:
        print(f"deixon resolve-caps: {r.resolve_caps} capped of {r.resolve_calls} top-level resolutions",
              file=sys.stderr)
    if r.lang == "java":
        from .java_patterns import java_patterns       # the pattern track on Java
        _pats = java_patterns(raw, root, built=(r, b))
    elif r.lang == "go":                              # the pattern track on Go
        from .go_patterns import go_patterns
        _pats = go_patterns(raw, root, built=(r, b))
    elif r.lang == "node":                          # the pattern track on Node
        from .node_patterns import node_patterns
        _pats = node_patterns(raw, root, built=(r, b))
    elif r.lang == "python":              # transcribed (computed natively in the emitter)
        _pats = _dec(raw["placed"]["patterns"])
    else:
        _pats = []
    progress.complete_stage("patterns")
    return Inputs(r.lang, index, facts, _pats, risk)   # built once


def _check_then_act(f: dict) -> set[str]:
    """The fields function ``f`` reads and then writes (same or later line), outside construction, with no lock
    held at the write."""
    reads: dict[str, int] = {}
    for a in f["accesses"]:
        if a["rw"] == "read" and a["via"] == "attribute" and not a["construction"]:
            reads[a["state"]] = min(reads.get(a["state"], a["line"]), a["line"])
    return {a["state"] for a in f["accesses"] if a["rw"] == "write" and a["via"] == "attribute" and not a["construction"]
            and not a["held"] and a["state"] in reads and reads[a["state"]] <= a["line"]}


def _risk(index: CodeIndex, cands: list, b: _Build) -> list[dict]:
    """A module's risk prior: the reasons and weights of ``survey/census.py``'s ``risk_ranking``, from the index and
    the raw facts only, never from the candidates (``cands`` is unused: a prior that counted them
    would shift whenever pairing changed).
    Multi-writer state: a field written outside construction from two or more modules, once
    per writing module. Check-then-act: a function reading a field and writing it at the same or a later line with no
    lock held at the write, per (function, field). Import cycle: per module in a bundle of several. Lock: per
    acquisition site. Worker: per start. No history (``changes`` 0); no retry, deployment or state-machine detector."""
    from ..survey.census import _WEIGHTS
    reasons: dict[str, dict[str, int]] = {m: {} for m in index.modules}

    def add(m, k, n=1):
        if m in reasons and n:
            reasons[m][k] = reasons[m].get(k, 0) + n
    writers: dict[str, set] = {}
    for f in b.r.fns.values():
        m = index.module_of_file(f["file"])
        for a in f["accesses"]:
            if a["rw"] == "write" and a["via"] == "attribute" and not a["construction"]:
                writers.setdefault(a["state"], set()).add(m)
        add(m, "check-then-act", len(_check_then_act(f)))
        add(m, "lock", len(f["acquires"]))
    for st, ms in writers.items():
        if len(ms) > 1:
            for m in ms:
                add(m, "multi-writer state")
    for bundle in index.bundles:
        if len(bundle) > 1:
            for m in bundle:
                add(m, "import cycle")
    for s in b.r.raw["starts"]:
        add(index.module_of_file(s["file"]), "worker or consumer")
    score = {m: float(sum(_WEIGHTS[k] * n for k, n in rs.items())) for m, rs in reasons.items()}
    return [{"module": m, "score": v, "structural_score": v, "changes": 0, "reasons": dict(sorted(reasons[m].items())),
             "files": []} for m, v in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))]


NOT_DETECTED = ("Java: no detector for SQL writes, state machines, retries, timeouts, consumers or in-process state; "
                "those counts are 0 by absence, not measured")
GO_NOT_DETECTED = ("Go: no detector for SQL writes, state machines, retries, timeouts, consumers or in-process state; "
                   "those counts are 0 by absence, not measured")
NODE_NOT_DETECTED = ("Node: no detector for SQL writes, state machines, retries, timeouts, consumers or in-process "
                     "state; those counts are 0 by absence, not measured")
LEAN_NOT_DETECTED = ("Lean (text-weak facts): no detector for SQL writes, state machines, retries, timeouts, "
                     "consumers or in-process state; those counts are 0 by absence, not measured")

#: per-language census strings, filled into the one shared census body
_CENSUS_TEXT = {
    "java": {"history": "none: the Java census reads no history", "noun": "Java file(s)",
             "switch": "Java: no interpreter lock; any two statements of different threads may interleave"},
    "go": {"history": "none: the Go census reads no history", "noun": "Go file(s)",
           "switch": "Go: no interpreter lock; any two statements of different goroutines may interleave"},
    "node": {"history": "none: the Node census reads no history", "noun": "JS/TS file(s)",
             "switch": "Node: no interpreter lock; workers are OS threads on separate heaps, the main thread one "
                       "cooperative loop"},
    "lean": {"history": "none: the Lean census reads no history", "noun": "Lean file(s)",
             "switch": "Lean: no interpreter lock; any two statements of different Tasks may interleave"},
}


def _census_from_raw(raw: dict, root: Path, lang: str):
    """The census of an extractor tree (Java, Go, Node) in ``survey/census.Census``'s shape: multi-writer state
    (written outside construction from two or more modules) and attributes (two or more functions); sites for each
    lock acquisition, each start (a worker) and each check-then-act; the risk rows of ``_risk``. No history."""
    from ..survey.census import Boundary, Census
    t = _CENSUS_TEXT[lang]
    inp = inputs_from_raw(raw, root)
    index = inp.index
    b = _Build(_Raw(raw, root))
    mods: dict[str, set] = {}
    fns: dict[str, set] = {}
    sites: dict[str, list] = {k: [] for k in ("retry", "lock", "timeout", "worker", "consumer", "check-then-act",
                                              "in-process-state", "lock-guards-write")}
    for q, f in sorted(b.r.fns.items()):
        m = index.module_of_file(f["file"])
        for a in f["accesses"]:
            if a["rw"] == "write" and a["via"] == "attribute" and not a["construction"]:
                mods.setdefault(a["state"], set()).add(m)
                fns.setdefault(a["state"], set()).add(q)
        for a in f["acquires"]:
            sites["lock"].append({"module": m, "function": q, "file": f["file"], "line": a.get("line", 0),
                                  "target": a["lock"], "note": "in-process"})
        for st in sorted(_check_then_act(f)):
            sites["check-then-act"].append({"module": m, "function": q, "file": f["file"], "line": f.get("start", 0),
                                            "target": st, "note": ""})
    for s in raw["starts"]:
        sites["worker"].append({"module": index.module_of_file(s["file"]), "function": s["function"],
                                "file": s["file"], "line": s["line"], "target": ",".join(s.get("targets", [])),
                                "note": s.get("kind", "")})
    files = sorted({f["file"] for f in b.r.fns.values()})
    size = {"modules": len(index.modules), "files": len(files), "bundles": len(index.bundles),
            "packages": len(index.modules), "scripts": 0, "unparsed_files": 0, "py2_rewritten_files": 0}
    mod_errs: list = []
    if lang == "go":
        # the denominator counts what LOADED, never skipped dirs (a tree
        # whose nested modules failed to load must not claim their packages).
        loaded = {index.module_of_file(f["file"]) for f in b.r.fns.values()}
        size["modules"] = size["packages"] = len(loaded)
        size["bundles"] = len([bd for bd in index.bundles if set(bd) & loaded])
        mod_errs = list(raw.get("module_errors", []))
    boundary = Boundary(missing_imports=[], unparsed_files=[], shallow=None, sparse=None, partial_filter=None,
                        history=t["history"],
                        denominator=f"this tree holds {size['modules']} package(s), {size['files']} {t['noun']}, "
                                    f"{size['bundles']} bundle(s)",
                        size=size, switch_note=t["switch"], module_errors=mod_errs)
    c = Census(scope="local", boundary=boundary, modules=list(index.modules),
               cycles=[bd for bd in index.bundles if len(bd) > 1],
               multi_writer={k: sorted(v) for k, v in sorted(mods.items()) if len(v) > 1},
               state_machines={}, sites=sites)
    c.risk = inp.census_risk
    cf = inp.facts.counts()
    c.concurrency = {k: cf[k] for k in ("contexts", "candidates", "questions", "unresolved_calls")}
    c.multi_writer_attributes = {k: sorted(v) for k, v in sorted(fns.items()) if len(v) > 1}
    return c


def java_census(raw: dict, root: str | Path):
    """The census of a Java tree (``_census_from_raw``)."""
    return _census_from_raw(raw, Path(root).resolve(), "java")


def go_census(raw: dict, root: str | Path):
    """The census of a Go tree (``_census_from_raw`` with Go strings)."""
    return _census_from_raw(raw, Path(root).resolve(), "go")


def node_census(raw: dict, root: str | Path):
    """The census of a Node tree (``_census_from_raw`` with Node strings)."""
    return _census_from_raw(raw, Path(root).resolve(), "node")


def lean_census(raw: dict, root: str | Path):
    """The census of a Lean tree (``_census_from_raw`` with Lean strings)."""
    return _census_from_raw(raw, Path(root).resolve(), "lean")

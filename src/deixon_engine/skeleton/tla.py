"""The TLA+ skeleton generator: same code in, same skeleton out.

From the code index and, when given, the deployment model, it writes the parts of a
module spec whose translation is deterministic, each marked ``@origin generated``:

- **constants**: ``Threads`` (concurrent callers); ``Instances`` when the module holds
  in-process state or locks; a candidate ``@bound`` constant for each module-level integer
  constant whose name says it is a size (``MAX_RESERVE = 10`` → ``MaxReserve``), to be
  raised by one by the bound probe — a log level such as ``BLATHER = 5`` is not one;
  one key set per database table the module writes;
- **variables**: one per database column the module writes (``@code sql:table.col``),
  per status field, per item of in-process state and per in-process lock (a function of
  the instance), and a per-thread program counter. A variable for a Python attribute is
  tagged ``@code module.Class.attr`` (attributes resolve in the code index); one the
  generator cannot tag (a module-level container, platform state) carries a TODO telling
  the agent to classify it (deixon_engine/skills/model-slice.md, "Classifying variables"), since an
  unclassified variable leaves every static confirmation uncertain;
- **platform imports** from the deployment model and the calls the index recognised: a
  database platform module when the module runs SQL, ``Pod_CrashRestart`` when the
  profile kills pods;
- **state machines**: the set of values each status field is written (literals passed to
  a method that writes the field from its parameter included; a set with a value the index
  cannot read says it is partial), and one transition per status assignment whose guard
  the code states (``if x.status == "a": x.status = "b"``) — the only action bodies the
  generator writes in full;
- **candidate actions**: one per exported operation, tagged ``@code`` with its symbol,
  with the body left ``FALSE`` and a TODO for the agent. An unwritten action is not in
  ``Next`` and is tagged ``@not-checked``, so it is neither a dead action nor an orphan,
  and neither the coverage map nor the scope gate (``scope_gap``) counts it as modelled. An action whose
  name would clash with
  a structural name (``Next``, ``Init``, ``Spec``, ``vars``, ``TypeOK``), a declared constant or
  variable, or a TLA+ keyword gets the suffix ``Op`` (a function ``next`` becomes ``NextOp(t)``);
  its ``@code`` tag still names the real function.

**Per-slice skeletons.** Given ``functions`` (dotted names, private ones allowed; the proposer's ``#<line>``
suffix is dropped), the skeleton has one candidate action per listed function instead of one per exported
operation, and only the slice's racing state (``slice_state``): the slice's own state items (``state``, from
its proposal), what one listed function writes after construction and another reads or writes (itself or
through the bundle functions it calls, two levels down), what the concurrency facts hold a race candidate on,
and the locks the listed functions acquire, by the facts' lock ids. Everything else they write is named in
the header (``not declared: ...``) for the agent to add. A private listed function only other listed
functions call has no action of its own: its callers' placeholders cite it (``inlined``). Its candidate
``@bound`` constants are only the size constants the listed functions, or the functions of the bundle they
call (followed transitively, through ``self.m()``, module functions and imports), read: a constant of another
module that none of them reads is not a bound of this slice. ``module`` names the TLA+ module, so several
slices of one bundle can each have their own spec beside the others. Action and variable names never take a
TLA+ keyword or a standard module's operator name (``Append``, ``Len``: suffix ``Op``); the module EXTENDS
Integers.

Every tag it writes is one the engine's lints accept: ``@code`` only for a reference the
code index resolves (an attribute or a module-level container is named in prose instead),
each tag on a comment line of its own and prose on separate lines (a TLA+ comment line carries
tags only when its first token is one: ``tla.text.tag_lines``). A variable's ``@code`` names the
attribute (``module.Class.attr``), never the class: a class with several locks gets one variable
per lock attribute. A method called on an attribute holding a project object
(``self._set.remove(x)`` where ``self._set = DescriptorSet()``) is a call into that class, not a
write of the attribute, so it makes no variable. A file Python cannot parse
is skipped and named in the skeleton's header, never a crash.

An attribute written on an object whose class the index cannot tell (``R.release = release``, ``R`` a local the
concurrency facts match to every class with a ``.release``) is one item, ``<function>:<receiver>.<attr>``, and one
variable (``R_release``), never one per matching class (``untyped_fan_out``); two owners of
one class name are qualified by module (``redis_Channel_release``), and a skeleton that would still declare a
name twice is refused. A class attribute every instance shares (assigned in the class body, never rebound on an
instance: ``class_level``) is tagged "per class: shared by every instance in the process", not "per instance";
a record class's fields (``@dataclass``, attrs, ``NamedTuple``) are per instance whatever default the class
body gives them, and only a ``ClassVar`` or an unannotated name in such a body is a class attribute. A per-slice skeleton instantiates the database platform only when the slice's own code runs SQL.

What it never writes: Init, the atomicity of an action, properties. A skeleton is not
checkable as generated — ``Init == FALSE`` makes the one-state lint reject it — and once ``Init`` is
written a clean verdict is still refused (``require_agent_action``, ``PlaceholderRefused``) on the surfaces
that finalise one until one action is the agent's. The header's last line counts the placeholders
(``placeholders when last generated or merged: N of M actions ...``, ``survey.coverage.placeholder_census``),
as of this generation or the last merge.

``merge`` regenerates a skeleton under an existing spec: generated elements are replaced,
agent elements (``@origin agent``) are kept verbatim — definitions, and the variables and
constants the agent declared (with their comments) and the modules it added to EXTENDS —
and an agent element whose ``@code`` symbol's source changed is flagged for the agent to
revisit. The agent's header comments (between the MODULE line and the
first declaration) are kept below the generated header. A generated declaration or definition
whose name the agent already defines or declares (a generated ``CONSTANT Threads`` beside the
agent's ``Threads == ...``) is skipped, and so is a generated placeholder action for a function
an agent definition already models (``@code``); each skip is listed in ``skipped``. Once the spec has agent
elements, a generated VARIABLE or CONSTANT it does not declare is not added back (the agent deleted it), nor
a generated variable whose ``@code`` target an agent variable already models; a generated element an agent
definition uses is kept even when this generation no longer makes it; an untagged definition the generator
does not write is the agent's; every definition ends up above its first use (``RECURSIVE`` lines with it).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..deploy.model import DB_ISOLATION_MODULE, DeploymentModel
from ..errors import Refusal
from ..index.python import CodeIndex, Site, bundle_name
from ..tla.text import identifiers, read_module
from ..trace.tags import parse_tags

VERSION = "1"


def camel(name: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", name) if p]
    return "".join(p[:1].upper() + p[1:].lower() if p.isupper() else p[:1].upper() + p[1:] for p in parts)


def ident(name: str) -> str:
    name = name.replace("[]", "_elem")   # an elements' state (``mod.C.tasks[]``) keeps a name
    s = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")   # distinct from its container's (``tasks``)
    return s if not s[:1].isdigit() else f"v_{s}"


def module_name(bundle: tuple[str, ...]) -> str:
    return "".join(camel(m.split(".")[-1]) for m in bundle)


# names a generated action must never take: the spec's own structure, and TLA+ keywords
STRUCTURAL = ("Next", "Init", "Spec", "vars", "TypeOK", "Fairness", "Done", "Termination")
TLA_KEYWORDS = frozenset("""ASSUME ASSUMPTION AXIOM BOOLEAN CASE CHOOSE CONSTANT CONSTANTS DOMAIN ELSE ENABLED
EXCEPT EXTENDS FALSE IF IN INSTANCE LET LOCAL MODULE OTHER SF_ STRING SUBSET THEN THEOREM TRUE UNCHANGED UNION
VARIABLE VARIABLES WF_ WITH LAMBDA RECURSIVE""".split())
ACTION_SUFFIX = "Op"


# operators of the standard modules a spec commonly EXTENDS: an action or variable of one of these names fails
# SANY ("already defined") as soon as the agent adds the module (``Append`` beside Sequences!Append)
STANDARD_OPERATORS = frozenset("""Nat Int Real Infinity Seq Len Append Head Tail SubSeq SelectSeq IsFiniteSet
Cardinality Print PrintT Assert JavaTime TLCGet TLCSet Permutations SortSeq RandomElement Any ToString TLCEval
IsABag BagToSet SetToBag BagIn EmptyBag CopiesIn BagCup BagUnion SubBag BagOfAll BagCardinality""".split())


def free_name(name: str, taken: set[str]) -> str:
    """``name``, or ``name`` with the action suffix (repeated) while it clashes with a taken name, a TLA+
    keyword or an operator of a standard module."""
    while name in taken or name in TLA_KEYWORDS or name in STANDARD_OPERATORS:
        name += ACTION_SUFFIX
    return name


def cite_symbol(name: str) -> str:
    """A symbol as a tag cites it: a Java synthetic method's ``@`` (``start$lambda@56:24``) written ``#``, since an ``@``
    would end the tag. Python names have neither."""
    return name.replace("@", "#") if "$" in name else name


def strip_site(name: str) -> str:
    """A function name without the proposer's site suffix (``pkg.mod.Class.method#2081`` -> ``...method``)."""
    return re.sub(r"#\d+$", "", name.strip())


@dataclass
class _Def:
    name: str
    comments: list[str]
    body: str
    params: str = ""

    def render(self) -> str:
        head = f"{self.name}({self.params}) == " if self.params else f"{self.name} == "
        lines = [f"\\* {c}" for c in self.comments]
        body = self.body.splitlines()
        indent = " " * len(head)
        lines.append(head + body[0])
        lines += [indent + b for b in body[1:]]
        return "\n".join(lines)


@dataclass
class Skeleton:
    name: str
    text: str
    elements: dict[str, list[str]] = field(default_factory=dict)   # definition -> @code symbols
    skipped: list[str] = field(default_factory=list)              # files Python could not parse
    # a per-slice skeleton: {"declared": {item: why}, "not_declared": {item: [writers]}, "inlined": {helper:
    # [hosts]}, "locks": {lock: [acquirers]}, "source": "facts" | "ast"}; None for a bundle skeleton
    slice: dict | None = None


_SIZE = re.compile(r"^(MAX|MIN)|(^|_)(MAX|MIN|LIMIT|SIZE|COUNT|NUM|CAPACITY|RETRIES|ATTEMPTS|TRIES|LEN|LENGTH|"
                   r"DEPTH|BATCH|WORKERS|THREADS|BUFFER|BOUND|ITEMS|ENTRIES)S?(_|$)")


def _is_size(name: str) -> bool:
    """A constant whose name says it limits a size or a count: a candidate bound."""
    return bool(_SIZE.search(name.upper()))


def _unparsed(index: CodeIndex, bundle: tuple[str, ...]) -> dict[str, str]:
    """file -> parse error, for the bundle's files the code index could not parse."""
    files = {f for m in bundle for f in index.modules[m].files}
    return {s.file: s.note for s in index.of("unparsed-file") if s.file in files}


def _guarded_transitions(index: CodeIndex, bundle: tuple[str, ...]) -> list[tuple[str, str, str, str, str]]:
    """(field key, function, guard value, new value, file) for ``if x.f == "a": x.f = "b"``."""
    out = []
    skip = _unparsed(index, bundle)
    for rel in sorted({f for m in bundle for f in index.modules[m].files} - set(skip)):
        try:
            tree = index.source_ast(rel)        # the Python 2 rewrite for a file in ``index.py2_files``
        except (OSError, SyntaxError, ValueError):   # the index reads files the same way; only a second guard
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in _own_nodes(fn):        # a nested function's transitions are its own, not fn's too
                if not isinstance(node, ast.If):
                    continue
                t = node.test
                if not (isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq)
                        and isinstance(t.left, ast.Attribute) and isinstance(t.comparators[0], ast.Constant)):
                    continue
                attr = t.left.attr
                for stmt in node.body:
                    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 \
                            and isinstance(stmt.targets[0], ast.Attribute) and stmt.targets[0].attr == attr \
                            and isinstance(stmt.value, ast.Constant):
                        out.append((attr, fn.name, str(t.comparators[0].value), str(stmt.value.value), rel))
    return sorted(set(out))


def _own_nodes(fn: ast.AST):
    """The nodes of ``fn``'s body, not descending into the functions (and classes) defined in it."""
    todo = list(ast.iter_child_nodes(fn))
    while todo:
        n = todo.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            todo.extend(ast.iter_child_nodes(n))


def _lock_attributes(index: CodeIndex, bundle: tuple[str, ...]) -> dict[str, list[str]]:
    """Class -> the attributes its ``__init__`` assigns an in-process lock to (``self._lock = Lock()``)."""
    out: dict[str, list[str]] = {}
    trees: dict[str, ast.Module] = {}
    for s in index.of("lock"):
        if s.module not in bundle or s.note != "in-process" or not s.function.endswith("__init__"):
            continue
        if s.file not in trees:
            try:
                trees[s.file] = index.source_ast(s.file)
            except (OSError, SyntaxError, ValueError):
                trees[s.file] = ast.parse("")
        for n in ast.walk(trees[s.file]):
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.lineno == s.line:
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self":
                        out.setdefault(s.function.rsplit(".", 1)[0], []).append(t.attr)
    return {c: sorted(set(a)) for c, a in out.items()}


def _int_constants(index: CodeIndex, bundle: tuple[str, ...]) -> list[Site]:
    return sorted((s for s in index.of("constant") if s.module in bundle), key=lambda s: s.target)


def _chosen_functions(index: CodeIndex, functions: list[str]) -> list[str]:
    """The qualified names of ``functions`` (dotted, private allowed); refused when one does not
    name exactly one function or method in the code index."""
    from ..errors import Refusal
    out, bad = [], []
    for f in functions:
        f = strip_site(f)            # the proposer's writer names carry their site: ``...interrupt#2081``
        sym = index.resolve(f)
        if sym is None or sym.kind not in ("function", "method"):
            bad.append(f)
        else:
            out.append(sym.name)
    if bad:
        raise Refusal(f"not a function or method the code index resolves (give the dotted name, e.g. "
                      f"pkg.module.Class._method): {', '.join(bad)}")
    return sorted(set(out))


# -- what the chosen functions read and write (ast only) -----------------------------------------

_ATTR_MUTATORS = {"append", "appendleft", "extend", "extendleft", "insert", "add", "update", "setdefault", "pop",
                  "popleft", "popitem", "remove", "discard", "clear", "put", "put_nowait", "sort", "reverse",
                  "set"}
_FIRST_ARG_MUTATORS = {"heapq.heappush", "heapq.heappop", "heapq.heapify", "heapq.heapreplace",
                       "heapq.heappushpop", "bisect.insort", "bisect.insort_left", "bisect.insort_right"}


class _Source:
    """Function nodes, imports and name resolution for the code index's files, read with ast."""

    def __init__(self, index: CodeIndex):
        self.index = index
        self.trees: dict[str, ast.Module | None] = {}
        self.dotted = {s.file: s.name for s in index.symbols.values() if s.kind == "module"}
        self._imports: dict[str, dict[str, str]] = {}

    def tree(self, rel: str) -> ast.Module | None:
        if rel not in self.trees:
            try:
                self.trees[rel] = self.index.source_ast(rel)     # Python 2 files: the index's rewrite
            except (OSError, SyntaxError, ValueError, UnicodeDecodeError):
                self.trees[rel] = None
        return self.trees[rel]

    def node(self, qual: str):
        sym = self.index.symbols.get(qual)
        tree = self.tree(sym.file) if sym else None
        if tree is None:
            return None
        last = qual.rsplit(".", 1)[-1]
        return next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                     and n.name == last and n.lineno == sym.start), None)

    def imports(self, rel: str) -> dict[str, str]:
        """local name -> dotted name, for every import in the file (relative ones resolved)."""
        if rel in self._imports:
            return self._imports[rel]
        out: dict[str, str] = {}
        tree, here = self.tree(rel), self.dotted.get(rel, "")
        pkg = here if rel.endswith("__init__.py") else here.rsplit(".", 1)[0] if "." in here else ""
        for n in ast.walk(tree) if tree is not None else []:
            if isinstance(n, ast.Import):
                for a in n.names:
                    out[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    parts = pkg.split(".") if pkg else []
                    parts = parts[:len(parts) - (n.level - 1)] if n.level > 1 else parts
                    base = ".".join(parts + ([n.module] if n.module else []))
                for a in n.names:
                    if a.name != "*":
                        out[a.asname or a.name] = f"{base}.{a.name}" if base else a.name
        self._imports[rel] = out
        return out

    def class_of(self, qual: str) -> str | None:
        q = qual
        while "." in q:
            q = q.rsplit(".", 1)[0]
            sym = self.index.symbols.get(q)
            if sym is not None and sym.kind == "class":
                return q
        return None

    def name_of(self, e, rel: str, selfname: str | None, cls: str | None) -> str | None:
        """The dotted name an expression (a name or an attribute chain) refers to, or None."""
        if isinstance(e, ast.Name):
            if selfname and e.id == selfname and cls:
                return cls
            imp = self.imports(rel).get(e.id)
            return imp or f"{self.dotted.get(rel, '')}.{e.id}"
        if isinstance(e, ast.Attribute):
            base = self.name_of(e.value, rel, selfname, cls)
            return f"{base}.{e.attr}" if base else None
        return None

    def bases(self, cls: str) -> list[str]:
        node = self.node(cls)
        sym = self.index.symbols.get(cls)
        if not isinstance(node, ast.ClassDef) or sym is None:
            return []
        out = []
        for b in node.bases:
            d = self.name_of(b, sym.file, None, None)
            if d:
                hit = self.index.resolve(d) if d not in self.index.symbols else self.index.symbols[d]
                if hit is not None and hit.kind == "class":
                    out.append(hit.name)
        return out

    def member(self, cls: str, name: str, seen: set | None = None) -> str | None:
        """``cls.name`` or the first base class's ``.name`` that the code index defines."""
        seen = seen or set()
        if cls in seen:
            return None
        seen.add(cls)
        if f"{cls}.{name}" in self.index.symbols:
            return f"{cls}.{name}"
        for b in self.bases(cls):
            hit = self.member(b, name, seen)
            if hit:
                return hit
        return None

    def project_object_attributes(self, cls: str) -> set[str]:
        """The attributes of ``cls`` (and its bases) that hold an object of a project class: every assignment
        ``self.x = C(...)`` in their methods constructs a class the code index defines. A method called on one
        (``self._descriptors.remove(p)`` where ``self._descriptors = DescriptorSet()``) runs that class's code,
        which writes that class's own attributes; it is not a write of ``x``."""
        cache = self.__dict__.setdefault("_objattrs", {})
        if cls in cache:
            return cache[cls]
        cache[cls] = set()
        kinds: dict[str, set[bool]] = {}
        for c in [cls] + self.bases(cls):
            node, sym = self.node(c), self.index.symbols.get(c)
            if not isinstance(node, ast.ClassDef) or sym is None:
                continue
            for fn in node.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                me = _selfname(fn)
                for n in ast.walk(fn):
                    if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
                        continue
                    for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == me:
                            kinds.setdefault(t.attr, set()).add(self._constructs_project_class(n.value, sym.file, me, c))
        cache[cls] = {a for a, k in kinds.items() if k == {True}}
        return cache[cls]

    def _constructs_project_class(self, e, rel: str, selfname: str | None, cls: str) -> bool:
        if not isinstance(e, ast.Call):
            return False
        d = self.name_of(e.func, rel, selfname, cls)
        if not d:
            return False
        hit = self.index.symbols.get(d) or self.index.resolve(d)
        return hit is not None and hit.kind == "class"

    def attribute_owner(self, cls: str, attr: str, seen: set | None = None) -> str:
        """The class (``cls`` or a base) whose attribute ``attr`` the code index resolves; ``cls`` if none."""
        seen = seen or set()
        if self.index.resolve(f"{cls}.{attr}") is not None or cls in seen:
            return cls
        seen.add(cls)
        for b in self.bases(cls):
            if self.index.resolve(f"{b}.{attr}") is not None:
                return b
            owner = self.attribute_owner(b, attr, seen)
            if owner != b:
                return owner
        return cls


def _selfname(fn) -> str | None:
    args = fn.args.posonlyargs + fn.args.args
    return args[0].arg if args else None


def _function_context(src: _Source, qual: str):
    """(node, file, self parameter name, class) of a function: the self name of the outermost method."""
    node = src.node(qual)
    sym = src.index.symbols.get(qual)
    cls = src.class_of(qual)
    selfname = None
    if cls is not None:
        method = qual[:len(cls)] + "." + qual[len(cls) + 1:].split(".")[0]
        outer = src.node(method) if method != qual else node
        if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decos = {getattr(d, "id", getattr(d, "attr", "")) for d in outer.decorator_list}
            selfname = None if "staticmethod" in decos else _selfname(outer)
    return node, (sym.file if sym else ""), selfname, cls


def _callees(src: _Source, functions: list[str], within: set[str], limit: int = 400,
             facts=None) -> list[str]:
    """``functions`` and every function or method of the modules in ``within`` they call, transitively."""
    if getattr(src.index, "language", "python") == "node" and facts is not None:
        fns = getattr(facts, "functions", None) or {}   # Node: no AST to walk; the facts' call edges
        seen, todo = [], list(functions)
        while todo and len(seen) < limit:
            q = todo.pop(0)
            if q in seen:
                continue
            seen.append(q)
            for call in fns.get(q, {}).get("calls", []):
                for t in call.get("targets", []):
                    sym = src.index.symbols.get(t)
                    if sym is not None and sym.kind in ("function", "method") and sym.module in within \
                            and t not in seen:
                        todo.append(t)
        return seen
    seen, todo = [], list(functions)
    while todo and len(seen) < limit:
        q = todo.pop(0)
        if q in seen:
            continue
        seen.append(q)
        node, rel, selfname, cls = _function_context(src, q)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for c in ast.walk(node):
            if not isinstance(c, ast.Call):
                continue
            d = src.name_of(c.func, rel, selfname, cls)
            if not d:
                continue
            target = None
            if cls and d.startswith(cls + ".") and d.count(".") == cls.count(".") + 1:
                target = src.member(cls, d.rsplit(".", 1)[1])
            elif d in src.index.symbols:
                target = d
            sym = src.index.symbols.get(target) if target else None
            if sym is not None and sym.kind == "class":
                target = src.member(sym.name, "__init__")
                sym = src.index.symbols.get(target) if target else None
            if sym is not None and sym.kind in ("function", "method") and sym.module in within and target not in seen:
                todo.append(target)
    return seen


def _constants_read(src: _Source, functions: list[str], constants: set[str]) -> set[str]:
    """The module-level constants (dotted names, of ``constants``) that ``functions`` read."""
    out = set()
    for q in functions:
        node, rel, selfname, cls = _function_context(src, q)
        if node is None:
            continue
        for e in ast.walk(node):
            if isinstance(e, (ast.Name, ast.Attribute)) and isinstance(getattr(e, "ctx", None), ast.Load):
                d = src.name_of(e, rel, selfname, cls)
                if d in constants:
                    out.add(d)
    return out


def _self_attr(e, selfname: str | None) -> str | None:
    """``x`` when ``e`` is ``self.x``, or an item of it (``self.x[k]``). An attribute of it
    (``self.x.y``) is not a write of ``x``: it reads ``x`` and writes ``y`` on the object ``x``
    holds (``self.root._ticks = ...`` in ``registerChild`` is not a write of ``Manager.root``)."""
    while isinstance(e, ast.Subscript):
        e = e.value
    if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == selfname:
        return e.attr
    return None


def _attribute_writes(src: _Source, functions: list[str]) -> dict[str, list[str]]:
    """``Class.attr`` -> the listed functions that write it (assign, augment, item-assign, delete, or a
    mutating call), nested functions included. A mutating-named method called on an attribute that holds a
    project object (``_Source.project_object_attributes``) is not a write of it: the class's own methods write
    its own attributes."""
    out: dict[str, set[str]] = {}
    for q in functions:
        node, rel, selfname, cls = _function_context(src, q)
        if node is None or not selfname or cls is None:
            continue
        hits = set()
        objects = src.project_object_attributes(cls)
        for n in ast.walk(node):
            targets = []
            if isinstance(n, ast.Assign):
                targets = list(n.targets)
            elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
                targets = [n.target]
            elif isinstance(n, ast.Delete):
                targets = list(n.targets)
            elif isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Attribute) and f.attr in _ATTR_MUTATORS:
                    a = _self_attr(f.value, selfname)
                    # a method of a project object (self.x.remove(..), x a project class's instance) is a call
                    # into that class, which writes its own attributes, not a write of x
                    direct = isinstance(f.value, ast.Attribute) and isinstance(f.value.value, ast.Name) \
                        and f.value.value.id == selfname
                    if a and not (direct and a in objects):
                        hits.add(a)
                if n.args and src.name_of(f, rel, selfname, cls) in _FIRST_ARG_MUTATORS:
                    a = _self_attr(n.args[0], selfname)
                    if a:
                        hits.add(a)
            while targets:
                t = targets.pop()
                if isinstance(t, (ast.Tuple, ast.List)):
                    targets += list(t.elts)
                elif isinstance(t, ast.Starred):
                    targets.append(t.value)
                else:
                    a = _self_attr(t, selfname)
                    if a:
                        hits.add(a)
        for a in hits:
            out.setdefault(f"{src.attribute_owner(cls, a)}.{a}", set()).add(q)
    return {k: sorted(v) for k, v in sorted(out.items())}


def _other_receiver_store(src: _Source, q: str, attr: str) -> bool:
    """Does function ``q`` write ``.attr`` through a receiver other than ``self`` (``p.attr = ...``,
    ``self.h.attr = ...``, ``for p.attr in ...``, ``p.attr.append(...)``)? Such a write may touch another
    class's attribute of the same name, so a writer claim for it is kept, never filtered."""
    node, rel, selfname, cls = _function_context(src, q)
    if node is None:
        return True                    # cannot see it: keep the claim
    for n in ast.walk(node):
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del)) and n.attr == attr \
                and _self_attr(n, selfname) != attr:
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            if n.func.attr in _ATTR_MUTATORS and isinstance(n.func.value, ast.Attribute) \
                    and n.func.value.attr == attr and _self_attr(n.func.value, selfname) != attr:
                return True
            if n.args and isinstance(n.args[0], ast.Attribute) and n.args[0].attr == attr \
                    and src.name_of(n.func, rel, selfname, cls) in _FIRST_ARG_MUTATORS \
                    and _self_attr(n.args[0], selfname) != attr:
                return True
    return False


def _verified(index: CodeIndex, mapping: dict, finder, other_receiver) -> dict:
    """``mapping`` ({state item: functions}) with inherited-attribute conflation removed: a function F of
    ``C.a`` is dropped only when F's own ``.a`` (found by ``finder``: ``self`` uses resolving, by the code
    index, to ``D.a`` with ``D`` not ``C``) covers the claim and no use goes through another receiver
    (``other_receiver``); anything the check cannot see through is kept. Callers keep their value type
    (sets stay sets, lists stay lists)."""
    src = _Source(index)
    own: dict[tuple[str, str], str] = {}
    for ref, fs in finder(src, sorted({f for fs in mapping.values() for f in fs})).items():
        o, _, a = ref.rpartition(".")
        for f in fs:
            own[(f, a)] = o
    drop: set[tuple[str, str]] = set()
    for s, fs in mapping.items():
        if ":" in s or s.count(".") < 2:
            continue
        o, _, a = s.rpartition(".")
        for f in fs:
            if own.get((f, a), o) != o and not other_receiver(src, f, a):
                drop.add((f, s))
    if not drop:
        return mapping
    return {s: type(fs)([f for f in fs if (f, s) not in drop]) for s, fs in mapping.items()}


def verified_writers(index: CodeIndex, writers: dict) -> dict:
    """``writers`` ({state item: functions}) with inherited-attribute conflation removed: the concurrency facts attribute ``self._running = ...`` in ``MemoryMonitor._start`` to
    ``Manager._running`` (its base-most definer, which keeps same-object base/subclass pairing), so
    writer lists blame subclass methods for base-class state. A writer F of ``C.a`` is dropped only when
    every ``.a`` write in F is a store on ``self`` resolving, by the code index, to ``D.a`` with ``D``
    not ``C`` (``_other_receiver_store``); anything the check cannot see through is kept. Callers keep
    their value type (sets stay sets, lists stay lists)."""
    return _verified(index, writers, _attribute_writes, _other_receiver_store)


def _attribute_reads(src: _Source, functions: list[str]) -> dict[str, list[str]]:
    """``Class.attr`` -> the listed functions that read it (a load of ``self.x`` or an item of it, or an
    augmenting assign, which reads what it updates), nested functions included. A read through any other
    receiver is not attributed here: ``_other_receiver_load`` keeps such a claim."""
    out: dict[str, set[str]] = {}
    for q in functions:
        node, rel, selfname, cls = _function_context(src, q)
        if node is None or not selfname or cls is None:
            continue
        hits = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                a = _self_attr(n, selfname)
                if a:
                    hits.add(a)
            elif isinstance(n, ast.AugAssign):
                a = _self_attr(n.target, selfname)
                if a:
                    hits.add(a)
        for a in hits:
            out.setdefault(f"{src.attribute_owner(cls, a)}.{a}", set()).add(q)
    return {k: sorted(v) for k, v in sorted(out.items())}


def _other_receiver_load(src: _Source, q: str, attr: str) -> bool:
    """Does function ``q`` read ``.attr`` through a receiver other than ``self`` (``p.attr``,
    ``self.h.attr``, ``for v in p.attr``, ``p.attr += 1``)? Such a read may touch another
    class's attribute of the same name, so a reader claim for it is kept, never filtered."""
    node, rel, selfname, cls = _function_context(src, q)
    if node is None:
        return True                    # cannot see it: keep the claim
    for n in ast.walk(node):
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and n.attr == attr \
                and _self_attr(n, selfname) != attr:
            return True
        if isinstance(n, ast.AugAssign):
            t = n.target
            while isinstance(t, ast.Subscript):
                t = t.value
            if isinstance(t, ast.Attribute) and t.attr == attr \
                    and _self_attr(n.target, selfname) != attr:
                return True
    return False


def verified_readers(index: CodeIndex, readers: dict) -> dict:
    """``readers`` ({state item: functions}) with inherited-attribute conflation removed: the reads mirror
    of ``verified_writers``. The concurrency facts attribute a subclass method's ``self`` read to the
    base-most definer, so reader lists blame subclass methods for base-class state. A reader F of ``C.a``
    is dropped only when F's ``.a`` reads resolve, by the code index, to ``D.a`` with ``D`` not ``C``
    and no read goes through another receiver (``_other_receiver_load``); anything the check cannot see
    through is kept. The check resolves receivers through Python AST, which has no tree for a non-Python
    file, so on non-Python trees it keeps every read. Callers keep their value type (sets stay sets,
    lists stay lists)."""
    return _verified(index, readers, _attribute_reads, _other_receiver_load)


# -- an attribute write on a receiver whose type the index does not know ---------------------------------------

def _receiver_text(src: _Source, q: str, line: int, attr: str) -> str | None:
    """The receiver of ``<receiver>.attr`` at ``line`` of function ``q`` (``R`` for ``R.release = release``), or
    None when the line holds no such attribute, or only one on ``self``."""
    node, rel, selfname, _ = _function_context(src, q)
    # the line is the file's: a class may define a function twice (a method and its debug
    # redefinition), and the index's symbol is the last one, so the whole file is searched, not that node
    tree = src.tree(rel) if rel else None
    if tree is None:
        return None
    selfname = selfname or "self"
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == attr and getattr(n, "lineno", None) == line:
            if isinstance(n.value, ast.Name) and n.value.id == selfname:
                continue
            try:
                return ast.unparse(n.value)
            except Exception:            # noqa: BLE001 - a receiver ast cannot print is named "?"
                return "?"
    return None


def untyped_fan_out(index: CodeIndex, q: str, accesses: list[dict], src: _Source | None = None) -> dict[tuple, tuple]:
    """``(line, state) -> (item, members)`` for the accesses of function ``q`` that one attribute expression on a
    receiver of unknown type fans out to: ``R.release = release`` in
    ``Resource.acquire``, ``R`` a local taken from the pool's queue, made the concurrency facts write
    ``Channel.release`` of every class with a ``.release`` attribute (~30). One site (same line, same attribute)
    resolved to two or more state items is one object's attribute whose class the index cannot tell: it becomes
    one item, ``<function>:<receiver>.<attr>`` (``kombu.resource.Resource.acquire:R.release``), whose members
    are the classes the index matched. A receiver on ``self`` never fans out (its class is known)."""
    groups: dict[tuple, set[str]] = {}
    for a in accesses:
        s, line = a.get("state", ""), a.get("line")
        if line is None or "." not in s or ":" in s:
            continue
        groups.setdefault((line, s.rsplit(".", 1)[1]), set()).add(s)
    out: dict[tuple, tuple] = {}
    for (line, attr), members in groups.items():
        if len(members) < 2:
            continue
        src = src or _Source(index)
        recv = _receiver_text(src, q, line, attr)
        if recv is None:
            continue                     # self.x of several owners, or a line the ast does not show: leave it
        item = f"{q}:{recv}.{attr}"
        for s in members:
            out[(line, s)] = (item, tuple(sorted(members)))
    return out


def _display_item(ref: str, untyped) -> str:
    """How an item reads to the spec author: an untyped ``function:receiver.attr`` item in the lint-clean
    dot form the VARIABLE lint accepts (``function.receiver.attr``); anything else
    unchanged. The colon form stays the internal key (relevance ranks on it)."""
    return ref.replace(":", ".") if ref in untyped else ref


# -- class-level attributes: one value shared by every instance --------------------------------------------------

def _class_body_attributes(node: ast.ClassDef) -> set[str]:
    out = set()
    for n in node.body:
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) \
            and n.value is not None else []
        for t in targets:
            for e in ([t] if not isinstance(t, (ast.Tuple, ast.List)) else list(t.elts)):
                if isinstance(e, ast.Name):
                    out.add(e.id)
    return out


# A record class's annotated body names are its FIELDS, set on every instance by the generated ``__init__``
# (``@dataclass class Job: attempts: int = 0`` is not "a class attribute ... every Job in the process shares one
# value"). Dataclasses, attrs classes and NamedTuples; the decorator names match confirm.py's
# ``_RECORD_DECORATORS`` (its own sharing rule).
_RECORD_DECORATORS = ("dataclass", "attr.s", "attrs", "define", "frozen", "mutable")
_RECORD_BASES = ("NamedTuple",)
_ATTRS_FIELD_CALLS = ("attr.ib", "attr.attrib", "attr.field", "attrs.field", "ib", "attrib")


def _dotted_name(e) -> str:
    try:
        return ast.unparse(e)
    except Exception:                                    # noqa: BLE001 - an odd node names nothing
        return ""


def _record_kind(node: ast.ClassDef) -> str | None:
    """``@dataclass`` / ``@attr.s`` ... / ``NamedTuple`` when ``node`` is a record class whose fields are per
    instance, else None."""
    for d in node.decorator_list:
        name = _dotted_name(d.func if isinstance(d, ast.Call) else d)
        if any(name == r or name.endswith("." + r) for r in _RECORD_DECORATORS):
            return f"@{name}"
    for b in node.bases:
        name = _dotted_name(b)
        if any(name == r or name.endswith("." + r) for r in _RECORD_BASES):
            return name
    return None


def _record_fields(node: ast.ClassDef) -> set[str]:
    """The body names of a record class that are per-instance fields: every annotated name except a
    ``ClassVar[...]`` (which stays a class attribute), and for attrs an ``x = attr.ib()`` / ``attrs.field()``. A
    plain ``x = 1`` in a dataclass body is not a field: it stays a class attribute."""
    if _record_kind(node) is None:
        return set()
    out = set()
    for n in node.body:
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            ann = _dotted_name(n.annotation)
            if not re.match(r"^(typing\.)?ClassVar\b", ann):
                out.add(n.target.id)
        elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) \
                and _dotted_name(n.value.func) in _ATTRS_FIELD_CALLS:
            out |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    return out


def _subclasses(src: _Source, cls: str) -> list[str]:
    cache = src.__dict__.setdefault("_subclasses", None)
    if cache is None:
        cache = {}
        for name, sym in src.index.symbols.items():
            if sym.kind == "class":
                for b in src.bases(name):
                    cache.setdefault(b, set()).add(name)
        src.__dict__["_subclasses"] = cache
    out, todo = [], [cls]
    while todo:
        for c in sorted(cache.get(todo.pop(), ())):
            if c not in out and c != cls:
                out.append(c)
                todo.append(c)
    return out


def _constructed_stores(src: _Source) -> set[tuple[str, str]]:
    """(attribute, class) for every store ``R.attr = ...`` or ``R.attr += ...`` in the project where ``R``
    is a local bound to a construction of a project class (``req.script_name = ...``
    with ``req = wrappers.Request(...)`` rebinds the attribute on an instance, though no method of the
    class stores ``self``). Flow-insensitive: any construction binding of the local in its function
    counts. Computed once per source: the class-level question asks once per class."""
    cache = src.__dict__.get("_constructed_stores")
    if cache is not None:
        return cache
    out: set[tuple[str, str]] = set()
    for q, sym in src.index.symbols.items():
        if sym.kind not in ("function", "method"):
            continue
        node = src.node(q)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        made: dict[str, set[str]] = {}
        for n in ast.walk(node):
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and isinstance(n.value, ast.Call):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                for t in targets:
                    if not isinstance(t, ast.Name):
                        continue
                    d = src.name_of(n.value.func, sym.file, None, None)
                    hit = src.index.symbols.get(d) if d else None
                    if hit is None and d:
                        hit = src.index.resolve(d)
                    if hit is not None and hit.kind == "class":
                        made.setdefault(t.id, set()).add(hit.name)
        if not made:
            continue
        for n in ast.walk(node):
            targets = []
            if isinstance(n, ast.Assign):
                targets = list(n.targets)
            elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
                targets = [n.target]
            while targets:
                t = targets.pop()
                if isinstance(t, (ast.Tuple, ast.List)):
                    targets += list(t.elts)
                elif isinstance(t, ast.Starred):
                    targets.append(t.value)
                elif isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) \
                        and t.value.id in made:
                    for c in made[t.value.id]:
                        out.add((t.attr, c))
    src.__dict__["_constructed_stores"] = out
    return out


def class_level_attributes(index: CodeIndex, cls: str, src: _Source | None = None) -> dict[str, str]:
    """attribute -> why, for the attributes of class ``cls`` that are one value shared by every instance in the
    process: assigned in the class body (``_queue_cache: dict = {}``) and never rebound on an instance
    (``self.x = ...`` or ``self.x += ...`` in a method of the class or a subclass, or ``R.x = ...`` where
    ``R`` is a local bound to a construction of the class: ``_constructed_stores``), so every instance reads
    and mutates the same object (``self._queue_cache[q] = d``, ``self._stop_extender.set()``) or the class
    rebinds it (``Channel._unacked_extender = Thread(...)``). An attribute the class body gives a default
    and a method rebinds on ``self`` (``closed = False`` ... ``self.closed = True``) is per instance. For the
    confirmation's sharing question (confirm.py): such state is shared whether or not one object is. A record
    class's fields (``@dataclass``, attrs, ``NamedTuple``: ``_record_fields``) are per instance, never
    class-level."""
    src = src or _Source(index)
    cache = src.__dict__.setdefault("_class_level", {})
    if cls in cache:
        return cache[cls]
    node = src.node(cls)
    if not isinstance(node, ast.ClassDef):
        cache[cls] = {}
        return {}
    body = _class_body_attributes(node) - _record_fields(node)
    rebound: set[str] = set()
    for c in [cls] + _subclasses(src, cls):
        cn = node if c == cls else src.node(c)
        if not isinstance(cn, ast.ClassDef):
            continue
        for fn in cn.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            decos = {getattr(d, "id", getattr(d, "attr", "")) for d in fn.decorator_list}
            if decos & {"staticmethod", "classmethod"}:
                continue
            me = _selfname(fn)
            for n in ast.walk(fn):
                # a copy: popping from ``n.targets`` would rewrite the (cached, shared) tree
                ts = list(n.targets) if isinstance(n, ast.Assign) else [n.target] \
                    if isinstance(n, (ast.AugAssign, ast.AnnAssign)) else []
                while ts:
                    t = ts.pop()
                    if isinstance(t, (ast.Tuple, ast.List)):
                        ts += list(t.elts)
                    elif isinstance(t, ast.Starred):
                        ts.append(t.value)
                    elif isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == me:
                        rebound.add(t.attr)
    mine = set(_subclasses(src, cls)) | {cls}
    rebound |= {a for a, c in _constructed_stores(src) if c in mine}
    short = cls.rsplit(".", 1)[-1]
    out = {a: f"a class attribute: assigned in the class body of {short} and never rebound on an instance, so "
              f"every {short} in the process shares one value" for a in sorted(body - rebound)}
    cache[cls] = out
    return out


def class_level(index: CodeIndex, ref: str, src: _Source | None = None) -> str | None:
    """Why ``module.Class.attr`` is one value shared by every instance of the class (``class_level_attributes``,
    on the class that defines it, a base included), or None when it is per instance or not a class's attribute."""
    if ":" in ref or ref.count(".") < 2:
        return None
    src = src or _Source(index)
    cls, attr = ref.rsplit(".", 1)
    sym = index.symbols.get(cls)
    if sym is None or sym.kind != "class":
        return None
    seen, todo = set(), [cls]
    while todo:
        c = todo.pop(0)
        if c in seen:
            continue
        seen.add(c)
        node = src.node(c)
        if isinstance(node, ast.ClassDef) and attr in _class_body_attributes(node):
            return class_level_attributes(index, c, src).get(attr)
        todo += src.bases(c)
    return None


@dataclass
class SliceState:
    """What a per-slice skeleton declares (``slice_state``), and what it leaves to the agent."""
    declared: dict[str, str]               # state item -> why it is declared
    writers: dict[str, list[str]]          # state item -> listed functions that write it (construction aside)
    readers: dict[str, list[str]]          # state item -> listed functions that read it
    locks: dict[str, list[str]]            # lock id -> listed functions that acquire it
    not_declared: dict[str, list[str]]     # written by listed functions, not declared -> those functions
    inlined: dict[str, list[str]]          # helper -> the listed functions whose actions model its step
    source: str                            # "facts" | "ast" (the facts could not be computed)
    # ``function:receiver.attr`` -> the classes the index matched an attribute write on a receiver of unknown
    # type to (``untyped_fan_out``): one item, never one per matched class
    untyped: dict[str, list[str]] = field(default_factory=dict)
    # relevance: an item or lock the racing rule found but the skeleton leaves to the agent -> why
    # (not project state, a lock held in a local, unrelated to the slice's state, or ranked below the first
    # ``RELEVANCE_CAP``); each is also under ``not_declared``
    ranked_out: dict[str, str] = field(default_factory=dict)
    # declared item or lock -> its relevance rank (0 the slice's state, 1 a lock held while touching it, 2 a
    # same-function read-then-write partner, 3 a race-candidate partner, 4 the rest)
    rank: dict[str, int] = field(default_factory=dict)
    # a listed private helper that is never inlined, because it runs later on its own (passed by
    # reference to a timer, a loop, a partial, a thread; or called from a nested closure that is) -> why
    handed_off: dict[str, str] = field(default_factory=dict)
    # declared state item -> functions outside the slice's function list that write it
    # (construction aside), so the skeleton can name the writers its placeholders miss; plain items only (an
    # untyped receiver's item keeps its own note)
    unlisted_writers: dict[str, list[str]] = field(default_factory=dict)
    # declared state item -> functions outside the slice's function list that read it (construction aside,
    # the same prestart rule as the writer scan), so the skeleton can name the readers its placeholders miss
    unlisted_readers: dict[str, list[str]] = field(default_factory=dict)
    # a listed method of a project container (``_derived["containers"]``, Java) with listed callers outside the container's family -> those callers. It has
    # no step of its own: the callers' actions model it and name it in prose, never by @code, since the step's locks
    # are the caller's (a container method's own entry locks, over every caller, drop the caller's monitor)
    container_inlined: dict[str, list[str]] = field(default_factory=dict)
    # each host -> the receivers it calls the container through, as written (a label, not a resolved object)
    container_holders: dict[str, list[str]] = field(default_factory=dict)


# above this many declared variables (state and locks, ``pc`` aside) the lower-ranked ones are left to the agent:
# authors keep most of a 1-2 variable skeleton and little of an 11+ one
RELEVANCE_CAP = 8
_RANK_WHY = {1: "a lock held while touching the slice's state", 2: "read then written in a function that touches "
             "the slice's state", 3: "a race candidate with a function that touches the slice's state",
             4: "racing, but not with the slice's state"}


def _references(src: "_Source", q: str) -> dict[str, int]:
    """function -> line, for the project functions ``q`` (and the functions nested in it) name without calling
    them: passed by reference (``partial(self._done)``, ``call_later(t, self._expire)``, ``Thread(target=run)``,
    ``add_timeout(t, on_timeout)``), so they run later, on their own, not inside ``q``'s step."""
    node, rel, selfname, cls = _function_context(src, q)
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return {}
    index = src.index
    called = {id(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}
    decorators = {id(d) for n in ast.walk(node) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  for d in n.decorator_list}
    nested = {}
    for n in ast.walk(node):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not node:
            hit = sorted(s for s in index.symbols if s.startswith(q + ".") and s.endswith("." + n.name))
            if hit:
                nested[n.name] = hit[0]
    out: dict[str, int] = {}
    for n in ast.walk(node):
        if id(n) in called or id(n) in decorators or not isinstance(getattr(n, "ctx", None), ast.Load):
            continue
        t = None
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == selfname and cls:
            t = src.member(cls, n.attr)
        elif isinstance(n, ast.Name):
            if n.id in nested:
                t = nested[n.id]
            elif n.id != selfname:
                d = src.name_of(n, rel, selfname, cls)
                t = d if d in index.symbols else None
        sym = index.symbols.get(t) if t else None
        if sym is not None and sym.kind in ("function", "method") and t not in out:
            out[t] = n.lineno
    return out


def _rank(index: CodeIndex, facts, declared: dict[str, str], locks: dict[str, set[str]], anchors: set[str],
          acc: dict[str, list[tuple]], keys: dict[str, str], writers: dict, readers: dict,
          touched_via: dict, via_of: dict | None = None) -> tuple[dict[str, int], dict[str, str]]:
    """(rank, ranked_out) of the items and locks the racing rule declares.

    Rank: 0 the slice's own state (the proposal's items: always declared); 1 a lock held while a listed function
    touches it; 2 an item a function that touches it reads and then writes (a check-then-act partner); 3 an item
    whose race candidate involves such a function; 4 the rest. Without proposal state, every listed function
    counts as touching it. Left to the agent (``ranked_out``), with the reason: an item the code index cannot name
    as the project's own attribute (an untyped receiver's, a library base class's), a lock held in a local (no
    code symbol to tag: 0 of 26 survived), a rank-4 item only one listed function touches (the facts' candidate is
    not with the slice's state), and, above ``RELEVANCE_CAP`` variables, the lowest ranked."""
    anchor_fns = {k for k, xs in acc.items() if any(x[0] in anchors for x in xs)} or set(acc)
    held = {lk for k in anchor_fns for s, rw, lks, line in acc.get(k, [])
            if (s in anchors if anchors else s in declared) for lk in lks}
    rank: dict[str, int] = {s: 0 for s in declared if s in anchors}
    for k in sorted(anchor_fns):
        rl: dict[str, list[int]] = {}
        wl: dict[str, list[int]] = {}
        for s, rw, lks, line in acc.get(k, []):
            (rl if rw == "read" else wl).setdefault(s, []).append(line or 0)
        for s in set(rl) & set(wl):
            if s in declared and min(rl[s]) <= max(wl[s]):
                rank.setdefault(s, 2)
    for c in getattr(facts, "candidates", []):
        if c.state in declared and c.state not in rank:
            accs = list(c.accesses) + [x for p in c.pairs for x in p] + [x for p in c.caller_pairs for x in p]
            if any(a.function in anchor_fns for a in accs):
                rank[c.state] = 3
    for s in declared:
        rank.setdefault(s, 4)
    for lk in locks:
        rank[lk] = 1 if lk in held else 4
    out: dict[str, str] = {}
    go = getattr(index, "language", "python") == "go"
    for s in declared:
        if s in anchors:
            continue
        attr = s.rsplit(".", 1)[-1]
        mangled = attr.startswith("__") and not attr.endswith("__")   # ``self.__ready``: the index names it
        # a Go attribute-via state no symbol names is a package-level variable (struct fields resolve;
        # the extractor emits nothing else shaped so). Its @code tag degrades to prose + TODO.
        pkgvar = (go and "attribute" in (via_of or {}).get(s, set()) and index.resolve(s) is None
                  and ("." not in s or index.resolve(s.rsplit(".", 1)[0]) is None))
        if ":" in s or "?" in s or index.resolve(s) is None and not mangled and not pkgvar:
            out[s] = ("not the project's own attribute (an object whose class the code index cannot tell, or a "
                      "library class's state): tag the project attribute that holds it if the property needs it")
        elif rank[s] == 4 and len(writers.get(s, set()) | readers.get(s, set()) | touched_via.get(s, set())) < 2:
            out[s] = "one listed function touches it, and its race candidate does not involve the slice's state"
    for lk in locks:
        if ":" in lk or "?" in lk or index.resolve(lk) is None:
            out[lk] = "a lock held in a local or on an object the code index cannot name: no code symbol to tag"
    kept = [x for x in list(declared) + list(locks) if x not in out]

    def touches(x: str) -> int:
        return len(locks[x]) if x in locks else \
            len(writers.get(x, set()) | readers.get(x, set()) | touched_via.get(x, set()))
    order = sorted(kept, key=lambda x: (rank[x], -touches(x), x))
    for i, x in enumerate(order):
        if i >= RELEVANCE_CAP and rank[x] > 0:
            out[x] = (f"ranked {i + 1} of {len(order)} by relevance ({_RANK_WHY[rank[x]]}); the skeleton declares "
                      f"the first {RELEVANCE_CAP}")
    return rank, out


def _example_name(q: str, dirs=()) -> bool:
    """``q`` (or a directory of its file) names example, demo, sample or test code."""
    parts = q.split(".")
    low = [p.lower() for p in parts[:-1]] + [p.lower() for p in dirs]
    if any(p in ("example", "examples", "demo", "demos", "sample", "samples", "test", "tests", "testing")
           or p.startswith("test_") or p.endswith("_test") for p in low):
        return True
    return parts[-1].startswith("test_") or any(p.startswith("Test") and p[4:5].isupper() for p in parts[:-1])


def _file_module(rel: str) -> str:
    """Dotted module of a file path relative to the root (``spkg/runner.py`` -> ``spkg.runner``)."""
    parts = list(Path(rel).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _example_function(index: CodeIndex, q: str) -> bool:
    """An example, demo, test or ``main`` entry point the proposer listed (``demo.basic_ftpd.main``,
    ``examples.robots.client.main``, ``t.unit.test_common.test_QoS.test_x``): not the library's code, and spec authors
    drop such placeholders."""
    sym = index.symbols.get(q)
    if _example_name(q, Path(sym.file).parts[:-1] if sym else ()):
        return True
    parts = q.split(".")
    parent = index.symbols.get(".".join(parts[:-1]))
    module_level = parent is None or parent.kind == "module"
    return parts[-1] == "main" and module_level or "__main__" in parts


def _facts_keys(chosen: list[str], facts_functions: dict) -> dict[str, str]:
    """facts function key -> the listed function it belongs to (itself, or one it is nested in)."""
    out = {}
    for k in facts_functions:
        owners = [f for f in chosen if k == f or k.startswith(f + ".")]
        if owners:
            out[k] = max(owners, key=len)           # a nested function that is itself listed is its own
    return out


def slice_state(index: CodeIndex, chosen: list[str], state: list[str] | None = None, facts=None) -> SliceState:
    """The state a per-slice skeleton declares: the slice's racing state, not everything its functions write.

    An item is declared when it is in ``state`` (the proposal's state items, which the proposer found racing), or
    when a listed function writes it after construction (``__init__`` writes of ``self`` are construction, per the
    concurrency facts) and either another listed function also reads or writes it (itself, or through the bundle
    functions it calls, two levels down), or the concurrency facts hold a race candidate on it. Locks are those the listed functions acquire, by the facts' lock ids (``with
    self._lock`` resolves to ``module.Class._lock``), never guessed from ``__init__``. Everything else a listed
    function writes is listed under ``not_declared`` for the agent to add if its property needs it.

    A listed private function that only other listed functions call (``_cleanup`` called by ``cancel`` and
    ``_dispatch``) has no step of its own: it is ``inlined`` into its callers' actions, which cite it too.

    Without the facts (they could not be computed), the rule runs on the ast writes alone: an attribute two
    listed functions write."""
    canon = (lambda s: facts.canonical(s)) if facts is not None else (lambda s: s)  # noqa: E731
    declared: dict[str, str] = {}
    for s in state or []:
        sym = index.resolve(s)
        declared[canon(sym.name if sym is not None else s)] = "the slice's state (the proposal names it)"
    anchors = set(declared)
    ranked_out: dict[str, str] = {}
    rank: dict[str, int] = {}
    handed_off: dict[str, str] = {}
    writers: dict[str, set[str]] = {}
    readers: dict[str, set[str]] = {}
    unlisted: dict[str, set[str]] = {}
    unlisted_readers: dict[str, set[str]] = {}
    built: dict[str, set[str]] = {}
    locks: dict[str, set[str]] = {}
    inlined: dict[str, list[str]] = {}
    container_inlined: dict[str, list[str]] = {}
    container_holders_: dict[str, list[str]] = {}
    fns = getattr(facts, "functions", None) or {}
    keys = _facts_keys(chosen, fns)
    untyped: dict[str, list[str]] = {}
    if facts is not None and keys:
        src0, fan_cache = _Source(index), {}

        def item(q: str, a: dict) -> str:
            """The state item an access names: one item for an untyped receiver's attribute."""
            if q not in fan_cache:
                fan_cache[q] = untyped_fan_out(index, q, fns.get(q, {}).get("accesses", []), src0)
            hit = fan_cache[q].get((a.get("line"), a["state"]))
            if hit is None:
                return a["state"]
            untyped[hit[0]] = list(hit[1])
            return hit[0]

        # every caller of every function (the facts' call edges, nested functions by their own key)
        raw_callers: dict[str, set[str]] = {}
        for q, d in fns.items():
            for call in d.get("calls", []):
                for t in call.get("targets", []):
                    raw_callers.setdefault(t, set()).add(q)
        # a pre-start function: only ``__init__`` methods call it (a server's ``setup``), so its writes are
        # construction, before any other thread can see the object
        entry_fns = {e for c in getattr(facts, "contexts", []) if c.kind != "caller" for e in c.entries}

        src_pre, refs_of = _Source(index), {}

        def prestart(q: str, seen: tuple = ()) -> bool:
            cs = raw_callers.get(q, set())
            if not cs or q in entry_fns or q.endswith(".__init__") or q in seen:
                return False
            for c in cs:                 # registered as a callback in __init__ is not called there (a channel's
                if c not in refs_of:     # __close_callback)
                    refs_of[c] = _references(src_pre, c)
                if q in refs_of[c]:
                    return False
            return all(c.endswith(".__init__") or prestart(c, seen + (q,)) for c in cs)

        acc: dict[str, list[tuple]] = {}      # facts key -> (item, rw, locks, line), construction aside
        for k, f in keys.items():
            pre = prestart(k)
            for a in fns[k].get("accesses", []):
                s = item(k, a)
                if a.get("via") == "construction" or pre and a["rw"] == "write":
                    built.setdefault(s, set()).add(f)
                    continue
                acc.setdefault(k, []).append((s, a["rw"], [canon(x) for x in a.get("locks", [])], a.get("line")))
                if a["rw"] == "write":
                    writers.setdefault(s, set()).add(f)
                else:
                    readers.setdefault(s, set()).add(f)
            for acq in fns[k].get("acquires", []):
                locks.setdefault(canon(acq["lock"]), set()).add(f)
        writers = verified_writers(index, writers)          # subclass self-stores are not base writes
        # writers outside the listed functions, for the skeleton's "unlisted writer" note (otherwise a writer of
        # declared state outside the list has no placeholder, silently); the same
        # construction/prestart rule as above, matched to declared items at the return below
        for q, d in fns.items():
            if q in keys:
                continue
            pre = prestart(q)
            for a in d.get("accesses", []):
                if a.get("rw") != "write" or a.get("via") == "construction" or pre:
                    continue
                unlisted.setdefault(canon(a["state"]), set()).add(q)
        unlisted = verified_writers(index, unlisted)
        # readers outside the listed functions, mirroring the "unlisted writer" note: an unlisted read of declared
        # state is equally a placeholder the slice's functions miss; the same construction/prestart rule, matched to
        # declared items at the return below, and passed through ``verified_readers`` like every other reader claim
        for q, d in fns.items():
            if q in keys:
                continue
            pre = prestart(q)
            for a in d.get("accesses", []):
                if a.get("rw") != "read" or a.get("via") == "construction" or pre:
                    continue
                unlisted_readers.setdefault(canon(a["state"]), set()).add(q)
        unlisted_readers = verified_readers(index, unlisted_readers)
        # what each listed function touches through the bundle functions it calls (two levels): call_later reads
        # the heap in its helper _check; unregister writes DescriptorSet._descriptors through remove()
        mods = {index.symbols[f].module for f in chosen if f in index.symbols}
        reach: dict[str, set[str]] = {}
        for k, f in keys.items():
            frontier = {k}
            for _ in range(2):
                nxt = set()
                for q in frontier:
                    for call in fns.get(q, {}).get("calls", []):
                        for t in call.get("targets", []):
                            sym = index.symbols.get(t)
                            if t in fns and t not in keys and sym is not None and sym.module in mods:
                                nxt.add(t)
                reach.setdefault(f, set()).update(nxt)
                frontier = nxt
        touched_via: dict[str, set[str]] = {}
        via_of: dict[str, set[str]] = {}      # how each item is touched (package vars are attribute-via)
        for f, qs in reach.items():
            for q in qs:
                for a in fns[q].get("accesses", []):
                    if a.get("via") != "construction":
                        touched_via.setdefault(item(q, a), set()).add(f)
                        via_of.setdefault(item(q, a), set()).add(a.get("via"))
        for k, f in keys.items():        # a listed function another listed one calls: touched by both
            for call in fns[k].get("calls", []):
                for t in call.get("targets", []):
                    if t in keys and keys[t] != f:
                        for a in fns[t].get("accesses", []):
                            if a.get("via") != "construction":
                                touched_via.setdefault(item(t, a), set()).add(f)
                                via_of.setdefault(item(t, a), set()).add(a.get("via"))
        for k in keys:                          # a listed function's own touches (via only, not counts)
            for a in fns[k].get("accesses", []):
                if a.get("via") != "construction":
                    via_of.setdefault(item(k, a), set()).add(a.get("via"))
        mine = set(keys)
        raced = set()
        for c in getattr(facts, "candidates", []):
            accs = list(c.accesses) + [x for p in c.pairs for x in p] + [x for p in c.caller_pairs for x in p]
            if any(a.function in mine for a in accs):
                raced.add(c.state)
        for s, ws in writers.items():
            touched = ws | readers.get(s, set()) | touched_via.get(s, set())
            if s in locks or s in declared:
                continue
            if len(touched) >= 2:
                declared[s] = "racing: written by " + ", ".join(sorted(_short(f) for f in ws)) + \
                              "; accessed by " + ", ".join(sorted(_short(f) for f in touched))
            elif s in raced:
                declared[s] = "racing: written by " + ", ".join(sorted(_short(f) for f in ws)) + \
                              ", and the concurrency facts hold a race candidate on it"
        # -- relevance: the slice's state first, then what races with it ---------------------------------------------
        rank, ranked_out = _rank(index, facts, declared, locks, anchors, acc, keys, writers, readers,
                                 touched_via, via_of)
        for s in ranked_out:
            declared.pop(s, None)
        for lk in [x for x in locks if x in ranked_out]:
            if not ranked_out[lk].startswith("a lock"):
                ranked_out[lk] = "a lock; " + ranked_out[lk]
            built.setdefault(lk, set()).update(locks.pop(lk))     # named under not_declared with its acquirers
        # helpers: a private listed function only other listed functions call has no step of its own
        callers: dict[str, set[str]] = {}
        entries = entry_fns
        for q, d in fns.items():
            for call in d.get("calls", []):
                for t in call.get("targets", []):
                    callers.setdefault(t, set()).add(keys.get(q, q))
        # ... unless it runs later on its own: a listed function or a closure nested in one passes
        # it by reference (a partial, a timer, a loop registration, a thread target) or hands it off (the facts'
        # hand-offs), or it is called from such a nested closure (tornado's _garbage_collect, called from wait's
        # on_timeout, which add_timeout runs later)
        src1 = _Source(index)
        handed: dict[str, tuple[str, str]] = {}          # function -> (who, how)
        for k in keys:
            for t, line in _references(src1, k).items():
                handed.setdefault(t, (k, f"passes it by reference (line {line})"))
            for h in facts.handoffs(k) if hasattr(facts, "handoffs") else []:
                for t in h.get("targets", []):
                    handed.setdefault(t, (k, f"hands it off ({h.get('api', '?')}, line {h.get('line')})"))
        helpers = {}
        derived = getattr(facts, "_derived", None) or {}
        containers = set(derived.get("containers") or ())
        family = {}
        if containers:
            mro = derived.get("mro") or {}
            family = {k: next((b for b in reversed(mro.get(k) or [k]) if b in containers), k) for k in containers}
        from ..survey.slices import _container_of
        for h in chosen:
            short = h.rsplit(".", 1)[-1]
            cs = callers.get(h, set()) - {h}
            k = _container_of(h, family) if family else None
            outside = set()
            if k:                                   # the container climb: through the family to its first outside callers
                seen, work = {h}, [h]
                while work:
                    for c in callers.get(work.pop(), set()):
                        if _container_of(c, family) == k:
                            if c not in seen:
                                seen.add(c)
                                work.append(c)
                        elif c in chosen:
                            outside.add(c)
            if outside and h not in handed:
                container_inlined[h] = sorted(outside)          # the container caller's step, not its own
                from ..survey.slices import container_holders
                for c in outside:
                    hs = container_holders(facts, c, {k}, family)
                    if hs:
                        container_holders_[c] = hs
                continue
            if not (cs and cs <= set(chosen) and short.startswith("_") and not short.startswith("__")
                    and h not in entries):
                continue
            closure = next((q for q in sorted(raw_callers.get(h, ())) if q in handed and q in keys
                            and q != keys[q]), None)
            if h in handed:
                who, how = handed[h]
                handed_off[h] = f"{_short(who)} {how}: it runs later, on its own"
            elif closure is not None:
                who, how = handed[closure]
                handed_off[h] = (f"called from the closure {closure.rsplit('.', 1)[-1]}; {_short(who)} "
                                 f"{how.replace(' it ', ' that closure ', 1)}: it runs later, on its own")
            else:
                helpers[h] = cs
        if len(helpers) < len(chosen):
            def hosts(h, seen=()):
                out = set()
                for c in helpers[h]:
                    out |= hosts(c, seen + (h,)) if c in helpers and c not in seen else {c}
                return out - set(helpers)
            inlined = {h: sorted(hosts(h)) for h in helpers if hosts(h)}
        source = "facts"
    else:
        src = _Source(index)
        for ref, ws in _attribute_writes(src, chosen).items():
            writers[ref] = set(ws)
        for ref, ws in writers.items():
            if len(ws) >= 2 and ref not in declared:
                declared[ref] = "written by " + ", ".join(sorted(_short(f) for f in ws))
        source = "ast"
    for d in list(declared):
        if d in locks:
            del declared[d]
    # what the listed functions write that is not declared: facts writes (construction too) and the ast writes
    written: dict[str, set[str]] = {}
    for table in (writers, built):
        for s, fs in table.items():
            written.setdefault(s, set()).update(fs)
    for ref, ws in _attribute_writes(_Source(index), chosen).items():
        sym = index.resolve(ref)
        written.setdefault(canon(sym.name if sym is not None else ref), set()).update(ws)
    not_declared = {s: sorted(fs) for s, fs in sorted(written.items()) if s not in declared and s not in locks}
    return SliceState(declared=dict(sorted(declared.items())),
                      writers={s: sorted(fs) for s, fs in writers.items()},
                      readers={s: sorted(fs) for s, fs in readers.items()},
                      locks={k: sorted(v) for k, v in sorted(locks.items())}, not_declared=not_declared,
                      inlined=inlined, source=source,
                      unlisted_writers={s: sorted(fs) for s, fs in sorted(unlisted.items()) if s in declared},
                      unlisted_readers={s: sorted(fs) for s, fs in sorted(unlisted_readers.items()) if s in declared},
                      untyped={k: v for k, v in sorted(untyped.items()) if k in declared or k in not_declared},
                      ranked_out={k: v for k, v in sorted(ranked_out.items()) if k in not_declared},
                      rank={k: v for k, v in sorted(rank.items()) if k in declared or k in locks},
                      handed_off=dict(sorted(handed_off.items())),
                      container_inlined=dict(sorted(container_inlined.items())),
                      container_holders=dict(sorted(container_holders_.items())))


def slice_coverage(state: list[str] | None, writers: dict[str, list[str]] | None, info: dict | None,
                   canon=None) -> dict:
    """Does the skeleton declare the slice's racing state?

    A per-slice skeleton that declares none of the slice's state items models something other than
    the slice: such a skeleton cannot find the slice's bug, while depth still spends its slots there. This compares the slice
    record's state (plus the writers' items, as ``generate_skeleton`` passes them) against the
    skeleton's ``declared`` keys and warns, naming what is missing and where it went, so the agent
    can add the functions that write it. Warn-only: a deliberately narrow spec stays legal.

    ``verdict`` is "covered" (some slice state declared, or the slice names none), "pruned" (none
    declared, some relevance-ranked out: the target the unlisted-writer notes describe), or "disjoint" (none
    declared anywhere). ``missing`` maps each undeclared item to where it landed: "ranked_out"
    (with the reason), "not_declared" (with the listed functions that write it), or "absent"
    (nothing listed writes it: add a writer). Both sides are canonicalised (``canon``) and read in
    the display form, so untyped ``function:receiver.attr`` items compare equal.
    """
    c = canon or (lambda s: s)  # noqa: E731
    disp = lambda s: s.replace(":", ".")  # noqa: E731
    want: list[str] = []
    for s in list(state or []) + [s for s in (writers or {}) if s not in (state or [])]:
        s = c(s)
        if s not in want:
            want.append(s)
    info = info or {}
    declared = {disp(k) for k in (info.get("declared") or {})}
    ranked_out = {disp(k): v for k, v in ((info.get("ranked_out") or {}).items())}
    not_declared = {disp(k): v for k, v in ((info.get("not_declared") or {}).items())}
    missing: dict[str, dict] = {}
    for s in want:
        if disp(s) in declared:
            continue
        if disp(s) in ranked_out:
            missing[s] = {"where": "ranked_out", "reason": ranked_out[disp(s)]}
        elif disp(s) in not_declared:
            missing[s] = {"where": "not_declared", "writers": not_declared[disp(s)]}
        else:
            missing[s] = {"where": "absent", "reason": "no listed function writes it"}
    if not want:
        return {"verdict": "covered", "slice_state": want, "declared": sorted(declared),
                "missing": missing, "note": "the slice names no state: nothing to cover"}
    names = ", ".join(f"`{_short(m)}` ({d['where']})" for m, d in sorted(missing.items()))
    add = sorted({f for d in missing.values() for f in (d.get("writers") or [])})
    fix = (f"add {', '.join(f'`{_short(f)}`' for f in add)} to the slice's functions" if add else
           "add a listed function that writes it")
    if not missing:
        note = f"declares all {len(want)} slice state item(s)"
    else:
        note = (f"declares {len(want) - len(missing)} of {len(want)} slice state item(s); "
                f"missing {names}: {fix}")
    if len(missing) < len(want):
        verdict = "covered"
    elif any(d["where"] == "ranked_out" for d in missing.values()):
        verdict = "pruned"
    else:
        verdict = "disjoint"
    return {"verdict": verdict, "slice_state": want, "declared": sorted(declared),
            "missing": missing, "note": note}


def _short(qual: str) -> str:
    """``Class.method`` of a qualified function name (``method`` for a module function)."""
    parts = qual.split(".")
    return ".".join(parts[-2:]) if len(parts) > 2 and parts[-2][:1].isupper() else parts[-1]


def _value_names(src: "_Source", site: Site) -> str:
    """The name a status write assigns when it is not a literal: ``x.state = mqtt_ms_publish`` gives
    ``mqtt_ms_publish``, ``self._state = State.CLOSED`` gives ``CLOSED``; "" when it is neither."""
    tree = src.tree(site.file)
    attr = site.target.rsplit(".", 1)[-1]
    for n in ast.walk(tree) if tree is not None else []:
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.lineno == site.line and n.value is not None:
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                if isinstance(t, ast.Attribute) and t.attr == attr:
                    v = n.value
                    if isinstance(v, ast.Name):
                        # a module constant or an imported name; never a parameter or local (``self.state =
                        # state`` takes its callers' values, which the status-value sites carry)
                        here = src.dotted.get(site.file, "")
                        imported = v.id in src.imports(site.file)
                        return v.id if imported or src.index.resolve(f"{here}.{v.id}") is not None and \
                            src.index.resolve(f"{here}.{v.id}").kind in ("global", "constant") else ""
                    if isinstance(v, ast.Attribute):
                        return v.attr
    return ""


def _one_line(text: str, cap: int = 200) -> str:
    """``text`` on one comment line: newlines folded, long causes cut with an ellipsis."""
    t = " ".join(str(text).split())
    return t if len(t) <= cap else t[:cap - 3] + "..."


def _require_unique(variables: list[tuple[str, str]], constants: list[tuple[str, str]]) -> None:
    """Refuse a skeleton that would declare one name twice: SANY rejects it (an untyped receiver's
    attribute could declare ``Channel_release`` ~20 times), so the generator fails rather than emit it."""
    from ..errors import Refusal
    seen: dict[str, int] = {}
    for n, _ in list(variables) + list(constants):
        seen[n] = seen.get(n, 0) + 1
    dup = sorted(n for n, c in seen.items() if c > 1)
    if dup:
        raise Refusal(f"generated skeleton would declare {', '.join(dup)} more than once (invalid TLA+): a "
                      f"skeleton generator defect; generate with functions= naming fewer functions, and report it")


def generate(index: CodeIndex, bundle: tuple[str, ...], model: DeploymentModel | None = None, *,
             functions: list[str] | None = None, module: str | None = None, state: list[str] | None = None,
             facts=None, temporal: dict[str, dict] | None = None, slice_id: str | None = None,
             facts_error: str | None = None) -> Skeleton:
    """The skeleton of ``bundle``; with ``functions``, of those functions only (a per-slice skeleton),
    named ``module`` when given. Without either, one skeleton per bundle over its exported operations.

    ``temporal``: the person's F4/F5 answers by subject (``progress:<op>``, ``failure:<kind>``: records as
    ``deploy.answers.QuestionAnswers.all()`` returns them; ``_temporal_scaffold``). With none that applies, the
    skeleton is byte-identical to one generated without them.

    ``facts_error``: why the caller's concurrency facts could not be built (``Type: message``); the skeleton
    then scopes its state by the ast rule and says why in its header, rather than build them again."""
    if module is not None and not re.fullmatch(r"[A-Za-z_]\w*", module):
        from ..errors import Refusal
        raise Refusal(f"module {module!r} is not a TLA+ module name (letters, digits, underscores)")
    name = module or module_name(bundle)
    requested = (list(functions or []), list(state or []))      # recorded in a per-slice header (review regenerates)
    # an example, demo, test or main entry point the proposer listed gets no placeholder, unless the
    # slice is nothing else; one the code index does not resolve (``t.unit.test_connection...``: the
    # index leaves tests out) no longer refuses the whole skeleton
    unresolved = [strip_site(f) for f in functions or [] if index.resolve(strip_site(f)) is None
                  and _example_name(strip_site(f))]
    if unresolved and len(unresolved) < len(functions):
        functions = [f for f in functions if strip_site(f) not in unresolved]
    else:
        unresolved = []
    chosen = _chosen_functions(index, functions) if functions else None
    examples = [f for f in chosen or [] if _example_function(index, f)]
    if examples and len(examples) < len(chosen):
        chosen = [f for f in chosen if f not in examples]
    else:
        examples = []
    examples = sorted(set(examples) | set(unresolved))
    scope = set(bundle) | ({index.symbols[f].module for f in chosen} if chosen else set())

    def by_chosen(s: Site) -> bool:
        """With chosen functions, only what they (or functions nested in them) do."""
        return chosen is None or any(s.function == f or s.function.startswith(f + ".") for f in chosen)

    mine = lambda kind: [s for s in index.of(kind) if s.module in scope]   # noqa: E731
    sql_writes = [s for s in mine("sql-write") if by_chosen(s)]
    columns = sorted({s.target for s in sql_writes if not s.target.endswith(".*")})
    tables = sorted({c.split(".")[0] for c in columns} | {s.target.split(".")[0] for s in sql_writes})
    status_fields = sorted({s.target for s in mine("status-write") if by_chosen(s)})
    in_proc = sorted({s.target for s in mine("in-process-state")})
    if chosen is not None:
        written = {s.target for s in mine("state-write") if by_chosen(s)}
        in_proc = [t for t in in_proc if t in written]
    locks = sorted({s.function.rsplit(".", 1)[0] for s in mine("lock")
                    if s.note == "in-process" and s.function.endswith("__init__")})
    if chosen is not None:
        locks = [c for c in locks if any(f.startswith(c + ".") for f in chosen)]
    exported = chosen if chosen is not None else sorted(op for m in bundle for op in index.modules[m].exported)
    lock_attrs = _lock_attributes(index, tuple(sorted(scope)))
    attr_writes: dict[str, list[str]] = {}
    bounds_read: set[str] | None = None
    sl: SliceState | None = None
    fact_writes: dict[str, set[tuple[str, int]]] = {}      # state item -> (function, line) of its facts writes
    slice_locks: dict[str, list[str]] = {}
    if chosen is not None:
        src = _Source(index)
        if facts is None and facts_error is None:
            try:
                from ..index.concurrency import concurrency_facts
                facts = concurrency_facts(index)
            except Exception as exc:     # noqa: BLE001 - the ast rule below still scopes the state; the cause is kept
                facts, facts_error = None, f"{type(exc).__name__}: {exc}"
        sl = slice_state(index, chosen, state, facts)
        # a status field of an object the index could not name (``x.state``: ``mod.?.state``) is not this
        # slice's to declare; one the slice declares keeps its value set
        status_fields = [f for f in status_fields if f in sl.declared]
        # ... and a declared field a listed function writes through another object's attribute
        # (``self._context.state = RUNNING``: the index's ``mod.?.state``), which the facts attribute to it, is a
        # status field too (a pool's ``PoolContext.state``)
        for q, d in (getattr(facts, "functions", None) or {}).items():
            for a in d.get("accesses", []):
                if a.get("rw") == "write" and a.get("line") is not None:
                    fact_writes.setdefault(a["state"], set()).add((q, a["line"]))
        unnamed = {(s.function, s.line, s.target.rsplit(".", 1)[1]) for s in mine("status-write")
                   if ".?." in s.target and by_chosen(s)}
        status_fields = sorted(set(status_fields) | {
            f for f in sl.declared if f.count(".") > 1 and ":" not in f and any(
                (q, line, f.rsplit(".", 1)[1]) in unnamed for q, line in fact_writes.get(f, ()))})
        in_proc = [t for t in in_proc if t in sl.declared]
        attr_writes = {k: sl.writers.get(k, []) for k in sl.declared
                       if k not in status_fields and k not in in_proc}
        slice_locks = sl.locks
        locks = []
        reached = _callees(src, chosen, set(bundle) | scope, facts=facts)
        bounds_read = _constants_read(src, reached, {s.target for s in _int_constants(index, tuple(sorted(scope)))})
        # an inlined helper keeps a placeholder of its own, marked "inlined into X": authors often split
        # inlined helpers back out
        exported = list(chosen)
    per_instance = bool(in_proc or locks or attr_writes or slice_locks)
    if chosen is None:
        uses_db = bool(sql_writes or mine("sql-read"))
        uses_queue = bool(mine("consumer"))
    else:
        # a slice gets the database platform only when its code runs SQL: a listed function (or one nested in it),
        # or a bundle function they call; another class's SQL in the same module is not this slice's (a
        # MemoryStorage beside a SqliteStorage)
        touch = set(reached)
        uses_db = any(by_chosen(s) or s.function in touch for s in mine("sql-write") + mine("sql-read"))
        # same rule for the queue platform: a listed function (or one nested in it) consumes, or a
        # bundle function they call does
        uses_queue = any(by_chosen(s) or s.function in touch for s in mine("consumer"))

    def tagged(*lines: str) -> str:
        """A declaration's comment lines: each tag on its own line, prose on lines of its own after them."""
        return "\n".join(ln for ln in lines if ln)

    def cite(ref: str) -> str:
        """``@code ref`` when the code index resolves it; otherwise the name in prose, which no lint reads."""
        return f"@code {ref}" if index.resolve(ref) is not None else f"models {ref} (no code symbol to cite)"

    constants: list[tuple[str, str]] = [("Threads", tagged("@origin generated",
                                                          "concurrent callers of the operations below"))]
    # A library profile checks one copy of in-process state (``checked_copies``: one per importing process), and
    # model-slice.md tells the agent to keep it 1 and the state scalar: agents otherwise often delete the constant
    # in library skeletons. Pod_CrashRestart instantiates
    # with ``1..Instances``, so a profile that kills pods always gets it.
    library = model is not None and model.kind == "library"
    pods = model is not None and "Pod_CrashRestart" in model.platform_modules()
    if (per_instance and not library) or pods:
        why = model.checked_copies()[1] if model else "set from the deployment profile"
        constants.append(("Instances", tagged("@origin generated", f"copies of in-process state ({why})")))
    for s in _int_constants(index, bundle if bounds_read is None else tuple(sorted(scope))):
        if not _is_size(s.target.split(".")[-1]):
            continue
        if bounds_read is not None and s.target not in bounds_read:
            continue                     # no listed function (nor a function it calls) reads it
        # one tag per line: anything after @code or @bound on its line would be read as more arguments
        constants.append((camel(s.target.split(".")[-1]),
                          tagged("@origin generated", f"@bound {camel(s.target.split('.')[-1])}", cite(s.target),
                                 f"code value {s.note}; the raised-bound probe checks {int(s.note) + 1}")))
    for t in tables:
        constants.append((f"{camel(t)}Keys", tagged("@origin generated", f"rows of table {t}")))
    for f in status_fields:
        # one set of objects per class, however many of its status fields are modelled (a channel class with
        # _recv_state and _send_state would otherwise declare its Ids constant twice, and the skeleton would refuse)
        ids = f"{camel(f.split('.')[-2])}Ids"
        if f.count(".") > 1 and not any(c == ids for c, _ in constants):
            fields = [g for g in status_fields if g.count(".") > 1 and f"{camel(g.split('.')[-2])}Ids" == ids]
            constants.append((ids, tagged("@origin generated", f"objects whose {', '.join(fields)} "
                                                               f"{'is' if len(fields) == 1 else 'are'} modelled")))

    _lang = getattr(index, "language", "python")
    lang = {"java": "Java", "go": "Go"}.get(_lang, "Python")
    # the four forms, ungilded: a VARIABLE's declaration comment is parsed for tags, and a second tag on the line
    # would classify the variable it was only meant to ask about (confirm.py's CLASSIFY carries the sigils)
    classify = (f'TODO(agent): classify this variable as {lang} state, external state, ghost or unclassifiable: '
                'a variable the code does not write is unclassifiable, with a reason (its verdict is then '
                'uncertain), and never ghost, which is bookkeeping the spec itself keeps '
                '(deixon_engine/skills/model-slice.md, "Classifying variables")')

    def var_note(note: str, ref: str) -> str:
        """``@origin generated`` and ``@code ref`` (when it resolves) each on its own line, then the prose note;
        a reference that does not resolve is named in prose, with the classify TODO."""
        c = cite(ref)
        if c.startswith("@code "):
            return tagged("@origin generated", c, note)
        return tagged("@origin generated", note, c, classify)

    variables: list[tuple[str, str]] = []
    for c in columns:
        variables.append((ident(c), tagged("@origin generated", f"@code sql:{c}")))
    status_var: dict[str, str] = {}      # status field -> the variable that models it (its transitions write it)
    for f in status_fields:
        if f.count(".") == 1 and ident(f) in {x for x, _ in variables}:
            status_var[f] = ident(f)      # a column: the sql:table.column variable above is this very item
            continue
        parts = f.split(".")
        k = 1 if f.count(".") == 1 else 2
        base = v = ident(".".join(parts[-k:]))
        taken = {x for x, _ in variables}
        while v in taken and k < len(parts):
            k += 1                        # taken by another item: qualify by more of the field's dotted path
            v = ident(".".join(parts[-k:]))
        # never skipped: a name still taken (no path left to qualify by) is declared twice, and _require_unique
        # refuses the skeleton below
        note = "status field" if v == base else f"status field; named {v}, as {base} is declared for another item"
        status_var[f] = v
        variables.append((v, var_note(note, f)))
    vsrc0 = _Source(index)
    shared: dict[str, str] = {}          # declared item -> why it is one value for the whole class

    def per(ref: str) -> str:
        """``per instance``, or ``per class: ...`` for a class attribute every instance shares."""
        why = class_level(index, ref, vsrc0)
        if why is None:
            return "per instance"
        shared[ref] = why
        return (f"per class: shared by every instance in the process ({why}); model it as one value, not a "
                f"function of the object")

    for s in in_proc:
        variables.append((ident(s.split(".")[-1]), var_note(per(s), s)))
    attr_names = [k.rsplit(".", 1)[1] if "." in k else k for k in attr_writes]

    def free_var(owner: str, attr: str, many: bool, depth: int = 1) -> str:
        """``attr``, or qualified by its owner (``Channel_release``), then by more of the owner's dotted path
        (``redis_Channel_release``) while the name is taken: two owners of one class name never share a name."""
        v = ident(attr)
        taken = {x for x, _ in variables}
        if many or v in taken or v in STRUCTURAL or v == "pc" or v in TLA_KEYWORDS or v in STANDARD_OPERATORS:
            parts = [p for p in re.split(r"[.:]", owner) if p]
            for k in range(min(depth, len(parts)), len(parts) + 1):
                v = ident("_".join(parts[-k:]) + "_" + attr)
                if v not in taken:
                    break
        return v

    from .tagged_forms import names_code               # cite the form the lint accepts
    for ref, fns in attr_writes.items():
        owner, attr = ref.rsplit(".", 1) if "." in ref else ("", ref)   # Go package vars are bare
        if attr.endswith("[]"):
            # an elements' state (``mod.C.tasks[]``): one variable for one element. @code cites
            # the container (the lint's symbol); the note says elements, so the spec models one record
            base = attr[:-2]
            v = free_var(owner, base + "_elem", attr_names.count(attr) > 1, 1)
            written = ", ".join(f.split(".")[-1] for f in fns)
            note = f"per element of {owner}.{base}" + (f"; written by {written}" if written else "")
            variables.append((v, var_note(note, f"{owner}.{base}")))
            continue
        if sl is not None and ref in sl.untyped:
            # one object's attribute whose class the index cannot tell: one variable, named by the receiver
            fn_, recv = owner.split(":", 1)
            members = sl.untyped[ref]
            names = sorted({".".join(m.split(".")[-3:-1]) for m in members})   # module.Class
            tag = _display_item(ref, sl.untyped)
            cite = f"@code {tag}" if names_code(index, tag) else f"models {tag} (no code symbol to cite)"
            note = ["@origin generated",
                    f"per object; {sl.declared[ref]}; the attribute {attr} of {recv} in {_short(fn_)}, an object "
                    f"whose class the code index cannot tell (it matches {len(members)} classes with a .{attr}: "
                    f"{', '.join(names[:6])}{', ...' if len(names) > 6 else ''})", cite]
            if not cite.startswith("@code "):
                note.append(classify)
            variables.append((free_var(fn_, f"{recv}_{attr}", False), tagged(*note)))
            continue
        # owners sharing a class name (redis.Channel, memory.Channel) are each qualified by their module
        same = sum(1 for k in attr_writes if (k.rsplit(".", 1)[1] if "." in k else k) == attr
                   and (k.rsplit(".", 1)[0] if "." in k else "").split(".")[-1] == owner.split(".")[-1])
        v = free_var(owner, attr, attr_names.count(attr) > 1, 2 if same > 1 else 1)
        written = ", ".join(f.split(".")[-1] for f in fns)
        note = f"{per(ref)}; written by {written}" if written else per(ref)
        if sl is not None:
            note = f"{per(ref)}; {sl.declared[ref]}"
            sym = index.resolve(ref)
            if sym is None and "." in owner:
                note += ("; not an attribute the project's code assigns (a library base class's state?): tag the "
                         "project attribute that holds the object, or classify it")
        variables.append((v, var_note(note, ref)))
    lock_owners = [k.rsplit(".", 1)[0] for k in slice_locks]
    for ref, fns in slice_locks.items():
        owner, attr = ref.rsplit(".", 1) if "." in ref else ("", ref)
        sym = index.symbols.get(owner)
        cls = sym is not None and sym.kind == "class"
        v = ident(owner.split(".")[-1] + "_lock") if cls and lock_owners.count(owner) == 1 else \
            free_var(owner, attr, True) if cls else free_var(owner, attr, False)
        if v in {x for x, _ in variables}:
            v = ident(owner.split(".")[-1] + "_" + attr)
        # a lock held in a function's local (the facts' ``mod.Class.method:lock``) is cited as that local
        tag = ref.replace(":", ".")
        variables.append((v, var_note("per instance; lock acquired by " + ", ".join(_short(f) for f in fns) +
                                      ("; held in a local of that function: tag the attribute it holds, if any"
                                       if ":" in ref else ""), tag)))
    for owner in locks:
        # one variable per lock attribute, tagged with the attribute (module.Class.attr), never the class
        attrs = lock_attrs.get(owner, [])
        cls_name = ident(owner.split(".")[-1])
        if len(attrs) <= 1:
            ref = f"{owner}.{attrs[0]}" if attrs else f"{owner}.<lock attribute>"
            note = "per instance; the class's lock" if attrs else \
                "per instance; the lock attribute could not be read from __init__"
            variables.append((cls_name + "_lock", var_note(note, ref)))
            continue
        for a in attrs:
            variables.append((ident(f"{cls_name}_{a}"), var_note(f"per instance; lock {a} of {owner.split('.')[-1]}",
                                                                 f"{owner}.{a}")))
    if exported:
        variables.append(("pc", tagged("@origin generated", "per-thread program counter")))

    platform: list[str] = []
    db_module = None
    repl = None
    delivery = ordering = None
    if uses_db:
        iso = model.get("db_isolation") if model else ""
        db_module = DB_ISOLATION_MODULE.get(iso, "Db_ReadCommitted")
        src = f"deployment {model.profile}: isolation {iso}" if model and iso in DB_ISOLATION_MODULE \
            else "no confirmed isolation: worst case read committed"
        platform += ["\\* @origin generated", f"\\* platform: {db_module} ({src})"]
        platform.append(f"Db == INSTANCE {db_module} WITH Keys <- DbKeys, Vals <- DbVals, Txns <- 1..Threads, "
                        f"db <- Db_db, valid <- Db_valid, rowlock <- Db_rowlock")
        constants += [("DbKeys", tagged("@origin generated", "database keys the spec models (TODO(agent))")),
                      ("DbVals", tagged("@origin generated", "values those keys hold (TODO(agent))"))]
        variables += [(v, tagged("@origin generated", "platform state", classify)) for v in ("Db_db", "Db_valid",
                                                                                             "Db_rowlock")]
        repl = next((m for m in ("Db_AsyncReplicaRead", "Db_SyncReplicaRead")
                     if model is not None and m in model.platform_modules()), None)
        if repl is not None:
            platform += ["\\* @origin generated", f"\\* platform: {repl} (deployment {model.profile}: "
                                                  f"replica reads {model.get('db_replica_reads')})"]
            platform.append(f"Repl == INSTANCE {repl} WITH Keys <- DbKeys, Vals <- DbVals, "
                            f"primary <- Repl_primary, replica <- Repl_replica")
            variables += [(v, tagged("@origin generated", "platform state", classify))
                          for v in ("Repl_primary", "Repl_replica")]
    if pods:
        platform += ["\\* @origin generated", f"\\* platform: Pod_CrashRestart (deployment {model.profile}: "
                                                 f"{model.get('failure')})"]
        platform.append("Pod == INSTANCE Pod_CrashRestart WITH Instances <- 1..Instances, up <- Pod_up, "
                        "crashes <- Pod_crashes")
        constants.append(("MaxCrashes", tagged("@origin generated", "@bound MaxCrashes crashes")))
        variables += [(v, tagged("@origin generated", "platform state", classify)) for v in ("Pod_up", "Pod_crashes")]
    queue_instanced: set[str] = set()
    if uses_queue and model is not None:
        mods = model.platform_modules()
        delivery = next((m for m in ("Queue_AtLeastOnce", "Queue_AtMostOnce") if m in mods), None)
        ordering = next((m for m in ("Queue_OrderedPerPartition", "Queue_Unordered") if m in mods), None)
        if delivery is not None:
            queue_instanced.add(delivery)
            platform += ["\\* @origin generated", f"\\* platform: {delivery} (deployment {model.profile}: "
                                                  f"messaging {model.get('messaging')})"]
            platform.append("Queue == INSTANCE " + delivery + " WITH Msgs <- QMsgs, queued <- Queue_queued, "
                            "inflight <- Queue_inflight")
            constants.append(("QMsgs", tagged("@origin generated", "message ids the spec models (TODO(agent))")))
            variables += [(v, tagged("@origin generated", "platform state", classify))
                          for v in ("Queue_queued", "Queue_inflight")]
        if ordering is not None:
            queue_instanced.add(ordering)
            platform += ["\\* @origin generated", f"\\* platform: {ordering} (deployment {model.profile}: "
                                                  f"messaging {model.get('messaging')})"]
            platform.append("OQueue == INSTANCE " + ordering + " WITH OMsgs <- QMsgs, MaxLen <- QMaxLen, "
                            "oq <- Queue_oq")
            if delivery is None:
                constants.append(("QMsgs", tagged("@origin generated", "message ids the spec models (TODO(agent))")))
            constants.append(("QMaxLen", tagged("@origin generated", "@bound QMaxLen queued messages")))
            variables += [(v, tagged("@origin generated", "platform state", classify)) for v in ("Queue_oq",)]
    # paired lenses are independent: say so where both are instanced, so no check over both passes silently
    if repl is not None:
        platform += ["\\* @origin generated", "\\* platform: Repl and Db model the store independently; no property "
                                              "spans both, so a check over both can hold trivially — link them in "
                                              "the module if the property needs it"]
    if delivery is not None and ordering is not None:
        platform += ["\\* @origin generated", "\\* platform: Queue and OQueue model delivery and ordering "
                                              "independently; no property spans both, so a check over both can hold "
                                              "trivially — link them in the module if the property needs it"]
    if model is not None:
        for pm in model.platform_modules():
            if pm.startswith("Db_") or pm == "Pod_CrashRestart" or pm in queue_instanced:
                continue               # instanced above (or, for Db, instanced or deliberately silent)
            platform += ["\\* @origin generated", f"\\* platform: {pm} is implied by deployment {model.profile}; "
                                                     "INSTANCE it if the slice involves it (platform/LIBRARY.json)"]

    _require_unique(variables, constants)
    var_names = sorted({v for v, _ in variables})
    # an action never takes a structural name, a declared name or one already defined
    taken = set(STRUCTURAL) | set(var_names) | {c for c, _ in constants} | {"Db", "Pod", "Queue", "OQueue",
                                                                                "Repl"}
    defs: list[_Def] = []
    elements: dict[str, list[str]] = {}
    defs.append(_Def("vars", ["@origin generated"], "<<" + ", ".join(var_names) + ">>"))
    machines = {}
    # a status write through another object's attribute (``self._context.state = CLOSED``: the index's target is
    # ``mod.?.state``) whose write the concurrency facts attribute to the field (without
    # this, values such as RUNNING, CLOSED and STOPPED go missing from the field's value set)
    for f in status_fields:
        writes = [s for s in index.of("status-write") if s.target == f]
        known = {(s.function, s.line) for s in writes}
        writes += [s for s in index.of("status-write") if ".?." in s.target and s.target.rsplit(".", 1)[1] ==
                   f.rsplit(".", 1)[1] and (s.function, s.line) in fact_writes.get(f, set()) - known]
        via_param = [s for s in index.of("status-value") if s.target == f]
        # a value written as a named constant (``x.state = mqtt_ms_publish``) is named by that constant
        vsrc = _Source(index)
        named = {id(s): _value_names(vsrc, s) for s in writes if not s.note}
        values = sorted({s.note for s in writes + via_param if s.note} | {v for v in named.values() if v})
        # a write whose value the index cannot read: not a literal, not a named constant, and not a parameter it
        # resolved
        partial = any(not s.note for s in via_param) or \
            any(not s.note and not named.get(id(s)) and not any(v.function == s.function for v in via_param)
                for s in writes)
        machines[f] = values
        dname = camel(f.replace(".", "_")) + "Values"
        say = ["this set is partial: the code also writes values the index cannot read (not a literal)"] \
            if partial else ["every value the code writes to this field"]
        # nothing uses it until the agent's TypeOK does: not an orphan until then (TLA-ORPHAN would refuse it)
        say.append("TODO(agent): use it in TypeOK, then delete the not-checked tag below")
        say.append("@not-checked a value set for TypeOK, unused until TypeOK is written")
        defs.append(_Def(dname, ["@origin generated", cite(f if f.count('.') > 1 else 'sql:' + f)] + say,
                         "{" + ", ".join(f'"{v}"' for v in values) + "}"))
    defs.append(_Def("TypeOK", ["@origin generated", "TODO(agent): one conjunct per variable"], "TRUE"))
    defs.append(_Def("Init", ["@origin generated", "TODO(agent): initial state; FALSE keeps this skeleton "
                                                   "from reaching a verdict until it is written"], "FALSE"))
    actions = []
    fair: list[tuple[str, str, dict, str]] = []     # F4: (action, op, answer, answered by), step 3
    # an answer reaches the overrides of the answered method, and a subclass's answer the base method it
    # inherits when this slice's receiver is that subclass; built only when some progress answer exists
    pctx = _ProgressContext(index, _Source(index),
                            [*(chosen or exported), *(state or []), *(sl.declared if sl is not None else [])]) \
        if temporal and any(k.startswith("progress:") for k in temporal) else None
    # a guarded transition is the one action body the generator writes in full: one it cannot write is named in
    # the header (and the slice info), never dropped unsaid. Another slice's function is not this one's to name.
    chosen_files = {index.symbols[f].file for f in chosen if f in index.symbols} if chosen is not None else None
    dropped_transitions: list[str] = []
    for attr, fn, before, after, rel in _guarded_transitions(index, tuple(sorted(scope))):
        sym = next((n for n in index.symbols if n.endswith("." + fn) and index.symbols[n].file == rel), None)
        what = f"{attr}: {before} -> {after}"
        if sym is None:
            if chosen_files is None or rel in chosen_files:
                dropped_transitions.append(f"{fn} in {rel} ({what}): the code index names no function {fn} there")
            continue
        if chosen is not None and sym not in chosen:
            continue
        # the field is the one this very function's status write names, not any field of that name
        key = next((s.target for s in index.of("status-write") if s.function == sym and s.note == after
                    and s.target.endswith("." + attr)), None)
        if key is None:
            dropped_transitions.append(f"{sym} ({what}): the code index records no status write of {after!r} to "
                                       f".{attr} in it")
            continue
        if key not in status_fields:     # a field this skeleton does not declare: no transition cites it
            dropped_transitions.append(f"{sym} ({key}: {before} -> {after}): {key} is not declared in this "
                                       f"skeleton")
            continue
        var = status_var[key]
        aname = free_name(camel(fn) + camel(after), taken | {d.name for d in defs})
        entities = f"{camel(key.split('.')[-2])}Ids" if key.count(".") > 1 else f"{camel(key.split('.')[0])}Keys"
        actions.append((aname + "(e)", entities))
        defs.append(_Def(aname, ["@origin generated", f"@code {sym}", f"state machine {key}: {before} -> {after}"],
                         f"/\\ {var}[e] = \"{before}\"\n/\\ {var}' = [{var} EXCEPT ![e] = \"{after}\"]", "e"))
        elements[aname] = [sym]
    for op in exported:
        aname = camel(op.split(".")[-1])
        if aname in STRUCTURAL:          # a function next() is NextOp, never a second Next
            aname += ACTION_SUFFIX
        if aname in elements or any(d.name == aname for d in defs):
            aname = camel(op.split(".")[-2]) + aname
        aname = free_name(aname, taken | set(elements) | {d.name for d in defs})
        writes = sorted({s.target for s in index.sites if s.function == op and s.kind in ("sql-write", "state-write",
                                                                                         "status-write")})
        notes = [f"writes {', '.join(writes)}"] if writes else []
        helpers = sorted(h for h, hosts in (sl.inlined.items() if sl is not None else []) if op in hosts)
        # a helper with no step of its own is modelled inside this action: it cites the helper too
        codes = [f"@code {cite_symbol(op)}"] + [f"@code {cite_symbol(h)}" for h in helpers]
        if helpers:
            notes.append("inlines " + ", ".join(h.rsplit(".", 1)[-1] for h in helpers) +
                         " (called only from listed functions: no step of its own)")
        if sl is not None and op in sl.inlined:
            notes.append(f"inlined into {', '.join(camel(x.split('.')[-1]) for x in sl.inlined[op])}: called only "
                         f"from listed functions, whose actions model its step and cite it; write a step of its own "
                         f"only if the property needs its interleaving, else delete this placeholder")
        chelpers = sorted(h for h, hosts in (sl.container_inlined.items() if sl is not None else []) if op in hosts)
        if chelpers:
            via = (sl.container_holders.get(op) if sl is not None else None) or []
            notes.append("inlines " + ", ".join(_short(h) for h in chelpers)
                         + (f" through {', '.join(via)}" if via else "")
                         + " (a container method: the step is this caller's, so its locks are this caller's; not cited "
                         "by @code)")
        if sl is not None and op in sl.container_inlined:
            notes.append(f"inlined into {', '.join(camel(x.split('.')[-1]) for x in sl.container_inlined[op])}: a "
                         f"container method, whose step is its caller's; write a step of its own only if the "
                         f"property is about the container itself, else delete this placeholder")
        if sl is not None and op in sl.handed_off:
            notes.append(f"never inlined: {sl.handed_off[op]}")
        if temporal:
            notes += _progress_note(op, aname, temporal, fair, pctx)
        # unwritten, so not in Next (it would be a dead action) and tagged not-checked (not an orphan)
        defs.append(_Def(aname, ["@origin generated"] + codes + notes +
                         ["TODO(agent): write the action body at the granularity the property needs, add it to "
                          "Next, and delete the not-checked tag below",
                          "@not-checked not modelled yet: the body is a placeholder"], "FALSE", "t"))
        elements[aname] = [op] + helpers
    if temporal:
        defs += _failure_defs(temporal, taken | set(elements) | {d.name for d in defs})
    nxt = "\n".join(f"\\/ \\E e \\in {e} : {a}" for a, e in actions)
    defs.append(_Def("Next", ["@origin generated", "TODO(agent): add each operation's action once written, and a "
                                                   "guarded Done step at the legitimate end state"],
                     nxt if actions else "FALSE"))
    if fair:
        defs.append(_fairness_def(fair))
    defs.append(_Def("Spec", ["@origin generated"], "Init /\\ [][Next]_vars" + (" /\\ Fairness" if fair else "")))

    skipped = _unparsed(index, bundle)
    lines = [f"---- MODULE {name} ----",
             f"\\* GENERATED by deixon_engine skeleton v{VERSION} for {bundle_name(bundle)}.",
             # prose only: a tag here would be read as the origin of the first definition below
             "\\* Elements tagged origin generated are rewritten on every regeneration; retag an element",
             "\\* origin agent once you refine it, and it is kept."]
    if chosen is not None:
        lines.append("\\* Per-slice skeleton: candidate actions for the chosen functions only, and the state they race on.")
        lines.append("\\* Declared: the slice's state, what one listed function writes and another reads or writes, and the")
        lines.append("\\* locks they acquire. Delete any generated element your property does not need; a regeneration")
        lines.append("\\* merged onto your spec does not add it back.")
        # the review gate regenerates this slice, not the whole bundle, from these arguments
        lines.append("\\* regenerate with: functions=" + ",".join(requested[0])
                     + (" state=" + ",".join(requested[1]) if requested[1] else ""))
        if slice_id:
            lines.append(f"\\* slice: {slice_id}")
        if facts_error is not None:
            lines.append(f"\\* concurrency facts failed ({_one_line(facts_error)}): the slice's state is scoped by "
                         f"the ast rule instead (state_from ast)")
        for ref, fns in sl.not_declared.items():
            extra = ""
            if ref in sl.untyped:
                fn_, rest = ref.split(":", 1)
                recv, attr = rest.rsplit(".", 1)
                extra = (f"; the attribute {attr} of {recv}, an object whose class the code index cannot tell: it "
                         f"matches {len(sl.untyped[ref])} classes with a .{attr}, so it is one item, not one per class")
            if ref in sl.ranked_out:
                extra += f"; {sl.ranked_out[ref]}"
            who = "acquired" if sl.ranked_out.get(ref, "").startswith("a lock") else "written"
            shown = _display_item(ref, sl.untyped)
            lines.append(f"\\* not declared: {shown} ({who} by {', '.join(_short(f) for f in fns)}{extra})")
        capped = sum(1 for why in sl.ranked_out.values() if why.startswith("ranked "))
        if capped:
            lines.append(f"\\* not declared: {capped} more racing item(s) ranked below the first {RELEVANCE_CAP} "
                         f"(the slice's state, the locks held on it, its read-then-write and race-candidate "
                         f"partners first): add one if the property needs it")
        for h, hosts in sorted(sl.inlined.items()):
            lines.append(f"\\* inlined helper: {h} has no step of its own; modelled inside "
                         f"{', '.join(_short(x) for x in hosts)}")
        for h, hosts in sorted(sl.container_inlined.items()):
            lines.append(f"\\* container method: {h} has no step of its own; its callers "
                         f"{', '.join(_short(x) for x in hosts)} model it")
        for h, why in sorted(sl.handed_off.items()):
            lines.append(f"\\* not inlined: {h} ({why})")
        # the tag forms for state authors add by hand, offered as candidates (not declared, so
        # the relevance cap and the declared set are unchanged; tagged_forms.py)
        from .tagged_forms import candidate_lines
        lines += candidate_lines(index, chosen, sl.declared, {x for x, _ in variables})
        for f in examples:
            # a dropped example that is the slice's only function in its module takes the
            # module out of the skeleton's scope (a dropped ``main`` can moot needs_composition); the
            # slice still spans the module, so say where to put it back
            extra = ""
            sym = index.symbols.get(f)
            if sym is not None and not any(g in index.symbols and index.symbols[g].file == sym.file
                                           for g in chosen or []):
                mod = _file_module(sym.file)
                extra = (f"; it is the slice's only function in {sym.file}: the slice still spans module "
                         f"{mod} (pass touched=[\"{mod}\"] at module_check if the property needs it)")
            lines.append(f"\\* not modelled: {f} (an example, demo, test or main entry point, not the library's "
                         f"code: no placeholder{extra})")
        for ref, fns in sorted(sl.unlisted_writers.items()):
            fns = [w for w in fns if w not in examples]
            if fns:
                lines.append(f"\\* unlisted writer: {_display_item(ref, sl.untyped)} is also written by "
                             f"{', '.join(_short(w) for w in fns)}, outside the slice's functions: add a "
                             f"placeholder if the property needs it")
        for ref, fns in sorted(sl.unlisted_readers.items()):
            fns = [r for r in fns if r not in examples]
            if fns:
                lines.append(f"\\* unlisted reader: {_display_item(ref, sl.untyped)} is also read by "
                             f"{', '.join(_short(r) for r in fns)}, outside the slice's functions: add a "
                             f"placeholder if the property needs it")
        # the person's option and scope answers (deploy/effects.py): listed functions in unused scope, and code in
        # them that an answered option value makes inactive; nothing without such an answer
        from ..deploy.effects import skeleton_notes
        dep_notes = skeleton_notes(getattr(facts, "deployment", None) or {}, chosen)
        lines += [f"\\* deployment answer: {n}" for n in dep_notes]
    else:
        lines.append("\\* Bundle skeleton: one placeholder per exported operation. For a slice, prefer a per-slice")
        lines.append("\\* skeleton (generate_skeleton with slice or functions, and module): one spec per slice.")
    lines += [f"\\* guarded transition not generated: {d}" for d in dropped_transitions]
    lines += [f"\\* SKIPPED {rel}: Python cannot parse it ({msg}); none of its code is in this skeleton."
              for rel, msg in sorted(skipped.items())]
    lines += ["EXTENDS Integers, FiniteSets", ""]
    lines.append("CONSTANTS")
    for i, (c, note) in enumerate(constants):
        lines += [f"    \\* {n}" for n in note.split("\n")]
        lines.append(f"    {c}{',' if i < len(constants) - 1 else ''}")
    # an empty VARIABLES block is a parse error (a bundle with no state and no operations)
    lines += ["", "VARIABLES"] if variables else []
    for i, (v, note) in enumerate(sorted(variables)):
        lines += [f"    \\* {n}" for n in note.split("\n")]
        lines.append(f"    {v}{',' if i < len(variables) - 1 else ''}")
    lines.append("")
    lines += platform + ([""] if platform else [])
    for d in defs:
        lines.append(d.render())
        lines.append("")
    lines.append("====")
    # untyped items read in the dot form here too, so the tool result names what the lint accepts
    show = lambda d: {_display_item(k, sl.untyped): v for k, v in d.items()}   # noqa: E731
    info = None if sl is None else {"declared": show(sl.declared), "not_declared": show(sl.not_declared),
                                    "inlined": sl.inlined, "container_inlined": sl.container_inlined,
                                    "container_holders": sl.container_holders,
                                    "locks": sl.locks, "source": sl.source,
                                    "ranked_out": show(sl.ranked_out), "rank": show(sl.rank),
                                    "handed_off": sl.handed_off, "unlisted_writers": show(sl.unlisted_writers),
                                    "unlisted_readers": show(sl.unlisted_readers),
                                    "examples": examples, "deployment": dep_notes,
                                    "untyped": show(sl.untyped), "class_level": dict(sorted(shared.items()))}
    if info is not None and dropped_transitions:
        info["dropped_transitions"] = dropped_transitions
    if info is not None and facts_error is not None:
        info["facts_error"] = facts_error
    return Skeleton(name, with_census_line("\n".join(lines) + "\n"), elements, sorted(skipped), info)


# -- F4 / F5 scaffold (deployment questions, step 3) ---------------------------------------------------------

class _ProgressContext:
    """The class hierarchy an F4 answer is read through: which classes a method's class overrides, which a
    slice is about (its receivers), and the method symbols an answer key names."""

    def __init__(self, index: CodeIndex, src: _Source, names: list[str]):
        self.index, self.src = index, src
        self._mro: dict[str, list[str]] = {}
        # the slice's receiver classes: the class of each listed function and of each state item it declares
        self.receivers = {c for c in (src.class_of(strip_site(n)) for n in names) if c}

    def mro(self, cls: str, seen: frozenset = frozenset()) -> list[str]:
        """Python's C3 linearisation over the project's classes (a base the index does not define is left out);
        depth-first, left to right, when the bases admit no C3 order."""
        if cls in self._mro:
            return self._mro[cls]
        if cls in seen:
            return [cls]
        bases = [b for b in self.src.bases(cls) if b != cls]
        seqs = [list(self.mro(b, seen | {cls})) for b in bases] + [list(bases)]
        out = [cls]
        while any(seqs):
            seqs = [q for q in seqs if q]
            head = next((q[0] for q in seqs if not any(q[0] in t[1:] for t in seqs)), None)
            if head is None:              # no C3 order: depth-first, left to right, first occurrence kept
                for q in seqs:
                    out += [x for x in q if x not in out]
                break
            out.append(head)
            seqs = [q[1:] if q[0] == head else q for q in seqs]
        self._mro[cls] = out
        return out

    def overrides(self, cls: str, base: str) -> bool:
        """``cls``'s methods override ``base``'s: ``cls`` comes before ``base`` in the MRO of ``cls`` or of a class
        derived from it (a subclass, or a mixin beside ``base`` in some class's bases)."""
        if cls == base:
            return False
        for d in [cls] + _subclasses(self.src, cls):
            m = self.mro(d)
            if cls in m and base in m and m.index(cls) < m.index(base):
                return True
        return False

    def defines(self, cls: str, meth: str) -> bool:
        s = self.index.symbols.get(f"{cls}.{meth}")
        return s is not None and s.kind in ("function", "method")

    def classes_named(self, name: str) -> list[str]:
        """Project classes whose dotted name is ``name`` or ends with it on a name boundary."""
        return sorted(n for n, s in self.index.symbols.items() if s.kind == "class"
                      and (n == name or n.endswith("." + name)))


def _progress_hit(op: str, temporal: dict[str, dict], ctx: "_ProgressContext | None") -> tuple[str, dict, str] | None:
    """(subject, record, how) of the F4 answer that applies to ``op``: its own (``progress_for``; how ""), else one
    on a method ``op`` overrides or implements (``pkg.Base.m`` for ``pkg.Sub.m``), else one on a subclass that
    inherits ``op`` when that subclass is this slice's receiver; None when none applies."""
    from ..deploy.temporal import progress_for
    hit = progress_for(op, temporal)
    if hit is not None or ctx is None or "." not in op:
        return None if hit is None else (hit[0], hit[1], "")
    cls, meth = ctx.src.class_of(op), op.rsplit(".", 1)[1]
    if cls is None:
        return None
    found = []
    for k, rec in temporal.items():
        if not k.startswith("progress:") or "." not in k[len("progress:"):]:
            continue
        kcls, kmeth = k[len("progress:"):].rsplit(".", 1)
        if kmeth != meth:
            continue
        for c in ctx.classes_named(kcls):
            if c == cls:
                continue
            if ctx.defines(c, meth) and ctx.overrides(cls, c):
                # an answer on the base method: every override or implementation of it must return too
                m = ctx.mro(cls)      # the nearest base first; a base reached only through a mixin last
                found.append((0, m.index(c) if c in m else len(m), k, rec,
                              f"for {c}.{meth}, which {op.rsplit('.', 2)[-2]}.{meth} overrides"))
            elif not ctx.defines(c, meth) and c in ctx.receivers and \
                    next((x for x in ctx.mro(c) if ctx.defines(x, meth)), None) == cls:
                # an answer on a subclass that inherits this method: only for a slice whose receiver it is
                found.append((1, 0, k, rec, f"for {c}.{meth}, which this slice's {c.rsplit('.', 1)[-1]} inherits "
                                            f"from {op.rsplit('.', 2)[-2]}"))
    if not found:
        return None
    _, _, k, rec, how = min(found, key=lambda f: (f[0], f[1], -len(f[2]), f[2]))
    return k, rec, how


def _progress_note(op: str, aname: str, temporal: dict[str, dict], fair: list,
                   ctx: "_ProgressContext | None" = None) -> list[str]:
    """The placeholder's F4 line for ``op`` (appending to ``fair`` when callers expect it to return); [] when no
    progress answer applies to it (``_progress_hit``)."""
    from ..deploy.answers import answered_by
    hit = _progress_hit(op, temporal, ctx)
    if hit is None or not isinstance(hit[1].get("answer"), dict):
        return []
    a, by = hit[1]["answer"], answered_by(hit[1])
    by_how = f"{by}, {hit[2]}" if hit[2] else by
    short = op.rsplit(".", 1)[-1]
    if a.get("expects_return") == "unknown":       # unsure never adds fairness ("unknown" is truthy)
        return [f"F4: unsure whether callers rely on {short} returning ({by_how}): no fairness is assumed for it"]
    if a.get("expects_return"):
        fair.append((aname, op, a, by))
        within = f" within {a['within_s']:g} s" if a.get("within_s") else ""
        return [f"F4: callers expect {short} to return{within} ({by_how}): under weak fairness in Fairness, with a "
                f"candidate property there"]
    return [f"F4: callers do not rely on {short} returning ({by_how}): no fairness is assumed for it"]


def _fairness_def(fair: list[tuple[str, str, dict, str]]) -> _Def:
    """``Fairness``: weak fairness on each action callers expect to return (F4), and the candidate liveness
    properties naming them, commented out (the agent writes pc's values and adds PROPERTY to the cfg)."""
    bys = sorted({by for _, _, _, by in fair})
    comments = ["@origin generated",
                f"F4 progress ({'; '.join(bys)}): callers expect "
                f"{', '.join(op.rsplit('.', 1)[-1] for _, op, _, _ in fair)} to return. Weak fairness on their "
                f"actions: once written and in Next, a step that stays enabled is eventually taken",
                "TODO(agent): keep WF only on steps the library's own threads, loop or timers take; a caller or a "
                "peer is not fair (delete its conjunct); never put a failure action here",
                "candidate properties (uncomment one, write the pc values, add PROPERTY <name> to the cfg):"]
    for aname, op, a, _ in fair:
        n = aname
        comments.append(f"  {n}Returns == \\A t \\in 1..Threads : pc[t] = \"{n}\" ~> pc[t] = \"Done\"")
        comments.append(f"  {n}NotStuck == \\A t \\in 1..Threads : <>[](pc[t] # \"{n}\")   (no caller waits "
                        f"in {op.rsplit('.', 1)[-1]} forever)")
        if a.get("within_s"):
            w = f"{a['within_s']:g}"
            comments.append(f"  {n}InTime == \\A t \\in 1..Threads : pc[t] = \"{n}\" => clock - since[t] <= "
                            f"{n}Ticks   (within {w} s: a Tick action advancing clock, since[t] set when t enters "
                            f"{n}, {n}Ticks the ticks in {w} s; an INVARIANT, checked without fairness)")
    body = "\n".join(f"/\\ WF_vars(\\E t \\in 1..Threads : {aname}(t))" for aname, _, _, _ in fair)
    return _Def("Fairness", comments, body)


def _failure_defs(temporal: dict[str, dict], taken: set[str]) -> list[_Def]:
    """A placeholder action per failure the person says the code must survive (F5): ``FALSE`` and not-checked,
    with the template of its effect and of the tag citing the code that observes it."""
    from ..deploy.answers import answered_by
    from ..deploy.temporal import FAILURES, enabled
    out = []
    for kind, (act, params, what, _, effect, observer) in FAILURES.items():
        rec = temporal.get(f"failure:{kind}")
        if rec is None or not enabled(kind, rec.get("answer")):
            continue
        name = free_name(act, taken | {d.name for d in out})
        how = f"; on SIGTERM it must {rec['answer']}" if kind == "sigterm" else ""
        nxt = f"\\E {params} \\in 1..Threads : {name}({params})" if params else name
        out.append(_Def(name, [
            "@origin generated",
            f"F5 failure model ({answered_by(rec)}): {what}{how}",
            f"TODO(agent): write its effect ({effect}), add it to Next as \\/ {nxt}, and delete the not-checked "
            f"tag below; never put it under fairness",
            f"template: cite {observer} on a comment line of its own: @code <module.Class.method> for project "
            f"code, @code <library.Class.method> for a library call",
            "@not-checked not modelled yet: the body is a placeholder"], "FALSE", params))
    return out


# -- regeneration --------------------------------------------------------------------------

@dataclass
class MergeResult:
    text: str
    kept: list[str]
    replaced: list[str]
    removed: list[str]
    revisit: list[str]       # agent elements whose @code source changed since the mapping was written
    skipped: list[str] = field(default_factory=list)   # generated elements left out: the agent's name or model


def mapping(index: CodeIndex, refs: dict[str, list[str]]) -> dict:
    """definition -> {symbol: digest}; the record drift detection compares against."""
    out = {}
    for d, syms in sorted(refs.items()):
        out[d] = {s: (index.resolve(s).digest if index.resolve(s) else None) for s in sorted(syms)}
    return out


def record_mapping(text: str, index: CodeIndex) -> dict:
    """Fresh drift record for a spec's agent elements: definition -> {symbol: digest}.

    Only ``@code`` refs that resolve are recorded: drift tracking needs a digest,
    and a ref the index cannot resolve (``sql:``, a library call) has none to
    compare. A symbol that resolves now but is gone by the next regen is reported
    once, then drops out of the record (its pending revisit still stands)."""
    mod = read_module(text)
    refs: dict[str, list[str]] = {}
    for name, d in mod.definitions.items():
        if d.tags.origin == "agent" and d.tags.code:
            kept = sorted({s for s in d.tags.code if index.resolve(s) is not None})
            if kept:
                refs[name] = kept
    return mapping(index, refs)


def refresh_mapping(merged_text: str, index: CodeIndex, old_mapping: dict | None = None,
                  pending: list[dict] | tuple = ()) -> dict:
    """The mapping to record after a regen: current digests, except still-pending
    elements keep their pre-drift ones — a regen without an update must not clear
    what the check refuses on."""
    fresh = record_mapping(merged_text, index)
    if isinstance(old_mapping, dict):
        for e in pending:
            el = e.get("element", "") if isinstance(e, dict) else ""
            if el in old_mapping:
                fresh[el] = old_mapping[el]
    return fresh


def element_sha(text: str, name: str) -> str | None:
    """Whitespace-normalized sha of one definition's block (comments above it
    included), or None when the spec no longer defines it. A whitespace-only
    touch does not change it: clearing a revisit takes a real edit."""
    spans = _def_spans(text)
    if name not in spans:
        return None
    return hashlib.sha256(re.sub(r"\s+", " ", spans[name][2]).encode()).hexdigest()


def _def_spans(text: str) -> dict[str, tuple[int, int, str]]:
    """definition name -> (start, end, block text) including its comment lines above."""
    mod = read_module(text)
    names = sorted(mod.definitions.values(), key=lambda d: d.body_start)
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for ln in lines:
        offsets.append(offsets[-1] + len(ln))
    starts = []
    for d in names:
        start_line = d.line - 1
        # its comment lines, and a ``RECURSIVE Op(_, _)`` declaration above it, belong to the definition (left
        # behind, the moved definition was an unknown operator to SANY)
        while start_line > 0 and (lines[start_line - 1].lstrip().startswith("\\*")
                                  or re.match(rf"RECURSIVE\b.*\b{re.escape(d.name)}\b", lines[start_line - 1])):
            start_line -= 1
        starts.append(start_line)
    out = {}
    for i, d in enumerate(names):
        end_line = next(j for j in range(len(offsets) - 1) if offsets[j + 1] >= d.body_end)
        # a body never runs into the next definition's comment or RECURSIVE lines
        if i + 1 < len(names):
            end_line = max(min(end_line, starts[i + 1] - 1), d.line - 1)
        out[d.name] = (offsets[starts[i]], offsets[end_line + 1], text[offsets[starts[i]]:offsets[end_line + 1]])
    return out


def _declarations(text: str) -> list[tuple[str, str, list[str]]]:
    """(VARIABLE | CONSTANT, name, comment lines) for each declared name, in order. A name's comments are
    those directly above its declaration block, the comment lines just above it inside the block, and a
    comment after it on its line."""
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"(VARIABLE|CONSTANT)S?\b(.*)$", line)
        if not m:
            continue
        above = []
        j = i - 1
        while j >= 0 and lines[j].lstrip().startswith("\\*"):
            above.insert(0, lines[j].strip())
            j -= 1
        pending: list[str] = []
        chunk = [m.group(2)] + [ln for ln in _block(lines, i)]
        for part in chunk:
            code, _, trailing = part.partition("\\*")
            if not code.strip():
                if trailing:
                    pending.append(part.strip())
                continue
            names = re.findall(r"[A-Za-z_]\w*", re.sub(r"\([^)]*\)", "", code))
            for n in names:
                out.append((m.group(1), n, above + pending + (["\\*" + trailing] if trailing else [])))
            pending = []
    return out


def _block(lines: list[str], header: int) -> list[str]:
    """The indented lines that continue the declaration starting at line ``header``."""
    out = []
    for ln in lines[header + 1:]:
        if not ln[:1].isspace() or not ln.strip():
            break
        out.append(ln)
    return out


def _keep_declarations(existing: str, text: str, used: set[str] = frozenset()) -> tuple[str, list[str]]:
    """Add to ``text`` the variables and constants ``existing`` declares as the agent's (``@origin agent``),
    and those of any origin an agent definition uses (``used``: a generated variable the agent built on, which
    this generation no longer declares), and the modules it EXTENDS, when the generated text lacks them."""
    gen = read_module(text)
    have = set(gen.variables) | set(gen.constants)
    kept = []
    for kw in ("CONSTANT", "VARIABLE"):
        add = [(n, c) for k, n, c in _declarations(existing)
               if k == kw and n not in have and (n in used or any(parse_tags(x).origin == "agent" for x in c))]
        if not add:
            continue
        lines = text.splitlines()
        head = next((i for i, ln in enumerate(lines) if re.match(rf"{kw}S?\b", ln)), None)
        if head is None:           # every generated declaration of this kind was skipped: start the block
            # constants go before the VARIABLES block; variables (every generated one skipped) after EXTENDS
            # (this was ``next(None, None)`` for variables, a TypeError)
            at = next((i for i, ln in enumerate(lines) if re.match(r"VARIABLES?\b", ln)), None) \
                if kw == "CONSTANT" else None
            if at is None:
                at = next((i + 1 for i, ln in enumerate(lines) if ln.startswith("EXTENDS")), 1)
            lines.insert(at, f"{kw}S")
            head = at
        block = _block(lines, head)
        last = max((head + 1 + k for k, ln in enumerate(block) if not ln.strip().startswith("\\*")), default=None)
        if last is not None:
            lines[last] = lines[last].rstrip() + ","
        new = []
        for k, (n, comments) in enumerate(add):
            new += ["    " + c for c in comments] + [f"    {n}{',' if k < len(add) - 1 else ''}"]
            kept.append(f"{kw} {n}")
        at = head + 1 + len(block)
        text = "\n".join(lines[:at] + new + lines[at:]) + "\n"
    extra = [e for e in read_module(existing).extends if e and e not in gen.extends]
    if extra:
        text = re.sub(r"^(EXTENDS .*)$", lambda m: m.group(1) + "".join(", " + e for e in extra), text, count=1,
                      flags=re.M)
        kept += [f"EXTENDS {e}" for e in extra]
    return text, kept


# the header lines the generator writes (prose): replaced on every regeneration, never kept as the agent's
_GENERATED_HEADER = re.compile(r"^\\\*\s*(GENERATED by deixon_engine|Elements tagged origin generated|"
                               r"origin agent once you refine|Per-slice skeleton|SKIPPED |Declared: the slice|"
                               r"locks they acquire\. Delete any generated|merged onto your spec does not add|"
                               r"not declared: |inlined helper: |container method: |not inlined: |not modelled: |candidate variable: |"
                               r"unlisted writer: |unlisted reader: |deployment answer: |"
                               r"Bundle skeleton: one placeholder|"
                               r"skeleton \(generate_skeleton with slice|regenerate with: |"
                               r"placeholders when last generated or merged: )")
_HEADER_END = re.compile(r"^(EXTENDS\b|CONSTANTS?\b|VARIABLES?\b|LOCAL\b|INSTANCE\b|ASSUME\b|====|[A-Za-z_]\w*\s*"
                         r"(\([^)]*\))?\s*==)")


def _header(text: str) -> tuple[int, int, list[str]]:
    """(index of the MODULE line, index of the first line after the header, the header lines)."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if re.match(r"^-{4,}\s*MODULE\b", ln)), 0)
    end = next((i for i in range(start + 1, len(lines)) if _HEADER_END.match(lines[i])), len(lines))
    return start, end, lines[start + 1:end]


def with_census_line(text: str) -> str:
    """``text`` with its header's census line (``survey.coverage.placeholder_census``) taken afresh: any old
    line removed, and the new one written as the header's last line, just before ``EXTENDS``. The line always
    appears, ``0 of N`` included, so a missing line never reads as none."""
    from ..survey.coverage import CENSUS_LINE, placeholder_census
    lines = [ln for ln in text.splitlines() if not CENSUS_LINE.fullmatch(ln)]
    rebuilt = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    start, end, _ = _header(rebuilt)
    out = rebuilt.splitlines()
    at = end
    while at > start + 1 and not out[at - 1].strip():
        at -= 1
    out.insert(at, placeholder_census(rebuilt).line())
    return "\n".join(out) + ("\n" if rebuilt.endswith("\n") else "")


def _keep_header(existing: str, text: str) -> tuple[str, bool]:
    """``text`` with the agent's header lines from ``existing`` (everything between its MODULE line and its
    first declaration that the generator did not write) placed after the generated header."""
    _, _, old = _header(existing)
    agent = [ln for ln in old if not _GENERATED_HEADER.match(ln.strip())]
    while agent and not agent[-1].strip():
        agent.pop()
    while agent and not agent[0].strip():
        agent.pop(0)
    if not agent:
        return text, False
    lines = text.splitlines()
    start, end, gen = _header(text)
    while gen and not gen[-1].strip():
        gen.pop()
    new = lines[:start + 1] + gen + agent + [""] + lines[end:]
    return "\n".join(new) + "\n", True


def _drop_declaration(text: str, name: str) -> tuple[str, bool]:
    """``text`` without the generated declaration of ``name`` (its comment lines too) in the CONSTANTS or
    VARIABLES block, and without it in ``vars``."""
    lines = text.splitlines()
    for kw in ("CONSTANTS", "VARIABLES"):
        head = next((i for i, ln in enumerate(lines) if ln.strip() == kw), None)
        if head is None:
            continue
        block = _block(lines, head)
        groups, cur = [], []
        for k, ln in enumerate(block):
            cur.append(head + 1 + k)
            if not ln.strip().startswith("\\*"):
                groups.append(cur)
                cur = []
        hit = next((g for g in groups if re.sub(r",\s*$", "", lines[g[-1]].strip()) == name), None)
        if hit is None:
            continue
        keep = [g for g in groups if g is not hit]
        drop = set(hit) | (set(cur) if not keep else set())
        if keep:
            last = keep[-1][-1]
            lines[last] = re.sub(r",\s*$", "", lines[last])
            out = [ln for i, ln in enumerate(lines) if i not in drop]
        else:                      # nothing left to declare: drop the keyword too
            out = [ln for i, ln in enumerate(lines) if i not in drop and i != head]
        text = "\n".join(out) + "\n"
        if kw == "VARIABLES":
            text = re.sub(r"^(vars == <<)(.*)(>>)$",
                          lambda m: m.group(1) + ", ".join(v for v in (x.strip() for x in m.group(2).split(","))
                                                           if v and v != name) + m.group(3), text, count=1, flags=re.M)
        return text, True
    return text, False


def _drop_definition(text: str, name: str) -> tuple[str, bool]:
    spans = _def_spans(text)
    if name not in spans:
        return text, False
    block = spans[name][2]
    return text.replace(block + "\n", "", 1) if block + "\n" in text else text.replace(block, "", 1), True


def _define_before_use(text: str, rounds: int = 200) -> str:
    """``text`` with every definition moved above the first definition that uses it (TLA+ defines before use):
    an agent definition kept in a generated element's place can sit below an agent definition that uses it
    (``Run == 1`` in a placeholder's slot, below ``RunDisconnect``). A mutually recursive group is left as is."""
    for _ in range(rounds):
        spans = _def_spans(text)
        order = sorted(spans, key=lambda n: spans[n][0])
        mod = read_module(text)
        moved = False
        for i, name in enumerate(order):
            pat = re.compile(rf"(?<![\w!]){re.escape(name)}(?!\w)")
            users = [u for u in order[:i] if u in mod.definitions and pat.search(mod.definitions[u].body)]
            if not users:
                continue
            first = users[0]
            # a cycle (name also uses that user) is RECURSIVE's business, not ours
            back = re.compile(rf"(?<![\w!]){re.escape(first)}(?!\w)")
            if name in mod.definitions and back.search(mod.definitions[name].body):
                continue
            block = spans[name][2]
            rest = text[:spans[name][0]] + text[spans[name][1]:]
            at = rest.index(spans[first][2])
            text = rest[:at] + block + ("" if block.endswith("\n\n") else "\n") + rest[at:]
            moved = True
            break
        if not moved:
            return text
    return text


class ClassificationRefused(Refusal):
    """Confirming a spec with TODO-marked unclassified variables (classify them, or
    mark each genuinely unclassifiable one ``@unclassifiable`` with a reason)."""


def require_classified(module: str | Path, cfg: str | Path | None = None) -> None:
    """Refuse confirmation of a spec whose skeleton TODOs are unanswered: every
    VARIABLE carrying a ``TODO(agent)`` classify marker must be classified
    (@code/@external/@ghost) or excused with a reasoned ``@unclassifiable``.
    Hand-written specs without the marker are grandfathered (no TODO, no refusal).
    With ``cfg``, the refusal names variables that look checking-only (mark @ghost)."""
    try:
        text = Path(module).read_text()
    except OSError:
        return                          # unreadable paths are the caller's error
    try:
        mod = read_module(text)
    except Exception:  # noqa: BLE001 - unparseable specs are the lint's error
        return
    kinds = mod.variable_kinds()
    comments: dict[str, list[str]] = {}
    for kind, name, lines in _declarations(text):
        if kind == "VARIABLE":
            comments.setdefault(name, []).extend(lines)
    pending = []
    for var in mod.variables:
        if kinds.get(var):
            continue
        blob = "\n".join(comments.get(var, []))
        if "TODO(agent)" not in blob or "classify" not in blob:
            continue
        tags = mod.declaration_tags.get(var, (0, None))[1]
        why = getattr(tags, "unclassifiable", []) or []
        if any(w.strip() for w in why):
            continue
        pending.append(var)
    if pending:
        names = ", ".join(sorted(pending))
        hints = ""
        if cfg is not None:
            try:
                from ..tla.cfg import load_cfg
                from ..tla.text import ghost_candidates
                cands = ghost_candidates(text, load_cfg(cfg))
                flagged = [f"{v} ({cands[v]})" for v in sorted(pending) if v in cands]
                if flagged:
                    hints = "; looks checking-only, mark @ghost: " + "; ".join(flagged)
            except Exception:  # noqa: BLE001 - hints never break the guard
                pass
        raise ClassificationRefused(
            f"cannot confirm with TODO-marked unclassified variables ({names}): classify each "
            "(@code/@external/@ghost), or mark the genuinely unclassifiable ones "
            f"`@unclassifiable` with a reason{hints}")


class ClaimRefused(Refusal):
    """A check whose cfg names properties without an English claim above their definition."""


def _claim_text(block: str) -> str:
    """Prose in the ``\\*`` comment block heading ``block`` (tags don't count)."""
    prose = []
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped.startswith("\\*"):
            break
        text = stripped[2:].strip()
        if text and not text.startswith("@"):
            prose.append(text)
    return " ".join(prose)


def require_claims(module: str | Path, cfg: str | Path) -> None:
    """Refuse checking a cfg whose properties lack an English claim: every
    INVARIANT/PROPERTY name except TypeOK needs one plain sentence in the
    ``\\*`` comment block directly above its definition, in the reader's terms.
    A named property the spec does not define is refused as undefined."""
    from ..tla.cfg import load_cfg
    try:
        names = [n for n in load_cfg(cfg).declared() if n != "TypeOK"]
    except Exception:  # noqa: BLE001 - unreadable cfgs are the caller's error
        return
    if not names:
        return
    try:
        text = Path(module).read_text()
    except OSError:
        return                          # unreadable paths are the caller's error
    try:
        spans = _def_spans(text)
    except Exception:  # noqa: BLE001 - unparseable specs are the lint's error
        return
    undefined = sorted(n for n in names if n not in spans)
    missing = sorted(n for n in names if n in spans and not _claim_text(spans[n][2]))
    if not undefined and not missing:
        return
    parts = []
    if undefined:
        parts.append(f"not defined in the spec: {', '.join(undefined)}")
    if missing:
        parts.append(f"no English claim in the comment block above: {', '.join(missing)}")
    raise ClaimRefused(f"cannot check {cfg}: {'; '.join(parts)}. The claim is one plain "
                       "sentence stating what must hold, in the reader's terms, not a "
                       "restatement of the formula")


class CodeTagRefused(Refusal):
    """An action with no @code tag (nothing attributes it to code)."""


def _is_action_body(body: str) -> bool:
    """The review's action test (a prime or UNCHANGED), minus full-line comments, so a commented
    mention never classifies a definition."""
    code = "\n".join(ln for ln in body.splitlines() if not ln.lstrip().startswith("\\*"))
    return "'" in code or "UNCHANGED" in code


def require_code_tags(module: str | Path) -> None:
    """Refuse checking a spec whose actions lack @code tags: every action except a terminally
    named one (Done and confirm.py's TERMINAL_PCS: completion, not a code step) needs the
    function it models, so the review can attribute it and confirmation can locate it. Ghost-only
    bookkeeping still counts as a step; tag it too."""
    from ..confirm import TERMINAL_PCS
    from ..tla.text import read_module
    try:
        text = Path(module).read_text()
    except OSError:
        return                          # unreadable paths are the caller's error
    try:
        mod = read_module(text)
    except Exception:  # noqa: BLE001 - unparseable specs are the lint's error
        return
    missing = sorted(name for name, d in mod.definitions.items()
                     if _is_action_body(d.body or "") and name.lower() not in TERMINAL_PCS
                     and not (d.tags and d.tags.code))
    if missing:
        raise CodeTagRefused(f"cannot check {module}: no @code tag on action(s): "
                             f"{', '.join(missing)}. Cite the function each step models.")


class ScopeRefused(Refusal):
    """A clean verdict over slice writers the spec does not model (model them, or
    declare the narrow scope in the spec)."""


_NARROW_SCOPE = re.compile(r"^\s*\\\*\s*narrow-scope:\s*(\S.*)$")
_SLICE_ID = re.compile(r"^\\\*\s*slice:\s*(\S+)\s*$", re.M)


def narrow_scope_count(text: str) -> int:
    """Narrow-scope declarations in ``text`` (``\\* narrow-scope: <why>`` lines)."""
    return sum(1 for ln in text.splitlines() if _NARROW_SCOPE.match(ln))


def _slice_writers(root, slice_id):
    """The slice record's writer functions (union over items), or None (no record)."""
    import json

    import yaml

    from ..layout import state_path
    d = state_path(root, "slices")
    rec = None
    y = d / f"{slice_id}.yaml"
    if y.is_file():
        loaded = yaml.safe_load(y.read_text()) or {}
        if isinstance(loaded, dict):
            rec = loaded
    if rec is None:
        p = d / "proposals.json"
        if p.is_file():
            data = json.loads(p.read_text())
            recs = data if isinstance(data, list) else data.get("scored", data.get("proposals", []))
            rec = next((r for r in recs if isinstance(r, dict) and r.get("id") == slice_id), None)
    if rec is None:
        return None
    writers = rec.get("writers") or {}
    if isinstance(writers, dict):
        return sorted({w for ws in writers.values() for w in (ws or [])})
    return sorted(writers or [])


def scope_gap(root, module, index) -> dict | None:
    """Slice-linked scope state, or None (no slice link). ``unmodelled``: writers no
    @code tag resolves to; ``narrow``: a reasoned narrow-scope declaration. Writers
    that resolve nowhere are noted, never required."""
    try:
        text = Path(module).read_text()
    except OSError:
        return None                           # unreadable paths are the caller's error
    m = _SLICE_ID.search(text)
    if not m:
        return None
    try:
        mod = read_module(text)
    except Exception:  # noqa: BLE001 - unparseable specs are the lint's error
        return None
    narrow = any(_NARROW_SCOPE.match(ln) for _, _, c in mod.comments for ln in c.splitlines())
    writers = _slice_writers(root, m.group(1))
    if writers is None:
        return {"slice": m.group(1), "writers": [], "unmodelled": [], "narrow": narrow,
                "record": "missing"}
    from ..survey.coverage import is_placeholder
    modelled = set()
    for d in mod.definitions.values():
        if is_placeholder(d.body or "", d.tags):     # a placeholder's @code models nothing (as modelling_refs)
            continue
        modelled.update(d.tags.code)
    for _, tags in mod.declaration_tags.values():
        modelled.update(tags.code)
    resolved = set()
    for ref in modelled:
        try:
            sym = index.resolve(ref)
        except Exception:  # noqa: BLE001 - resolution failure reads as unmodelled below
            sym = None
        if sym is not None:
            resolved.add(sym.name)
    unmodelled, unresolved = [], []
    for w in writers:
        try:
            sym = index.resolve(w)
        except Exception:  # noqa: BLE001 - an unresolvable writer is noted, never required
            sym = None
        if sym is None:
            unresolved.append(w)
        elif sym.name not in resolved:
            unmodelled.append(w)
    return {"slice": m.group(1), "writers": writers, "unmodelled": sorted(unmodelled),
            "narrow": narrow, "unresolved_writers": sorted(unresolved)}


def require_scope_covered(root, module, index, outcome) -> dict | None:
    """Refuse a clean verdict over unmodelled slice writers (model them, or declare
    the narrow scope with a reason). Violations flow (a found bug reports); unsliced
    specs and missing records without a link pass untouched — a missing record
    *with* a link fails closed unless narrowed. Returns the scope info for the
    verdict (None when inapplicable)."""
    gap = scope_gap(root, module, index)
    if gap is None:
        return None
    if gap.get("record") == "missing" and not gap["narrow"]:
        raise ScopeRefused(f"cannot claim clean: slice {gap['slice']!r} names no record "
                           f"({gap.get('slice')}.yaml or proposals.json): re-choose the slice, or "
                           "declare the narrow scope")
    if outcome == "clean" and gap["unmodelled"] and not gap["narrow"]:
        missing = ", ".join(gap["unmodelled"])
        raise ScopeRefused(f"cannot claim clean: slice writers not modelled by the spec ({missing}): "
                           "model them, or declare `narrow-scope: <why>` in the spec")
    return gap


class PlaceholderRefused(Refusal):
    """A clean verdict on a spec that descends from a skeleton and in which no action is the agent's: every
    action is still the generator's placeholder or one of its transitions (write an action, or retag a
    generated one ``@origin agent`` once it models what the property needs)."""


def require_agent_action(module: str | Path, outcome: str) -> None:
    """Refuse a clean verdict on an unwritten skeleton (``survey.coverage.is_unwritten``): a spec tagged
    ``@origin generated`` with no agent action. A violation flows (a found bug reports); a spec written by hand
    (no ``@origin generated``) is exempt, as ``require_classified`` exempts specs without the TODO marker. An
    unwritten Alloy model (``survey.coverage.is_unwritten_alloy``) is refused the same way."""
    if outcome != "clean":
        return
    from ..survey.coverage import is_unwritten, placeholder_census
    try:
        text = Path(module).read_text()
    except OSError:
        return                          # unreadable paths are the caller's error
    if Path(module).suffix == ".als":
        from ..survey.coverage import alloy_generated_count, is_unwritten_alloy
        if not is_unwritten_alloy(text):
            return
        name = Path(module).name
        count = alloy_generated_count(text)
        if count:
            raise PlaceholderRefused(
                f"cannot claim clean: {name} descends from a generator and no element in it is the agent's "
                f"({count} generated elements): add an element of yours, or retag a generated one `@origin "
                "agent` once it models what the property needs")
        raise PlaceholderRefused(
            f"cannot claim clean: {name} descends from a skeleton (its header line) and no element in it is "
            "the agent's (no `@origin` tags: it was generated before element tagging): add an element of "
            "yours, or retag a generated one `@origin agent` once it models what the property needs")
    c = placeholder_census(text)
    if not c.generated or not is_unwritten(text):
        return
    names = f" ({', '.join(c.placeholders)})" if c.placeholders else ""
    raise PlaceholderRefused(f"cannot claim clean: {Path(module).name} descends from a skeleton and no action in "
                             f"it is the agent's (placeholders: {c.count} of {c.of}{names}; any other action is a "
                             "generated transition, or one Next never takes): write an action Next takes, or retag "
                             "a generated one `@origin agent` once it models what the property needs")


def _agent_marked(comments: list[str]) -> bool:
    return any(parse_tags(c).origin == "agent" for c in comments)


def unmarked_deltas(existing: str, snapshot: str) -> list[str]:
    """Unmarked work a regen would destroy, as human fragments. A definition present
    in both whose block changed without an ``@origin agent`` marker (in-place edits
    to generated blocks are replaced), and a declaration added since the snapshot
    without one (unmarked additions are dropped by the merge). Marked elements,
    added definitions (kept by the merge), and deletions (skill-sanctioned) are
    never deltas. Empty: regen is safe."""
    deltas = []
    try:
        old_spans, new_spans = _def_spans(snapshot), _def_spans(existing)
    except Exception:  # noqa: BLE001 - unparseable text is the merge's error, not a delta
        return []
    try:
        old_decls = {(k, n) for k, n, _ in _declarations(snapshot)}
        new_decls = _declarations(existing)
    except Exception:  # noqa: BLE001 - unparseable text is the merge's error, not a delta
        old_decls, new_decls = set(), []
    for name in sorted(set(old_spans) & set(new_spans)):
        if old_spans[name][2] == new_spans[name][2]:
            continue
        comments = [ln for ln in new_spans[name][2].splitlines() if ln.lstrip().startswith("\\*")]
        if not _agent_marked(comments):
            deltas.append(f"definition {name} edited")
    for kind, name, comments in new_decls:
        if (kind, name) in old_decls or _agent_marked(comments):
            continue
        deltas.append(f"{kind} {name} added")
    return deltas


def merge(existing: str, generated: str, index: CodeIndex, old_mapping: dict | None = None,
          canonical=None, last_gen: str | None = None) -> MergeResult:
    """``generated`` merged onto ``existing`` (see the module docstring). Once the agent owns elements of the spec
    (any ``@origin agent``), a generated VARIABLE or CONSTANT the spec does not declare is not added (the agent
    deleted it, or modelled the state another way; TLC would refuse a variable Init leaves unset), nor is a
    generated variable whose ``@code`` target a variable of the agent's already models (``canonical`` maps a
    resolved symbol to the one object it names, e.g. the concurrency facts' ``canonical`` for aliases); each is
    listed in ``skipped``. A generated definition that uses a declaration left out goes with it. With
    ``last_gen`` (the bytes the previous generation produced), a generated placeholder the last generation held
    and the spec no longer defines is not re-added when the spec has agent elements — the agent deleted it —
    and is listed in ``skipped``; without the record, or when the name is new to this generation, the
    fail-safe direction is to add."""
    old = read_module(existing)
    gen = read_module(generated)
    skipped: list[str] = []
    text = generated
    # the agent's own names and the functions its definitions model: a generated element that clashes with
    # one, or a generated placeholder for a function an agent element already models, is left out
    agent_defs = {n for n, d in old.definitions.items() if d.tags.origin == "agent"}
    agent_decls = {n for _, n, c in _declarations(existing) if any(parse_tags(x).origin == "agent" for x in c)}
    modelled = {sym for n in agent_defs for sym in old.definitions[n].tags.code}
    for n in sorted((set(gen.constants) | set(gen.variables)) & (agent_defs | agent_decls)):
        text, done = _drop_declaration(text, n)
        if done:
            what = "defines" if n in agent_defs else "declares"
            skipped.append(f"{'CONSTANT' if n in gen.constants else 'VARIABLE'} {n}: the agent {what} {n}")
    dropped: set[str] = set()
    if agent_defs or agent_decls:
        def target(ref: str) -> str:
            sym = index.resolve(ref)
            name = sym.name if sym is not None else ref
            return canonical(name) if canonical is not None else name
        have = set(old.variables) | set(old.constants) | set(old.definitions)
        modelled_state = {target(r): v for v in old.variables if v in agent_decls
                          for r in (old.declaration_tags[v][1].code if v in old.declaration_tags else [])}
        for n in sorted((set(gen.constants) | set(gen.variables)) - (agent_defs | agent_decls)):
            kind = "CONSTANT" if n in gen.constants else "VARIABLE"
            refs = gen.declaration_tags[n][1].code if n in gen.declaration_tags else []
            twin = next((modelled_state[target(r)] for r in refs if target(r) in modelled_state), None)
            why = None
            if twin is not None and twin != n:
                why = f"your variable {twin} already models {', '.join(refs)}"
            elif n not in have:
                why = ("not in your spec (deleted, or modelled another way); add it if the property needs it"
                       + (f" ({', '.join(refs)})" if refs else ""))
            if why is None:
                continue
            text, done = _drop_declaration(text, n)
            if done:
                dropped.add(n)
                skipped.append(f"{kind} {n}: {why}")
        # a generated definition using a declaration left out (a state machine's transition) goes with it
        changed = True
        while changed and dropped:
            changed = False
            mod = read_module(text)
            for dn, d in mod.definitions.items():
                if dn == "vars" or d.tags.origin == "agent" or dn in agent_defs:
                    continue
                if dropped & set(re.findall(r"[A-Za-z_]\w*", d.body)):
                    text, done = _drop_definition(text, dn)
                    if done:
                        skipped.append(f"{dn}: uses {', '.join(sorted(dropped & set(re.findall(r'[A-Za-z_]\w*', d.body))))}"
                                       ", which your spec does not declare")
                        dropped.add(dn)
                        changed = True
                        break
    for n, d in gen.definitions.items():
        if n in agent_defs or not d.tags.code or d.body.strip() != "FALSE":
            continue
        if set(d.tags.code) <= modelled:
            text, done = _drop_definition(text, n)
            if done:
                skipped.append(f"{n}: a placeholder for {', '.join(d.tags.code)}, which an agent definition "
                               "already models")
    if last_gen is not None and (agent_defs or agent_decls):
        from ..survey.coverage import is_placeholder
        try:
            had = set(read_module(last_gen).definitions)
        except Exception:  # noqa: BLE001 - a corrupt record grandfathers: the fail-safe direction is to add
            had = set()
        have = set(old.variables) | set(old.constants) | set(old.definitions)
        for n, d in gen.definitions.items():
            if n in agent_defs or not is_placeholder(d.body or "", d.tags):
                continue
            if d.tags.origin == "agent":
                continue              # the generation's own agent element: never a generated placeholder
            if d.tags.code and set(d.tags.code) <= modelled:
                continue              # the modelled rule above owns it, with its sentence
            if n not in had or n in have:
                continue
            text, done = _drop_definition(text, n)
            if done:
                skipped.append(f"{n}: a placeholder your spec no longer defines (deleted); not added back")
    for n in sorted(set(gen.definitions) & agent_decls):
        text, done = _drop_definition(text, n)
        if done:
            skipped.append(f"{n}: the agent declares {n}")
    new_spans = _def_spans(text)
    old_spans = _def_spans(existing)
    kept, replaced, removed, revisit = [], [], [], []
    agent_only = []
    # what the agent's definitions use: a generated element they build on stays, even when this generation no
    # longer makes it (a variable the scoping now leaves out; ``Unknown operator`` otherwise)
    used = set().union(*(identifiers(old.definitions[n].body) for n in agent_defs)) if agent_defs else set()
    for name, d in old.definitions.items():
        if d.tags.origin is None and name not in new_spans and name not in agent_decls:
            # untagged and not the generator's (it tags all it writes): the agent's, e.g. a property written
            # right below a tagged definition with no tag of its own; dropping it would lose a property
            agent_only.append(name)
            kept.append(name)
            continue
        if d.tags.origin != "agent":
            if name not in new_spans and name in used and name not in agent_decls:
                agent_only.append(name)
                kept.append(name)
                continue
            if name not in new_spans:
                removed.append(name)
            continue
        if name in new_spans:
            text = text.replace(new_spans[name][2], old_spans[name][2], 1)
        else:
            agent_only.append(name)
        kept.append(name)
        for sym, digest in (old_mapping or {}).get(name, {}).items():
            now = index.resolve(sym)
            if now is None:
                # a symbol already gone when the mapping was recorded stays silent: it was
                # reported on the regen that first saw it go, and re-reporting it every
                # regen would bury new drift (and refuse checks forever)
                if digest is not None:
                    revisit.append(f"{name}: {sym} no longer exists")
            elif now.digest != digest:
                revisit.append(f"{name}: {sym} changed")
    # last first: the spec defined each before its uses, so by the time a definition is placed every agent
    # definition that uses it is already in the text (in order, ``Caller == 2`` went after ``PubReserve``, which
    # was not placed yet, and SANY refused the merged spec)
    for name in reversed(agent_only):
        # before the first definition that uses it (TLA+ defines before use), else at the end
        block = old_spans[name][2]
        spans = _def_spans(text)
        mod = read_module(text)
        users = [spans[n] for n, dd in mod.definitions.items() if n in spans and n != name
                 and re.search(rf"(?<![\w!]){re.escape(name)}(?!\w)", dd.body)]
        if users:
            at = min(u[0] for u in users)
            text = text[:at] + block + "\n" + text[at:]
        else:
            text = text.replace("\n====\n", "\n" + block + "\n====\n", 1)
    text = _define_before_use(text)
    replaced = sorted(n for n in new_spans if n not in kept and n in old.definitions)
    text, declared = _keep_declarations(existing, text, used)
    final = read_module(text)
    vd = final.definitions.get("vars")
    if vd is not None and vd.tags.origin != "agent" and "vars" not in agent_decls:
        # the generated vars tuple names every variable the merged spec declares, the agent's and carried ones too
        text = re.sub(r"^vars == <<.*>>$", "vars == <<" + ", ".join(sorted(final.variables)) + ">>", text, count=1,
                      flags=re.M)
    text, header = _keep_header(existing, text)
    if header:
        declared.append("header")
    text = with_census_line(text)
    return MergeResult(text, sorted(kept) + declared, replaced, sorted(removed), sorted(revisit), skipped)


def write_mapping(path: Path, index: CodeIndex, spec_text: str) -> dict:
    mod = read_module(spec_text)
    m = mapping(index, {n: d.tags.code for n, d in mod.definitions.items() if d.tags.code})
    path.write_text(json.dumps(m, indent=1, sort_keys=True))
    return m

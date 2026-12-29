"""Alloy skeleton generator: the structural shadow of a slice.

Curated-only by design: a skeleton is derived only for a slice
carrying, or candidate for, a structural curated property. The division of
labour mirrors the TLA skeleton: the engine derives the scaffolding from the
slice's class -- ``State`` fields from ``__init__`` (containers become ``set
Elem`` relations, scalars become ``Int``; locks and synchronisation objects
are omitted, they are the temporal model's business), one operation
predicate stub per public method with frame-condition templates, the
pattern's assert stub with its English-claim slot, and run/check commands.
The author writes the operation semantics and the assert body.

The pinned Alloy is old: no primed names in predicate parameters (use
``s2``), no ternary expressions, and ordered-trace scopes are EXACT -- the
State scope must equal the trace length (steps + 1) or the witness is
silently unsatisfiable and checks pass vacuously. Generated commands pick
``2 * operations + 3`` and say so; adjust to the steps actually used.
"""

import ast
import re
from dataclasses import dataclass, field

from ..alloy.names import escape as alloy_escape
from ..alloy.names import is_reserved as alloy_reserved
from ..errors import Refusal
from ..index.python import CodeIndex
from .tla import Skeleton

_CONTAINER_CALLS = {
    "set", "dict", "list", "Set", "Dict", "List", "OrderedDict", "defaultdict",
    "deque", "LifoQueue", "Queue", "SimpleQueue",
}
_MAP_CALLS = {"dict", "Dict", "OrderedDict", "defaultdict"}
MAP = "Elem -> lone Elem"                                           # a map, as a function; its sigs are the author's
_SYNC_HINTS = ("lock", "semaphore", "event", "condition", "barrier", "rlock")

PATTERNS: dict[str, tuple[str, str]] = {
    # pattern id -> (assert name, one-line description for the header)
    "relational-properties": ("RelationalShape", "relations keep their shape (acyclic, functional, injective)"),
    "hierarchy-containment": ("ProperTree", "parent-child structure is a proper tree; containment is consistent"),
    "consistency-coherence": ("NoDangling", "references resolve, nothing is orphaned, derived copies agree with their source"),
    "access-control": ("AccessShaped", "only permitted actors hold or reach the guarded state"),
    "constraint-satisfaction": ("ConstraintsHold", "the declared constraints hold in every reachable snapshot"),
}


@dataclass
class _Field:
    name: str
    alloy: str          # "set Elem" | "Elem -> lone Elem" (a map) | "Int"
    source: str         # the __init__ line, for the header comment


_ALLOY_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")

# Field names the checker's Alloy rejects as a `sig State` member come from ``alloy.names``,
# where each was probed on the installed Alloy (`sig State { <w>: Int }` + a trivial run).
# Notably `distinct`, `if`, `true`, `false`, `null`, `new`, `delete`, `protected` and `static`
# parse there and stay modellable; re-probe that list on an Alloy upgrade. Ops take only the
# ident check (`Op_set` is no keyword).


def _alloy_name_ok(name: str) -> str | None:
    """None when ``name`` is usable as an Alloy field; else the omit note."""
    if not _ALLOY_IDENT.fullmatch(name):
        return f"{name}: not an Alloy identifier, omitted"
    if alloy_reserved(name):
        return f"{name}: an Alloy keyword, omitted"
    return None


def _call_name(node: ast.expr) -> str:
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
    return ""


def _classify(value: ast.expr) -> str | None:
    """'relation' | 'map' | 'int' | 'sync' | None (not derivable)."""
    if isinstance(value, ast.IfExp):
        return _classify(value.body) or _classify(value.orelse)
    if isinstance(value, ast.Dict):
        return "map"                                   # a dict is a function from keys to values
    if isinstance(value, (ast.Set, ast.List)):
        return "relation"
    if isinstance(value, ast.Call):
        name = _call_name(value)
        if name in _MAP_CALLS:
            return "map"
        if name in _CONTAINER_CALLS:
            return "relation"
        if name in ("int", "len"):
            return "int"
        if any(h in name.lower() for h in _SYNC_HINTS):
            return "sync"
        return None
    if isinstance(value, ast.Constant):
        if isinstance(value.value, (bool, int)):
            return "int"  # booleans ride as 0/1: the flag is structural state too
        return None
    if isinstance(value, ast.UnaryOp) and isinstance(value.operand, ast.Constant):
        return "int"
    return None


_ATTRS_DECS = {"attrs.define", "attr.s", "attr.attrs", "attr.attributes", "dataclasses.dataclass",
               "define", "s", "attrs", "attributes", "dataclass", "dataclasses"}
_ATTRS_MODS = {"attrs", "attr", "dataclasses", "dataclass"}


def _is_attrs_class(tree: ast.Module, cls: ast.ClassDef) -> bool:
    """An attrs/dataclass declaration: a known decorator plus the import (a local ``define``
    decorator without the import is not attrs)."""
    if not any(_dotted(d) in _ATTRS_DECS for d in cls.decorator_list):
        return False
    return any((isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in _ATTRS_MODS)
               or (isinstance(n, ast.Import) and any(a.name.split(".")[0] in _ATTRS_MODS for a in n.names))
               for n in ast.walk(tree))


def _dotted(node: ast.expr) -> str:
    while isinstance(node, ast.Call):
        node = node.func                           # @attrs.define(...) et al
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


_REL_ANNS = {"list", "set", "frozenset", "sequence", "mutablesequence", "collection"}
_MAP_ANNS = {"dict", "mapping", "mutablemapping", "defaultdict", "ordereddict", "counter"}
_INT_ANNS = {"int", "bool"}


def _classify_ann(ann: ast.expr) -> str | None:
    """'relation' | 'map' | 'int' | None for a field annotation."""
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            return _classify_ann(ast.parse(ann.value, mode="eval").body)
        except SyntaxError:
            return None                        # a forward reference: not classified, not guessed
    if isinstance(ann, ast.Subscript):
        base = _dotted(ann.value).rsplit(".", 1)[-1].lower()
        if base == "optional":
            return _classify_ann(ann.slice) if isinstance(ann.slice, ast.expr) else None
        if base in ("classvar", "initvar"):
            return None                        # not instance state
        if base in ("final", "annotated"):
            inner = ann.slice.elts[0] if isinstance(ann.slice, ast.Tuple) else ann.slice
            return _classify_ann(inner) if isinstance(inner, ast.expr) else None
        if base in _REL_ANNS:
            return "relation"
        if base in _MAP_ANNS:
            return "map"
        return None
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        return _classify_ann(ann.left) or _classify_ann(ann.right)     # X | None
    name = _dotted(ann).rsplit(".", 1)[-1].lower()
    if name in _REL_ANNS:
        return "relation"
    if name in _MAP_ANNS:
        return "map"
    if name in _INT_ANNS:
        return "int"
    return None


def _fields_and_ops(tree: ast.Module, class_name: str) -> tuple[list[_Field], list[str], list[str]] | None:
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name), None)
    if cls is None:  # nested class: search all
        cls = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == class_name), None)
    if cls is None:
        return None
    fields: list[_Field] = []
    seen: set[str] = set()
    notes: list[str] = []
    init = next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
    if init is not None:
        for stmt in ast.walk(init):
            if isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                targets = [stmt.target]
                value = stmt.value
                stmt = ast.Assign(targets=targets, value=value, lineno=stmt.lineno)  # unify below
            if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
                continue
            t = stmt.targets[0]
            if not (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                    and t.value.id == "self") or t.attr in seen:
                continue
            kind = _classify(stmt.value)
            if kind in ("relation", "map"):
                fields.append(_Field(t.attr, MAP if kind == "map" else "set Elem", f"line {stmt.lineno}"))
                seen.add(t.attr)
            elif kind == "int":
                fields.append(_Field(t.attr, "Int", f"line {stmt.lineno}"))
                seen.add(t.attr)
            elif kind == "sync":
                notes.append(f"{t.attr}: synchronisation object, omitted (temporal model's business)")
                seen.add(t.attr)
    if not fields and _is_attrs_class(tree, cls):
        # attrs/dataclass annotations when __init__ assigns nothing (assigns win on clashes,
        # so a mixed class reads its assigns only; ClassVar/InitVar and unparseable annotations skip)
        for stmt in cls.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) \
                    and not stmt.target.id.startswith("__"):
                kind = _classify_ann(stmt.annotation)
                if kind in ("relation", "map"):
                    fields.append(_Field(stmt.target.id, MAP if kind == "map" else "set Elem",
                                         f"line {stmt.lineno}"))
                elif kind == "int":
                    fields.append(_Field(stmt.target.id, "Int", f"line {stmt.lineno}"))
    ops = list(dict.fromkeys(n.name for n in cls.body
                             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                             and not n.name.startswith("_")))
    return fields, ops, notes


_JAVA_RELATIONS = {
    "Collection", "List", "ArrayList", "LinkedList", "Set", "HashSet", "TreeSet", "LinkedHashSet", "SortedSet",
    "NavigableSet", "EnumSet", "Map", "HashMap", "TreeMap", "LinkedHashMap", "SortedMap", "NavigableMap", "EnumMap",
    "IdentityHashMap", "WeakHashMap", "ConcurrentMap", "ConcurrentHashMap", "ConcurrentSkipListMap",
    "ConcurrentSkipListSet", "Queue", "Deque", "ArrayDeque", "PriorityQueue", "ConcurrentLinkedQueue",
    "ConcurrentLinkedDeque", "CopyOnWriteArrayList", "CopyOnWriteArraySet", "BlockingQueue", "BlockingDeque",
    "LinkedBlockingQueue", "LinkedBlockingDeque", "ArrayBlockingQueue", "PriorityBlockingQueue", "DelayQueue",
    "SynchronousQueue", "LinkedTransferQueue", "TransferQueue"}
_JAVA_MAPS = {"Map", "HashMap", "TreeMap", "LinkedHashMap", "SortedMap", "NavigableMap", "EnumMap", "IdentityHashMap",
              "WeakHashMap", "ConcurrentMap", "ConcurrentHashMap", "ConcurrentSkipListMap"}
_JAVA_INTS = {"int", "long", "short", "byte", "Integer", "Long", "Short", "Byte", "AtomicInteger", "AtomicLong",
              "LongAdder"}
_JAVA_SYNC = {"Lock", "ReentrantLock", "ReadWriteLock", "ReentrantReadWriteLock", "StampedLock", "Semaphore",
              "CountDownLatch", "CyclicBarrier", "Phaser", "Condition"}


def _java_simple(t: str) -> str:
    """A Java type's simple name, type arguments dropped (``java.util.Set<String>`` -> ``Set``)."""
    return t.split("<", 1)[0].strip().rsplit(".", 1)[-1]


def _java_array_init(init: str) -> bool:
    """An array field by its initialiser (``new int[4]``, ``{1, 2}``): the extractor's type is the element type."""
    return bool(re.match(r"new\s+[\w.$<>]+\s*\[", init)) or init.lstrip().startswith("{")


def _java_fields_and_ops(raw: dict, class_name: str) -> tuple[list[_Field], list[str], list[str]] | None:
    """A Java class's state and operations, from the extractor's raw rows (the module docstring's division)."""
    cls = next((c for c in raw.get("classes", []) if c["name"] == class_name), None)
    if cls is None:
        return None
    fields, notes = [], []
    for f in sorted(cls.get("fields", []), key=lambda f: f["line"]):       # source order, as __init__'s
        t, name = f.get("type") or "", f["name"]
        simple = _java_simple(t)
        if f.get("static"):
            notes.append(f"{name}: static field, omitted (class-wide, not a State field)")
        elif simple in _JAVA_MAPS:
            fields.append(_Field(name, MAP, f"line {f['line']}"))           # a map, as a function
        elif t.endswith("[]") or simple in _JAVA_RELATIONS or _java_array_init(f.get("init") or ""):
            fields.append(_Field(name, "set Elem", f"line {f['line']}"))
        elif simple in _JAVA_INTS:
            fields.append(_Field(name, "Int", f"line {f['line']}"))
        elif simple in _JAVA_SYNC or (simple == "Object" and "lock" in name.lower()):
            notes.append(f"{name}: synchronisation object, omitted (temporal model's business)")
        else:
            notes.append(f"{name}: {t or 'untyped'}, not a container or an integer: omitted")
    own = [fn for fn in raw.get("functions", []) if fn["q"].rsplit(".", 1)[0] == class_name]
    ops = list(dict.fromkeys(fn["q"].rsplit(".", 1)[-1] for fn in sorted(own, key=lambda fn: fn["start"])
                             if fn.get("kind") == "method" and fn.get("public") and not fn.get("static")
                             and "$" not in fn["q"] and not fn["q"].endswith(".<init>")))
    return fields, ops, notes


_NODE_MAPS = ("Map<", "Record<", "WeakMap<", "{ [")
_NODE_SLICES = ("Set<", "Array<", "ReadonlyArray<", "WeakSet<")
_NODE_INTS = {"number", "bigint"}
_NODE_SYNC = {"Worker", "MessagePort", "MessageChannel", "SharedArrayBuffer", "Atomics", "Mutex", "Semaphore",
              "Lock", "Condition"}


def _node_simple(t: str) -> str:
    """A TS type's simple name, type arguments and nullability dropped (``Sink | null`` -> ``Sink``)."""
    return t.split("<", 1)[0].split("|", 1)[0].strip().rsplit(".", 1)[-1]


def _node_fields_and_ops(raw: dict, class_name: str) -> tuple[list[_Field], list[str], list[str]] | None:
    """A TS/JS class's state and operations, from the extractor's raw rows (the Java division). Typed
    fields classify by annotation (``number`` reads as Int: counters, not floats); untyped (JS) fields
    with item-via accesses read as containers, other untyped fields are omitted with a note."""
    cls = next((c for c in raw.get("classes", []) if c["name"] == class_name), None)
    if cls is None:
        return None
    itemed = set()
    for fn in raw.get("functions", []):
        for a in fn.get("accesses", []):
            if a.get("via") == "item" and a.get("state", "").rsplit(".", 1)[0] == class_name:
                itemed.add(a["state"].rsplit(".", 1)[-1])
    fields, notes = [], []
    for f in sorted(cls.get("fields", []), key=lambda f: f["line"]):       # source order, as __init__'s
        t, name = (f.get("type") or "").strip(), f["name"]
        simple = _node_simple(t)
        if f.get("static"):
            notes.append(f"{name}: static field, omitted (class-wide, not a State field)")
        elif t.startswith(_NODE_MAPS) or (t.startswith("{") and ":" in t):
            fields.append(_Field(name, MAP, f"line {f['line']}"))
        elif t.endswith("[]") or t.startswith(_NODE_SLICES):
            fields.append(_Field(name, "set Elem", f"line {f['line']}"))
        elif simple in _NODE_INTS:
            fields.append(_Field(name, "Int", f"line {f['line']}"))
        elif simple in _NODE_SYNC or (simple == "Object" and "lock" in name.lower()):
            notes.append(f"{name}: synchronisation object, omitted (temporal model's business)")
        elif not t and name in itemed:
            fields.append(_Field(name, "set Elem", f"line {f['line']} (item accesses)"))
        else:
            notes.append(f"{name}: {t or 'untyped'}, not a container or an integer: omitted")
    own = [fn for fn in raw.get("functions", []) if fn["q"].rsplit(".", 1)[0] == class_name]
    ops = list(dict.fromkeys(fn["q"].rsplit(".", 1)[-1] for fn in sorted(own, key=lambda fn: fn["start"])
                             if fn.get("kind") == "method" and fn.get("public") and not fn.get("static")
                             and "$" not in fn["q"]))
    return fields, ops, notes


def _go_fields_and_ops(raw: dict, struct_name: str) -> tuple[list[_Field], list[str], list[str]] | None:
    """A Go struct's state and operations, from the extractor's raw rows (the Java division)."""
    from ..index.go_types import is_chan, is_int, is_map, is_slice, is_sync
    cls = next((c for c in raw.get("classes", []) if c["name"] == struct_name), None)
    if cls is None:
        return None
    fields, notes = [], []
    for f in sorted(cls.get("fields", []), key=lambda f: f["line"]):       # source order, as __init__'s
        t, name = (f.get("type") or "").strip(), f["name"]
        if is_map(t):
            fields.append(_Field(name, MAP, f"line {f['line']}"))           # a map, as a function
        elif is_slice(t):
            fields.append(_Field(name, "set Elem", f"line {f['line']}"))
        elif is_int(t):
            fields.append(_Field(name, "Int", f"line {f['line']}"))
        elif is_sync(t):
            notes.append(f"{name}: synchronisation object, omitted (temporal model's business)")
        elif is_chan(t):
            notes.append(f"{name}: channel, omitted (the TLA+ side models channels)")
        else:
            notes.append(f"{name}: {t or 'untyped'}, not a container or an integer: omitted")
    own = [fn for fn in raw.get("functions", []) if fn["q"].rsplit(".", 1)[0] == struct_name]
    ops = list(dict.fromkeys(fn["q"].rsplit(".", 1)[-1] for fn in sorted(own, key=lambda fn: fn["start"])
                             if fn.get("kind") == "method" and fn.get("public") and not fn.get("static")
                             and "$" not in fn["q"]))
    return fields, ops, notes


def _lean_fields_and_ops(raw: dict, struct_name: str) -> tuple[list[_Field], list[str], list[str]] | None:
    """A Lean structure's state and operations, from the extractor's raw rows (the Java division).
    Field types are s-expressions (``index.lean_types``); namespaced functions (``S.f``) are the
    operations, projections included (they read as getters: TODO stubs)."""
    from ..index.lean_types import head, is_int, is_map, is_rel, is_sync
    cls = next((c for c in raw.get("classes", []) if c["name"] == struct_name), None)
    if cls is None:
        return None
    fields, notes = [], []
    for f in sorted(cls.get("fields", []), key=lambda f: f["line"]):       # declaration order
        t, name = (f.get("type") or "").strip(), f["name"]
        show = head(t) or (t[:47] + "..." if len(t) > 50 else t) or "untyped"
        if is_map(t):
            fields.append(_Field(name, MAP, f"line {f['line']}"))           # a map, as a function
        elif is_rel(t):
            fields.append(_Field(name, "set Elem", f"line {f['line']}"))
        elif is_int(t):
            fields.append(_Field(name, "Int", f"line {f['line']}"))
        elif is_sync(t):
            notes.append(f"{name}: shared-state handle, omitted (temporal model's business)")
        else:
            notes.append(f"{name}: {show}, not a container or an integer: omitted")
    own = [fn for fn in raw.get("functions", []) if fn["q"].rsplit(".", 1)[0] == struct_name]
    # operations are written down: generated helpers (casesOn/recOn/noConfusion/sizeOf,
    # all unpositioned) are not operations
    ops = list(dict.fromkeys(fn["q"].rsplit(".", 1)[-1] for fn in sorted(own, key=lambda fn: fn["start"])
                             if fn.get("kind") == "method" and fn.get("public") and not fn.get("static")
                             and fn.get("file") and "$" not in fn["q"]))
    return fields, ops, notes


def generate(index: CodeIndex, class_ref: str, *, pattern: str,
             module: str | None = None, raw: dict | None = None) -> Skeleton:
    """The Alloy skeleton for ``class_ref`` (a qualified class name) under
    structural meta-pattern ``pattern``. Raises Refusal when nothing can be
    derived -- the class does not resolve, the pattern is unknown, or the
    class holds no container/scalar state in ``__init__``. A Java class takes its state from its typed
    instance fields and its operations from its public instance methods (``_java_fields_and_ops``); ``raw`` is the
    extractor's document, extracted from ``index.root`` when not given."""
    if pattern not in PATTERNS:
        raise Refusal(f"unknown structural pattern {pattern!r}; known: {', '.join(sorted(PATTERNS))}. "
                      "A pattern with no Alloy template gets no skeleton (curated-only).")
    sym = index.resolve(class_ref)
    if sym is None or sym.kind != "class":
        raise Refusal(f"{class_ref!r} does not resolve to a class in the code index; "
                      "name the slice's class (package.module.Class).")
    class_name = sym.name.rsplit(".", 1)[-1]
    lang = getattr(index, "language", "python")
    if lang == "java":       # the extractor's class rows, not a Python AST
        if raw is None:
            from ..index.java import extract
            raw = extract(index.root)
        derived = _java_fields_and_ops(raw, sym.name)
    elif lang == "go":       # the Go extractor's struct rows
        if raw is None:
            from ..index.go import extract
            raw = extract(index.root)
        derived = _go_fields_and_ops(raw, sym.name)
    elif lang == "node":     # the Node extractor's class rows (typed fields, item-via inference)
        if raw is None:
            from ..index.node import extract
            raw = extract(index.root)
        derived = _node_fields_and_ops(raw, sym.name)
    elif lang == "lean":     # the Lean extractor's structure rows (s-expression field types)
        if raw is None:
            from ..index.lean import extract
            raw = extract(index.root)
        derived = _lean_fields_and_ops(raw, sym.name)
    else:
        pytree = index.source_ast(sym.file)
        derived = _fields_and_ops(pytree, class_name)
    if derived is None:
        raise Refusal(f"class {class_name} not found in {sym.file} (skeleton generator defect; report it)")
    fields, ops, notes = derived
    # Unmodellable names never reach Alloy text (a `#x` field or `#m` op is not
    # an identifier; `set` et al are reserved): omit with a note, all languages.
    kept = []
    for f in fields:
        why = _alloy_name_ok(f.name)
        if why is None:
            kept.append(f)
        else:
            notes.append(why)
    fields = kept
    kept_ops = []
    for m in ops:
        if _ALLOY_IDENT.fullmatch(m):
            kept_ops.append(m)
        else:
            notes.append(f"{m}: not an Alloy identifier, omitted")
    ops = kept_ops

    def arguments_ok(m, ex) -> bool:
        """A predicate argument is Alloy's to read: its own word (`no`, `some`) or a name outside the
        grammar is omitted with a note, and the method keeps its hand-written stub, because renaming it in
        the extracted body would change what the formula says."""
        bad = [n for n, _ in ex.params if not _ALLOY_IDENT.fullmatch(n) or alloy_reserved(n)]
        if bad:
            why = ", ".join(f"{n} is " + ("not an Alloy identifier" if not _ALLOY_IDENT.fullmatch(n)
                                          else "an Alloy keyword") for n in bad)
            notes.append(f"{m}: argument {why}, extraction omitted")
        return not bad
    # mechanical bodies for decidable methods (Python by ast,
    # Java/Go/Node by tree-sitter, Node's grammar by file suffix; Lean has no
    # mechanical extraction in v0: elaborated-term translation is the follow-up).
    # Unavailable grammars or undecidable shapes stay stubs; a verify mismatch
    # demotes to a stub, never a wrong op.
    extracted: dict[str, object] = {}
    guards: dict[str, object] = {}
    if lang == "python":
        from .extract import extract_class, verify
        ftypes = {f.name: f.alloy for f in fields}
        for m, ex in extract_class(pytree, class_name, ftypes).items():
            if ex is None or m not in ops:
                continue                  # privates/dunders are not ops; helpers stay stubs
            why = verify(pytree, class_name, m, ex)
            if why is not None:
                notes.append(f"{m}: extraction unverified ({why}), hand-TODO kept")
                continue
            if not arguments_ok(m, ex):
                continue
            notes += [f"{m}: {d}" for d in ex.dropped]     # what the extracted op leaves out, each named
            (guards if ex.kind == "guard" else extracted)[m] = ex
    elif lang in ("java", "go", "node"):
        from .extract_ts import available, extract_class_ts, grammar_for_suffix, verify_ts
        glang = grammar_for_suffix(sym.file) if lang == "node" else lang
        if glang is not None and available(glang):
            try:
                src = index.source_text(sym.file).encode("utf-8", "replace")
            except OSError:
                src = b""
            if src:
                ftypes = {f.name: f.alloy for f in fields}
                short = class_name.rsplit(".", 1)[-1]
                for m, ex in extract_class_ts(src, glang, short, ftypes, ops).items():
                    if ex is None:
                        continue
                    why = verify_ts(src, glang, short, m, ex)
                    if why is not None:
                        notes.append(f"{m}: extraction unverified ({why}), hand-TODO kept")
                        continue
                    if not arguments_ok(m, ex):
                        continue
                    (guards if ex.kind == "guard" else extracted)[m] = ex
    if not fields:
        where = {"java": "declared", "go": "declared", "lean": "declared"}.get(lang, "assigned in __init__")
        detail = f" Omitted: {'; '.join(notes)}." if notes else ""
        raise Refusal(f"{class_ref} holds no container or scalar state {where}; "
                      "a structural skeleton has nothing to relate. If the state lives "
                      "elsewhere (class attributes, lazy creation), model it by hand." + detail)
    name = module or re.sub(r"\W", "", class_name) + "Struct"
    if not re.fullmatch(r"[A-Za-z_]\w*", name):
        raise Refusal(f"module {name!r} is not an Alloy module name")
    assert_name, pattern_desc = PATTERNS[pattern]
    scope = max(5, min(13, 2 * len(ops) + 3))
    rel_fields = [f.name for f in fields if f.alloy != "Int"]
    int_fields = [f.name for f in fields if f.alloy == "Int"]

    out: list[str] = []
    out.append(f"module {name}")
    out.append(f"-- Structural skeleton for {sym.name} (pattern: {pattern} -- {pattern_desc}).")
    out.append("-- Generated by deixon_engine.skeleton.alloy. Complete the TODOs:")
    out.append("-- operation semantics in each Op_ predicate, and the assert body. The")
    out.append("-- claim comment above the assert is REQUIRED (jit review refuses an")
    out.append("-- accept without it). Scopes are exact: State scope must equal the")
    out.append(f"-- trace length (steps + 1); generated as {scope}, adjust to the steps used.")
    if any(f.alloy == MAP for f in fields):
        out.append("-- A map is Elem -> lone Elem: name its key and value sigs, and make it Elem -> set Elem when its")
        out.append("-- values are collections (the facts do not give the types).")
    for n in notes:
        out.append(f"-- omitted: {n}")
    out.append("")
    out.append("open util/ordering[State]")
    out.append("")
    out.append("sig Thread {}")
    out.append("sig Elem {}")
    out.append("")
    out.append("sig State {")
    body = ",\n".join(f"  {f.name}: {f.alloy}" for f in fields)
    out.append(body)
    out.append("}")
    out.append("")
    out.append("pred init[s: State] {")
    for f in fields:
        out.append(f"  {'s.' + f.name + ' = 0' if f.alloy == 'Int' else 'no s.' + f.name}")
    out.append("}")
    out.append("")
    for op in ops:
        ex = extracted.get(op)
        if ex is None:
            out.append(f"-- TODO semantics: {class_name}.{op} (frame: name every field this op does NOT change)")
            out.append(f"pred Op_{op}[s, s2: State, t: Thread] {{")
            out.append("  -- TODO: preconditions and effects on the fields above")
            frame = " and ".join(f"s2.{f.name} = s.{f.name}" for f in fields) or "s2 = s"
            out.append(f"  {frame}")
        else:
            par = "".join(f", {n}: {t}" for n, t in ex.params)
            out.append(f"-- extracted from {class_name}.{op}: check it before trusting it")
            out.append(f"pred Op_{op}[s, s2: State, t: Thread{par}] {{")
            rest = [f for f in fields if f.name not in ex.touched]
            out.append("  " + " and ".join(ex.lines + [f"s2.{f.name} = s.{f.name}" for f in rest]))
        out.append("}")
        out.append("")
    taken = {f"Op_{op}" for op in ops} | {assert_name, "init", "step", "Witness", "State", "Thread", "Elem"}
    for g in [o for o in ops if o in guards]:
        ex = guards[g]
        par = "".join(f", {n}: {t}" for n, t in ex.params)
        name = alloy_escape(g, taken)          # a guard called `run` is `run_`, and `run_` beside it is `run__`
        taken.add(name)
        out.append(f"-- extracted pure predicate {class_name}.{g}: for asserts and guards")
        out.append(f"pred {name}[s: State{par}] {{")
        out.append(f"  {ex.lines[0]}")
        out.append("}")
        out.append("")
    out.append("pred step[s, s2: State] {")
    if ops:
        alts = []
        for op in ops:
            ex = extracted.get(op)
            if ex is None or not ex.params:
                alts.append(f"Op_{op}[s, s2, t]")
            else:
                ps = ", ".join(f"{n}: {t}" for n, t in ex.params)
                alts.append(f"(some {ps} | Op_{op}[s, s2, t, {', '.join(n for n, _ in ex.params)}])")
        out.append("  some t: Thread | " + " or ".join(alts))
    else:
        out.append("  s2 != s  -- TODO: no public methods derived; write the operations")
    out.append("}")
    out.append("")
    if ops:                                     # the trace cites the operations it steps through (the lint's rule)
        out.append(f"-- @code {' '.join(sym.name + '.' + op for op in ops)}")
        out.append(f"-- the state changes only through {class_name}'s operations, from init")
    out.append("fact Trace {")
    out.append("  init[first]")
    out.append("  all s: State - last | step[s, s.next]")
    out.append("}")
    out.append("")
    scope_spec = f"{scope} State, 2 Thread, 3 Elem" + (", 4 Int" if int_fields else "")
    out.append(f"run Witness {{ some s: State | s != first }} for {scope_spec}")
    out.append("")
    out.append("-- TODO claim: <one English sentence stating what must hold, in the reader's terms>")
    out.append(f"assert {assert_name} {{")
    out.append("  all s: State | s = s  -- TODO: the structural claim over the fields above")
    out.append("}")
    out.append(f"check {assert_name} for {scope_spec}")
    out.append("")
    return Skeleton(name=name, text="\n".join(out),
                    elements={"fields": [f.name for f in fields], "operations": ops,
                              "extracted": sorted(extracted), "guards": sorted(guards)},
                    skipped=notes)

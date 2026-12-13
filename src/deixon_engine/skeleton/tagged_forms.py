"""Tag forms for state that authors add to a spec by hand and could not otherwise tag.

A spec variable with no ``@code`` tag cannot be confirmed against the code. Such hand-added variables have
five shapes. Each now has a
citable ``@code`` form, which keeps the existing grammar: a dotted name, one token, with no spaces.

| shape | form | written by |
|---|---|---|
| iterator or snapshot over a collection | ``@code <collection>:iter`` | a ``for``, a comprehension, or ``list/tuple/sorted/...(...)`` over it |
| the ``+=`` temporary | ``@code <state>:tmp`` | ``X += ...`` or ``X = f(X)`` (the load half; also at the next step's anchor) |
| a parameter's or local's attribute, a patched module attribute | ``@code <function>.<name>.<attr>`` | a store, ``del``, ``setattr``/``delattr``, a mutating call, ``with`` on it, a sync call |
| a lock or Condition held in a local or parameter | ``@code <function>.<local>`` (as before) | ``with``, ``acquire``/``release``, ``wait``/``notify`` on it |
| Future / thread / process / timer lifecycle, a stdlib object's internals | ``@code <library.Class.method> ...`` | a call of one of the methods (as ``@external`` matches calls) |
| a length snapshot (``n = len(x)``, ``range(len(x), n)``) | ``@code <collection>:len`` | a ``len(...)`` of it |
| a thread or process ending with no call (its target returns, raises, or the process is killed) | ``@code <library.Class>:ended`` (``threading.Thread``, ``threading.Timer``, ``multiprocessing.Process`` or a project subclass of one) | the target's code running to its exit, or a read of ``is_alive()`` / ``exitcode`` on such an object |

``<collection>`` and ``<state>`` are any ``@code`` reference that resolves: ``mod.Class.attr``, ``mod.name``,
``mod.Class.method.local``, or a ``<function>.<name>.<attr>`` path.

This module holds:
- the grammar (``split_view``, ``function_prefix``, ``ended_kind``);
- the index-only check the lint uses (``resolves``), and ``names_code``: the one rule by which the lint
  (``compose/check.py``) and the coverage map (``survey/coverage.py``) decide that a ``@code`` reference names
  something in the code (otherwise coverage, using the plain index, would list forms the lint accepts as stale);
- ``form_function``: the project function a form names, for the coverage map's modelled functions;
- the skeleton's emission of pre-tagged variables (``tagged_variables``).

Confirm (``confirm.py``, "tagged forms") matches the forms against the code with the concurrency facts' types.
"""

from __future__ import annotations

import ast

VIEWS = ("iter", "tmp", "len", "ended")

# library classes whose objects end with no call (``<class>:ended``): the kind of execution context their
# target runs as in the concurrency facts
ENDED = {
    "threading.Thread": "thread",
    "threading.Timer": "timer",
    "multiprocessing.Process": "process",
    "multiprocessing.context.Process": "process",
    "multiprocessing.process.BaseProcess": "process",
}

# calls that iterate their first argument (a snapshot, or a reduction run in one go)
ITER_CALLS = frozenset({"list", "tuple", "sorted", "set", "frozenset", "dict", "enumerate", "reversed", "iter",
                        "sum", "any", "all", "min", "max"})
# methods whose result is a view or copy of the receiver, iterated in its place
VIEW_METHODS = frozenset({"items", "keys", "values", "copy"})

# library classes whose life the skeleton offers a variable for: the methods that change it
LIFECYCLE = {
    "threading.Thread": ("start",),
    "threading.Timer": ("start", "cancel"),
    "multiprocessing.Process": ("start", "terminate", "kill"),
    "concurrent.futures.Future": ("set_result", "set_exception", "cancel", "set_running_or_notify_cancel"),
    "asyncio.Future": ("set_result", "set_exception", "cancel"),
}


def split_view(ref: str) -> tuple[str, str | None]:
    """``("mod.C.attr", "iter")`` for ``mod.C.attr:iter``; ``(ref, None)`` for any other reference."""
    base, sep, view = ref.rpartition(":")
    if sep and base and view in VIEWS:
        return base, view
    return ref, None


def function_prefix(index, dotted: str) -> tuple[str, tuple[str, ...]] | None:
    """``(function, (name, attr, ...))`` when ``dotted`` is a project function's qualified name followed by at least
    one more name: the longest such function. None otherwise."""
    parts = dotted.split(".")
    for i in range(len(parts) - 1, 0, -1):
        s = index.symbols.get(".".join(parts[:i]))
        if s is not None and s.kind in ("function", "method"):
            return ".".join(parts[:i]), tuple(parts[i:])
    return None


def function_node(index, q: str):
    """The ``def`` node of project function ``q``, or None."""
    s = index.symbols.get(q)
    if s is None or s.kind not in ("function", "method"):
        return None
    try:
        tree = index.source_ast(s.file)
    except (OSError, SyntaxError, ValueError):
        return None
    name = q.rsplit(".", 1)[-1]
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name and (
                n.lineno == s.start or any(d.lineno == s.start for d in n.decorator_list)):
            return n
    return None


def text(e) -> str:
    try:
        return ast.unparse(e)
    except Exception:  # noqa: BLE001
        return "?"


def own_nodes(node):
    """The nodes of a function's own body: nested functions, classes and lambdas excluded."""
    stack = list(node.body)
    while stack:
        n = stack.pop()
        yield n
        for c in ast.iter_child_nodes(n):
            if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                stack.append(c)


def iterations(node):
    """``(iterated expression, first line, last line)`` of each iteration in a function's own body: a ``for``
    header, each generator of a comprehension (its whole expression: the comprehension's loop runs throughout),
    and a call of ``list``/``tuple``/``sorted``/... with an argument."""
    for n in own_nodes(node):
        if isinstance(n, (ast.For, ast.AsyncFor)):
            yield n.iter, n.lineno, n.iter.end_lineno or n.lineno
        elif isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for g in n.generators:
                yield g.iter, n.lineno, n.end_lineno or n.lineno
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ITER_CALLS and n.args \
                and not isinstance(n.args[0], ast.Starred):
            yield n.args[0], n.lineno, n.end_lineno or n.lineno


def peel(e):
    """The collection an iterated expression iterates: through ``list(x)``, ``sorted(x)``, ``x.items()``,
    ``x.copy()``, ... (one expression; locals are followed by the caller, which knows the bindings)."""
    while True:
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id in ITER_CALLS and e.args \
                and not isinstance(e.args[0], ast.Starred):
            e = e.args[0]
        elif isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and e.func.attr in VIEW_METHODS \
                and not e.args and not e.keywords:
            e = e.func.value
        else:
            return e


def read_modify_writes(node):
    """``(target, first line, last line, statement)`` of each read-modify-write in a function's own body:
    ``X += ...`` (also on ``X[k]``: then both ``X[k]`` and ``X``) and ``X = f(..., X, ...)`` with one target."""
    for n in own_nodes(node):
        if isinstance(n, ast.AugAssign):
            t = n.target
            yield t, n.lineno, n.end_lineno or n.lineno, n
            if isinstance(t, ast.Subscript):
                yield t.value, n.lineno, n.end_lineno or n.lineno, n
        elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], (ast.Name, ast.Attribute)):
            t = text(n.targets[0])
            if any(isinstance(x, (ast.Name, ast.Attribute)) and text(x) == t for x in ast.walk(n.value)):
                yield n.targets[0], n.lineno, n.end_lineno or n.lineno, n


def mentions(node, path: tuple[str, ...]) -> bool:
    """Does a function (with the functions nested in it) mention the expression ``path`` (``queue._put``), also as
    ``setattr``/``delattr``/``getattr``/``hasattr(queue, "_put", ...)``?"""
    want = ".".join(path)
    for n in ast.walk(node):
        if isinstance(n, (ast.Attribute, ast.Name)) and text(n) == want:
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and len(path) >= 2 and len(n.args) >= 2 \
                and n.func.id in ("setattr", "delattr", "getattr", "hasattr") and text(n.args[0]) == ".".join(path[:-1]) \
                and isinstance(n.args[1], ast.Constant) and n.args[1].value == path[-1]:
            return True
    return False


def _stdlib_attr(dotted: str):
    from ..confirm import _stdlib            # one implementation of "a standard-library name"
    return _stdlib(dotted)


def library_method(index, ref: str) -> bool:
    """Is ``ref`` a library class's method (``threading.Timer.cancel``): not under a project package, at least
    ``module.Class.method``, and, for the standard library, a callable that exists?"""
    parts = ref.split(".")
    if len(parts) < 3 or not all(p.isidentifier() for p in parts):
        return False
    tops = {s.split(".")[0] for s in index.symbols} | {m.split(".")[0] for m in index.modules}
    if parts[0] in tops:
        return False
    import sys
    if parts[0] in getattr(sys, "stdlib_module_names", ()):
        obj = _stdlib_attr(ref)
        cls = _stdlib_attr(".".join(parts[:-1]))
        return obj is not None and callable(obj) and isinstance(cls, type)
    return True


def ended_kind(index, base: str, depth: int = 0) -> tuple[str, str] | None:
    """``(library class, kind)`` when ``base`` is a class whose objects end with no call (``ENDED``), or a project
    class deriving from one (read from its ``class`` statement and its module's imports); None otherwise."""
    if base in ENDED:
        return base, ENDED[base]
    if depth > 5:
        return None
    sym = index.resolve(base)
    if sym is None or sym.kind != "class":
        return None
    try:
        tree = index.source_ast(sym.file)
    except (OSError, SyntaxError, ValueError):
        return None
    imports = _imports(tree)
    name = sym.name.rsplit(".", 1)[-1]
    mod = sym.name.rsplit(".", 1)[0]
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.name == name and n.lineno == sym.start:
            for b in n.bases:
                d = _dotted(b, imports)
                if d is None:
                    continue
                for cand in (d, f"{mod}.{d}"):
                    got = ended_kind(index, cand, depth + 1)
                    if got is not None:
                        return got
    return None


MONITOR = "monitor:"          # a Java monitor, as the facts name its lock
MUTEX = "mutex:"              # a Go mutex, as the facts name its lock: by its holder


def resolves(index, ref: str) -> bool:
    """Does a tagged form name something in the code (the lint's question; the index only, no facts)?
    - ``X:iter``/``X:tmp``/``X:len``: ``X`` resolves (``index.resolve``) or is an attribute path;
    - ``X:ended``: ``X`` is ``threading.Thread``/``threading.Timer``/``multiprocessing.Process`` or a project
      subclass of one (``ended_kind``);
    - ``<function>.<name>.<attr>...``: the function mentions ``name.attr...``;
    - ``<library.Class.method>``: ``library_method``;
    - ``monitor:<Class>`` (``synchronized`` instance methods and ``synchronized (this)``), ``monitor:<Class>.class``
      (static ones) or ``monitor:<field>`` (``synchronized (lockField)``): the Java facts' lock id for a monitor, when
      the class or field resolves;
    - ``mutex:<holder>`` in a Go tree: the facts' lock id for a mutex, named by the struct field or package variable
      that holds it (``Ledger.guard``, ``gate``), when that holder resolves to an attribute or a global."""
    if ref.startswith(MONITOR):
        x = ref[len(MONITOR):]
        sym = index.resolve(x[:-len(".class")] if x.endswith(".class") else x)
        return sym is not None and sym.kind in ("class", "attribute")
    if ref.startswith(MUTEX):
        if getattr(index, "language", "python") != "go":
            return False
        sym = index.resolve(ref[len(MUTEX):])
        return sym is not None and sym.kind in ("attribute", "global")
    base, view = split_view(ref)
    if view == "ended":
        return ended_kind(index, base) is not None
    if view is not None:
        return index.resolve(base) is not None or resolves(index, base)
    if index.resolve(ref) is not None:
        return False                     # an ordinary reference, not a form
    p = function_prefix(index, ref)
    if p is not None and len(p[1]) >= 2:
        node = function_node(index, p[0])
        return node is not None and mentions(node, p[1])
    return library_method(index, ref)


def names_code(index, ref: str) -> bool:
    """Does a ``@code`` reference name something in the code: an ordinary reference the index resolves, or a
    tagged form that does (``resolves``)? The lint (``compose/check.py``) and the coverage map
    (``survey/coverage.py``) both decide with this, so a form the lint accepts is never reported stale."""
    return index.resolve(ref) is not None or resolves(index, ref)


def form_function(index, ref: str) -> str | None:
    """The project function a tagged form names, when it names one: a ``<function>.<name>.<attr>`` path's function,
    or the function of the local (or path) under ``:iter``/``:tmp``/``:len``. None for an attribute, a module
    global, a library form or an ordinary reference. Confirm reads the same function (``_Form.fq``)."""
    if index.resolve(ref) is not None or not resolves(index, ref):
        return None
    base, view = split_view(ref)
    if view == "ended":
        return None
    if view is not None:
        sym = index.resolve(base)
        if sym is not None:
            return sym.name.rsplit(".", 1)[0] if sym.kind == "local" else None
        p = function_prefix(index, base)
        return p[0] if p is not None else None
    p = function_prefix(index, ref)
    return p[0] if p is not None and len(p[1]) >= 2 else None


# ----------------------------------------------------------------------------- the skeleton's emission

def _imports(tree) -> dict[str, str]:
    """Local name -> dotted name, from a module's imports."""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            for a in n.names:
                out[a.asname or a.name] = f"{n.module}.{a.name}"
    return out


def _dotted(e, imports: dict[str, str]) -> str | None:
    if isinstance(e, ast.Name):
        return imports.get(e.id, e.id)
    if isinstance(e, ast.Attribute):
        head = _dotted(e.value, imports)
        return f"{head}.{e.attr}" if head else None
    return None


def tagged_variables(index, chosen: list[str], declared, taken: set[str]) -> list[tuple[str, str]]:
    """Pre-tagged variables for the shapes authors add by hand, emitted for the listed functions ``chosen``
    only, as ``(name, comment)`` declarations like the generator's own:
    - ``<attr>_iter`` (``@code <ref>:iter``) for an iteration over a declared attribute ``<ref>``;
    - ``<attr>_tmp`` (``@code <ref>:tmp``) for a read-modify-write (``self.x += ...``) of a declared attribute;
    - ``<class>_life`` (``@code <library.Class.method> ...``) for a thread, timer, process or future a listed
      function constructs.
    ``declared`` is the slice's declared state (``mod.Class.attr`` keys); ``taken`` the names already used.
    Each is emitted once, in a deterministic order."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    used = set(taken)

    def name_for(stem: str) -> str:
        base = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in stem).strip("_") or "v"
        if base[0].isdigit():
            base = "v_" + base
        n, i = base, 2
        while n in used:
            n, i = f"{base}{i}", i + 1
        used.add(n)
        return n

    def attr_ref(q: str, node, e) -> str | None:
        """The declared state item ``self.<attr>`` (or ``Cls.<attr>``) names in method q, or None."""
        if not (isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name)):
            return None
        owner = q.rsplit(".", 1)[0]
        me = node.args.args[0].arg if node.args.args else None
        if e.value.id != me and e.value.id != owner.rsplit(".", 1)[-1]:
            return None
        sym = index.resolve(f"{owner}.{e.attr}")
        ref = sym.name if sym is not None else f"{owner}.{e.attr}"
        return ref if ref in declared else None

    for q in sorted(chosen):
        node = function_node(index, q)
        sym = index.symbols.get(q)
        if node is None or sym is None:
            continue
        if sym.kind == "method":
            # iterations: also through a local bound once to a snapshot (``ws = list(self.workers)``)
            binds: dict[str, list] = {}
            for n in own_nodes(node):
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Name):
                            binds.setdefault(t.id, []).append(n.value)
            for e, ln, _ in sorted(iterations(node), key=lambda x: (x[1], text(x[0]))):
                x = peel(e)
                if isinstance(x, ast.Name) and len(binds.get(x.id, [])) == 1:
                    x = peel(binds[x.id][0])
                ref = attr_ref(q, node, x)
                if ref is None or f"{ref}:iter" in seen:
                    continue
                seen.add(f"{ref}:iter")
                attr = ref.rsplit(".", 1)[-1]
                out.append((name_for(f"{attr.lstrip('_')}_iter"), "\n".join([
                    "@origin generated", f"@code {ref}:iter",
                    f"per thread; the iteration over {attr} in {q.rsplit('.', 2)[-2]}.{q.rsplit('.', 1)[-1]} "
                    f"(line {ln}): its snapshot and position. A dict or set that another thread resizes "
                    "while it runs raises RuntimeError at the next step of the loop; drop it if no other thread "
                    "changes the collection"])))
            for t, ln, _, st in sorted(read_modify_writes(node), key=lambda x: (x[1], text(x[0]))):
                ref = attr_ref(q, node, t)
                if ref is None or f"{ref}:tmp" in seen:
                    continue
                seen.add(f"{ref}:tmp")
                attr = ref.rsplit(".", 1)[-1]
                out.append((name_for(f"{attr.lstrip('_')}_tmp"), "\n".join([
                    "@origin generated", f"@code {ref}:tmp",
                    f"per thread; the value `{text(st).splitlines()[0][:60]}` (line {ln}) loaded before its "
                    "store: split the statement into a load step and a store step for a lost update"])))
        try:
            imports = _imports(index.source_ast(sym.file))
        except (OSError, SyntaxError, ValueError):
            imports = {}
        for n in sorted((n for n in own_nodes(node) if isinstance(n, ast.Call)), key=lambda c: (c.lineno, c.col_offset)):
            cls = _dotted(n.func, imports)
            if cls not in LIFECYCLE or cls in seen:
                continue
            seen.add(cls)
            short = cls.rsplit(".", 1)[-1]
            out.append((name_for(f"{short.lower()}_life"), "\n".join([
                "@origin generated", "@code " + " ".join(f"{cls}.{m}" for m in LIFECYCLE[cls]),
                f"per object; the life of the {short} built in {q.rsplit('.', 1)[-1]} (line {n.lineno}): "
                f"changed only by {', '.join(LIFECYCLE[cls])}. Its end (the target returning, a crash) is no "
                "call: model it as a step of the code that ends it, or drop this variable"])))
    return out


def candidate_lines(index, chosen: list[str], declared, taken: set[str]) -> list[str]:
    """``tagged_variables`` as header comment lines (``\\* candidate variable: ...``), for the skeleton to offer
    without declaring: a variable is added only when the property needs it, so the relevance cap holds. Each line
    leads with prose, never a tag, so no tag reader takes it for one."""
    out = []
    for name, comment in tagged_variables(index, chosen, declared, taken):
        lines = comment.split("\n")
        tag = next(ln for ln in lines if ln.startswith("@code "))
        prose = next((ln for ln in lines if not ln.startswith("@")), "")
        out.append(f"\\* candidate variable: {name}, tagged `{tag}` ({prose.split('. ')[0]})")
    return out

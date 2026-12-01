"""Code index for Python, read with the standard library's ``ast`` (no parser install).

Everything here is counted from the syntax tree; nothing is inferred from names except
where a rule below says so, and those rules are listed so a reader can check a count by
hand:

- **files read**: every ``.py`` file under the source root except those under a directory in ``SKIP_DIRS``
  (``tests``, ``test``, ``venv``, ``build`` ...) or a hidden one, test modules by name (``test_*.py``,
  ``*_test.py``, ``conftest.py``) unless a non-test file imports them (a ``test_utils`` the program uses), and test-only
  directories: one whose ``.py`` files are all test modules or
  ``__init__.py``, or one named ``t`` holding test modules (a ``t/unit`` layout).
- **module** = a package (a directory with ``__init__.py``); a ``.py`` file outside any
  package is a module of its own. Packages are merged into a bundle
  only where their *files* import each other in a loop; imports under
  ``if TYPE_CHECKING:`` are not run-time dependencies and are ignored.
- **Python 2 sources**: a file ``ast.parse`` rejects is parsed again through a line-preserving Python 2 rewrite
  (``index/py2.py``); ``py2_files`` records which files and which rewrites, ``source_text`` / ``source_ast`` give
  the parsed text. A file that still fails is an ``unparsed-file`` site. Inside a package an absolute ``import x``
  names the sibling ``pkg.x`` when no top-level ``x`` exists (Python 2's implicit relative import), unless the
  file has ``from __future__ import absolute_import`` (``import_target``). An import path the rewrite renamed
  (``from pkg.core.async import ...`` read as ``pkg.core.async_``) resolves, and is reported missing, by its
  original name.
- **SQL writes and reads** come from string literals passed as the first argument of a
  call named ``execute``, ``executemany`` or ``executescript``: ``UPDATE t SET c = …``,
  ``INSERT INTO t (c, …)``, ``DELETE FROM t``, ``SELECT … FROM t`` (with ``FOR UPDATE``
  noted).
- **status fields** are columns or attributes named ``status`` or ``state`` (or ending in
  ``_status`` / ``_state``); their values are the string literals written to them.
- **in-process state** is a module-level name bound to a mutable container (``{}``,
  ``[]``, ``set()``, ``dict()``, ``list()``, a ``Queue``, ``deque`` or ``defaultdict``)
  that some function mutates.
- **retries** are ``for … in range(…)`` or ``while`` loops whose body holds a ``try``,
  and functions decorated with a name containing ``retry`` or ``backoff``; a retry is
  *keyed* when its function mentions ``idempot`` or ``dedup``.
- **locks**: ``threading``/``asyncio``/``multiprocessing`` lock constructors and ``with``
  blocks over a name containing ``lock`` (in-process); ``FOR UPDATE`` and
  ``pg_advisory`` in SQL (database).
- **timeouts**: a ``timeout=`` keyword, ``asyncio.wait_for`` or ``signal.alarm``.
- **workers**: ``Thread``, ``Process``, executor constructors, ``asyncio.create_task``
  and ``@task``-style decorators. **Consumers**: ``subscribe`` / ``basic_consume`` /
  ``consume`` calls given a handler function.
- **check-then-act**: a function that reads a table without ``FOR UPDATE`` and later
  writes the same table; or a method whose ``if`` reads an attribute of ``self`` that some
  other method of the class writes (not only ``__init__``), returns or raises in that
  branch, and later mutates a different attribute of ``self``, with no lock held around
  either (``if self._state == CLOSED: return`` … ``self._queue.append(r)``).
- **status values through a parameter**: ``self.state = state`` where ``state`` is a
  parameter takes its values from the literal arguments of the calls to that method
  (``status-value`` sites; an argument that is not a literal gives an empty value).
- **lone-read**: ``execute("SELECT … FROM t WHERE c = ?").fetchone()`` without ``LIMIT 1``
  — the code assumes at most one row of ``t`` per value of ``c``.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import hashlib
import re
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path

from deixon_engine import memguard
from deixon_engine.index import py2 as _py2
from deixon_engine.index.rawcache import heavy


# CPython's own line split for source segments (``ast._splitlines_no_ff``): \r\n, \n or \r, never \f.
_LINE = re.compile(r"(.*?(?:\r\n|\n|\r|$))")


@functools.lru_cache(maxsize=256)
def _source_lines(source: str) -> tuple[str, ...]:
    return tuple(m[0] for m in _LINE.finditer(source))


def source_segment(source: str, node) -> str | None:
    """Exactly ``ast.get_source_segment(source, node)`` (unpadded), but each source is split into lines
    once. ``ast`` re-splits the whole file on every call, which made ``members`` quadratic in
    file size."""
    try:
        if node.end_lineno is None or node.end_col_offset is None:
            return None
        lineno, end_lineno = node.lineno - 1, node.end_lineno - 1
        col_offset, end_col_offset = node.col_offset, node.end_col_offset
    except AttributeError:
        return None
    lines = _source_lines(source)
    if end_lineno == lineno:
        return lines[lineno].encode()[col_offset:end_col_offset].decode()
    first = lines[lineno].encode()[col_offset:].decode()
    last = lines[end_lineno].encode()[:end_col_offset].decode()
    return "".join([first, *lines[lineno + 1:end_lineno], last])

SKIP_DIRS = {"__pycache__", "node_modules", "venv", ".venv", "env", "build", "dist", "tests", "test"}

_UPDATE = re.compile(r"\bUPDATE\s+(\w+)\s+SET\s+(.+?)(?:\s+WHERE\b|\s+RETURNING\b|$)", re.I | re.S)
_INSERT = re.compile(r"\bINSERT\s+(?:OR\s+\w+\s+)?INTO\s+(\w+)\s*\(([^)]*)\)(?:\s*VALUES\s*\(([^)]*)\))?", re.I | re.S)
_DELETE = re.compile(r"\bDELETE\s+FROM\s+(\w+)", re.I)
_SELECT = re.compile(r"\bSELECT\b.+?\bFROM\s+(\w+)", re.I | re.S)
_SET_COL = re.compile(r"(\w+)\s*=\s*('(?:[^']*)'|\?|%s|:\w+|[^,]+)")
_STATUS = re.compile(r"^(status|state|\w+_status|\w+_state)$")
_LOCK_CTORS = {"Lock", "RLock", "Semaphore", "BoundedSemaphore", "Condition"}
_LOCK_MODULES = {"threading", "asyncio", "multiprocessing"}
_WORKER_CTORS = {"Thread", "Process", "ThreadPoolExecutor", "ProcessPoolExecutor"}
_CONTAINERS = {"dict", "list", "set", "Queue", "SimpleQueue", "LifoQueue", "deque", "defaultdict", "OrderedDict"}
_MUTATORS = {"append", "extend", "insert", "add", "update", "setdefault", "pop", "popitem", "remove",
             "discard", "clear", "put", "put_nowait", "appendleft"}
_CONSUME = {"subscribe", "basic_consume", "consume"}


@dataclass(frozen=True)
class Symbol:
    name: str          # fully qualified: package.module.Class.method
    kind: str          # module | class | function | method | constant
    module: str        # owning module (package) name
    file: str          # path relative to the root, posix
    start: int
    end: int
    digest: str        # sha256 of the source text, first 16 hex digits


#: Init-track providers by index language (``index/init_providers.py`` registers its own at import:
#: ``patterns.py`` must not import that module -- ``test_patterns`` pins its import surface).
#: ``(source_text, class_start_line, simple_name, rel_path) -> facts | None``
#: (``rel_path`` picks the grammar where one language has several). Mutated, never rebound.
INIT_PROVIDERS: dict = {}


@dataclass(frozen=True)
class Site:
    kind: str          # sql-write | sql-read | status-write | state-write | retry | lock | timeout | worker
    #                    | consumer | lone-read | queue-config | ...
                       # | consumer | check-then-act | lock-guards-write | missing-import | in-process-state
                       # | status-value | unparsed-file
    module: str
    function: str      # enclosing function's qualified name, or the module file's dotted name
    file: str
    line: int
    target: str = ""   # table.column, field key, state name, imported name, ...
    note: str = ""     # value written, lock kind, "keyed"/"unkeyed", ...


@dataclass
class Module:
    name: str
    path: str                      # directory (package) or file, relative to the root
    files: list[str] = field(default_factory=list)
    exported: list[str] = field(default_factory=list)


@dataclass
class CodeIndex:
    root: Path
    modules: dict[str, Module]
    imports: dict[str, list[str]]          # module -> modules it imports (local, sorted)
    bundles: list[tuple[str, ...]]         # every module in exactly one bundle
    symbols: dict[str, Symbol]
    sites: list[Site]
    external: dict[str, list[str]]         # module -> third-party / stdlib top-level names
    # files read through the Python 2 rewrite (``index/py2.py``): file -> {"rewrites": [...], "renames": {...},
    # "lexer": "tokens" | "lines"}. Their symbols, sites and line numbers are those of the rewritten text, whose
    # lines are the original's; ``source_text`` / ``source_ast`` give that text and tree.
    py2_files: dict[str, dict] = field(default_factory=dict)
    dotted: dict[str, str] = field(default_factory=dict)            # file -> its dotted module name
    absolute_import: set[str] = field(default_factory=set)          # files with ``from __future__ import absolute_import``
    _py2_texts: dict[str, str] = field(default_factory=dict, repr=False)
    _trees: dict[str, object] = field(default_factory=dict, repr=False, compare=False)   # dotted -> tree
    language: str = "python"       # "java" for an index built from the Java extractor (``index/java.py``)
    # Django models by qualified class name (``index/django.py``); empty for a tree without Django
    django_models: dict = field(default_factory=dict, compare=False)
    # SQLAlchemy models by qualified class name (``index/sqla.py``); empty without SQLAlchemy
    sqla_models: dict = field(default_factory=dict, compare=False)

    def source_text(self, rel: str) -> str:
        """The text the index parsed for ``rel``: the Python 2 rewrite for a file in ``py2_files`` (same lines),
        else the file as it is on disk."""
        if rel in self._py2_texts:
            return self._py2_texts[rel]
        return (self.root / rel).read_text(errors="replace")

    def source_ast(self, rel: str) -> ast.Module:
        """``ast.parse`` of ``source_text(rel)``; raises ``SyntaxError`` for a file the index could not parse
        (an ``unparsed-file`` site), as ``ast.parse`` of the raw text would."""
        return parse_quiet(self.source_text(rel), filename=rel)

    def import_target(self, name: str, rel: str, names: "list[str] | None" = None, *, alias: str | None = None,
                      bare: bool = False) -> str:
        """The module an absolute ``import name`` (or ``from name import ...``) in file ``rel`` names: Python 2's
        implicit relative import resolves it to the sibling ``<package>.name`` when that module is in the clone
        and no top-level ``name`` is, unless the file has ``from __future__ import absolute_import`` or the
        implicit reading would fail (``py2.implicit_import_works``). The statement decides that:
        ``names`` are the names of a ``from name import ...`` (each must be bound by the sibling); ``bare`` marks
        ``import name [as alias]`` (each ``name.attr`` / ``alias.attr`` the file uses must be). With neither, the
        sibling is returned whenever it exists, and the caller checks the statement itself
        (``ConcurrencyFacts._check_implicit``)."""
        d = self.dotted.get(rel)
        if d is None:
            return name
        known = set(self.dotted.values())
        works = None
        if names is not None or bare:
            def works(sibling: str) -> bool:
                return _py2.implicit_import_works(sibling, name, names, alias, known, self._module_tree,
                                                  None if names is not None else self._module_tree(d))
        return _py2.implicit_relative(name, d, rel.endswith("__init__.py"), known,
                                      rel in self.absolute_import, works)

    def _module_tree(self, dotted: str) -> ast.Module | None:
        """The parsed tree of project module ``dotted`` (cached); None when the index could not parse it."""
        cache = self._trees
        if dotted not in cache:
            rel = next((r for r, x in self.dotted.items() if x == dotted), None)
            try:
                cache[dotted] = None if rel is None or any(s.kind == "unparsed-file" and s.file == rel
                                                           for s in self.sites) else self.source_ast(rel)
            except (OSError, SyntaxError, ValueError):
                cache[dotted] = None
        return cache[dotted]

    def of(self, kind: str) -> list[Site]:
        return [s for s in self.sites if s.kind == kind]

    def bundle_of(self, module: str) -> tuple[str, ...]:
        return next(b for b in self.bundles if module in b)

    def resolve(self, ref: str) -> Symbol | None:
        """A @code reference: an exact qualified name, or a unique suffix at a dot boundary.

        ``sql:table.column`` names database state; it resolves when some code writes or reads it.
        """
        if ref.startswith("sql:"):
            target = ref[4:]
            hits = [s for s in self.sites if s.kind in ("sql-write", "sql-read")
                    and (s.target == target or s.target == target.split(".")[0])]
            if not hits:
                return None
            h = hits[0]
            return Symbol(ref, "sql", h.module, h.file, h.line, h.line, "")
        if "$" in ref and "#" in ref:
            ref = ref.replace("#", "@")           # a Java synthetic method as a tag cites it (skeleton/tla.py ``cite_symbol``)
        if ref in self.symbols:
            return self.symbols[ref]
        hits = [s for n, s in self.symbols.items() if n.endswith("." + ref)]
        if hits:
            return hits[0] if len(hits) == 1 else None
        # state a spec variable models: an attribute (``Class.attr``) or a function's local
        # (``Class.method.v``), read from the source with ast only; never a definition's own symbol
        members = self.members()
        if ref in members:
            return members[ref]
        hits = [s for n, s in members.items() if n.endswith("." + ref)]
        return hits[0] if len(hits) == 1 else None

    def external_call(self, name: str) -> tuple[str, Symbol | None]:
        """What an ``@external`` call name names: ``("project", symbol)`` for a project function or method
        (its exact qualified name, or one under a project package that resolves); ``("unresolved", None)``
        for a name under a project package that resolves to no function or method; ``("unqualified",
        symbol)`` for a name outside the project packages that resolves only as a suffix of a project
        function (cite it qualified); ``("ctypes", global symbol or None)`` for a ctypes foreign function
        (``ctypes_targets``: ``<module>.<global>``, or ``<module>.<lib>.<name>`` for one used directly through a
        library global); else ``("library", None)``: a call into a library, matched by its class and method
        names."""
        ct = self.ctypes_target(name)
        if ct is not None:
            return "ctypes", self.members().get(ct["global"]) if ct["global"] else None
        tops = {s.split(".")[0] for s in self.symbols} | {m.split(".")[0] for m in self.modules}
        if getattr(self, "language", "python") == "java":
            # Java packages share first components (``org``) with every library, so a name is the project's
            # only under one of its packages
            ours = any(name.startswith(m + ".") for m in self.modules)
        else:
            ours = name.split(".")[0] in tops
        sym = self.symbols.get(name)
        if sym is None and ours:
            sym = self.resolve(name)
            if sym is None or sym.kind not in ("function", "method"):
                return "unresolved", sym
        if sym is not None:
            return ("project", sym) if sym.kind in ("function", "method") else ("unresolved", sym)
        sym = self.resolve(name)
        if sym is not None and sym.kind in ("function", "method"):
            return "unqualified", sym
        return "library", None

    def ctypes_targets(self) -> dict:
        """The ctypes foreign functions the project binds at module level (read with ast; nothing is loaded).

        ``{"libs": {global: info}, "targets": {name: info}}``. A *library* global is bound (at module level,
        also inside ``if``/``try``/``with`` blocks) to ``ctypes.CDLL/PyDLL/WinDLL/OleDLL(...)``,
        ``ctypes.cdll.LoadLibrary(...)`` (also ``windll``/``oledll``/``pydll``), ``ctypes.cdll.<name>``, or to
        another library global (also one imported from a project module). A *target* is an external call
        target of kind ``ctypes`` named ``<module>.<global>`` for a module global bound to ``lib.name``,
        ``lib["name"]``, ``getattr(lib, "name")`` or ``prototype(("name", lib), ...)`` (``prototype`` a
        ``ctypes.CFUNCTYPE/WINFUNCTYPE/PYFUNCTYPE(...)`` call or a global bound to one), and
        ``<module>.<lib>.<name>`` for ``lib.name`` used directly in the module's code. Each info: ``kind``
        "ctypes", ``module``, ``global`` (None for a direct use), ``foreign`` (the C symbol), ``lib``, ``line``,
        ``how`` (attribute | prototype | direct), ``releases_gil`` (False for PyDLL / PYFUNCTYPE)."""
        cache = self.__dict__.get("_ctypes")
        if cache is not None:
            return cache
        files: dict[str, tuple] = {}
        for q, sym in self.symbols.items():
            if sym.kind == "module" and sym.file not in files:
                try:
                    files[sym.file] = (q, self.source_ast(sym.file))
                except (OSError, SyntaxError, ValueError):
                    continue
        loaders = {"ctypes.CDLL": True, "ctypes.PyDLL": False, "ctypes.WinDLL": True, "ctypes.OleDLL": True,
                   "ctypes.cdll.LoadLibrary": True, "ctypes.windll.LoadLibrary": True,
                   "ctypes.oledll.LoadLibrary": True, "ctypes.pydll.LoadLibrary": False}
        lib_attrs = {"ctypes.cdll.": True, "ctypes.windll.": True, "ctypes.oledll.": True, "ctypes.pydll.": False}
        protos = {"ctypes.CFUNCTYPE": True, "ctypes.WINFUNCTYPE": True, "ctypes.PYFUNCTYPE": False}
        libs: dict[str, dict] = {}
        proto_globals: dict[str, bool] = {}
        targets: dict[str, dict] = {}

        def module_stmts(nodes):
            for n in nodes:
                if isinstance(n, (ast.If, ast.Try, ast.With)) or (hasattr(ast, "TryStar") and isinstance(n, ast.TryStar)):
                    for block in ("body", "orelse", "finalbody"):
                        yield from module_stmts(getattr(n, block, []) or [])
                    for h in getattr(n, "handlers", []) or []:
                        yield from module_stmts(h.body)
                else:
                    yield n

        def table_of(dotted: str, is_pkg: bool, tree, rel: str) -> dict[str, str]:
            table: dict[str, str] = {}
            for n in module_stmts(tree.body):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        full = self.import_target(a.name, rel, alias=a.asname, bare=True)
                        table[a.asname or a.name.split(".")[0]] = full if a.asname else \
                            full[:len(full) - len(a.name)] + a.name.split(".")[0]
                elif isinstance(n, ast.ImportFrom):
                    base = self.import_target(n.module or "", rel, [a.name for a in n.names]) \
                        if not n.level else (n.module or "")
                    if n.level:
                        parts = dotted.split(".") if is_pkg else dotted.split(".")[:-1]
                        up = parts[:len(parts) - (n.level - 1)] if n.level > 1 else parts
                        base = ".".join(up + ([base] if base else []))
                    for a in n.names:
                        if a.name != "*":
                            table[a.asname or a.name] = f"{base}.{a.name}" if base else a.name
            return table

        def dotted_of(e, table, mod) -> str:
            if isinstance(e, ast.Name):
                return table.get(e.id, f"{mod}.{e.id}")
            if isinstance(e, ast.Attribute):
                d = dotted_of(e.value, table, mod)
                return f"{d}.{e.attr}" if d else ""
            return ""

        prepared = []
        for rel, (dotted, tree) in sorted(files.items()):
            prepared.append((rel, dotted, tree, table_of(dotted, rel.endswith("__init__.py"), tree, rel)))
        for _ in range(4):                       # library globals imported from another project module
            before = (len(libs), len(proto_globals), len(targets))
            for rel, mod, tree, table in prepared:
                for n in module_stmts(tree.body):
                    if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
                        continue
                    names = [t.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
                             if isinstance(t, ast.Name)]
                    if not names:
                        continue
                    v = n.value
                    lib_info = None
                    if isinstance(v, ast.Call):
                        fd = dotted_of(v.func, table, mod)
                        if fd in loaders:
                            lib_info = {"loader": fd, "releases_gil": loaders[fd]}
                        elif fd in protos:
                            for x in names:
                                proto_globals[f"{mod}.{x}"] = protos[fd]
                            continue
                    elif isinstance(v, (ast.Attribute, ast.Name)):
                        vd = dotted_of(v, table, mod)
                        pre = next((p for p in lib_attrs if vd.startswith(p) and vd.count(".") == 2), None)
                        if pre:
                            lib_info = {"loader": vd, "releases_gil": lib_attrs[pre]}
                        elif vd in libs:
                            lib_info = dict(libs[vd])
                    if lib_info is not None:
                        for x in names:
                            libs.setdefault(f"{mod}.{x}", {**lib_info, "line": n.lineno, "module": mod})
                        continue
                    ff = _foreign_function(v, lambda e: dotted_of(e, table, mod), libs, protos, proto_globals)
                    if ff is not None:
                        foreign, lib, how, gil = ff
                        for x in names:
                            targets.setdefault(f"{mod}.{x}", {
                                "kind": "ctypes", "module": mod, "global": f"{mod}.{x}", "foreign": foreign,
                                "lib": lib, "line": n.lineno, "how": how, "releases_gil": gil})
            if (len(libs), len(proto_globals), len(targets)) == before:
                break
        for rel, mod, tree, table in prepared:      # lib.name used directly
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and isinstance(n.ctx, ast.Load) \
                        and not n.attr.startswith("_"):
                    lib = table.get(n.value.id, f"{mod}.{n.value.id}")
                    if lib in libs:
                        targets.setdefault(f"{lib}.{n.attr}", {
                            "kind": "ctypes", "module": mod, "global": None, "foreign": n.attr, "lib": lib,
                            "line": n.lineno, "how": "direct", "releases_gil": libs[lib]["releases_gil"]})
        out = {"libs": libs, "targets": targets}
        self.__dict__["_ctypes"] = out
        return out

    def ctypes_target(self, name: str) -> dict | None:
        """The ctypes target ``name`` names (``ctypes_targets``), also ``<lib global>.<name>`` for any
        identifier, or None."""
        ct = self.ctypes_targets()
        if name in ct["targets"]:
            return ct["targets"][name]
        lib, _, attr = name.rpartition(".")
        if lib in ct["libs"] and attr.isidentifier() and not attr.startswith("_"):
            info = ct["libs"][lib]
            return {"kind": "ctypes", "module": info["module"], "global": None, "foreign": attr, "lib": lib,
                    "line": info["line"], "how": "direct", "releases_gil": info["releases_gil"]}
        return None

    def members(self) -> dict[str, Symbol]:
        """Attributes and locals as symbols, for ``@code`` on a spec variable (computed once, with ast).

        An attribute is ``module.Class.attr``: assigned (or deleted) as ``self.attr`` in a method of the
        class, or bound in the class body. A local is ``module.func.name`` (``module.Class.method.name``):
        a parameter, or a name the function binds in its own body (not a nested definition's). A module
        global is ``module.name``: a name the module binds at its top level (kind ``global``; an upper-case
        constant is already a ``constant`` symbol). A class or function defined more than once under one name
        (again under an ``if``) has the members of all its definitions.
        None is added to ``symbols``: they are not operations, and the coverage map never counts them.
        """
        cache = self.__dict__.get("_members")
        if cache is not None:
            return cache
        out: dict[str, Symbol] = {}
        trees: dict[str, tuple[str, ast.Module]] = {}
        same_name: dict[str, dict[str, list]] = {}
        for q, sym in self.symbols.items():
            if sym.kind == "module":
                try:
                    src = self.source_text(sym.file)
                    tree = parse_quiet(src)
                except (OSError, SyntaxError, ValueError):
                    continue
                trees.setdefault(sym.file, (src, tree))
                found_g: dict[str, list] = {}
                for st in tree.body:
                    if isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                        for t in (st.targets if isinstance(st, ast.Assign) else [st.target]):
                            for n in ast.walk(t):
                                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                                    found_g.setdefault(n.id, []).append(st)
                for name, nodes in found_g.items():
                    full = f"{q}.{name}"
                    if full in self.symbols:
                        continue
                    text = "\n".join(source_segment(src, n) or "" for n in nodes)
                    out[full] = Symbol(full, "global", sym.module, sym.file, nodes[0].lineno, nodes[-1].lineno,
                                       _digest(text))
                continue
            if sym.kind not in ("class", "function", "method"):
                continue
            if sym.file not in trees:
                try:
                    src = self.source_text(sym.file)
                    trees[sym.file] = (src, parse_quiet(src))
                except (OSError, SyntaxError, ValueError):
                    trees[sym.file] = ("", ast.parse(""))
            src, tree = trees[sym.file]
            node = next((n for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef,
                                                                       ast.AsyncFunctionDef))
                         and n.lineno <= sym.start <= (n.end_lineno or n.lineno) and n.name == q.rsplit(".", 1)[-1]
                         and (n.lineno == sym.start or any(d.lineno == sym.start for d in n.decorator_list))), None)
            if node is None:
                continue
            # a name defined more than once (a ``Resource.acquire`` defined again under ``if DEBUG:``) is
            # one symbol; its members are those of every definition
            if sym.file not in same_name:
                same_name[sym.file] = _definitions_by_path(tree)
            tail = q[len(self.dotted[sym.file]) + 1:] if self.dotted.get(sym.file) and \
                q.startswith(self.dotted[sym.file] + ".") else None
            group = [n for n in same_name[sym.file].get(tail, []) if isinstance(n, ast.ClassDef) ==
                     isinstance(node, ast.ClassDef)]
            defs = group if any(n is node for n in group) else [node]
            found: dict[str, list] = {}
            for node in defs:
                self._members_of(node, found)
            kind = "attribute" if isinstance(defs[0], ast.ClassDef) else "local"
            for name, nodes in found.items():
                full = f"{q}.{name}"
                # an attribute member coexists with a same-named method or function (an
                # ``Application.response`` that is both); ``resolve`` still returns the definition first,
                # and confirm reads the attribute alongside it
                if full in self.symbols and not (
                        kind == "attribute" and self.symbols[full].kind in ("function", "method")):
                    continue
                lines = sorted(getattr(n, "lineno", sym.start) for n in nodes)
                text = "\n".join(source_segment(src, n) or "" for n in nodes)
                out[full] = Symbol(full, kind, sym.module, sym.file, lines[0], lines[-1], _digest(text))
        self.__dict__["_members"] = out
        return out

    @staticmethod
    def _members_of(node, found: dict[str, list]) -> None:
        """Add to ``found`` the attributes a class binds (``node`` a ``ClassDef``) or the locals a function binds."""
        if isinstance(node, ast.ClassDef):
            for st in node.body:
                if isinstance(st, (ast.Assign, ast.AnnAssign)):
                    for t in (st.targets if isinstance(st, ast.Assign) else [st.target]):
                        if isinstance(t, ast.Name):
                            found.setdefault(t.id, []).append(st)
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)) and st.args.args:
                    me = st.args.args[0].arg
                    for n in ast.walk(st):
                        if isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del)) \
                                and isinstance(n.value, ast.Name) and n.value.id == me:
                            found.setdefault(n.attr, []).append(n)
        else:
            a = node.args
            for x in a.posonlyargs + a.args + a.kwonlyargs + ([a.vararg] if a.vararg else []) + \
                    ([a.kwarg] if a.kwarg else []):
                found.setdefault(x.arg, []).append(x)
            stack = list(node.body)
            while stack:
                n = stack.pop()
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                    found.setdefault(n.id, []).append(n)
                for c in ast.iter_child_nodes(n):
                    if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                        stack.append(c)

    def module_of_file(self, rel: str) -> str | None:
        return next((m.name for m in self.modules.values() if rel in m.files), None)


def _foreign_function(v, dotted, libs: dict, protos: dict, proto_globals: dict) -> tuple | None:
    """(C symbol, library global, how, releases the GIL?) when ``v`` is a ctypes foreign-function object:
    ``lib.name``, ``lib["name"]``, ``getattr(lib, "name")`` or ``prototype(("name", lib), ...)``."""
    if isinstance(v, ast.Attribute) and not v.attr.startswith("_"):
        lib = dotted(v.value)
        if lib in libs:
            return v.attr, lib, "attribute", libs[lib]["releases_gil"]
    if isinstance(v, ast.Subscript) and isinstance(v.slice, ast.Constant) and isinstance(v.slice.value, str):
        lib = dotted(v.value)
        if lib in libs:
            return v.slice.value, lib, "attribute", libs[lib]["releases_gil"]
    if not isinstance(v, ast.Call):
        return None
    if isinstance(v.func, ast.Name) and v.func.id == "getattr" and len(v.args) >= 2 \
            and isinstance(v.args[1], ast.Constant) and isinstance(v.args[1].value, str):
        lib = dotted(v.args[0])
        if lib in libs:
            return v.args[1].value, lib, "attribute", libs[lib]["releases_gil"]
        return None
    p = v.func
    gil = None
    if isinstance(p, ast.Call) and dotted(p.func) in protos:
        gil = protos[dotted(p.func)]
    elif isinstance(p, (ast.Name, ast.Attribute)) and dotted(p) in proto_globals:
        gil = proto_globals[dotted(p)]
    if gil is None or not v.args or not isinstance(v.args[0], ast.Tuple) or len(v.args[0].elts) != 2:
        return None
    sym, lib_e = v.args[0].elts
    lib = dotted(lib_e)
    if lib not in libs or not (isinstance(sym, ast.Constant) and isinstance(sym.value, (str, int))):
        return None
    return str(sym.value), lib, "prototype", gil and libs[lib]["releases_gil"]


@contextlib.contextmanager
def quiet_compile():
    """Silence the warnings compiling the code under study raises (``SyntaxWarning: invalid escape sequence``,
    ``DeprecationWarning``): they are about that code, not the engine, and 157 of them on stderr made the
    CLI's JSON unparseable for a reader of ``2>&1``."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        yield


def parse_quiet(source: str, filename: str = "<unknown>") -> ast.Module:
    """``ast.parse`` under ``quiet_compile``."""
    with quiet_compile():
        return ast.parse(source, filename=filename)


def _definitions_by_path(tree: ast.Module) -> dict[str, list]:
    """Each class and function definition of a module by its dotted path in the module (``Class.method``), in file
    order; a path defined more than once (under an ``if``, or redefined) lists every definition."""
    out: dict[str, list] = {}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                path = prefix + [child.name]
                out.setdefault(".".join(path), []).append(child)
                walk(child, path)
            else:
                walk(child, prefix)
    walk(tree, [])
    return out


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _source_roots(root: Path) -> list[Path]:
    src = root / "src"
    # A polyglot monorepo may hold non-Python code in src/ (C++/Java) with
    # Python elsewhere (ray: src/ + python/): only prefer src/ when it holds
    # Python, else the index would come back empty. Stops at the first hit.
    if src.is_dir() and next(src.rglob("*.py"), None) is not None:
        return [src]
    return [root]


def is_test_module(name: str | Path) -> bool:
    """A file pytest or unittest collects as tests, by its name: ``test_*.py``, ``*_test.py`` or ``conftest.py``."""
    name = Path(name).name
    return name == "conftest.py" or (name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")))


# a directory named ``t`` holding test modules is a test tree (a ``t/unit/test_*.py`` layout)
_TEST_TREE_NAMES = {"t"}


def _defines(f: Path) -> bool:
    """An ``__init__.py`` that defines a function or class is a module of the program, not a package marker."""
    try:
        return re.search(r"^\s*(?:async\s+)?(?:def|class)\s", f.read_text(errors="replace"), re.M) is not None
    except OSError:
        return False


_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+)?import[ \t]+(\([^)]*\)|[^\n]*)", re.M)


def _imported_names(files: list[Path]) -> set[str]:
    """Every name an ``import`` statement of ``files`` mentions (``from .test_utils import X`` gives ``test_utils``
    and ``X``): textual, to keep a module the program itself imports though its name looks like a test's."""
    out: set[str] = set()
    for f in files:
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        for m in _IMPORT.finditer(text):
            out.update(re.findall(r"\w+", (m.group(1) or "") + " " + m.group(2)))
    return out


def _test_only_dirs(root: Path, files: list[Path], tests: set[Path]) -> set[Path]:
    """Directories under ``root`` whose code is tests, not the program. Conservative:

    - a directory whose ``.py`` files (its whole subtree) are all test modules (``tests``) or
      ``__init__.py`` files defining no function or class, with at least one test module;
    - a directory named ``t`` with at least one test module in its subtree (its helpers - ``t/mocks.py`` - go too).

    A directory holding any other module (a package with its tests beside its code) stays."""
    n_tests: dict[Path, int] = {}
    others: dict[Path, int] = {}
    for f in files:
        test = f in tests
        plain = not test and (f.name != "__init__.py" or _defines(f))
        for d in f.parents:
            if d == root or root not in d.parents:
                break
            if test:
                n_tests[d] = n_tests.get(d, 0) + 1
            if plain:
                others[d] = others.get(d, 0) + 1
    return {d for d, n in n_tests.items() if n and (not others.get(d) or d.name in _TEST_TREE_NAMES)}


def _walk(root: Path) -> list[Path]:
    """The ``.py`` files the index reads: not under a skipped or hidden directory (``SKIP_DIRS``), not a test
    module by name (``is_test_module``) unless another file imports it, not under a test-only directory
    (``_test_only_dirs``)."""
    files = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        files.append(p)
    # a test-named module the program imports is the program's (a ``test_utils``, imported by the
    # project's ``pytest_plugin``): only the other files' imports are read
    imported = _imported_names([p for p in files if not is_test_module(p)])
    tests = {p for p in files if is_test_module(p) and not (p.name != "conftest.py" and p.stem in imported)}
    test_dirs = _test_only_dirs(root, files, tests)
    return [p for p in files if p not in tests and not any(d in test_dirs for d in p.parents)]


def _dotted(src_root: Path, path: Path) -> str:
    rel = path.relative_to(src_root).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _package_of(src_root: Path, file: Path) -> tuple[str, Path]:
    """The innermost package directory holding ``file``, or the file itself if none."""
    d = file.parent
    if (d / "__init__.py").exists():
        return _dotted(src_root, d / "__init__.py"), d
    return _dotted(src_root, file), file


class _FileVisitor(ast.NodeVisitor):
    def __init__(self, idx: "_Builder", module: str, dotted: str, rel: str, source: str):
        self.b, self.module, self.dotted, self.rel, self.source = idx, module, dotted, rel, source
        self.scope: list[str] = []
        self.kinds: list[str] = []
        self.with_locks: list[int] = []      # depth counter of enclosing lock with-blocks (line numbers)
        self.globals_ = self._module_containers()

    # -- helpers ---------------------------------------------------------------------------
    def qual(self, name: str | None = None) -> str:
        parts = [self.dotted] + self.scope + ([name] if name else [])
        return ".".join(parts)

    def func(self) -> str:
        return self.qual() if self.scope else self.dotted

    def site(self, kind: str, line: int, target: str = "", note: str = "") -> None:
        self.b.sites.append(Site(kind, self.module, self.func(), self.rel, line, target, note))

    def _module_containers(self) -> set[str]:
        tree = self.b.trees[self.rel]
        names = set()
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                value = node.value
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if _is_container(value):
                    names |= {t.id for t in targets if isinstance(t, ast.Name)}
        return names

    def _symbol(self, node, kind: str, name: str) -> None:
        text = source_segment(self.source, node) or ""
        q = self.qual(name)
        self.b.symbols[q] = Symbol(q, kind, self.module, self.rel, node.lineno, node.end_lineno or node.lineno,
                                   _digest(text))

    # -- definitions -----------------------------------------------------------------------
    def visit_ClassDef(self, node: ast.ClassDef):
        self._symbol(node, "class", node.name)
        self.scope.append(node.name)
        self.kinds.append("class")
        self.generic_visit(node)
        self.scope.pop()
        self.kinds.pop()

    def _function(self, node):
        kind = "method" if self.kinds and self.kinds[-1] == "class" else "function"
        self._symbol(node, kind, node.name)
        self.scope.append(node.name)
        self.kinds.append("function")
        for dec in node.decorator_list:
            name = _call_name(dec.func if isinstance(dec, ast.Call) else dec)
            low = name.lower()
            if "retry" in low or "backoff" in low:
                self.site("retry", node.lineno, name, self._keyed(node))
            if low.split(".")[-1] in ("task", "shared_task"):
                self.site("worker", node.lineno, name, "task decorator")
        self._check_then_act(node)
        self.generic_visit(node)
        self.scope.pop()
        self.kinds.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_Assign(self, node: ast.Assign):
        if not self.scope:
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id.isupper() and isinstance(node.value, ast.Constant):
                    self._symbol(node, "constant", t.id)
                    if isinstance(node.value.value, int) and not isinstance(node.value.value, bool):
                        self.site("constant", node.lineno, self.qual(t.id), str(node.value.value))
        for t in node.targets:
            self._assign_target(t, node.value, node.lineno)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign):
        self._assign_target(node.target, None, node.lineno)
        self.generic_visit(node)

    def _assign_target(self, t, value, line: int) -> None:
        if isinstance(t, ast.Attribute) and _STATUS.match(t.attr):
            owner = t.value.id if isinstance(t.value, ast.Name) else "?"
            key = (self.qual().rsplit(".", 1)[0] + "." + t.attr) if owner == "self" and len(self.scope) >= 2 \
                else f"{self.dotted}.?.{t.attr}"
            self.site("status-write", line, key, _literal(value))
            fn = self.b.function_nodes.get(self.qual()) if self.scope else None
            if isinstance(value, ast.Name) and fn is not None and value.id in _param_names(fn):
                # the value is whatever the callers pass: resolved after every file is read
                self.b.param_writes.append((self.qual(), value.id, key, self.module, self.rel, line))
        if not self.scope:
            return
        if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id in self.globals_:
            self.site("state-write", line, f"{self.dotted}.{t.value.id}", "item assignment")
            self._lock_guards(line, f"{self.dotted}.{t.value.id}")

    # -- calls -----------------------------------------------------------------------------
    def visit_Call(self, node: ast.Call):
        name = _call_name(node.func)
        last = name.split(".")[-1]
        if last in ("execute", "executemany", "executescript") and node.args:
            sql = _string(node.args[0])
            if sql:
                self._sql(sql, node)
        named = self._named_query(node)
        if named is not None:
            qname, sql = named
            self._sql(sql, node)
            if "one" in last.lower() or "fetchone" in last.lower():
                m = _SELECT.search(sql)
                where = re.search(r"\bWHERE\b(.*?)(?:\bORDER\b|\bGROUP\b|\bLIMIT\b|\bFOR\b|;|$)", sql, re.I | re.S)
                if m and where and not re.search(r"\bLIMIT\s+1\b", sql, re.I):
                    self.site("lone-read", node.lineno, m.group(1).lower(), _where_note(where.group(1)))
        if last == "fetchone" and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call) \
                and _call_name(node.func.value.func).endswith("execute") and node.func.value.args:
            # the code reads one row: it assumes at most one row matches the WHERE columns
            sql = _string(node.func.value.args[0]) or ""
            m = _SELECT.search(sql)
            where = re.search(r"\bWHERE\b(.*?)(?:\bORDER\b|\bGROUP\b|\bLIMIT\b|\bFOR\b|$)", sql, re.I | re.S)
            if m and where and not re.search(r"\bLIMIT\s+1\b", sql, re.I):
                self.site("lone-read", node.lineno, m.group(1).lower(), _where_note(where.group(1)))
        if last in _LOCK_CTORS and (name.split(".")[0] in _LOCK_MODULES or name == last):
            self.site("lock", node.lineno, name, "in-process")
        if any(k.arg == "timeout" for k in node.keywords) or name in ("asyncio.wait_for", "signal.alarm"):
            self.site("timeout", node.lineno, name)
        if last in _WORKER_CTORS or name == "asyncio.create_task":
            self.site("worker", node.lineno, name)
        if last in _CONSUME and isinstance(node.func, ast.Attribute):
            handler = next((a for a in node.args if isinstance(a, (ast.Name, ast.Attribute))), None)
            if handler is not None:
                hname = _call_name(handler)
                self.b.consumers.append((self.module, self.rel, node.lineno, self.func(), self.dotted, hname))
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                and node.func.value.id in self.globals_ and node.func.attr in _MUTATORS and self.scope:
            self.site("state-write", node.lineno, f"{self.dotted}.{node.func.value.id}", node.func.attr)
        on_self = isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
            and node.func.value.id == "self"
        self.b.calls.append((last, self.qual().rsplit(".", 1)[0] if on_self and len(self.scope) >= 2 else None,
                             [None if isinstance(a, ast.Starred) else _literal(a) for a in node.args],
                             {k.arg: _literal(k.value) for k in node.keywords if k.arg},
                             self.module, self.rel, node.lineno))
        self.generic_visit(node)

    def _named_query(self, call: ast.Call):
        """A query passed by name (``sql.queries["fetch_job"]``) from a named-query .sql file."""
        for a in list(call.args) + [k.value for k in call.keywords]:
            if isinstance(a, ast.Subscript) and isinstance(a.slice, ast.Constant) \
                    and isinstance(a.slice.value, str) and a.slice.value in self.b.named_queries:
                return a.slice.value, self.b.named_queries[a.slice.value]
        return None

    def _sql(self, sql: str, call: ast.Call) -> None:
        params = call.args[1] if len(call.args) > 1 and isinstance(call.args[1], (ast.Tuple, ast.List)) else None
        values = [_literal(e) for e in params.elts] if params else []
        for m in _UPDATE.finditer(sql):
            table = m.group(1).lower()
            q = 0
            for col, rhs in _SET_COL.findall(m.group(2)):
                rhs = rhs.strip()
                val = rhs.strip("'") if rhs.startswith("'") else ""
                if rhs in ("?", "%s"):
                    val = values[q] if q < len(values) else ""
                    q += 1
                self.site("sql-write", call.lineno, f"{table}.{col.lower()}", "update")
                if _STATUS.match(col.lower()):
                    self.site("status-write", call.lineno, f"{table}.{col.lower()}", val)
                self._lock_guards(call.lineno, f"{table}.{col.lower()}")
        for m in _INSERT.finditer(sql):
            table = m.group(1).lower()
            cols = [c.strip().lower() for c in m.group(2).split(",") if c.strip()]
            slots = [s.strip() for s in (m.group(3) or "").split(",")]
            for i, col in enumerate(cols):
                self.site("sql-write", call.lineno, f"{table}.{col}", "insert")
                if _STATUS.match(col):
                    val = ""
                    if i < len(slots):
                        s = slots[i]
                        if s.startswith("'"):
                            val = s.strip("'")
                        elif s in ("?", "%s"):
                            pos = sum(1 for x in slots[:i] if x in ("?", "%s"))
                            val = values[pos] if pos < len(values) else ""
                    self.site("status-write", call.lineno, f"{table}.{col}", val)
                self._lock_guards(call.lineno, f"{table}.{col}")
        for m in _DELETE.finditer(sql):
            self.site("sql-write", call.lineno, f"{m.group(1).lower()}.*", "delete")
            self._lock_guards(call.lineno, f"{m.group(1).lower()}.*")
        for m in _SELECT.finditer(sql):
            locked = bool(re.search(r"\bFOR\s+UPDATE\b", sql, re.I))
            self.site("sql-read", call.lineno, m.group(1).lower(), "for update" if locked else "")
        if re.search(r"\bFOR\s+UPDATE\b|pg_advisory", sql, re.I):
            self.site("lock", call.lineno, "sql", "database")

    # -- blocks ----------------------------------------------------------------------------
    def visit_With(self, node):
        locks = [i for i in node.items if "lock" in _call_name(i.context_expr).lower()]
        for i in locks:
            self.site("lock", node.lineno, _call_name(i.context_expr), "in-process")
        if locks:
            self.with_locks.append(node.lineno)
        self.generic_visit(node)
        if locks:
            self.with_locks.pop()

    visit_AsyncWith = visit_With

    def _lock_guards(self, line: int, target: str) -> None:
        if self.with_locks:
            self.site("lock-guards-write", self.with_locks[-1], target, "in-process lock")

    def _loop(self, node):
        if any(isinstance(n, ast.Try) for n in node.body):
            is_range = isinstance(node, ast.For) and _call_name(node.iter.func if isinstance(node.iter, ast.Call)
                                                                else node.iter) == "range"
            if is_range or isinstance(node, ast.While):
                enclosing = self.b.function_nodes.get(self.func())
                self.site("retry", node.lineno, "loop", self._keyed(enclosing) if enclosing else "unkeyed")
        self.generic_visit(node)

    visit_For = _loop
    visit_While = _loop

    def _keyed(self, fn) -> str:
        text = (source_segment(self.source, fn) or "").lower()
        return "keyed" if ("idempot" in text or "dedup" in text) else "unkeyed"

    def _check_then_act(self, fn) -> None:
        reads, writes = [], []
        locked_lines = set()
        for n in ast.walk(fn):
            if isinstance(n, ast.With) and any("lock" in _call_name(i.context_expr).lower() for i in n.items):
                locked_lines |= set(range(n.lineno, (n.end_lineno or n.lineno) + 1))
            if isinstance(n, ast.Call) and _call_name(n.func).split(".")[-1] in ("execute", "executemany") and n.args:
                sql = _string(n.args[0]) or ""
                for m in _SELECT.finditer(sql):
                    if not re.search(r"\bFOR\s+UPDATE\b", sql, re.I):
                        reads.append((n.lineno, m.group(1).lower()))
                for rx in (_UPDATE, _INSERT, _DELETE):
                    for m in rx.finditer(sql):
                        writes.append((n.lineno, m.group(1).lower()))
        q = self.qual()
        seen = set()
        for rline, table in sorted(reads):
            for wline, wtable in sorted(writes):
                if wtable == table and wline > rline and table not in seen:
                    seen.add(table)
                    guard = "in-process lock" if rline in locked_lines and wline in locked_lines else "none"
                    self.b.sites.append(Site("check-then-act", self.module, q, self.rel, rline, table, guard))
        if len(self.kinds) >= 2 and self.kinds[-2] == "class":
            self._attribute_check_then_act(fn, q.rsplit(".", 1)[0], locked_lines)

    def _attribute_check_then_act(self, fn, cls: str, locked_lines: set[int]) -> None:
        """``if self.a ...: return`` and later a mutation of ``self.b``, no lock held: the check can be stale
        by the time of the act. Only an attribute some method other than ``__init__`` writes counts as
        state; a check on configuration set once is not a race."""
        state = set()
        for name, node in self.b.function_nodes.items():
            if name.rsplit(".", 1)[0] == cls and not name.endswith(".__init__"):
                state |= {a for a, _ in _self_mutations(node)}
        seen = set()
        for n in sorted((n for n in ast.walk(fn) if isinstance(n, ast.If)), key=lambda n: n.lineno):
            if n.lineno in locked_lines or not any(isinstance(b, (ast.Return, ast.Raise)) for b in n.body):
                continue
            funcs = {id(c.func) for c in ast.walk(n.test) if isinstance(c, ast.Call)}
            checked = sorted({a.attr for a in ast.walk(n.test) if isinstance(a, ast.Attribute)
                              and isinstance(a.value, ast.Name) and a.value.id == "self" and id(a) not in funcs}
                             & state)
            acts = [(line, b) for b, line in _self_mutations(fn)
                    if line > (n.end_lineno or n.lineno) and line not in locked_lines and b not in checked]
            for a in checked:
                if a in seen or not acts:
                    continue
                seen.add(a)
                self.b.sites.append(Site("check-then-act", self.module, self.qual(), self.rel, n.lineno,
                                         f"{cls}.{a} -> {cls}.{min(acts)[1]}", "none"))


def _param_names(fn) -> list[str]:
    return [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]


def _self_attr(node) -> str | None:
    """``b`` for ``self.b`` and for ``self.b[k]``."""
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
        return node.attr
    return None


def _self_mutations(fn) -> list[tuple[str, int]]:
    """(attribute, line) for each write to an attribute of ``self`` in ``fn``: assignment, item
    assignment, augmented assignment, or a mutating call (``self.q.append(x)``)."""
    out = []
    for n in ast.walk(fn):
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, (ast.AugAssign,
                                                                                         ast.AnnAssign)) else []
        for t in targets:
            for e in (t.elts if isinstance(t, ast.Tuple) else [t]):
                if (a := _self_attr(e)) is not None:
                    out.append((a, n.lineno))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _MUTATORS \
                and (a := _self_attr(n.func.value)) is not None:
            out.append((a, n.lineno))
    return out


def _param_values(b: "_Builder") -> None:
    """``status-value`` sites for status fields written from a parameter (``self.state = state``): one per
    call of the writing method, with the literal it passes, or an empty value when it passes none."""
    for fq, param, key, module, rel, line in b.param_writes:
        fn = b.function_nodes[fq]
        cls, name = fq.rsplit(".", 1)
        positional = [a.arg for a in fn.args.posonlyargs + fn.args.args]
        method = b.symbols.get(fq) is not None and b.symbols[fq].kind == "method"
        pos = positional.index(param) - (1 if method else 0) if param in positional else -1
        calls = [c for c in b.calls if c[0] == name and c[1] in (None, cls)]
        for _, _, args, kwargs, cmod, crel, cline in calls:
            value = kwargs[param] if param in kwargs else (args[pos] if 0 <= pos < len(args) else None)
            b.sites.append(Site("status-value", module, fq, crel, cline, key, value or ""))
        if not calls:
            b.sites.append(Site("status-value", module, fq, rel, line, key, ""))


def _where_note(where: str) -> str:
    """``cols|col=literal,...`` for a WHERE clause: the columns compared with a parameter, and the
    columns pinned to a literal (``status = 'todo'``), which narrow what the read assumes."""
    params = sorted({c.lower().split(".")[-1] for c in
                     re.findall(r"([\w.]+)\s*=\s*(?:\?|%s|%\(\w+\)s|:\w+)", where)})
    lits = sorted({f"{c.lower().split('.')[-1]}={v}" for c, v in re.findall(r"([\w.]+)\s*=\s*'([^']*)'", where)})
    return ",".join(params) + ("|" + ",".join(lits) if lits else "")


def _named_queries(root: Path) -> dict[str, str]:
    """Named SQL queries kept in .sql files: ``-- name --`` blocks or
    ``-- name: x`` (aiosql/yesql). Code that passes ``queries["name"]`` runs that SQL."""
    out: dict[str, str] = {}
    for f in sorted(root.rglob("*.sql")):
        rel = f.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        heads = list(re.finditer(r"^--\s*(?:name:\s*)?([a-z_][a-z0-9_]*)\s*(?:--)?\s*$", text, re.M | re.I))
        for i, h in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            body = "\n".join(l for l in text[h.end():end].splitlines() if not l.strip().startswith("--")).strip()
            if body:
                out.setdefault(h.group(1), body)
    return out


def _is_container(value) -> bool:
    if isinstance(value, (ast.Dict, ast.List, ast.Set)):
        return True
    if isinstance(value, ast.Call):
        return _call_name(value.func).split(".")[-1] in _CONTAINERS
    return False


def _call_name(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Call):
        return _call_name(node.func)
    return ""


_OVERLOAD = {"overload", "typing.overload", "typing_extensions.overload", "t.overload"}


def is_overload(node) -> bool:
    """Is a def decorated ``@overload`` (``typing.overload``, ``typing_extensions.overload``)?"""
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
        _call_name(d) in _OVERLOAD for d in node.decorator_list)


def overload_stubs(nodes) -> set[int]:
    """The ids of the ``@overload`` stubs among one block's statements that have an implementation: a later
    def of the same name in the block without ``@overload``. Such a stub is a type
    declaration, not a definition: symbol lookup, ``within`` resolution, call targets and ``function_at`` all
    name the implementation. Stubs with no implementation (a ``Protocol`` class, a stub file) are kept. The code
    index's own ``symbols`` need no filter: the implementation comes last and replaces the stubs' entries."""
    out: set[int] = set()
    pending: dict[str, list[int]] = {}
    for n in nodes:
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if is_overload(n):
            pending.setdefault(n.name, []).append(id(n))
        else:
            out.update(pending.pop(n.name, []))
    return out


def tree_overload_stubs(tree) -> set[int]:
    """``overload_stubs`` over every statement block of a tree."""
    out: set[int] = set()
    for n in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(n, field, None)
            if isinstance(block, list):
                out |= overload_stubs(block)
    return out


def _string(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "?" for v in node.values)
    return None


def _literal(node) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, bool)):
        return str(node.value)
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


class _Builder:
    def __init__(self, root: Path):
        self.root = root
        self.symbols: dict[str, Symbol] = {}
        self.sites: list[Site] = []
        self.trees: dict[str, ast.Module] = {}
        self.function_nodes: dict[str, ast.AST] = {}
        self.consumers: list[tuple] = []
        self.named_queries: dict[str, str] = _named_queries(root)
        self.param_writes: list[tuple] = []      # (function, parameter, status key, module, file, line)
        self.calls: list[tuple] = []             # (name, self's class or None, args, kwargs, module, file, line)
        self.py2_files: dict[str, dict] = {}
        self.py2_texts: dict[str, str] = {}


def _resolve_import(name: str, local_files: dict[str, str], local_top: set[str]) -> tuple[str, str]:
    """('local', module) | ('missing', name) | ('external', top). ``name`` must be a module name."""
    if name in local_files:
        return "local", local_files[name]
    top = name.split(".")[0]
    if top in local_top:
        return "missing", name
    return "external", top


def _estimate_files(srcs: list[Path]) -> int:
    """Cheap pre-flight count of the ``.py`` files ``_walk`` would read: its skip/hidden/test-name
    filters, no reads. A test-named module the program imports is missed (``_walk`` keeps those): a
    slight underestimate, and the watchdog still guards the grind."""
    n = 0
    for src in srcs:
        for p in src.rglob("*.py"):
            rel = p.relative_to(src)
            if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
                continue
            if is_test_module(p):
                continue
            n += 1
    return n


@heavy
def build_index(root: str | Path) -> CodeIndex:
    root = Path(root).resolve()
    srcs = _source_roots(root)
    budget = memguard.file_budget()
    if budget is not None:
        n = _estimate_files(srcs)
        if n > budget:
            raise memguard.TreeTooLarge(n, budget, memguard.limit_mb())
    b = _Builder(root)
    modules: dict[str, Module] = {}
    dotted_to_module: dict[str, str] = {}   # any dotted file or package name -> owning module
    file_info = []
    for src in srcs:
        for f in _walk(src):
            rel = f.relative_to(root).as_posix()
            module, mpath = _package_of(src, f)
            dotted = _dotted(src, f)
            mod = modules.setdefault(module, Module(module, mpath.relative_to(root).as_posix()))
            mod.files.append(rel)
            dotted_to_module[dotted] = module
            file_info.append((f, rel, module, dotted))
    local_top = {d.split(".")[0] for d in dotted_to_module}

    imports: dict[str, set[str]] = {m: set() for m in modules}
    file_imports: dict[str, set[str]] = {d: set() for _, _, _, d in file_info}
    external: dict[str, set[str]] = {m: set() for m in modules}
    known = set(dotted_to_module)
    absolute: set[str] = set()
    rel_of = {d: (f, rel) for f, rel, _, d in file_info}
    sibling_trees: dict[str, ast.Module | None] = {}

    def module_tree(d: str) -> ast.Module | None:
        """A project module's tree for the implicit-import rule: parsed on demand, through the Python 2
        rewrite when needed; None when it cannot be parsed (unknowable: the implicit reading stays)."""
        if d not in sibling_trees:
            t = None
            if d in rel_of:
                fp, r = rel_of[d]
                try:
                    text = fp.read_text(errors="replace")
                except OSError:
                    sibling_trees[d] = None      # dangling symlink, permissions: unknowable, like unparsed
                    return None
                try:
                    t = parse_quiet(text, filename=r)
                except (SyntaxError, ValueError):
                    with quiet_compile():
                        p2 = _py2.parse(text, filename=r)
                    t = p2.tree if p2 is not None else None
            sibling_trees[d] = t
        return sibling_trees[d]
    for i, (f, rel, module, dotted) in enumerate(file_info):
        if i % 64 == 0:
            memguard.check()  # refuse a crossed ceiling mid-parse instead of at the end
        try:
            original = source = f.read_text(errors="replace")
        except OSError as exc:
            # unreadable (a dangling symlink, permissions): reported like an unparseable file, never
            # a crash of the whole index (a project may ship dangling module-alias symlinks)
            b.sites.append(Site("unparsed-file", module, dotted, rel, 0, "", f"unreadable: {exc}"))
            b.trees[rel] = ast.parse("")
            continue
        try:
            tree = parse_quiet(source, filename=rel)
        except (SyntaxError, ValueError) as exc:
            # code this Python cannot parse: Python 2 syntax gets a line-preserving rewrite (index/py2.py) and a
            # second parse; a file that still fails is reported, never a crash of the whole index, and
            # contributes nothing else
            with quiet_compile():
                p2 = _py2.parse(source, filename=rel)
            if p2 is None:
                b.sites.append(Site("unparsed-file", module, dotted, rel, getattr(exc, "lineno", 0) or 0, "",
                                    str(getattr(exc, "msg", exc))))
                b.trees[rel] = ast.parse("")
                continue
            tree, source = p2.tree, p2.text
            b.py2_files[rel] = p2.record()
            b.py2_texts[rel] = source
        else:
            # parsed, but maybe only because Python 3.14 (PEP 758) reads Python 2's ``except X, e:`` as a tuple
            # of exception types: rewrite the binding form and parse again
            with quiet_compile():
                p2 = _py2._pep758(source, tree, rel)
            if p2 is not None:
                tree, source = p2.tree, p2.text
                b.py2_files[rel] = p2.record()
                b.py2_texts[rel] = source
        b.trees[rel] = tree
        is_pkg = f.name == "__init__.py"
        is_abs = _py2.has_absolute_import(tree)
        if is_abs:
            absolute.add(rel)

        def implicit(name: str, names: "list[str] | None" = None, alias: str | None = None) -> str:
            # only when the implicit reading would work (the sibling binds what is imported)
            def works(sibling: str) -> bool:
                return _py2.implicit_import_works(sibling, name, names, alias, known, module_tree,
                                                  None if names is not None else tree)
            return _py2.implicit_relative(name, dotted, is_pkg, known, is_abs, works)
        # the ``async-await-names`` rewrite renamed ``async`` to ``async_`` in import paths too (``from
        # rpyc.core.async import ...``): an import resolves, and a missing one is reported, by its original name
        back = {new: old for old, new in (b.py2_files.get(rel, {}).get("renames") or {}).items()}

        def unrenamed(name: str) -> str:
            return ".".join(back.get(p, p) for p in name.split(".")) if back and name else name

        def pick(*names: str) -> str:
            """The first of ``names`` that is a module of the clone; else the original (last) one."""
            return next((x for x in names if x in dotted_to_module), names[-1])
        # imports only a type checker runs (``if TYPE_CHECKING:``) are not run-time dependencies
        type_only = {id(m) for n in ast.walk(tree) if isinstance(n, ast.If)
                     and _call_name(n.test).split(".")[-1] == "TYPE_CHECKING" for m in ast.walk(n)}
        for node in ast.walk(tree):
            if id(node) in type_only:
                continue
            # (kind, target) per imported module: ``import a.b`` names a module exactly;
            # ``from a.b import c`` names module a.b.c if it exists, else a symbol of a.b
            resolved: list[tuple[str, str]] = []
            files_hit: list[str] = []
            if isinstance(node, ast.Import):
                names = [pick(implicit(a.name, alias=a.asname), implicit(unrenamed(a.name), alias=a.asname))
                         for a in node.names]
                resolved = [_resolve_import(x, dotted_to_module, local_top) for x in names]
                files_hit = [x for x in names if x in dotted_to_module]
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if not node.level:
                    imported = [a.name for a in node.names]
                    base = pick(implicit(mod, imported), implicit(unrenamed(mod), imported))
                else:
                    pkg_parts = dotted.split(".") if is_pkg else dotted.split(".")[:-1]
                    up = pkg_parts[:len(pkg_parts) - (node.level - 1)] if node.level > 1 else pkg_parts
                    base = pick(*(".".join(up + ([m] if m else [])) for m in (mod, unrenamed(mod))))
                for a in node.names:
                    sub = pick(f"{base}.{a.name}", f"{base}.{unrenamed(a.name)}") if base else a.name
                    if sub in dotted_to_module:
                        resolved.append(("local", dotted_to_module[sub]))
                        files_hit.append(sub)
                    else:
                        resolved.append(_resolve_import(base, dotted_to_module, local_top))
                        if base in dotted_to_module:
                            files_hit.append(base)
            else:
                continue
            file_imports[dotted] |= {x for x in files_hit if x != dotted}
            for kind, what in sorted(set(resolved)):
                if kind == "local" and what != module:
                    imports[module].add(what)
                elif kind == "external" and what not in sys.stdlib_module_names:
                    external[module].add(what)
                elif kind == "missing":
                    b.sites.append(Site("missing-import", module, dotted, rel, node.lineno, what))
        _register_functions(b, tree, dotted)
        v = _FileVisitor(b, module, dotted, rel, source)
        b.symbols[dotted] = Symbol(dotted, "module", module, rel, 1, len(source.splitlines()) or 1, _digest(original))
        v.visit(tree)
        for name in sorted(v.globals_):
            if any(s.kind == "state-write" and s.target == f"{dotted}.{name}" for s in b.sites):
                node = next(n for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))
                            and any(isinstance(t, ast.Name) and t.id == name
                                    for t in (n.targets if isinstance(n, ast.Assign) else [n.target])))
                b.sites.append(Site("in-process-state", module, dotted, rel, node.lineno, f"{dotted}.{name}",
                                    "cache" if "cache" in name.lower() else "container"))

    _param_values(b)
    for module, rel, line, func, dotted, hname in b.consumers:
        target = b.function_nodes.get(f"{dotted}.{hname}")
        note = "unresolved handler"
        if target is not None:
            src = b.py2_texts.get(rel) or (b.root / rel).read_text(errors="replace")
            text = (source_segment(src, target) or "").lower()
            note = ("keyed" if ("idempot" in text or "dedup" in text) else "unkeyed") + \
                   (", acks" if ".ack(" in text else "")
        b.sites.append(Site("consumer", module, func, rel, line, f"{dotted}.{hname}", note))

    for mod in modules.values():
        mod.files.sort()
        mod.exported = _exported(mod, b)
    graph = {m: sorted(v) for m, v in sorted(imports.items())}
    # Django models and ORM calls, Celery tasks (index/django.py)
    from .django import django_models as _django_models, orm_sites as _orm_sites
    parsed = [(module, dotted, rel, b.trees[rel]) for _, rel, module, dotted in file_info if rel in b.trees]
    dj = _django_models([(rel, dotted, tree) for _, dotted, rel, tree in parsed])
    _orm_sites(parsed, dj, lambda *a: b.sites.append(Site(*a)))
    # SQLAlchemy models and .one() lone-reads (index/sqla.py)
    from .sqla import orm_sites as _sqla_sites, sqla_models as _sqla_models
    sq = _sqla_models([(rel, dotted, tree) for _, dotted, rel, tree in parsed])
    _sqla_sites(parsed, sq, lambda *a: b.sites.append(Site(*a)))
    sites = sorted(set(b.sites), key=lambda s: (s.kind, s.module, s.file, s.line, s.target, s.note, s.function))
    bundles = _package_bundles(list(modules), {d: sorted(v) for d, v in file_imports.items()}, dotted_to_module)
    return CodeIndex(root, dict(sorted(modules.items())), graph, bundles, dict(sorted(b.symbols.items())),
                     sites, {m: sorted(v) for m, v in sorted(external.items())},
                     py2_files=dict(sorted(b.py2_files.items())),
                     dotted={rel: d for _, rel, _, d in file_info}, absolute_import=absolute,
                     _py2_texts=b.py2_texts, django_models=dj, sqla_models=sq)


def _register_functions(b: _Builder, tree: ast.Module, dotted: str) -> None:
    def walk(nodes, prefix):
        for n in nodes:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                b.function_nodes[f"{prefix}.{n.name}"] = n
                walk(n.body, f"{prefix}.{n.name}")
            elif isinstance(n, ast.ClassDef):
                walk(n.body, f"{prefix}.{n.name}")
    walk(tree.body, dotted)


def _exported(mod: Module, b: _Builder) -> list[str]:
    """Public functions and public methods of public classes, limited by ``__all__`` when declared."""
    init = next((f for f in mod.files if f.endswith("__init__.py")), None)
    declared = None
    if init:
        for node in b.trees[init].body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
                if isinstance(node.value, (ast.List, ast.Tuple)):
                    declared = {e.value for e in node.value.elts if isinstance(e, ast.Constant)}
    out = []
    for name, s in b.symbols.items():
        if s.module != mod.name or s.kind not in ("function", "method"):
            continue
        rel_parts = name.split(".")
        leaf = rel_parts[-1]
        if leaf.startswith("_"):
            continue
        file_stem = Path(s.file).stem
        if file_stem.startswith("_") and file_stem != "__init__":
            continue
        if s.kind == "method":
            cls = rel_parts[-2]
            if cls.startswith("_") or (declared is not None and cls not in declared):
                continue
        elif declared is not None and leaf not in declared:
            continue
        # nested functions are not operations
        parent = ".".join(rel_parts[:-1])
        if parent in b.symbols and b.symbols[parent].kind in ("function", "method"):
            continue
        out.append(name)
    return sorted(out)


def _bundles(graph: dict[str, list[str]]) -> list[tuple[str, ...]]:
    """Tarjan's strongly connected components, each sorted, listed in name order."""
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = [0]

    def strong(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in graph.get(v, []):
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            out.append(tuple(sorted(comp)))

    sys.setrecursionlimit(max(sys.getrecursionlimit(), 10000))
    for v in sorted(graph):
        if v not in index:
            strong(v)
    return sorted(out)


def _package_bundles(modules: list[str], file_graph: dict[str, list[str]],
                     module_of: dict[str, str]) -> list[tuple[str, ...]]:
    """Packages merged only where their files import each other in a loop.

    A cycle between packages that exists only at package level — package A's hub file
    imports package B, and B's files import A's leaf utilities — is not a cycle: each side
    can be specified without the other. So bundles come from the strongly connected
    components of the *file* graph, lifted to the packages those files belong to.
    """
    parent = {m: m for m in modules}

    def find(m):
        while parent[m] != m:
            parent[m] = parent[parent[m]]
            m = parent[m]
        return m
    for comp in _bundles(file_graph):
        pkgs = sorted({module_of[f] for f in comp})
        for other in pkgs[1:]:
            parent[find(other)] = find(pkgs[0])
    groups: dict[str, list[str]] = {}
    for m in modules:
        groups.setdefault(find(m), []).append(m)
    return sorted(tuple(sorted(g)) for g in groups.values())


def bundle_name(bundle: tuple[str, ...]) -> str:
    return "+".join(bundle)

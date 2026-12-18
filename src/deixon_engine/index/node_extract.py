"""The in-process Node.js extractor (tree-sitter grammars, zero toolchain).

Parses a tree's JS/TS with pinned grammars and emits raw v2 rows.
Design notes:

- Every v0 row is syntactic: Node's concurrency primitives are
  name-identified stdlib (``Worker``, ``SharedArrayBuffer``,
  ``Atomics``, ``MessageChannel``), so no type checker is needed.
  The TS API stays the recorded precision-upgrade path.
- Shared memory is ``SharedArrayBuffer`` contents, period: workers
  run separate isolates (only SAB is shared; transferred buffers
  move), and the main thread is run-to-completion, so module-scope
  state never races across threads. The extractor emits SAB allocs,
  views and ops as rows; ``facts/raw.py`` links them into shared
  states and gates race pairing to SAB-anchored states.
- Call targets resolve same-module + import/export-map only;
  unresolvable sites are counted, never guessed.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
from pathlib import Path

from .node import NODE_SOURCE_SUFFIXES

PINS = {"tree-sitter": "0.26.1", "tree-sitter-javascript": "0.25.0",
        "tree-sitter-typescript": "0.23.2"}


class NodeExtractError(ValueError):
    pass

EXCLUDE_DIRS = frozenset({"node_modules", "__pycache__", "__tests__", "coverage", "dist", "build",
                          "testdata", "test", "tests", "examples", "benchmarks"})  # test/ + examples/ lookalikes
                          # (SharedArrayBuffer/message decoys in test and example code) never ship; detection still counts
                          # them as Node code for classification (is_node_tree is unchanged)

_PARSERS: dict[str, object] = {}


def _parsers_for(suffix: str):
    """A cached tree-sitter Parser for ``suffix`` (KeyError: not a source suffix)."""
    import tree_sitter
    import tree_sitter_javascript as tsjs
    import tree_sitter_typescript as tsts
    if suffix in (".js", ".mjs", ".cjs"):
        key, lang = "js", tree_sitter.Language(tsjs.language())
    elif suffix in (".ts", ".mts", ".cts"):
        key, lang = "ts", tree_sitter.Language(tsts.language_typescript())
    elif suffix in (".jsx", ".tsx"):
        key, lang = "tsx", tree_sitter.Language(tsts.language_tsx())
    else:
        raise KeyError(suffix)
    if key not in _PARSERS:
        _PARSERS[key] = tree_sitter.Parser(lang)
    return _PARSERS[key]


def _excluded(rel: str) -> bool:
    p = Path(rel)
    if any(part in EXCLUDE_DIRS or part.startswith(".") for part in p.parts[:-1]):
        return True
    name = p.name
    if name.endswith((".d.ts", ".min.js", ".map")):
        return True
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return ".test." in name or ".spec." in name or stem.endswith((".test", ".spec"))


def iter_files(root: str | Path) -> list[str]:
    """Project JS/TS rel paths, pruned + sorted (deterministic)."""
    root = Path(root)
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS and not d.startswith("."))
        for f in sorted(filenames):
            if f.endswith(NODE_SOURCE_SUFFIXES) and not _excluded(os.path.join(os.path.relpath(dirpath, root), f)):
                out.append(os.path.join(os.path.relpath(dirpath, root), f).replace("./", ""))
    return sorted(out)


def module_key(rel: str) -> str:
    """Dotted module for ``rel`` (slashes to dots, extension dropped)."""
    stem = rel.rsplit(".", 1)[0]
    return stem.replace("/", ".").replace("\\", ".")


_MEMBER_SEPS = (".", "?.", "?", "optional_chain")
_IDENT_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*\Z")
_SUBSCRIPT_SEPS = ("[", "]", "?.", "?", "optional_chain")
_ATTR = ("property_identifier", "identifier", "private_property_identifier")


def _text(n, src: bytes) -> str:
    return src[n.start_byte:n.end_byte].decode("utf-8", "replace")


def _line(n) -> int:
    return n.start_point[0] + 1


def _key(n):
    """Identity for tree-sitter nodes (proxies: ``id()``/``is`` are unstable across traversals)."""
    return (n.start_byte, n.end_byte, n.type)


def _same(a, b) -> bool:
    return a is b or _key(a) == _key(b)


def _end_line(n) -> int:
    return n.end_point[0] + 1


def _digest_span(src: bytes, n) -> str:
    return hashlib.sha256(src[n.start_byte:n.end_byte]).hexdigest()[:16]


def _walk(n):
    """A node and every descendant (ERROR subtrees skipped by callers)."""
    yield n
    for c in n.children:
        yield from _walk(c)


def _named(n, *types):
    return [c for c in n.children if c.type in types]


def _field(n, name: str):
    try:
        return n.child_by_field_name(name)
    except (AttributeError, ValueError):
        return None


def _ceff(n):
    """Children minus extras (comments), positionally stable."""
    return [c for c in n.children if not c.is_extra]


def _kids(n, *types):
    return [c for c in _ceff(n) if c.type in types]


def _one(n, *types):
    xs = _kids(n, *types)
    return xs[0] if xs else None


def _head(n):
    cs = _ceff(n)
    return cs[0] if cs else None


def _last(n):
    cs = _ceff(n)
    return cs[-1] if cs else None


def _unwrap(n):
    """See through transparent wrappers (casts, non-null, parens) to the value expression."""
    while n is not None and n.type in ("as_expression", "satisfies_expression",
                                       "non_null_expression", "parenthesized_expression"):
        if n.type == "parenthesized_expression":
            named = [c for c in _ceff(n) if c.is_named]
            n = named[0] if named else None
        else:
            n = _head(n)
    return n


def _ident(n, src: bytes) -> str | None:
    if n is not None and n.type in ("identifier", "property_identifier", "type_identifier",
                                    "private_property_identifier", "shorthand_property_identifier_pattern"):
        return _text(n, src)
    return None


def _pattern_names(n, src: bytes) -> set[str]:
    """Bound names of a declarator/parameter pattern (identifiers, nesting, defaults, rest)."""
    out = set()
    for d in _walk(n):
        if d.type == "identifier" and d.parent is not None and d.parent.type not in (
                "member_expression", "subscript_expression", "call_expression", "new_expression",
                "pair", "assignment_expression", "augmented_assignment_expression"):
            out.add(_text(d, src))
        elif d.type == "shorthand_property_identifier_pattern":
            out.add(_text(d, src))
    return out


def _pattern_names_ordered(n, src: bytes) -> list[str]:
    """Bound names in source order (for positional threading; the set decides, order positions)."""
    names = _pattern_names(n, src)
    out: list[str] = []
    for d in _walk(n):
        t = _text(d, src)
        if d.type == "identifier" and t in names and t not in out:
            out.append(t)
    return out


def _fn_param_info(n, src: bytes) -> tuple[list[str], list[tuple[str, int, str | None]], dict[str, str]]:
    """(names, slots, annots) for a function node, paren-less arrows included (``x => …``
    carries its parameter as a direct identifier child, not a ``formal_parameters`` node —
    missing it mis-scoped the body and mis-bound closure captures)."""
    params = _one(n, "formal_parameters")
    if params is not None:
        return (sorted(_pattern_names(params, src)), _param_slots(params, src),
                _param_types(params, src))
    if n.type == "arrow_function":
        pre = []
        for c in n.children:
            if c.type == "=>":
                break
            if c.is_named and c.type != "async":
                pre.append(c)
        if len(pre) == 1 and pre[0].type == "identifier":
            nm = _text(pre[0], src)
            return [nm], [(nm, 0, None)], {}
    return [], [], {}


def _param_types(n, src: bytes) -> dict[str, str]:
    """{param: annotated type text} for simply-annotated params (a bare name, or a union whose only
    non-null member is one). Destructured/rest patterns and generics stay untyped here."""
    out: dict[str, str] = {}
    for c in [c for c in _ceff(n) if c.is_named]:
        pat = c
        while pat.type in ("required_parameter", "optional_parameter"):
            inner = next((x for x in _ceff(pat) if x.is_named), None)
            if inner is None:
                break
            pat = inner
        if pat.type == "assignment_pattern":
            pat = _head(pat) or pat
        if pat is None or pat.type != "identifier":
            continue
        ann = next((x for x in _ceff(c) if x.type == "type_annotation"), None)
        if ann is None:
            continue
        t = next((x for x in _ceff(ann) if x.is_named), None)
        if t is None:
            continue
        if t.type == "type_identifier":
            out[_text(pat, src)] = _text(t, src)
        elif t.type == "union_type":
            alts = [x for x in _ceff(t) if x.is_named]
            names = [_text(x, src) for x in alts if x.type == "type_identifier"]
            nulls = [x for x in alts if x.type in ("literal_type", "predefined_type")]
            if len(names) == 1 and len(names) + len(nulls) == len(alts):
                out[_text(pat, src)] = names[0]
    return out


def _param_slots(n, src: bytes) -> list[tuple[str, int, str | None]]:
    """(name, positional index, object key or None) per bound param, in source order. Destructured
    object params share their pattern's index and match call-site object keys; rest params get index -1
    (no fixed position: skipped by threading)."""
    out: list[tuple[str, int, str | None]] = []
    for i, c in enumerate([c for c in _ceff(n) if c.is_named]):
        pat = c
        while pat.type in ("required_parameter", "optional_parameter"):
            inner = next((x for x in _ceff(pat) if x.is_named), None)
            if inner is None:
                break
            pat = inner
        if pat.type == "assignment_pattern":
            pat = _head(pat) or pat
        if pat.type == "rest_pattern":
            continue
        if pat.type == "object_pattern":
            for p in _ceff(pat):
                if p.type in ("pair", "pair_pattern"):
                    named = [x for x in _ceff(p) if x.is_named]
                    if len(named) >= 2 and named[0].type in ("property_identifier", "identifier", "string"):
                        key = _text(named[0], src).strip("\"'")
                        for v in _pattern_names_ordered(named[-1], src):
                            out.append((v, i, key))
                elif p.type == "shorthand_property_identifier_pattern":
                    nm = _text(p, src)
                    out.append((nm, i, nm))
        else:
            for v in _pattern_names_ordered(pat, src):
                out.append((v, i, None))
    return out


class _File:
    """One parsed file: functions, classes, imports/exports, module lets."""

    def __init__(self, rel: str, src: bytes, tree, module: str):
        self.rel, self.src, self.tree, self.module = rel, src, tree, module
        self.functions: list[dict] = []       # {name, q, node, kind, class, params, async, generator, start, end}
        self.classes: list[dict] = []         # {name, q, node, bases, start, end, fields, methods}
        self._fields: dict[str, dict] = {}  # classq -> {field: terminal kind} (thread_flows fills)
        self._by_q: dict[str, dict] | None = None  # q -> record, built on first scope walk
        self.imports: list[dict] = []         # {source, names: {local: imported}, side_effect, re_export?}
        self.aliases: dict[str, str] = {}     # import-alias local -> aliased text (opaque file-local value)
        self.exports: dict[str, str] = {}     # exported -> local q-name or same-module name
        self.lets: dict[str, int] = {}         # module-scope bindings -> first binding line
        self._consts: dict[str, tuple[str, str]] = {}  # module const -> ("str", v)|("for", d)|("bare", name)
        self._binds_symbol: bool = False      # module binds its own Symbol: Symbol.* never folds
        self.deferred: list[dict] = []        # {kind, callback q, scheduler q, line} edges
        self.removals: list[dict] = []        # {method, recv, event, handler q, scheduler q, line}
        self.destroys: list[dict] = []        # {method, recv, has_callback, scheduler q, line}
        self._pending: list[tuple] = []       # (name, node, fn q, rw) in-scope refs, resolved post-pass
        self._bind_cache = None               # binder caches (nodekeyed; reset with _by_q)
        self._ctors: set[str] = set()         # constructor row qs (marked pre-walk)
        self._xrefs: set[str] = set()         # imported locals used with new/instanceof
        self.guard_rows: list[dict] = []      # path-guard rows (collect_guards fills)
        self._registry: dict[str, "_File"] = {}
        self._collect()
        self.collect_requires()
        root = self.tree.root_node
        has_await = any(d.type == "await_expression" for d in _walk(root)
                        if not any(a.type in self._FN_TYPES for a in self._ancestors_of(d, root)))
        self.functions.append({"name": "$init", "q": f"{self.module}.$init", "node": root, "kind": "func",
                               "class": "", "params": [], "async": has_await, "generator": False,
                               "start": 1, "end": _end_line(root)})
        self.iife_exports()
        self.sweep_nested()
        self.collect_guards()

    def fn_row(self, f: dict) -> dict:
        return {"q": f["q"], "file": self.rel, "module": self.module, "start": f["start"], "end": f["end"],
                "kind": "constructor" if f["kind"] == "constructor" else "method",
                "class": f["class"], "public": self._is_public(f),
                "static": False, "abstract": False, "params": f["params"], "recv": "",
                "async": f["async"], "generator": f["generator"], "awaits": f.get("awaits", []),
                "deferred": f.get("deferred", False),
                "digest": _digest_span(self.src, f["node"]),
                "calls": f.get("calls", []), "accesses": f.get("accesses", []), "acquires": [],
                "synchronized": False, "anon_type": None, "returns_new": False, "returns_new_classes": [],
                "returns_self": False, "publishes_self": False,
                "throws": False, "throw_lines": [], "tries": [],
                "switch_points": [], "handoffs": [], "blocking": [], "blocks_via": [],
                "entry_locks": []}

    def _is_public(self, f: dict) -> bool:
        if f["class"]:
            segs = f["class"].split(".")[1:] if f.get("_linked") else \
                [f["class"].rsplit(".", 1)[-1]]     # linked rows: any owner segment exported
            return any(s in self.exports or any(v == s for v in self.exports.values()) for s in segs)
        return f["name"] in self.exports or any(v == f["name"] for v in self.exports.values())

    def class_row(self, c: dict) -> dict:
        return {"name": c["q"], "file": self.rel, "module": self.module, "kind": "class",
                "public": c["name"] in self.exports, "abstract": c["abstract"],
                "bases": c["bases"], "lib_ancestors": [], "start": c["start"], "end": c["end"],
                "digest": _digest_span(self.src, c["node"]),
                "fields": [{"name": fd["name"], "line": fd["line"], "type": fd["type"],
                            "type_args": [], "static": fd["static"], "final": False, "volatile": False,
                            "init": "", "assigned": []} for fd in c["fields"]]}

    def _registry_spec(self, spec: str) -> str | None:
        """An import specifier's in-tree module key, else None (external/bare package). Directory
        imports resolve to their ``index`` module (``./worker_pool`` -> ``./worker_pool/index``)."""
        if not spec.startswith("."):
            return None
        cand = posixpath.normpath(posixpath.join(posixpath.dirname(self.rel), spec))
        return self._registry_rel(cand) or self._registry_rel(cand + "/index")

    def _registry_rel(self, rel: str) -> str | None:
        """An in-tree rel path's (or extensionless stem's) module key, else None."""
        for mod, f in self._registry.items():
            if f.rel == rel or f.rel.rsplit(".", 1)[0] == rel:
                return mod
        return None

    # -- structure ----------------------------------------------------------

    def _q(self, *parts: str) -> str:
        return ".".join([self.module, *[p for p in parts if p]])

    def _collect(self):
        root = self.tree.root_node
        self._consts = self._build_consts(root)
        for stmt in root.children:
            self._top(stmt, None)

    def _plain_string(self, n) -> str | None:
        """A plain string literal's value, else None (no templates, no escapes)."""
        if n is None or n.type != "string":
            return None
        t = _text(n, self.src)
        if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" and "\\" not in t:
            return t[1:-1]
        return None

    def _call_parts(self, n):
        """(receiver-text, single-plain-string-arg) for a call, else (None, None)."""
        if n is None or n.type != "call_expression":
            return None, None
        kids = [c for c in _ceff(n) if c.is_named]
        fn = kids[0] if kids and kids[0].type != "arguments" else None
        args = _one(n, "arguments")
        arg = None
        if args is not None:
            named = [c for c in _ceff(args) if c.is_named]
            arg = named[0] if len(named) == 1 else None
        if fn is None:
            return None, None
        if fn.type == "identifier":
            return _text(fn, self.src), self._plain_string(arg)
        if fn.type == "member_expression":
            return _text(fn, self.src).replace(" ", ""), self._plain_string(arg)
        return None, None

    def _build_consts(self, root) -> dict[str, tuple[str, str]]:
        """Module top-level ``const`` bindings with static key values: strings fold to the
        literal, ``Symbol.for(d)`` to its registry key, bare ``Symbol()`` to the const's own
        identity (unique per evaluation — never the description). First binding wins.
        ``export const`` counts (unwrapped); a module binding its own ``Symbol`` folds no
        ``Symbol.*`` call (shadowed registry)."""
        out: dict[str, tuple[str, str]] = {}
        lexes = []
        for stmt in root.children:
            if stmt.type == "lexical_declaration":
                lexes.append(stmt)
            elif stmt.type == "export_statement":
                lexes.extend(c for c in stmt.children if c.type == "lexical_declaration")
        self._binds_symbol = any(
            (_head(d) is not None and _head(d).type == "identifier"
             and _text(_head(d), self.src) == "Symbol")
            for lex in lexes for d in _kids(lex, "variable_declarator"))
        for lex in lexes:
            if not any(c.type == "const" for c in lex.children):
                continue
            for d in _kids(lex, "variable_declarator"):
                nm = _head(d)
                if nm is None or nm.type != "identifier":
                    continue
                name = _text(nm, self.src)
                if name in out:
                    continue
                rest = _ceff(d)[1:]
                value = next((c for c in rest if c.type not in ("=", "type_annotation")), None)
                lit = self._plain_string(_unwrap(value))
                if lit is not None:
                    out[name] = ("str", lit)
                    continue
                if self._binds_symbol:
                    continue
                recv, desc = self._call_parts(_unwrap(value))
                if recv == "Symbol.for" and desc is not None:
                    out[name] = ("for", desc)
                elif recv == "Symbol":
                    out[name] = ("bare", name)
        return out

    def _symbol_shadowed(self, scope) -> bool:
        """Whether ``Symbol`` is shadowed where it stands: a param/local/import/class binding
        (the stdlib global itself never shadows — it *is* the registry). Dict scopes carry
        binding kinds; sets (ctor scan) carry shadowing names only."""
        if self._binds_symbol:
            return True
        if not scope:
            return False
        if isinstance(scope, dict):
            return scope.get("Symbol", "global") != "global"
        return "Symbol" in scope

    def _safe_literal(self, lit: str | None) -> str | None:
        """A string key that cannot merge with a symbol canonical: literals spelling the
        symbol (or escape) namespace escape with a ``str:`` prefix; one level, everything
        else untouched."""
        if lit is not None and (lit.startswith("symbol:") or lit.startswith("str:")):
            return f"str:{lit}"
        return lit

    def _const_key(self, expr, scope) -> str | None:
        """Canonical name for a computed key, else None (resolve-or-silent).

        String literals fold to the literal; module consts fold through the table
        (registry ``Symbol.for(d)`` → ``symbol:for:d`` — exact, same symbol; bare
        ``Symbol()`` → ``symbol:bare:<ConstName>`` — const identity, never the
        description, since each evaluation is unique). Inline bare ``Symbol()``,
        numbers, shadowed names and anything dynamic stay unresolvable.
        ``__proto__`` and friends are NOT special-cased (unmodelled-prototype,
        same as dotted access).
        """
        expr = _unwrap(expr)
        if expr is None:
            return None
        if expr.type == "string":
            return self._safe_literal(self._plain_string(expr))
        if expr.type == "identifier":
            name = _text(expr, self.src)
            if scope and name in scope:
                return None
            hit = self._consts.get(name)
            if hit is None:
                return None
            kind, val = hit
            if kind == "str":
                return self._safe_literal(val)
            if kind == "for":
                return f"symbol:for:{val}"
            return f"symbol:bare:{name}"
        if expr.type == "call_expression":
            if self._symbol_shadowed(scope):
                return None                       # Symbol shadowed: not the registry
            recv, desc = self._call_parts(expr)
            if recv == "Symbol.for" and desc is not None:
                return f"symbol:for:{desc}"
            return None                          # inline bare Symbol(): unique per call
        if expr.type == "member_expression":
            if self._symbol_shadowed(scope):
                return None                       # Symbol shadowed: not the registry
            parts = [c for c in _ceff(expr) if c.type not in _MEMBER_SEPS]
            if len(parts) == 2 and parts[0].type == "identifier" and _text(parts[0], self.src) == "Symbol" \
                    and parts[1].type in _ATTR:
                prop = _text(parts[1], self.src)
                if prop in ("iterator", "asyncIterator"):
                    return f"symbol:{prop}"       # the well-known iterator symbols, by name
            return None
        return None

    def _def_key(self, m) -> str | None:
        """A method/field definition's name: plain identifier, else a resolvable computed key."""
        nm = _ident(_one(m, *_ATTR), self.src)
        if nm is not None:
            return nm
        comp = _one(m, "computed_property_name")
        if comp is None:
            return None
        named = [c for c in _ceff(comp) if c.is_named]
        if len(named) != 1:
            return None
        return self._const_key(named[0], {})

    def _recv_name(self, b0, f, scope, pending_rw) -> str | None:
        """Dotted receiver for a resolved computed key, else None (member-obj rules)."""
        if b0.type == "this" and f["class"]:
            return f["class"]
        r = self._target_state(b0, f, scope, pending_rw)
        if r is None or r[1] == "item":
            return None        # storing through an item: the fallback records the container
        return r[0]

    def _top(self, n, cls: str | None):
        if n.type in ("function_declaration", "generator_function_declaration"):
            name = _ident(_one(n, "identifier"), self.src) or "<anon>"
            self._function(name, n, cls, "func" if cls is None else "method")
        elif n.type in ("lexical_declaration", "variable_declaration"):
            for d in _kids(n, "variable_declarator"):
                self._declarator(d, cls, top=True)
        elif n.type == "class_declaration":
            self._class(n)
        elif n.type == "export_statement":
            self._export(n, cls)
        elif n.type == "import_statement":
            self._import(n)
        elif n.type == "import_alias":
            ids = [c for c in _ceff(n) if c.type == "identifier"]
            if ids:
                self.aliases[_text(ids[0], self.src)] = _text(n, self.src)[:120]
        elif n.type == "expression_statement":
            self._top_expr(_one(n, "assignment_expression", "call_expression"), cls)

    def _function(self, name: str, n, cls: str | None, kind: str, extra_body=None):
        names, slots, annots = _fn_param_info(n, self.src)
        is_async = any(c.type == "async" for c in n.children)
        is_gen = n.type in ("generator_function_declaration", "generator_function")
        q = self._q(cls, name) if cls else self._q(name)
        self.functions.append({"name": name, "q": q, "node": n, "kind": kind,
                               "class": self._q(cls) if cls else "", "enclosing": None,
                               "params": names, "_slots": slots, "_annots": annots,
                               "async": is_async, "generator": is_gen,
                               "start": _line(n), "end": _end_line(n)})
        return q

    def _declarator(self, d, cls: str | None, top: bool):
        name_node = _head(d)
        rest = _ceff(d)[1:]
        value = next((c for c in rest if c.type not in ("=", "type_annotation")), None)
        if name_node is not None and name_node.type == "identifier" and value is not None and value.type in (
                "arrow_function", "function_expression", "generator_function"):
            self._function(_text(name_node, self.src), value, cls, "func")
            return
        val = _unwrap(value) if value is not None else None
        if name_node is not None and name_node.type == "identifier" and val is not None and \
                val.type in ("class_expression", "class"):
            self._class(val, self._class_short(val, _text(name_node, self.src)))  # const X = class
            return
        if top and cls is None and name_node is not None:
            for nm in _pattern_names(name_node, self.src):
                self.lets.setdefault(nm, _line(d))

    def _class_short(self, n, fallback: str) -> str:
        """A class expression's name: its inner name (canonical: ``Q.name``), else the assigned name."""
        return _ident(_one(n, "identifier", "type_identifier"), self.src) or fallback

    def _class(self, n, name: str | None = None):
        name = name if name is not None else _ident(_one(n, "identifier", "type_identifier"), self.src)
        if name is None:
            return
        body = _one(n, "class_body")
        bases, fields, abstract = [], [], False
        her = _one(n, "class_heritage")
        if her is not None:
            clauses = _kids(her, "extends_clause", "implements_clause")
            if clauses:
                for e in clauses:
                    t = _text(e, self.src).replace("extends", "").replace("implements", "").strip()
                    bases.extend(b.strip().split("<", 1)[0] for b in t.split(",") if b.strip())
            else:
                for c in _ceff(her):            # JS shape: `extends <expr>` with no clause wrapper
                    if c.type != "extends" and c.is_named:
                        bases.append(_text(c, self.src).split("<", 1)[0].strip())
        if body is not None:
            for m in body.children:
                if m.type == "method_definition":
                    mn = self._def_key(m) or "<anon>"
                    kind = "constructor" if mn == "constructor" else "method"
                    self._function(mn, m, name, kind)
                elif m.type in ("field_definition", "public_field_definition"):
                    fn = self._def_key(m)
                    if fn is not None:
                        ann = _one(m, "type_annotation")
                        fields.append({"name": fn, "line": _line(m),
                                       "type": _text(ann, self.src).lstrip(": ").strip() if ann is not None else "",
                                       "static": any(c.type == "static" for c in m.children)})
        if body is not None:                    # JS constructor assigns are field declarations
            seen = {f["name"] for f in fields}
            for m in body.children:
                if m.type != "method_definition":
                    continue
                mn = self._def_key(m)
                if mn != "constructor":
                    continue
                params = set(_fn_param_info(m, self.src)[0])
                params.update(self._own_declarators(m))   # body locals shadow too: fields must agree with accesses
                for d in _walk(m):
                    if d.type not in ("assignment_expression", "augmented_assignment_expression"):
                        continue
                    kids = [c for c in _ceff(d) if c.is_named]
                    if not kids:
                        continue
                    fn = None
                    if kids[0].type == "member_expression":
                        parts = [c for c in _ceff(kids[0]) if c.type not in _MEMBER_SEPS]
                        if len(parts) == 2 and parts[0].type == "this" and parts[1].type in _ATTR:
                            fn = _text(parts[1], self.src)
                    elif kids[0].type == "subscript_expression":
                        sub = [c for c in _ceff(kids[0]) if c.type not in _SUBSCRIPT_SEPS]
                        if len(sub) == 2 and sub[0].type == "this":
                            fn = self._const_key(sub[1], params)
                    if fn is not None and fn not in seen:
                        seen.add(fn)
                        fields.append({"name": fn, "line": _line(d), "type": "",
                                       "static": False})
        self.classes.append({"name": name, "q": self._q(name), "node": n, "bases": sorted(set(bases)),
                             "start": _line(n), "end": _end_line(n), "fields": sorted(fields, key=lambda f: f["line"]),
                             "abstract": abstract})

    def _import(self, n):
        req = _one(n, "import_require_clause")
        if req is not None:
            src = next((c for c in _walk(req) if c.type == "string"), None)
            local = _ident(next((x for x in _ceff(req) if x.type == "identifier"), None), self.src)
            if src is not None and local:
                self.imports.append({"source": _text(src, self.src).strip("\"'`"),
                                     "names": {local: "*"}, "side_effect": False})
            return                              # import eq = require(m): the whole module (CJS parity)
        src = next((c for c in n.children if c.type == "string"), None)
        if src is None:
            return
        spec = _text(src, self.src).strip("\"'`")
        names: dict[str, str] = {}
        clause = _one(n, "import_clause")
        if clause is not None:
            for c in _ceff(clause):
                if c.type == "identifier":
                    names[_text(c, self.src)] = "default"
        for c in _walk(n):
            if c.type == "import_specifier":
                ids = [x for x in _ceff(c) if x.type == "identifier"]
                if ids:
                    names[_text(ids[-1], self.src)] = _text(ids[0], self.src)
            elif c.type in ("namespace_import", "default_import"):
                local = _ident(next((x for x in _walk(c) if x.type == "identifier"), None), self.src)
                if local:
                    names[local] = "*" if c.type == "namespace_import" else "default"
        self.imports.append({"source": spec, "names": names, "side_effect": not names})

    def _export(self, n, cls: str | None):
        default = any(c.type == "default" for c in n.children)
        if any(c.type == "=" for c in n.children):
            rhs = next((c for c in _ceff(n) if c.type == "identifier"), None)
            self.exports["default"] = _text(rhs, self.src) if rhs is not None else "?"
            return                              # TS `export = x`: the whole module is x (CJS parity)
        src = next((c for c in n.children if c.type == "string"), None)
        if src is not None:
            self._reexport(n, _text(src, self.src).strip("\"'`"))
            return                              # `export .. from m`: a dependency edge, no local binding
        for c in n.children:
            if c.type in ("function_declaration", "generator_function_declaration", "class_declaration",
                          "lexical_declaration", "variable_declaration"):
                self._top(c, cls)
                for d in ([c] if c.type in ("function_declaration", "generator_function_declaration",
                                            "class_declaration") else _kids(c, "variable_declarator")):
                    nm = _ident(_one(d, "identifier", "type_identifier"), self.src)
                    if nm is not None:
                        self.exports[nm] = nm
                        if default:
                            self.exports["default"] = nm
            elif c.type == "export_clause":
                for s in _kids(c, "export_specifier"):
                    pair = self._specifier_pair(s)
                    if pair is not None:
                        self.exports[pair[1]] = pair[0]

    def _specifier_pair(self, s) -> tuple[str, str] | None:
        """An export specifier to (original, exported): ``{a}``, ``{a as b}``, ``{a as default}``,
        ``{default as b}`` all map correctly (the old inline copy inverted the last)."""
        kids = [x for x in _ceff(s) if x.type != "as"]
        if not kids:
            return None

        def _nm(x) -> str | None:
            if x.type == "default" or (x.type == "identifier" and _text(x, self.src) == "default"):
                return "default"
            return _text(x, self.src) if x.type == "identifier" else None

        orig, exp = _nm(kids[0]), _nm(kids[-1])
        return (orig, exp) if orig is not None and exp is not None else None

    def _reexport(self, n, spec: str):
        """``export {a, b as c} from m`` / ``export * [as ns] from m``: dependency edge only."""
        names: dict[str, str] = {}
        clause = _one(n, "export_clause")
        if clause is not None:
            for s in _kids(clause, "export_specifier"):
                pair = self._specifier_pair(s)
                if pair is not None:
                    self.exports[pair[1]] = pair[0]
                    names[pair[1]] = pair[0]
        else:
            ns = _one(n, "namespace_export")
            ident = next((c for c in _walk(ns) if c.type == "identifier"), None) if ns is not None else None
            if ident is not None:
                self.exports[_text(ident, self.src)] = _text(ident, self.src)
                names[_text(ident, self.src)] = "*"
        self.imports.append({"source": spec, "names": names, "side_effect": not names, "re_export": True})

    def _top_expr(self, n, cls: str | None):
        if n is None:
            return
        if n.type == "assignment_expression":
            kids = [c for c in _ceff(n) if c.type not in ("=", ";")]
            if len(kids) >= 2:
                self._export_assign(kids[0], kids[1])
                val = _unwrap(kids[1])
                if val is not None and val.type in ("class_expression", "class"):
                    t = _text(kids[0], self.src)    # module.exports = class / exports.X = class
                    short = t.split(".")[-1] if "." in t else (t or self.module.rsplit(".", 1)[-1])
                    if short in ("exports", "module"):
                        short = self.module.rsplit(".", 1)[-1]
                    self._class(val, self._class_short(val, short))
        elif n.type == "call_expression":
            pass  # top-level calls: recorded in the body walk, not here

    def _export_assign(self, lhs, rhs):
        """``module.exports = ...`` / ``exports.x = ...`` / ``module.exports.x = ...``."""
        t = _text(lhs, self.src)
        if t == "module.exports" and rhs.type == "object":
            for p in _kids(rhs, "pair", "shorthand_property_identifier"):
                if p.type == "pair":
                    ks = _kids(p, "property_identifier", "identifier", "string")
                    vs = [c for c in p.children if c not in ks and c.type not in (":", ",")]
                    if ks and vs:
                        self.exports[_text(ks[0], self.src).strip("\"'`")] = _text(vs[0], self.src)
                else:
                    self.exports[_text(p, self.src)] = _text(p, self.src)
        elif t == "module.exports":
            val = _unwrap(rhs)
            if val is not None and val.type in ("class_expression", "class"):
                self.exports["default"] = self._class_short(val, self.module.rsplit(".", 1)[-1])
            else:
                self.exports["default"] = _text(rhs, self.src)
        elif t.startswith("exports.") or t.startswith("module.exports."):
            key = t.split(".", 2)[-1]
            val = _unwrap(rhs)
            if val is not None and val.type in ("class_expression", "class"):
                self.exports[key] = self._class_short(val, key)
            else:
                self.exports[key] = _text(rhs, self.src)

    # -- UMD / IIFE exports ---------------------------------------------------

    _IIFE_WRAPPERS = ("parenthesized_expression",)

    def _iife(self, fn) -> bool:
        """``fn`` is immediately invoked: ``(function () {...}())``, ``(function () {...})()``, ``(() => {...})()``
        and the ``!function () {...}()`` form."""
        n = fn
        while n.parent is not None and n.parent.type in self._IIFE_WRAPPERS:
            n = n.parent
        p = n.parent
        if p is not None and p.type == "call_expression" and _head(p) is not None and _key(_head(p)) == _key(n):
            return True                     # tree-sitter hands out fresh wrappers: compare by _key, never ``is``
        return p is not None and p.type == "unary_expression" and p.parent is not None \
            and p.parent.type == "call_expression"

    def _module_scope(self, n) -> bool:
        """Every function enclosing ``n`` is immediately invoked: ``n`` runs once, at module load."""
        a = n.parent
        while a is not None:
            if a.type in self._FN_TYPES and not self._iife(a):
                return False
            a = a.parent
        return True

    def iife_exports(self):
        """A module whose exports are assigned inside an immediately invoked function -- the
        UMD layout, ``(function () { var lib = {}; lib.each = function ...; module.exports = lib; }())`` --
        exported nothing, so none of its functions was public and the caller context had no entry (a UMD library
        of hundreds of functions showed no entry point at all). Only a module that
        recorded no export at top level is read: its ``module.exports``/``exports.x`` assignments at module scope
        (``_module_scope``) are taken as exports, and when ``module.exports`` is an identifier, every member
        assigned to that identifier at module scope (``lib.each = ...``) is exported under its own name."""
        if self.exports:
            return
        objs = []
        assigns = [d for d in _walk(self.tree.root_node) if d.type == "assignment_expression"]
        for d in assigns:
            kids = [c for c in _ceff(d) if c.type not in ("=", ";")]
            if len(kids) < 2:
                continue
            lhs = _text(kids[0], self.src)
            if lhs != "module.exports" and not lhs.startswith(("exports.", "module.exports.")):
                continue
            if not self._module_scope(d):
                continue
            self._export_assign(kids[0], kids[1])
            val = _unwrap(kids[1])
            if lhs == "module.exports" and val is not None and val.type == "identifier":
                objs.append(_text(val, self.src))
        for obj in objs:
            for d in assigns:
                kids = [c for c in _ceff(d) if c.type not in ("=", ";")]
                if len(kids) < 2 or kids[0].type != "member_expression":
                    continue
                lhs = _text(kids[0], self.src)
                head, _, member = lhs.partition(".")
                if head == obj and member and "." not in member and self._module_scope(d):
                    self.exports.setdefault(member, member)

    # -- nested sweep --------------------------------------------------------

    _FN_TYPES = ("arrow_function", "function_expression", "generator_function", "function_declaration",
                 "generator_function_declaration", "method_definition")

    def sweep_nested(self):
        """Register every function-like node missed by top-level collection (nested, callbacks, object
        and export-position methods). Assigned arrows take the var name (so calls resolve); default
        exports take ``default``; the rest take ``{enclosing}$N`` in source order. ``this``-class
        propagates through arrows only (functions/objects rebind it)."""
        seen = {_key(f["node"]) for f in self.functions}
        counters: dict[str, int] = {}
        by_node = {_key(f["node"]): f for f in self.functions}
        for d in _walk(self.tree.root_node):
            if d.type not in self._FN_TYPES or _key(d) in seen:
                continue
            seen.add(_key(d))
            enclosing_q = self._enclosing(d, by_node)
            cls = self._this_class(d)
            name, kind = self._nested_name(d)
            if name is None:
                counters[enclosing_q] = counters.get(enclosing_q, 0) + 1
                name = f"${counters[enclosing_q]}"
            q = f"{enclosing_q}.{name}" if not name.startswith("$") else f"{enclosing_q}{name}"
            if d.type == "method_definition" and name == "constructor":
                kind = "constructor"
            names, slots, annots = _fn_param_info(d, self.src)
            self.functions.append({"name": name, "q": q, "node": d, "kind": kind, "class": cls,
                                   "enclosing": enclosing_q,
                                   "params": names,
                                   "_slots": slots,
                                   "_annots": annots,
                                   "async": any(c.type == "async" for c in d.children),
                                   "generator": d.type in ("generator_function", "generator_function_declaration"),
                                   "start": _line(d), "end": _end_line(d)})
            by_node[_key(d)] = self.functions[-1]
            if name == "default":
                self.exports["default"] = q
        self.link_prototypes()

    # -- prototype linkage ----------------------------------------------------

    def link_prototypes(self):
        """Constructor/prototype + object-literal ``this`` linkage (end of sweep; rows renamed
        pre-walk, so edges, deferred records, and lazy maps all see final qs).

        Phases: (A) collect target patterns by tree walk and resolve owners against visible
        function rows (nodekeyed machinery only — no ``_by_q`` use before the reset); (B) mark
        ctors (a ``F.prototype`` assignment, ``new F``, ``x instanceof F``); (C1) rename/class/kind prototype-linked methods (nested rows
        carried), reset ``_by_q`` and the binder cache; (C2) literal/object owners (fresh
        binder) + links, reset again; (D) arrow propagation for marked/linked rows.
        Cross-file marks resolve later (``resolve_cross_ctors``), once the registry exists."""
        by_node = {_key(g["node"]): g for g in self.functions}
        used_qs = {g["q"] for g in self.functions}
        tomark: list[dict] = []               # A/B: rows to mark as ctors
        links: list[tuple] = []               # C1: (row, owner_q, method) prototype links
        l3: list[tuple] = []                  # C2: (site, parts, member, rhs) object links
        seen_mark: set[int] = set()
        for n in _walk(self.tree.root_node):
            if n.type == "assignment_expression":
                self._link_assign(n, by_node, tomark, links, l3, seen_mark)
            elif n.type == "variable_declarator":
                self._link_declarator(n, by_node, l3)
            elif n.type == "new_expression":
                self._link_new(n, by_node, tomark, seen_mark)
            elif n.type == "binary_expression":
                self._link_instanceof(n, by_node, tomark, seen_mark)
        for g in tomark:                      # B: marks (propagation in D)
            if g["node"].type == "arrow_function":
                continue                          # arrows cannot construct: silent
            self._apply_mark(g)
        self._apply_links(links, used_qs)    # C1: prototype renames
        self._by_q, self._bind_cache = None, None
        self._link_l3(l3, by_node, used_qs)
        self._by_q, self._bind_cache = None, None
        for g in self.functions:              # D: arrow propagation for marked/linked rows
            if g.get("_ctor") or g.get("_linked"):
                self._propagate_arrow_this(g, g["class"], by_node)

    def _target_parts(self, lhs) -> list[str] | None:
        """Strict dotted identifier path of an assignment target, else None (no computed keys)."""
        if lhs is None:
            return None
        parts = _text(lhs, self.src).split(".")
        if all(_IDENT_RE.match(p) for p in parts):
            return parts
        return None

    def _site_rows(self, node, by_node) -> list:
        """Innermost-first registered rows enclosing ``node`` (nodekeyed; valid pre-rename)."""
        out, seen, a = [], set(), node.parent
        while a is not None:
            k = _key(a)
            if k in by_node and by_node[k]["q"] not in seen:
                seen.add(by_node[k]["q"])
                out.append(by_node[k])
            a = a.parent
        return out

    def _visible_fn(self, chain: list, name: str):
        """Innermost visible function row named ``name`` (params shadow; top-level last), else None."""
        if any(name in g.get("params", []) for g in chain):
            return None
        chainqs = [g["q"] for g in chain]
        cands = [g for g in self.functions
                 if g["name"] == name and (g.get("enclosing") is None or g.get("enclosing") in chainqs)]

        def _depth(g):
            enc = g.get("enclosing")
            if enc is None:
                return len(chainqs)
            try:
                return chainqs.index(enc)
            except ValueError:
                return len(chainqs)
        cands.sort(key=_depth)
        return cands[0] if cands else None

    def _resolve_fn_at_site(self, site, name: str, by_node):
        """Function row ``name`` resolves to at ``site`` (scope-visibility, inner-first)."""
        return self._visible_fn(self._site_rows(site, by_node), name)

    def _has_plain_eq(self, n) -> bool:
        return any(c.type == "=" for c in n.children)

    def _link_assign(self, n, by_node, tomark, links, l3, seen_mark):
        kids = [c for c in _ceff(n) if c.type not in ("=", ";")]
        if len(kids) < 2 or not self._has_plain_eq(n):
            return
        parts = self._target_parts(kids[0])
        if not parts or parts[0] in ("exports", "module", "this"):
            return                                  # deferred corners (CJS surface, this-fields)
        rhs = _unwrap(kids[1]) or kids[1]
        if len(parts) == 3 and parts[1] == "prototype":
            x = self._resolve_fn_at_site(n, parts[0], by_node)
            if x is None:
                return                              # namespace/proto on non-function: silent
            if id(x) not in seen_mark:
                seen_mark.add(id(x))
                tomark.append(x)                   # F.prototype.m = ... marks F (any RHS shape)
            if rhs.type == "arrow_function":
                return                              # arrow methods bind the outer this: silent
            mrow = by_node.get(_key(rhs)) if rhs.type in self._FN_TYPES else None
            if mrow is not None:
                links.append((mrow, x["q"], parts[2]))
            return
        if len(parts) == 2 and parts[1] == "prototype":
            x = self._resolve_fn_at_site(n, parts[0], by_node)
            if x is None:
                return
            if id(x) not in seen_mark:
                seen_mark.add(id(x))
                tomark.append(x)                   # F.prototype = ... marks F
            if rhs is not None and rhs.type == "object":
                for mnode, mname in self._literal_methods(rhs):
                    mrow = by_node.get(_key(mnode))
                    if mrow is not None:
                        links.append((mrow, x["q"], mname))
            return
        l3.append((n, parts, rhs))

    def _link_declarator(self, n, by_node, l3):
        kids = [c for c in _ceff(n) if c.is_named]
        if len(kids) < 2 or kids[0].type != "identifier":
            return
        val = _unwrap(kids[1]) or kids[1]
        if val.type == "object":
            l3.append((n, [_text(kids[0], self.src)], val))

    def _link_new(self, n, by_node, tomark, seen_mark):
        eff = [c for c in _ceff(n) if c.type != "new"]
        head = _unwrap(eff[0]) if eff else None
        if head is None or head.type != "identifier":
            return                                  # member-new deferred
        name = _text(head, self.src)
        x = self._resolve_fn_at_site(n, name, by_node)
        if x is not None:
            if id(x) not in seen_mark:
                seen_mark.add(id(x))
                tomark.append(x)                   # new F marks F
        elif name in self._import_locals():
            self._xrefs.add(name)

    def _link_instanceof(self, n, by_node, tomark, seen_mark):
        if not any(c.type == "instanceof" for c in n.children):
            return
        right = n.child_by_field_name("right")
        if right is None or right.type != "identifier":
            return
        name = _text(right, self.src)
        x = self._resolve_fn_at_site(n, name, by_node)
        if x is not None:
            if id(x) not in seen_mark:
                seen_mark.add(id(x))
                tomark.append(x)                   # x instanceof F marks F
        elif name in self._import_locals():
            self._xrefs.add(name)

    def _literal_methods(self, obj) -> list:
        """(node, name) methods directly in an object literal (pair arrows excluded: outer this)."""
        out = []
        for c in _ceff(obj):
            if c.type == "method_definition":
                nm = _ident(_one(c, *_ATTR), self.src)
                if nm is not None:
                    out.append((c, nm))
            elif c.type == "pair":
                ks = _kids(c, "property_identifier", "identifier", "string")
                vs = [x for x in c.children if x.type not in (":", ",") and x not in ks]
                v = _unwrap(vs[0]) if vs else None
                if ks and v is not None and v.type in ("function_expression", "generator_function"):
                    out.append((v, _text(ks[0], self.src).strip("\"'`")))
        return out

    def _link_l3(self, l3: list, by_node, used_qs: set):
        """C2: object-literal + module/nested-object methods (fresh binder; statics skipped)."""
        for site, parts, rhs in l3:
            root = parts[0]
            if any(c["name"] == root for c in self.classes):
                continue                              # statics on ES classes: silent
            xr = self._resolve_fn_at_site(site, root, by_node)
            if xr is not None and xr["q"] in self._ctors:
                continue                              # statics on ctors would conflate: silent
            if len(parts) == 1:
                if rhs.type != "object":
                    continue                          # V = fn: a plain function, not a method
                owner = self._lit_owner(site, root, by_node)
                methods = self._literal_methods(rhs)
            elif rhs.type == "object":
                owner = self._path_owner(site, parts, by_node)
                methods = self._literal_methods(rhs)
            else:
                if rhs.type == "arrow_function":
                    continue                          # arrow methods bind the outer this: silent
                mrow = by_node.get(_key(rhs)) if rhs.type in self._FN_TYPES else None
                if mrow is None:
                    continue
                owner = self._path_owner(site, parts[:-1], by_node)
                self._apply_links([(mrow, owner, parts[-1])], used_qs)
                continue
            for mnode, mname in methods:
                mrow = by_node.get(_key(mnode))
                if mrow is not None:
                    self._apply_links([(mrow, owner, mname)], used_qs)

    def _apply_links(self, links: list, used_qs: set):
        """Rename linked rows owner-qualified, carrying nested rows (qs must nest under enclosing
        qs: ``_callback_q`` and scope machinery rely on the prefix invariant)."""
        for row, ownerq, mname in links:
            newq = f"{ownerq}.{mname}"
            if newq in used_qs:
                continue                      # first wins; collisions stay silent
            self._rename_subtree(row, newq, used_qs)
            row["kind"] = "method"
            row["class"], row["_linked"] = ownerq, True

    def _rename_subtree(self, row, newq: str, used_qs: set):
        oldq = row["q"]
        used_qs.add(newq)
        row["q"] = newq
        kids = [g for g in self.functions if g.get("enclosing") == oldq]
        for g in kids:
            g["enclosing"] = newq
            if not g["q"].startswith(oldq):
                continue                      # q already independent
            child_new = newq + g["q"][len(oldq):]
            if child_new in used_qs:
                continue                      # collision: stale-but-unique subtree keeps working
            self._rename_subtree(g, child_new, used_qs)

    def _enc_q(self, site, by_node) -> str:
        """Enclosing row q of ``site`` (module sites map to ``$init``)."""
        chain = self._site_rows(site, by_node)
        if chain:
            return chain[0]["q"]
        return f"{self.module}.$init"

    def _lit_owner(self, site, root: str, by_node) -> str:
        """Owner q of a literal bound to V: declaring fn (exact for declarators) or module."""
        enc = self._enc_q(site, by_node)
        if site.type == "variable_declarator":
            if enc == f"{self.module}.$init":
                return f"{self.module}.{root}"
            return f"{enc}.{root}"
        eq = self._bind_name(enc, root)
        if eq is None or eq.endswith(".$init"):
            return f"{self.module}.{root}"
        return f"{eq}.{root}"

    def _path_owner(self, site, objpath: list, by_node) -> str:
        """Owner q of a dotted object path (root through the binder)."""
        eq = self._bind_name(self._enc_q(site, by_node), objpath[0])
        prefix = self.module if eq is None or eq.endswith(".$init") else eq
        return f"{prefix}.{'.'.join(objpath)}"

    def _guard_row(self, kind: str, polarity: bool, test, governed, rows: list):
        """A guard row unless the governed span holds no line of its own (Java's one-liner rule)."""
        start, end = _line(governed), _end_line(governed)
        span_from = max(start, _end_line(test) + 1)
        if span_from > end:
            return
        rows.append({"kind": kind, "polarity": polarity, "line": _line(test), "end": _end_line(test),
                     "gov": [span_from, end], "text": _text(test, self.src).strip(),
                     "reads": self._guard_reads(test), "calls": self._guard_calls(test)})

    def _guard_reads(self, test) -> list[str]:
        """Outermost dotted reads of a test (members as full text; subscripts flat; no nesting)."""
        out: list[str] = []

        def emit(n):
            t = _text(n, self.src).replace(" ", "").replace("\t", "").replace("\n", "")
            if t and t not in out:
                out.append(t)

        def visit(n, nested: bool):
            if n.type in ("member_expression", "optional_chain"):
                if not nested:
                    emit(n)
                return                              # no reads beneath an outermost member
            if n.type == "subscript_expression":
                if nested:
                    return
                kids = [c for c in _ceff(n) if c.is_named]
                if kids:
                    visit(kids[0], False)           # the base loads
                    for k in kids[1:]:
                        visit(k, False)             # each index loads (flat, Java's shape)
                return
            if n.type == "identifier":
                if not nested:
                    emit(n)
                return
            for c in _ceff(n):
                visit(c, nested or n.type in ("member_expression", "optional_chain",
                                              "subscript_expression"))
        visit(test, False)
        return out

    def _guard_calls(self, test) -> list[str]:
        """Dotted callee of every call in a test (Java: reads and calls overlap by design)."""
        out: list[str] = []
        for n in _walk(test):
            if n.type != "call_expression":
                continue
            head = next((c for c in _ceff(n) if c.is_named), None)
            if head is None:
                continue
            t = _text(head, self.src).replace(" ", "")
            if t and t not in out:
                out.append(t)
        return out

    def _guard_leaves(self, stmt) -> bool:
        """A statement that always leaves its block: blocks by their last statement, ifs with
        both arms leaving (recursive: Java checks the last statement only; the recursion covers
        nested error-exits like ``if (e) { if (a) return; else return; }``)."""
        if stmt.type == "statement_block":
            kids = [c for c in _ceff(stmt) if c.is_named and c.type not in ("{", "}")]
            if not kids:
                return False
            return self._guard_leaves(kids[-1])
        if stmt.type == "if_statement":
            cons = self._guard_consequence(stmt)
            els = next((c for c in _ceff(stmt) if c.type == "else_clause"), None)
            if cons is None or els is None:
                return False
            body = [c for c in _ceff(els) if c.is_named]
            if not body:
                return False
            return self._guard_leaves(cons) and self._guard_leaves(body[-1])
        return stmt.type in ("return_statement", "throw_statement", "continue_statement",
                             "break_statement")

    def _guard_test(self, n):
        """The test expression of an if/while/switch (unwrapping its parentheses), else None."""
        paren = next((c for c in _ceff(n) if c.type == "parenthesized_expression"), None)
        if paren is None:
            return None
        inner = [c for c in _ceff(paren) if c.is_named]
        return inner[0] if len(inner) == 1 else None

    def _guard_consequence(self, n):
        """The governed statement of an if/while (first named child past the test), else None."""
        test = self._guard_test(n)
        if test is None:
            return None
        found = False
        for c in _ceff(n):
            if not c.is_named:
                continue
            if found and c.type != "else_clause":
                return c
            if _same(c, test.parent):
                found = True
        return None

    def collect_guards(self):
        """Path-guard rows mirroring Java's Guards.java (if/else/while/for/switch/ternary/exit)."""
        rows: list[dict] = []
        for n in _walk(self.tree.root_node):
            if n.type == "if_statement":
                test = self._guard_test(n)
                cons = self._guard_consequence(n)
                if test is None or cons is None:
                    continue
                self._guard_row("if", True, test, cons, rows)
                els = next((c for c in _ceff(n) if c.type == "else_clause"), None)
                if els is not None:
                    body = [c for c in _ceff(els) if c.is_named]
                    if body:
                        self._guard_row("else", False, test, body[-1], rows)
            elif n.type == "while_statement":
                test = self._guard_test(n)
                cons = self._guard_consequence(n)
                if test is not None and cons is not None:
                    self._guard_row("while", True, test, cons, rows)
            elif n.type == "for_statement":
                cond = self._for_condition(n)
                body = self._loop_body(n)
                if cond is not None and body is not None:
                    self._guard_row("for", True, cond, body, rows)
            elif n.type == "for_in_statement":
                it = self._for_iterable(n)
                body = self._loop_body(n)
                if it is not None and body is not None:
                    self._guard_row("for", True, it, body, rows)
            elif n.type == "ternary_expression":
                parts = [c for c in _ceff(n) if c.is_named]
                if len(parts) == 3:
                    test, cons, alt = parts
                    if _line(cons) > _end_line(test):
                        self._guard_row("ternary", True, test, cons, rows)
                    if _line(alt) > _end_line(test):
                        self._guard_row("ternary", False, test, alt, rows)
            elif n.type == "switch_statement":
                self._guard_switch(n, rows)
            elif n.type in ("statement_block", "program"):
                self._guard_exits([c for c in _ceff(n) if c.is_named and c.type not in ("{", "}")], rows)
            elif n.type in ("switch_case", "switch_default"):
                self._guard_exits(self._case_statements(n), rows)
        rows.sort(key=lambda r: (r["line"], r["end"], r["kind"], r["text"]))
        self.guard_rows = rows

    def _for_condition(self, n):
        """The test of a C-style for (after the init, before the last top-level ``;``), else None."""
        kids = [c for c in _ceff(n)]
        semis = [i for i, c in enumerate(kids) if c.type == ";"]
        if not semis:
            return None
        pre = kids[:semis[0]]
        if any(c.type in ("lexical_declaration", "variable_declaration") for c in pre):
            lo = max(i for i, c in enumerate(kids) if c.type in ("lexical_declaration",
                                                                 "variable_declaration"))
        else:
            lo = semis[0]
        parts = [c for c in kids[lo + 1:semis[-1]] if c.is_named]
        if len(parts) != 1:
            return None
        return parts[0]

    def _loop_body(self, n):
        """The body statement of a for/while (last named child when it is not the test)."""
        named = [c for c in _ceff(n) if c.is_named]
        if len(named) < 2:
            return None
        body = named[-1]
        if body.type in ("statement_block", "expression_statement", "statement", "empty_statement"):
            return None if body.type == "empty_statement" else body
        return body if body.type not in ("variable_declarator", "variable_declaration") else None

    def _for_iterable(self, n):
        """The iterated expression of a for-in/of (named after in/of, before ')'), else None."""
        seen_kw, it = False, None
        for c in _ceff(n):
            if c.type in ("in", "of"):
                seen_kw = True
                continue
            if c.type == ")":
                break
            if seen_kw and c.is_named:
                if it is not None:
                    return None                     # malformed: two expressions
                it = c
        return it

    def _guard_switch(self, n, rows: list):
        test = self._guard_test(n)
        if test is None:
            return
        reads, calls = self._guard_reads(test), self._guard_calls(test)
        body = next((c for c in _ceff(n) if c.type == "switch_body"), None)
        if body is None:
            return
        for c in _ceff(body):
            if c.type not in ("switch_case", "switch_default"):
                continue
            label, stmts, past = None, [], False
            for k in _ceff(c):
                if k.type == ":":
                    past = True
                    continue
                if not k.is_named:
                    continue
                if not past:
                    label = k
                else:
                    stmts.append(k)
            if not stmts:
                continue                              # empty (fallthrough): no governed lines
            text = _text(label, self.src).strip() if label is not None else "default"
            span_from, span_to = _line(stmts[0]), _end_line(stmts[-1])
            rows.append({"kind": "match", "polarity": True, "line": _line(c), "end": _end_line(c),
                         "gov": [span_from, span_to], "text": text, "reads": list(reads),
                         "calls": list(calls)})

    def _case_statements(self, n) -> list:
        past, out = False, []
        for c in _ceff(n):
            if c.type == ":":
                past = True
                continue
            if past and c.is_named:
                out.append(c)
        return out

    def _guard_exits(self, stmts: list, rows: list):
        """An if with no else whose body leaves, governing the rest of its statement list."""
        for i, s in enumerate(stmts):
            if s.type != "if_statement" or i + 1 >= len(stmts):
                continue
            if any(c.type == "else_clause" for c in _ceff(s)):
                continue
            test = self._guard_test(s)
            cons = self._guard_consequence(s)
            if test is None or cons is None or not self._guard_leaves(cons):
                continue
            span_from, span_to = _line(stmts[i + 1]), _end_line(stmts[-1])
            rows.append({"kind": "exit", "polarity": False, "line": _line(test), "end": _end_line(test),
                         "gov": [span_from, span_to], "text": _text(test, self.src).strip(),
                         "reads": self._guard_reads(test), "calls": self._guard_calls(test)})

    def _apply_mark(self, g):
        g["class"] = g["q"]
        g["_ctor"] = True
        self._ctors.add(g["q"])

    def _propagate_arrow_this(self, start, classq: str, by_node):
        """``class`` through transparent arrow descendants (plain fns/methods/classes rebind)."""
        startk = _key(start["node"])
        stack = [start["node"]]
        while stack:
            d = stack.pop()
            for c in _ceff(d):
                if c.type in ("class_declaration", "class", "class_expression"):
                    continue                              # a class's this is its own
                ck = _key(c)
                if ck in by_node and ck != startk:
                    g = by_node[ck]
                    if g["node"].type == "arrow_function" and not g["class"]:
                        g["class"] = classq
                        stack.append(c)
                    continue                              # other functions rebind: do not descend
                stack.append(c)

    def _resolve_imported_row(self, local: str):
        """(file, row) ``local`` imports (require-default `*`, ESM default/named via exports), else None."""
        for im in self.imports:
            if local not in im["names"]:
                continue
            mod = self._registry_spec(im["source"])
            if mod is None or mod not in self._registry:
                return None
            orig = im["names"][local]
            key = "default" if orig in ("*", "default") else orig
            target = self._registry[mod]
            lname = target.exports.get(key)
            if not lname or not _IDENT_RE.match(lname):
                return None
            initq = f"{target.module}.$init"
            for g in target.functions:
                if g["name"] == lname and g.get("enclosing") in (None, initq):
                    return target, g
            return None
        return None

    def _ctor_target(self, f, scope: dict, name: str):
        """Ctor row q for `new name` (same-file registry or imported), else None."""
        if scope.get(name) == "import":
            r = self._resolve_imported_row(name)
            if r is not None and r[1]["q"] in r[0]._ctors:
                return r[1]["q"]
            return None
        row = self._visible_fn(self._scope_chain(f), name)
        if row is not None and row["q"] in self._ctors:
            return row["q"]
        return None

    def resolve_cross_ctors(self):
        """Mark imported ctors used with new/instanceof (extract_tree, pre-walk)."""
        for local in sorted(self._xrefs):
            r = self._resolve_imported_row(local)
            if r is None:
                continue
            tfile, trow = r
            if trow["q"] in tfile._ctors:
                continue
            tfile._apply_mark(trow)
            tfile._propagate_arrow_this(trow, trow["q"], {_key(g["node"]): g for g in tfile.functions})

    # -- bodies ---------------------------------------------------------------

    _STDLIB = frozenset("""console JSON Math Object Array String Number Boolean BigInt Symbol Map Set
        WeakMap WeakSet Promise Proxy Reflect Date RegExp Error RangeError TypeError URIError EvalError
        AggregateError Intl parseInt parseFloat isNaN isFinite decodeURI encodeURI escape unescape
        setTimeout clearTimeout setInterval clearInterval setImmediate clearImmediate queueMicrotask
        process Buffer URL URLSearchParams TextEncoder TextDecoder performance structuredClone
        fetch Request Response Headers FormData Blob File AbortController EventTarget EventEmitter
        ArrayBuffer SharedArrayBuffer Atomics DataView WeakRef FinalizationRegistry MessageChannel MessagePort
        Infinity NaN undefined
        """.split())

    def walk_bodies(self):
        """Calls/accesses/special rows per function (needs ``self._registry`` set)."""
        self.starts, self.shared, self.messages = [], [], []
        self._pending = []
        self.counts = {"resolved": 0, "external": 0, "unresolved": 0}
        for f in self.functions:
            f["_memflow"] = self._memflow(f)
            scope = self._scope_of(f)
            calls, accesses, awaits = [], [], []
            self._walk_body(f["node"], f, scope, calls, accesses, awaits)
            f["calls"], f["accesses"], f["awaits"] = calls, accesses, sorted(awaits)

    def resolve_captured(self):
        """Closure-captured locals become cross-instant state.

        The main walk records every in-scope reference in ``_pending`` (name, node, fn q,
        rw) with the same position filtering the module path applies. A reference is a
        capture when its innermost binder E sits outside the deferred callback subtree
        containing the referencing function F. Captured READS emit on the callback side
        and captured WRITES on the scheduler side (F == E), both as ``{E}.{N}`` with via
        ``closure``; everything else is dropped, so uncaptured locals add no rows.
        Binders are locals, params, and catch names; ``$init`` never binds (module scope
        is the module rule's: a second name for one binding would split pairs).
        A binder that is itself inside a deferred subtree never emits scheduler-side
        (nested-deferral corner: the safe direction drops the write). Emission follows
        walk order (deterministic); the final row sort orders the rows."""
        pending, self._pending = self._pending, []
        if not pending or not self.deferred:
            return
        by_q = {g["q"]: g for g in self.functions}
        children: dict[str, list] = {}
        for g in self.functions:
            children.setdefault(g.get("enclosing") or "", []).append(g["q"])
        members: list[set] = []               # one lexical subtree per deferred edge
        for e in self.deferred:
            seen, stack = set(), [e["callback"]]
            while stack:
                q = stack.pop()
                if q in seen:
                    continue
                seen.add(q)
                stack.extend(children.get(q, []))
            members.append(seen)
        captured: set[tuple] = set()
        for name, _n, fq, _rw in pending:
            eq = self._bind_name(fq, name)
            if eq is None or fq == eq or (eq, name) in captured:
                continue
            if eq.endswith(".$init"):
                continue                      # module scope: the module rule owns it
            for m in members:
                if fq in m and eq not in m:
                    captured.add((eq, name))
                    break
        for name, node, fq, rw in pending:
            eq = self._bind_name(fq, name)
            if eq is None or (eq, name) not in captured:
                continue
            if any(fq in m and eq not in m for m in members):
                if rw != "read":              # the callback side contributes reads only
                    continue
            elif fq != eq or any(fq in m for m in members):
                continue                      # a nested sync helper's ref, or a deferred binder
            elif rw != "write":               # the scheduler side contributes writes only
                continue
            row = by_q.get(fq)
            if row is not None:
                row["accesses"].append(self._acc(f"{eq}.{name}", rw, node, via="closure"))

    def _memflow(self, f) -> dict:
        """Intra-procedural shared-memory flow: var -> ("sab", key) | ("wd", key) | ("view", var).
        Single-assignment, last-wins; nested bodies excluded (own flows). Inherits the enclosing
        function, else the module ($init bindings: top-level lets/allocs are visible everywhere)."""
        if "_memflow" in f:
            return f["_memflow"]
        flow: dict[str, tuple] = {}
        if f["q"] != f"{self.module}.$init":
            for g in self.functions:
                if g["q"] == f"{self.module}.$init":
                    flow.update(self._memflow(g))
            enc = f.get("enclosing")
            for g in self.functions:
                if enc and g["q"] == enc:
                    flow.update(self._memflow(g))
        stack = [f["node"]]
        while stack:
            d = stack.pop()
            if _key(d) != _key(f["node"]) and (d.type in self._FN_TYPES or d.type in (
                    "class_declaration", "class", "class_expression")):
                continue                            # nested body (own flow): prune the subtree
            stack.extend(reversed(_ceff(d)))
            if d.type not in ("variable_declarator", "assignment_expression"):
                continue
            if d.type == "assignment_expression" and "=" not in [_text(c, self.src) for c in _ceff(d)]:
                continue                            # augmented (+=): not a rebinding
            kids = [c for c in _ceff(d) if c.type != "="]
            if len(kids) < 2:
                continue
            self._bind(flow, kids[0], kids[-1], f)
        f["_memflow"] = flow
        return flow

    def _pair_kv(self, c):
        """(key-text, value-node) of a ``pair``/``pair_pattern`` (None key when unreadable)."""
        named = [x for x in _ceff(c) if x.is_named]
        if len(named) < 2 or named[0].type not in ("property_identifier", "identifier", "string"):
            return None, None
        return _text(named[0], self.src).strip("\"'`"), named[-1]

    def _bind(self, flow: dict, lhs, rhs, f):
        """Bind ``lhs`` pattern from ``rhs`` expression (SAB/view/workerData shapes only)."""
        if lhs.type == "identifier":
            flow[_text(lhs, self.src)] = self._flow_of(rhs, f, flow)
        elif lhs.type == "object_pattern":
            base = self._flow_of(rhs, f, flow)
            for c in _ceff(lhs):
                if c.type in ("pair", "pair_pattern"):
                    key, val = self._pair_kv(c)
                    if key is not None and val is not None and val.type == "identifier":
                        flow[_text(val, self.src)] = (("wd", key) if base[0] == "wdobj" else ("local",))
                elif c.type == "shorthand_property_identifier_pattern":
                    nm = _text(c, self.src)
                    flow[nm] = (("wd", nm) if base[0] == "wdobj" else ("local",))

    def _flow_of(self, n, f, flow: dict) -> tuple:
        """The flow value an expression denotes: ("sab", key) | ("wd", key) | ("wdobj",) | ("view", var)
        | ("local",)."""
        if n is None:
            return ("local",)
        if n.type == "new_expression":
            kids = [c for c in _ceff(n) if c.type != "new"]
            head = _text(kids[0], self.src) if kids else ""
            if head == "SharedArrayBuffer" and self._unshadowed(f, "SharedArrayBuffer"):
                return ("sab", f"{self.module}.sab.{_line(n)}")
            if head in self._TYPED_ARRAYS and self._unshadowed(f, head):
                a = _one(n, "arguments")
                arg0 = next((c for c in _ceff(a) if c.is_named), None) if a is not None else None
                if arg0 is not None and arg0.type == "identifier":
                    return ("view", _text(arg0, self.src))
                if arg0 is not None and arg0.type == "member_expression":
                    parts = [c for c in _ceff(arg0) if c.type not in _MEMBER_SEPS]
                    if len(parts) == 2 and parts[0].type == "identifier" and \
                            _text(parts[0], self.src) == "workerData":
                        return ("wd", _text(parts[1], self.src))
            return ("local",)
        if n.type == "identifier":
            nm = _text(n, self.src)
            if nm == "workerData":
                return ("wdobj",)
            return flow.get(nm, ("local",))
        if n.type == "member_expression":
            parts = [c for c in _ceff(n) if c.type not in _MEMBER_SEPS]
            if len(parts) == 2 and parts[0].type == "identifier" and _text(parts[0], self.src) == "workerData":
                return ("wd", _text(parts[1], self.src))
            return ("local",)
        return ("local",)

    def _kind_of(self, rhs, f, flow: dict, fields: dict | None = None) -> tuple:
        """The flow kind an RHS expression denotes (workers/ports/channels + the memory shapes),
        resolved against ``flow`` (locals + threaded params) and ``fields`` (the class's, so far). Terminal
        kinds except ("view", "this.<field>") (deferred to the field fixpoint) and ("local",) (unknown)."""
        n = _unwrap(rhs)
        if n is None:
            return ("local",)
        if n.type == "new_expression":
            kids = [c for c in _ceff(n) if c.type != "new"]
            head = _unwrap(kids[0]) if kids else None
            nm, recv = None, None
            if head is not None and head.type == "identifier":
                nm = _text(head, self.src)
            elif head is not None and head.type == "member_expression":
                parts = [_unwrap(p) or p for p in _ceff(head) if p.type not in _MEMBER_SEPS]
                if len(parts) >= 2:
                    recv, nm = _text(parts[0], self.src), _text(parts[-1], self.src)
            if nm == "Worker" and (recv is None or self._import_source(recv) in self._WORKER_SOURCES) \
                    and (recv is not None or self._import_source("Worker") in self._WORKER_SOURCES):
                return ("worker",)
            if nm == "MessageChannel" and self._unshadowed(f, "MessageChannel"):
                return ("channel",)
            if nm == "SharedArrayBuffer" and self._unshadowed(f, "SharedArrayBuffer"):
                return ("sab", f"{self.module}.sab.{_line(n)}")
            if nm in self._TYPED_ARRAYS and self._unshadowed(f, nm):
                a = _one(n, "arguments")
                arg0 = next((c for c in _ceff(a) if c.is_named), None) if a is not None else None
                if arg0 is not None:
                    k = self._kind_of(arg0, f, flow, fields)
                    if k[0] == "sab":
                        return k
                    if k[0] == "wd":
                        return k
                    if k[0] == "view" and k[1].startswith("this."):
                        return k                    # a view of a field: deferred to the fixpoint
                    if k[0] == "local" and _unwrap(arg0) is not None and _unwrap(arg0).type == "identifier":
                        return ("view", _text(_unwrap(arg0), self.src))
            return ("local",)
        if n.type == "call_expression":
            eff = _ceff(n)
            if eff:
                head = _unwrap(eff[0])
                nm, recv = None, None
                if head is not None and head.type == "identifier":
                    nm = _text(head, self.src)
                elif head is not None and head.type == "member_expression":
                    parts = [_unwrap(p) or p for p in _ceff(head) if p.type not in _MEMBER_SEPS]
                    if len(parts) >= 2:
                        recv, nm = _text(parts[0], self.src), _text(parts[-1], self.src)
                if self._fork_api(recv, nm) is not None:
                    return ("child",)
            return ("local",)
        if n.type == "identifier":
            nm = _text(n, self.src)
            if nm == "workerData":
                return ("wdobj",)
            v = flow.get(nm, ("local",))
            if v[0] in ("worker", "child", "port", "channel", "sab", "wd", "wdobj"):
                return v
            return self._resolve_flow(flow, nm)
        if n.type == "member_expression":
            parts = [_unwrap(p) or p for p in _ceff(n) if p.type not in _MEMBER_SEPS]
            if len(parts) == 2 and parts[0].type == "identifier" and \
                    _text(parts[0], self.src) == "workerData":
                return ("wd", _text(parts[1], self.src)) if parts[1].type in _ATTR else ("local",)
            if len(parts) == 2 and parts[0].type == "identifier" and parts[1].type in _ATTR and \
                    flow.get(_text(parts[0], self.src), ("local",))[0] == "wdobj":
                return ("wd", _text(parts[1], self.src))  # wd.X with wd = workerData
            if len(parts) == 2 and parts[0].type == "this" and parts[1].type in _ATTR and fields is not None:
                return fields.get(_text(parts[1], self.src), ("local",))
            if len(parts) == 2 and parts[1].type in _ATTR and \
                    _text(parts[1], self.src) in ("port1", "port2"):
                base = _unwrap(parts[0])
                if base is not None and base.type == "identifier" and \
                        flow.get(_text(base, self.src), ("local",))[0] == "channel":
                    return ("port",)
                if base is not None and base.type == "member_expression":
                    k = self._kind_of(base, f, flow, fields)
                    if k[0] == "channel":
                        return ("port",)
            return ("local",)
        return ("local",)

    def _resolve_flow(self, flow: dict, var: str, depth: int = 0) -> tuple:
        """Follow view/alias chains to ("sab", key) | ("wd", key) | ("local",)."""
        seen = set()
        while var in flow and depth < 10 and var not in seen:
            seen.add(var)
            val = flow[var]
            if val[0] in ("sab", "wd"):
                return val
            if val[0] == "view":
                var = val[1]
                continue
            return ("local",)
        return ("local",)

    def _resolve_operand(self, f, n) -> tuple[str | None, str | None]:
        """An operand expression to (sab key, workerData key): locals, threaded params, ``this.X``
        fields and workerData shapes (either may be None)."""
        if n is None:
            return None, None
        n = _unwrap(n)
        if n is None:
            return None, None
        if n.type == "identifier":
            flow = dict(f.get("_memflow", {}))
            for p, k in f.get("_params", {}).items():
                flow.setdefault(p, k)
            val = self._resolve_flow(flow, _text(n, self.src))
            if val[0] == "sab":
                return val[1], None
            if val[0] == "wd":
                return None, val[1]
            return None, None
        if n.type == "member_expression":
            parts = [_unwrap(p) or p for p in _ceff(n) if p.type not in _MEMBER_SEPS]
            if len(parts) == 2 and parts[0].type == "identifier" and \
                    _text(parts[0], self.src) == "workerData" and parts[1].type in _ATTR:
                return None, _text(parts[1], self.src)
            if len(parts) == 2 and parts[0].type == "this" and parts[1].type in _ATTR and f.get("class"):
                k = self._fields.get(f["class"], {}).get(_text(parts[1], self.src), ("local",))
                if k[0] == "sab":
                    return k[1], None
                if k[0] == "wd":
                    return None, k[1]
        return None, None

    def _local_flow(self, f) -> dict:
        """``f``'s locals as kinds (memory flow + worker/child/port/channel sets, unthreaded)."""
        flow = dict(self._memflow(f))
        for vs, kind in zip(self._flow_vars(f, threaded=False), ("worker", "child", "port", "channel")):
            for v in vs:
                if flow.get(v, ("local",))[0] == "local":
                    flow[v] = (kind,)           # a known kind beats memflow's unknown
        return flow

    def _merged_flow(self, f) -> dict:
        """Locals plus threaded params (locals shadow)."""
        flow = self._local_flow(f)
        for p, k in f.get("_params", {}).items():
            flow.setdefault(p, k)
        return flow

    def _calls_by_callee(self) -> dict:
        """One walk attributing every call/new to its innermost function: callee key
        (("id", name) / ("attr", name)) -> [(caller record, arg nodes, receiver base or None)]."""
        by_node = {_key(g["node"]): g for g in self.functions}
        out: dict[tuple, list] = {}

        def visit(n, g):
            if _key(n) in by_node:
                g = by_node[_key(n)]
            if n.type in ("call_expression", "new_expression") and g is not None:
                eff = [c for c in _ceff(n) if c.type != "new"]
                head = _unwrap(eff[0]) if eff else None
                key, base = None, None
                if head is not None and head.type == "identifier":
                    key = ("id", _text(head, self.src))
                elif head is not None and head.type == "member_expression":
                    parts = [_unwrap(p) or p for p in _ceff(head) if p.type not in _MEMBER_SEPS]
                    if len(parts) >= 2 and parts[-1].type in _ATTR:
                        key = ("attr", _text(parts[-1], self.src))
                        base = _text(parts[0], self.src) if parts[0].type == "identifier" else None
                if key is not None:
                    args = _one(n, "arguments")
                    out.setdefault(key, []).append(
                        (self, g, [c for c in _ceff(args) if c.is_named] if args is not None else [],
                         base))
            for c in n.children:
                visit(c, g)

        visit(self.tree.root_node, None)
        return out

    def _param_flow(self, f, calls_by_callee: dict) -> dict:
        """One-level param threading: each param's kind from the call sites (a single distinct known
        kind wins; conflicts and unknowns stay silent). Callers resolve in their own file's flow, so SAB keys
        stay module-qualified; ``calls_by_callee`` spans files (construction constantly crosses them)."""
        slots = f.get("_slots") or []
        if not slots:
            return {}
        if f["kind"] == "constructor" or f.get("_ctor"):
            keys = [(("id", (f["class"] or "").rsplit(".", 1)[-1]))]
        elif f["class"]:
            keys = [("attr", f["name"])]
        else:
            keys = [(("id", f["name"]))]
        kinds: dict[str, set] = {}
        for key in keys:
            for cfile, g, arglist, base in calls_by_callee.get(key, []):
                if key[0] == "attr" and base in self._GLOBALS:
                    continue                    # Atomics.add is not our method add
                flow = cfile._local_flow(g)
                fields = cfile._fields.get(g.get("class") or "")
                for p, i, slot_key in slots:
                    if i < 0 or i >= len(arglist):
                        continue
                    arg = arglist[i]
                    if slot_key is not None:    # {port} = opts: match the object key
                        arg = _unwrap(arg)
                        if arg is None or arg.type != "object":
                            continue
                        val = None
                        for pr in _ceff(arg):
                            if pr.type == "shorthand_property_identifier" and \
                                    _text(pr, cfile.src) == slot_key:
                                val = pr
                                break
                            if pr.type == "pair":
                                kk, vv = cfile._pair_kv(pr)
                                if kk == slot_key:
                                    val = vv
                                    break
                        if val is None:
                            continue
                        if val.type == "shorthand_property_identifier":
                            v = flow.get(_text(val, cfile.src), ("local",))
                            k = v if v[0] in ("worker", "child", "port", "channel", "sab", "wd",
                                              "wdobj") else cfile._resolve_flow(flow, _text(val, cfile.src))
                        else:
                            k = cfile._kind_of(val, g, flow, fields)
                    else:
                        k = cfile._kind_of(arg, g, flow, fields)
                    if k[0] != "local":
                        kinds.setdefault(p, set()).add(k)
        return {p: next(iter(ks)) for p, ks in kinds.items() if len(ks) == 1}

    def _field_flows(self) -> dict:
        """``{classq: {field: terminal kind}}`` from field initializers + ``this.X`` assigns (fixpoint,
        4 rounds). Conflicting knowns drop the field (unknown beats wrong)."""
        assigns: list[tuple] = []
        for c in self.classes:
            body = _one(c["node"], "class_body")
            ctor = next((g for g in self.functions
                         if g.get("class") == c["q"] and g["kind"] == "constructor"), None)
            scope_fn = ctor or next((g for g in self.functions if g.get("class") == c["q"]), None)
            if body is not None and scope_fn is not None:
                for m in body.children:
                    if m.type in ("field_definition", "public_field_definition"):
                        fn = _ident(_one(m, *_ATTR), self.src)
                        val = next((x for x in _ceff(m)
                                    if x.type not in (*_ATTR, "static",
                                                      "type_annotation", "declare", ";", "=")), None)
                        if fn is not None and val is not None:
                            assigns.append((c["q"], fn, val, {}, scope_fn))
        for g in self.functions:
            cls = g.get("class")
            if not cls:
                continue
            flow = self._merged_flow(g)
            for d in _walk(g["node"]):
                if d.type != "assignment_expression":
                    continue
                kids = [c for c in _ceff(d) if c.type != "="]
                if len(kids) < 2 or kids[0].type != "member_expression":
                    continue
                parts = [c for c in _ceff(kids[0]) if c.type not in _MEMBER_SEPS]
                if len(parts) == 2 and parts[0].type == "this" and parts[1].type in _ATTR:
                    assigns.append((cls, _text(parts[1], self.src), kids[-1], flow, g))
        fields: dict[str, dict] = {}
        for _ in range(4):
            changed = False
            votes: dict[tuple, set] = {}
            for cls, fld, rhs, flow, g in assigns:
                votes.setdefault((cls, fld), set()).add(
                    self._kind_of(rhs, g, flow, fields.get(cls, {})))
            for (cls, fld), ks in votes.items():
                ks.discard(("local",))
                terminal = {k for k in ks if not (k[0] == "view" and k[1].startswith("this."))}
                if len(terminal) == 1:
                    new = next(iter(terminal))
                elif not terminal and len(ks) == 1:
                    new = next(iter(ks))           # deferred view-of-field: the fixpoint resolves it
                else:
                    new = None                      # conflict or nothing: unknown beats wrong
                cur = fields.setdefault(cls, {})
                if new is None:
                    if fld in cur:
                        del cur[fld]
                        changed = True
                elif cur.get(fld) != new:
                    cur[fld] = new
                    changed = True
            if not changed:
                break
        for cls, fs in fields.items():              # deferred views, resolved or dropped
            for fld, k in list(fs.items()):
                if k[0] == "view" and k[1].startswith("this."):
                    t = fs.get(k[1][5:], ("local",))
                    fs[fld] = t if t[0] in ("sab", "wd") else ("local",)
                    if fs[fld] == ("local",):
                        del fs[fld]
        return {c: fs for c, fs in fields.items() if fs}

    def thread_flows(self, calls_by_callee=None):
        """Pre-walk: every function's threaded params, then the class field flows. ``calls_by_callee``
        spans the registry (extract_tree builds it); None keeps one file (tests, ranges-adjacent probes)."""
        calls = calls_by_callee if calls_by_callee is not None else self._calls_by_callee()
        for f in self.functions:
            f["_params"] = self._param_flow(f, calls)
            f["_ptypes"] = {p: q for p, t in f.get("_annots", {}).items()
                            if (q := self._resolve_type(t)) is not None}
        self._fields = self._field_flows()

    def rethread_params(self, calls_by_callee):
        """Additive param refresh once every file's fields exist (callers passing ``this.X``)."""
        for f in self.functions:
            for p, k in self._param_flow(f, calls_by_callee).items():
                f["_params"].setdefault(p, k)

    def _walk_body(self, node, f, scope: dict, calls: list, accesses: list, awaits: list):
        if node.type in self._FN_TYPES and node is not f["node"]:
            return                              # nested bodies have own rows
        if node.type in ("class_declaration", "class", "class_expression") and node is not f["node"]:
            return
        if node.is_extra or node.type == "ERROR" or node.is_missing:
            return                              # comments and unparseable regions contribute nothing
        if node.type in ("interface_declaration", "type_alias_declaration", "ambient_declaration",
                         "declare_module") and node is not f["node"]:
            return                              # types carry no runtime behavior (v0)
        if node.type in ("export_clause", "namespace_export"):
            return                              # spec lists, not behavior (_collect already recorded them)
        for c in node.children:
            self._walk_body(c, f, scope, calls, accesses, awaits)
        self._dispatch(node, f, scope, calls, accesses, awaits)

    def _is_load_position(self, node) -> bool:
        """A member/subscript expression read as a value (self-resolved by _dispatch).

        Members skip callees, store targets, and anything nested inside a larger member or
        subscript base (the outer expression resolves the whole). Subscripts skip store
        targets and bases of an outer subscript (the outer counts the depth); everything
        else self-resolves, including call heads (``callbacks[k](x)`` loads the entry: the
        call itself is unresolvable) and member objects (``users[k].name``: the outer member
        skips itself, the subscript carries the reads)."""
        p = node.parent
        if p is None:
            return False
        if node.type == "subscript_expression":
            if p.type == "subscript_expression":
                first = next((c for c in _ceff(p) if c.is_named), None)
                if first is not None and _same(first, node):
                    return False                  # base of an outer subscript: it counts the depth
                return True                       # an index position (a[b[k]]): self-resolve
            if p.type in ("assignment_expression", "augmented_assignment_expression",
                          "update_expression", "for_in_statement", "for_statement"):
                first = next((c for c in _ceff(p) if c.is_named), None)
                if first is not None and _same(first, node):
                    return False                  # the store target: _assign/_update/_for_target own it
            return True
        if p.type in ("call_expression", "new_expression"):
            head = _head(p) if p.type == "call_expression" else next(
                (c for c in _ceff(p) if c.type != "new"), None)
            if head is not None and _same(head, node):
                return False                            # the callee
        if p.type == "member_expression":
            top, q = node, p                            # this.free.pop(): the intermediate this.free
            while q is not None and q.type == "member_expression":   # loads (Python: inner Attribute Load)
                top, q = q, q.parent
            if q is not None and q.type in ("call_expression", "new_expression"):
                head = _head(q) if q.type == "call_expression" else next(
                    (c for c in _ceff(q) if c.type != "new"), None)
                if head is not None and _same(head, top):
                    return True
        if p.type in ("member_expression", "subscript_expression", "optional_chain",
                      "assignment_expression", "augmented_assignment_expression", "update_expression",
                      "variable_declarator", "for_in_statement", "for_statement"):
            first = next((c for c in _ceff(p) if c.is_named), None)
            if first is not None and _same(first, node):
                return False                            # nested inside, or a store target
        return True

    def _for_target(self, n, f, scope: dict, accesses: list):
        """A `for (x ...)` / `for (x in/of ...)` head assigning an outer name."""
        head = next((c for c in _ceff(n) if c.type not in ("for", "(", ")", ";", "{", "}")), None)
        if head is None or head.type in ("lexical_declaration", "variable_declaration"):
            return                              # declared (a local)
        r = self._target_state(head, f, scope, ("write",))
        if r is not None:
            accesses.append(self._acc(r[0], "write", n, via=r[1]))

    def _scope_chain(self, f) -> list:
        """``f`` then its enclosing functions, inner-first ($init never appears: module-level names are
        module state, and ``_enclosing`` stops at the module string)."""
        if self._by_q is None:
            self._by_q = {g["q"]: g for g in self.functions}
        by_q = self._by_q
        out, seen, g = [], set(), f
        while g is not None and g["q"] not in seen:
            seen.add(g["q"])
            out.append(g)
            g = by_q.get(g.get("enclosing") or "")
        return out

    def _bind_name(self, fq: str, name: str) -> str | None:
        """Innermost binder q of ``name`` visible from F (locals, params, catch names), else None.

        Shared by the capture resolver (guarded by its tests) and the prototype linkage. Caches are keyed
        by node identity with qs read at call time, so row renames cannot stale them; reset with
        ``_by_q`` after any rename (linkage does)."""
        if self._by_q is None:
            self._by_q = {g["q"]: g for g in self.functions}
        if self._bind_cache is None:
            self._bind_cache = ({}, {})
        own, binder = self._bind_cache
        g = self._by_q.get(fq)
        if g is None:
            return None
        key = (_key(g["node"]), name)
        if key not in binder:
            b = None
            for h in self._scope_chain(g):
                hk = _key(h["node"])
                if hk not in own:
                    bound = self._own_declarators(h["node"])
                    for p in h.get("params", []):
                        bound.setdefault(p, "param")
                    own[hk] = bound
                if name in own[hk]:
                    b = h["q"]
                    break
            binder[key] = b
        return binder[key]

    def _own_declarators(self, node) -> dict:
        """Declarator/catch names bound directly in ``node`` (nested bodies pruned: their locals must
        not leak outward)."""
        out: dict[str, str] = {}
        stack = [node]
        while stack:
            d = stack.pop()
            if _key(d) != _key(node) and (d.type in self._FN_TYPES or d.type in (
                    "class_declaration", "class", "class_expression")):
                continue
            stack.extend(reversed(_ceff(d)))
            if d.type == "variable_declarator" and d.children:
                kids = [c for c in _ceff(d) if c.is_named]
                val = kids[1] if len(kids) >= 2 else None
                head = _head(val) if val is not None and val.type == "call_expression" else None
                kind = "import" if head is not None and head.type == "identifier" and \
                    _text(head, self.src) == "require" else "local"
                for nm in _pattern_names(d.children[0], self.src):
                    out.setdefault(nm, kind)
            elif d.type == "catch_clause":
                for nm in _pattern_names(d, self.src):
                    out.setdefault(nm, "local")
        return out

    def _scope_of(self, f) -> dict:
        """Lexical names shadowing module scope: own + enclosing params/locals (inner wins), then nested
        fns, imports, globals, classes. Enclosing functions' bindings close over nested bodies."""
        out: dict[str, str] = {}
        for g in self._scope_chain(f):
            for p in g["params"]:
                out.setdefault(p, "param")
            for nm, kind in self._own_declarators(g["node"]).items():
                out.setdefault(nm, kind)
        for g in self._GLOBALS:
            out.setdefault(g, "global")
        for c in self.classes:
            out.setdefault(c["name"], "class")
        for g in self.functions:
            if g is not f and g["q"].startswith(f["q"] + ".") and "$" not in g["name"]:
                out.setdefault(g["name"].split(".")[-1].lstrip("$"), g["q"])
        for local in self._import_locals():
            out.setdefault(local, "import")
        for local in self.aliases:
            out.setdefault(local, "local")      # import A = B.C: a file-local opaque value
        return out

    def _ptypes_of(self, f) -> dict:
        """Param types over the scope chain (inner wins): nested bodies see enclosing annotations."""
        out: dict[str, str] = {}
        for g in reversed(self._scope_chain(f)):
            out.update(g.get("_ptypes", {}))
        return out

    def _import_locals(self) -> set[str]:
        out = set()
        for im in self.imports:
            if not im.get("re_export"):         # re-exports bind nothing locally
                out.update(im["names"])
        return out

    def _dispatch(self, node, f, scope: dict, calls: list, accesses: list, awaits: list):
        t = node.type
        if t in ("call_expression", "new_expression", "import_expression"):
            self._call(node, f, scope, calls, accesses)
        elif t == "member_expression" and self._is_load_position(node):
            kids = [c for c in _ceff(node) if c.type not in _MEMBER_SEPS]
            if len(kids) == 2 and any(d.type == "subscript_expression" for d in _walk(kids[0])):
                pass                                # a[k].b: the subscript self-resolves (attr+item)
            else:
                r = self._target_state(node, f, scope, ("read",))
                if r is not None:
                    accesses.append(self._acc(r[0], "read", node, via=r[1]))
        elif t == "subscript_expression" and self._is_load_position(node):
            self._subscript_load(node, f, scope, accesses)
        # NOTE (v0): `delete a[k]` emits the loads only; the removal itself is not a write here.
        elif t in ("assignment_expression", "augmented_assignment_expression"):
            self._assign(node, f, scope, accesses, read_too=t != "assignment_expression")
        elif t == "update_expression":
            self._update(node, f, scope, accesses)
        elif t == "await_expression":
            awaits.append(_line(node))
        elif t == "shorthand_property_identifier":
            name = _text(node, self.src)
            if name not in scope:
                accesses.append(self._acc(f"{self.module}.{name}", "read", node, via="attribute"))
            else:
                self._pending.append((name, node, f["q"], "read"))   # `{x}` reads the local
        elif t in ("for_in_statement", "for_statement"):
            self._for_target(node, f, scope, accesses)
        elif t == "variable_declarator":
            kids = [c for c in _ceff(node) if c.is_named]
            if len(kids) >= 2:                  # an initialized binding stores its pattern
                for nm in _pattern_names_ordered(kids[0], self.src):
                    self._pending.append((nm, node, f["q"], "write"))
        elif t == "identifier":
            self._load(node, f, scope, accesses)

    _LOAD_PARENTS = frozenset({"call_expression", "new_expression", "member_expression", "subscript_expression",
                               "assignment_expression", "augmented_assignment_expression", "update_expression",
                               "variable_declarator", "pair", "arguments", "template_substitution", "spread_element",
                               "expression_statement", "return_statement", "if_statement", "while_statement",
                               "for_statement", "for_in_statement", "switch_statement", "throw_statement",
                               "binary_expression", "unary_expression", "ternary_expression", "await_expression",
                               "yield_expression", "sequence_expression", "parenthesized_expression", "array",
                               "new_expression", "class_heritage", "extends_clause", "new_target", "meta_property"})

    def _defined(self, name: str) -> bool:
        """A module-level function or class name (values, not state: loads skipped, stores kept)."""
        return any(g["name"] == name and (g["class"] == "" or g.get("_ctor"))
                   and g.get("enclosing") in (None, self.module)
                   for g in self.functions) or any(c["name"] == name for c in self.classes)

    def _subscript_load(self, node, f, scope: dict, accesses: list):
        """A subscript read: the base plus one item read per level (``m[i][j]`` reads m, m[i], m[i][j],
        Python parity). SAB/workerData bases resolve through the function's flow; the attribute read
        on those keys is the same harmless shape the stores emit."""
        depth, b = 0, node
        while b is not None and b.type == "subscript_expression":
            kids = [c for c in _ceff(b) if c.is_named]
            b = kids[0] if kids else None
            depth += 1
        r = self._target_state(node, f, scope, ("read",))
        if r is None:
            return
        accesses.append(self._acc(r[0], "read", node, via="attribute"))
        for _ in range(depth):
            accesses.append(self._acc(r[0], "read", node, via="item"))

    def _load(self, n, f, scope: dict, accesses: list):
        """A bare identifier load of module scope (params/locals/imports/declarations excluded).

        The scope check sits AFTER the position checks, so in-scope references reach
        ``_pending`` with the same callee/LHS/target filtering the module path applies."""
        name = _text(n, self.src)
        if self._defined(name) or n.parent is None:
            return
        p = n.parent
        if p.type in ("call_expression", "new_expression"):
            head = _head(p) if p.type == "call_expression" else next(
                (c for c in _ceff(p) if c.type != "new"), None)
            if head is not None and _same(head, n):
                return                          # the callee, not an argument
        if p.type in ("assignment_expression", "augmented_assignment_expression"):
            first = next((c for c in _ceff(p) if c.is_named), None)
            if first is not None and _same(first, n):
                return                          # the LHS: _assign owns it (RHS still loads)
        if p.type == "update_expression":
            return                              # the target: _update owns it
        if p.type in ("for_in_statement", "for_statement"):
            first = next((c for c in _ceff(p) if c.is_named), None)
            if first is not None and _same(first, n):
                return                          # the loop target: _for_target owns it
        if p.type == "variable_declarator" and _head(p) is not None and _same(_head(p), n):
            return                              # a declaration, not a load
        if p.type in ("member_expression", "subscript_expression", "optional_chain"):
            kids = [c for c in _ceff(p) if c.is_named]
            if not kids:
                return
            if not _same(kids[0], n):
                if p.type == "subscript_expression":
                    pass                        # an index (a[b]): the index expression loads (record below)
                else:
                    return                      # a property part, not the base
            elif p.type == "member_expression":
                parts = [c for c in _ceff(p) if c.type not in _MEMBER_SEPS]
                if len(parts) == 2 and parts[1].type in _ATTR and \
                        _text(parts[1], self.src) in ("size", "length"):
                    return                      # `x.size` resolves to x in _target_state (no duplicate)
                pass                            # the base of `base.prop` reads the module var (record below)
            else:
                return                          # a subscript base (_subscript_load owns it) or a `?.` chain
                                                # base (the inner member handles it)
        if p.type in ("function_declaration", "generator_function_declaration", "method_definition",
                      "class_declaration", "arrow_function", "function_expression",
                      "internal_module", "module"):
            return                              # a name being defined
        if p.type == "nested_identifier":
            gp = p.parent
            if gp is not None and gp.type in ("internal_module", "module"):
                return                          # `module M.N`: a name being defined
            kids = [c for c in _ceff(p) if c.is_named]
            if not kids or not _same(kids[0], n):
                return                          # a qualified part (Ns.Sub), not the base
        if p.type == "pair" and _head(p) is not None and _same(_head(p), n):
            return                              # an object key
        if p.type in ("labeled_statement", "break_statement", "continue_statement",
                      "property_identifier", "shorthand_property_identifier"):
            return
        if name in scope:
            self._pending.append((name, n, f["q"], "read"))
            return
        accesses.append(self._acc(f"{self.module}.{name}", "read", n, via="attribute"))

    _MODULE_GLOBALS = frozenset({"module", "exports", "require", "__dirname", "__filename", "global",
                                  "globalThis", "self", "navigator", "window", "Deno", "Bun"})
    _GLOBALS = _STDLIB | _MODULE_GLOBALS

    def _acc(self, state: str, rw: str, n, via: str, construction: bool = False) -> dict:
        return {"state": state, "rw": rw, "line": _line(n), "locks": [], "locks_with_entry": [],
                "held": [], "via": via, "recv": "self" if "." in state and state.rsplit(".", 1)[0] in
                {c["q"] for c in self.classes} else "?", "construction": construction, "final": False,
                "static": False, "sync": False, "value": "?", "volatile": False}

    def _target_state(self, expr, f, scope: dict, pending_rw=None):
        """(state, via-chain) for an assigned/accessed expression, else None. Transparent wrappers unwrapped.

        ``pending_rw`` is the rw kind(s) the caller would emit; an in-scope identifier
        records one pending ref per kind and still returns None (module rows unchanged)."""
        expr = _unwrap(expr)
        if expr is None:
            return None
        if expr.type == "identifier":
            name = _text(expr, self.src)
            if name in scope:
                if pending_rw:
                    for rw in pending_rw:
                        self._pending.append((name, expr, f["q"], rw))
                return None
            return f"{self.module}.{name}", "attribute"
        if expr.type == "this":
            return None                         # bare `this` (passed along, not a field access)
        if expr.type == "member_expression":
            kids = [c for c in _ceff(expr) if c.type not in _MEMBER_SEPS]
            if len(kids) != 2:
                return None
            obj, attr = kids
            if attr.type not in _ATTR:
                return None
            if _text(attr, self.src) in ("size", "length"):
                return self._target_state(obj, f, scope, pending_rw)    # .size/.length read the container
            if obj.type == "this" and f["class"]:
                return f"{f['class']}.{_text(attr, self.src)}", "attribute"
            if obj.type == "identifier" and _text(obj, self.src) not in scope:
                return f"{self.module}.{_text(obj, self.src)}.{_text(attr, self.src)}", "attribute"
            if obj.type in ("member_expression", "subscript_expression", "optional_chain"):
                r = self._target_state(obj, f, scope, pending_rw)
                if r is None:
                    return None
                if r[1] == "item":
                    return r                    # storing through an item (a[k].b = v mutates the container)
                return f"{r[0]}.{_text(attr, self.src)}", "attribute"
            if obj.type == "identifier" and _text(obj, self.src) in scope and pending_rw:
                for rw in pending_rw:       # a captured-local base resolves post-pass
                    self._pending.append((_text(obj, self.src), obj, f["q"], rw))
            return None                         # super.x, params/locals, calls (Python precedent: unresolved)
        if expr.type == "subscript_expression":
            kids = [c for c in _ceff(expr) if c.type not in _SUBSCRIPT_SEPS]
            if len(kids) >= 1:
                b0 = kids[0]
                if b0.type == "identifier":
                    val = self._resolve_flow(f.get("_memflow", {}), _text(b0, self.src))
                    if val[0] == "sab":
                        return val[1], "item"
                    if val[0] == "wd":
                        return f"wd:{val[1]}", "item"
                if len(kids) >= 2:
                    key = self._const_key(kids[1], scope)
                    if key is not None:
                        recv = self._recv_name(b0, f, scope, pending_rw)
                        if recv is not None:
                            return f"{recv}.{key}", "attribute"
                base = self._target_state(b0, f, scope, pending_rw)
                if base is not None:
                    return base[0], "item"
            return None
        if expr.type == "optional_chain":
            for c in expr.children:
                r = self._target_state(c, f, scope, pending_rw)
                if r is not None:
                    return r
            return None
        return None

    def _assign(self, n, f, scope: dict, accesses: list, read_too: bool):
        kids = [c for c in n.children if c.type not in ("=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=",
                                                         ">>>=", "&=", "|=", "^=", "&&=", "||=", "??=", ";")]
        if len(kids) < 2:
            return
        r = self._target_state(kids[0], f, scope, ("read", "write") if read_too else ("write",))
        if r is None:
            return
        state, via = r
        if via == "item":
            accesses.append(self._acc(state, "read", n, via="attribute"))
        if read_too:
            accesses.append(self._acc(state, "read", n, via=via))
        construction = via == "attribute" and (f["kind"] == "constructor" or f.get("_ctor"))
        accesses.append(self._acc(state, "write", n, via=via, construction=construction))

    def _update(self, n, f, scope: dict, accesses: list):
        arg = next((c for c in n.children if c.type not in ("++", "--")), None)
        r = self._target_state(arg, f, scope, ("read", "write")) if arg is not None else None
        if r is None:
            return
        state, via = r
        if via == "item":
            accesses.append(self._acc(state, "read", n, via="attribute"))
        accesses.append(self._acc(state, "read", n, via=via))
        accesses.append(self._acc(state, "write", n, via=via))

    _MUTATORS = frozenset({"set", "delete", "clear", "add", "push", "pop", "shift", "unshift",
                             "splice", "sort", "reverse", "fill", "copyWithin"})

    def _mutator_write(self, f, scope: dict, n, head, accesses: list):
        """A mutating container call (``Map.set``, ``arr.push``) writes its receiver (Python's
        ``_MUTATORS`` precedent: name-based; the receiver read is already covered by the call-head rule)."""
        if head is None or head.type != "member_expression" or n.type == "new_expression":
            return
        parts = [_unwrap(p) or p for p in _ceff(head) if p.type not in _MEMBER_SEPS]
        if len(parts) != 2 or parts[-1].type not in _ATTR:
            return
        if _text(parts[-1], self.src) not in self._MUTATORS:
            return
        r = self._target_state(parts[0], f, scope, ("write",))
        if r is not None:
            accesses.append(self._acc(r[0], "write", n, via="attribute"))

    def _call(self, n, f, scope: dict, calls: list, accesses: list):
        if n.type == "import_expression":
            return                              # dynamic import: loading, not a call (v0)
        eff = _ceff(n)
        if n.type == "new_expression":
            eff = [c for c in eff if c.type != "new"]
        if not eff:
            return
        head, args = _unwrap(eff[0]), _one(n, "arguments")
        recv, name = None, None
        if head is None:
            self.counts["unresolved"] += 1
            return
        if head.type == "identifier":
            name = _text(head, self.src)
        elif head.type == "member_expression":
            parts = [c for c in _ceff(head) if c.type not in _MEMBER_SEPS]
            parts = [_unwrap(p) or p for p in parts]
            if len(parts) >= 2:
                recv = ".".join(_text(p, self.src) for p in parts[:-1])
                name = _text(parts[-1], self.src)
        elif head.type == "super":
            recv, name = "super", None
        if recv is None and name is None:
            self.counts["unresolved"] += 1
            return
        argtexts = []
        if args is not None:
            for c in _ceff(args):
                if c.is_named:
                    argtexts.append(_text(c, self.src)[:160])
        text = _text(n, self.src)[:160]
        is_new = n.type == "new_expression"
        special = self._special(f, n, recv, name, args, is_new)
        if special is not None:
            self._arg_edges(f, scope, calls, n, recv, name, args)
            return                              # starts/SAB/messages rows instead of a call row
        rec = self._deferral(f, scope, n, recv, name, args)   # needs no resolution (recv often unknown)
        self._removal(f, scope, n, recv, name, args)
        self._destroy(f, scope, n, recv, name, args)
        self._mutator_write(f, scope, n, head, accesses)
        targets, status = self._resolve(f, scope, recv, name, is_new)
        if status == "skip":
            return
        self.counts["resolved" if status == "proj" else "external" if status == "ext" else "unresolved"] += 1
        if status == "unresolved":
            if rec:                             # a deferred callback IS invoked — reachability needs it
                self._arg_edges(f, scope, calls, n, recv, name, args)
            return                              # counted, not rowed (like Java's unresolved count)
        calls.append({"line": _line(n), "method": name or "", "recv": recv or "?",
                      "rtype": "", "status": status, "targets": sorted(targets), "text": text,
                      "args": [], "argtexts": argtexts, "held": []})
        self._arg_edges(f, scope, calls, n, recv, name, args)

    _TIMER_FNS = frozenset({"setTimeout", "setInterval", "setImmediate", "queueMicrotask"})
    _TIMER_SOURCES = frozenset({"timers", "node:timers"})
    _THEN_FNS = frozenset({"then", "catch", "finally"})
    # An event handler runs whenever its event fires, and an error-first callback when its I/O
    # completes -- both after the loop turns, like a timer. Callback and emitter code (queue workers,
    # HTTP/2 handlers) interleaves there, not across an ``await``.
    _EVENT_FNS = frozenset({"on", "once", "addListener", "prependListener", "prependOnceListener"})
    _ERR_PARAMS = frozenset({"err", "error", "er"})      # not "e": forEach((e) => ...) is an element

    def _is_timer_call(self, f, scope: dict, recv: str | None, name: str | None) -> bool:
        """A timer/microtask schedule (never a shadowed local): bare globals, ``timers.*`` imports,
        or ``process.nextTick``. (``timers/promises`` takes no callback, so it never yields edges.)"""
        if name == "nextTick" and recv == "process":
            return True
        if name not in self._TIMER_FNS:
            return False
        if recv in (None, ""):
            v = scope.get(name or "")
            return v is None or v == "global" or (
                v == "import" and self._import_source(name or "") in self._TIMER_SOURCES)
        return self._import_source(recv) in self._TIMER_SOURCES

    def _deferral(self, f, scope: dict, n, recv: str | None, name: str | None, args):
        """Deferred-execution edges (timer callbacks, promise continuations): the callback runs after
        the loop turns, so loop work interleaves before it fires. Marks the callback records deferred."""
        kind = None
        arglist = [c for c in _ceff(args) if c.is_named] if args is not None else []
        if self._is_timer_call(f, scope, recv, name):
            kind = "timer"
        elif name in self._THEN_FNS and recv:
            kind = "then"                       # .then always defers, whatever the receiver holds
        elif name in self._EVENT_FNS and recv and len(arglist) >= 2 and arglist[0].type in ("string",
                                                                                            "template_string"):
            kind = "event"                      # emitter.on('end', handler): the handler runs per event
        elif arglist and self._err_first(arglist[-1]):
            kind = "callback"                   # io(..., (err, res) => ...): runs when the I/O completes
        if kind is None or args is None:
            return False
        idxs = ((0, 1) if (kind == "then" and name == "then") else (1,) if kind == "event"
                else (len(arglist) - 1,) if kind == "callback" else (0,))
        recorded = False
        for i in idxs:
            if i >= len(arglist):
                continue
            q = self._fn_arg_q(f, scope, arglist[i])
            if not q:
                continue
            event = self._plain_string(arglist[0]) if kind == "event" else None
            self.deferred.append({"kind": kind, "method": name, "recv": recv, "callback": q,
                                  "scheduler": f["q"], "line": _line(n), "event": event})
            recorded = True
            for g in self.functions:
                if g["q"] == q:
                    g["deferred"] = True
        return recorded

    def _err_first(self, c) -> bool:
        """An inline function whose first parameter is named like an error (Node's error-first callback)."""
        if c.type not in ("arrow_function", "function_expression"):
            return False
        _names, slots, _annots = _fn_param_info(c, self.src)    # names come sorted; slots carry positions
        first = [s[0] for s in slots if s[1] == 0]
        return bool(first) and first[0] in self._ERR_PARAMS

    def _fn_arg_q(self, f, scope: dict, c) -> str:
        """A function-valued argument's q (arrow/function node, or a scope-resolved name), else ""."""
        if c.type in ("arrow_function", "function_expression", "generator_function"):
            return self._callback_q(f, c)
        if c.type == "identifier":
            nm = _text(c, self.src)
            v = scope.get(nm)
            if isinstance(v, str) and "." in v:
                return v
            if v is None:
                # a module-level function passed by name (``stream.once('end', onEnd)``, the usual Node
                # style) is not in the call site's scope; a hoisted declaration of that name in this module is it
                q = f"{self.module}.{nm}"
                if any(g["q"] == q for g in self.functions):
                    return q
        return ""

    _REMOVAL_FNS = frozenset({"off", "removeListener", "removeAllListeners"})

    def _removal(self, f, scope: dict, n, recv: str | None, name: str | None, args):
        """Listener-removal rows: ``emitter.off(event, handler)`` and kin, recorded regardless
        of resolution (emitter receivers are usually params). The event is a plain string or
        None (non-literal/absent); the handler resolves like any function argument (None when
        absent — ``removeAllListeners(event)`` — or unresolvable)."""
        if name not in self._REMOVAL_FNS or not recv or args is None:
            return
        arglist = [c for c in _ceff(args) if c.is_named]
        event = self._plain_string(arglist[0]) if arglist else None
        handler = self._fn_arg_q(f, scope, arglist[1]) if len(arglist) > 1 else ""
        self.removals.append({"method": name, "recv": recv, "event": event,
                              "handler": handler or None, "scheduler": f["q"], "line": _line(n)})

    def _destroy(self, f, scope: dict, n, recv: str | None, name: str | None, args):
        """Teardown-call rows: method-form ``.destroy(...)`` recorded even when the receiver is
        unresolved (the usual dispatcher case; bare ``destroy()`` already resolves to call
        rows). ``has_callback`` is whether any argument is function-valued under the same rule
        as arg edges — an unresolvable reference reads as data (documented approximation)."""
        if name != "destroy" or not recv or args is None:
            return
        arglist = [c for c in _ceff(args) if c.is_named]
        has_cb = any(self._fn_arg_q(f, scope, c) for c in arglist)
        self.destroys.append({"method": name, "recv": recv, "has_callback": has_cb,
                              "scheduler": f["q"], "line": _line(n)})

    def _arg_edges(self, f, scope: dict, calls: list, n, recv, name, args):
        """Status-``arg`` rows for function-valued arguments (Java precedent; reachability needs them)."""
        if args is None:
            return
        for c in _ceff(args):
            if not c.is_named or c.type == ",":
                continue
            q, ln = self._fn_arg_q(f, scope, c), _line(c)
            if q:
                calls.append({"line": ln, "method": f"<arg:{name or '?'}>", "recv": recv or "?",
                              "rtype": "", "status": "arg", "targets": [q],
                              "text": _text(n, self.src)[:160], "args": [], "argtexts": [], "held": []})
                self.counts["resolved"] += 1

    # -- resolution + special forms --------------------------------------------

    _TYPED_ARRAYS = frozenset({"Int8Array", "Uint8Array", "Uint8ClampedArray", "Int16Array", "Uint16Array",
                               "Int32Array", "Uint32Array", "Float32Array", "Float64Array", "BigInt64Array",
                               "BigUint64Array"})

    def _lit(self, n):
        """A path literal: strings, no-substitution templates, ``__filename`` / ``__dirname``-joins and
        ``fileURLToPath(new URL(..))``, resolved against this file; else None."""
        here = posixpath.dirname(self.rel)
        if n is None:
            return None
        if n.type == "string":
            return _text(n, self.src).strip("\"'`")
        if n.type == "template_string" and not any(c.type == "template_substitution" for c in n.children):
            return _text(n, self.src)[1:-1]
        if n.type == "identifier" and _text(n, self.src) == "__filename":
            return self.rel
        if n.type == "member_expression":
            t = _text(n, self.src)
            if t == "import.meta.url":
                return self.rel
            return None
        if n.type == "call_expression":
            kids = _ceff(n)
            head = kids[0] if kids else None
            h = _text(head, self.src) if head is not None else ""
            a = _one(n, "arguments")
            rest = [c for c in _ceff(a) if c.is_named] if a is not None else []
            if h == "fileURLToPath" and rest and rest[0].type == "new_expression":
                inner = [c for c in _ceff(rest[0]) if c.type != "new"]
                if inner and _text(inner[0], self.src) == "URL":
                    ia = _one(rest[0], "arguments")
                    iparts = [c for c in _ceff(ia) if c.is_named] if ia is not None else []
                    if iparts and iparts[0].type == "string":
                        return posixpath.normpath(posixpath.join(
                            here, _text(iparts[0], self.src).strip("\"'`")))
                return None
            if h.split(".")[-1] in ("join", "resolve") and rest:
                vals = [self._lit(c) for c in rest]
                if all(v is not None for v in vals):
                    return posixpath.normpath(posixpath.join(here, *vals))
                return None
            return None
        if n.type == "binary_expression":
            parts = [c for c in _ceff(n) if c.type != "+"]
            if len(parts) == 2 and parts[0].type == "identifier" and \
                    _text(parts[0], self.src) == "__dirname":
                lit = self._lit(parts[1])
                if lit is not None:
                    return posixpath.normpath(posixpath.join(here, lit))
            return None
        return None

    def _assigned_var(self, n) -> str:
        p = n.parent
        while p is not None and p.type not in ("variable_declarator", "assignment_expression"):
            if p.type in self._FN_TYPES or p.type == "program":
                return ""
            p = p.parent
        if p is None:
            return ""
        head = _head(p)
        if head is not None and head.type == "identifier":
            return _text(head, self.src)[:80]
        if head is not None and head.type == "member_expression":
            parts = [c for c in _ceff(head) if c.type not in _MEMBER_SEPS]
            if len(parts) == 2 and parts[0].type == "this" and parts[1].type in _ATTR:
                return f"this.{_text(parts[1], self.src)}"[:80]
        return ""

    def _worker_data(self, n) -> dict:
        """``{key: sab-var | literal | '?'}`` for a workerData/fork-arg object literal."""
        out: dict[str, str] = {}
        if n is None:
            return out
        obj = None
        if n.type == "object":
            obj = n
        elif n.type == "identifier":
            return {"*": f"var:{_text(n, self.src)[:60]}"}
        for c in _kids(obj, "pair", "shorthand_property_identifier") if obj is not None else []:
            if c.type == "shorthand_property_identifier":
                out[_text(c, self.src)] = f"var:{_text(c, self.src)}"
                continue
            key, v = self._pair_kv(c)
            if key is not None and v is not None:
                out[key] = (
                    f"literal:{_text(v, self.src)[:60]}" if v.type in ("string", "number", "true", "false",
                                                                       "null", "template_string")
                    else f"var:{_text(v, self.src)[:60]}" if v.type == "identifier" else "?")
        return out

    def _resolve(self, f, scope: dict, recv: str | None, name: str | None, is_new: bool):
        """(targets, status); status in proj/ext/unresolved/skip (no arg rows in v0: handlers carry
        their callback qs explicitly). Every proj target names an existing row (verified by test)."""
        if name is None and recv != "super":
            return [], "skip"
        if name in ("require",) or (recv, name) == (None, None):
            return [], "skip"                   # loading, covered by imports
        if is_new and name and recv in (None, "", "?") and name[0].isupper():
            for c in self.classes:              # new ProjectClass() -> its constructor
                if c["name"] == name:
                    return [f"{c['q']}.constructor"], "proj"
            ctor = self._ctor_target(f, scope, name)    # same-file or imported constructor
            if ctor is not None:
                return [ctor], "proj"
            if name in scope and scope[name] == "import":
                mod = self._import_module(name)
                if mod is not None:
                    t = f"{mod}.{self._imported_name(name)}.constructor"
                    if self._exists(t):
                        return [t], "proj"
                return [], "ext"                # new Something from a package
            if name in self._GLOBALS or name in self._STDLIB:
                return [], "ext"                # new Map/Set/Promise/... (stdlib)
            return [], "unresolved"
        if recv == "super":
            ts = [t for b in self._bases_of(f["class"]) for t in
                  [f"{b}.constructor" if name is None else f"{b}.{name}"] if self._exists(t)]
            return ts, "proj" if ts else "unresolved"
        if recv == "this" and f["class"]:
            return [f"{f['class']}.{name}"], "proj"
        if recv in (None, "", "?") and name:
            if is_new:
                ctor = self._ctor_target(f, scope, name)    # lowercase new, uniform edges
                if ctor is not None:
                    return [ctor], "proj"
            if name in scope and scope[name] not in ("param", "local", "global", "import"):
                return [scope[name]], "proj"    # nested/assigned function
            if name in scope and scope[name] == "import":
                mod = self._import_module(name)
                if mod is not None:
                    t = f"{mod}.{self._imported_name(name)}"
                    if self._exists(t):
                        return [t], "proj"
                return [], "ext"                # node builtins (fs, path, ...) or an unknown package
            if name == "require":
                return [], "skip"               # loading, covered by imports
            if name in scope and scope[name] == "global":
                return [], "ext"                # String(), fetch(), timers... (scheduling refined elsewhere)
            if name in scope:
                return [], "unresolved"         # a param/local value invoked (callee unknowable here)
            for g in self.functions:
                if g["name"] == name and g["class"] == "":
                    return [g["q"]], "proj"
            if name in self._STDLIB or name in self._GLOBALS:
                return [], "ext"
            return [], "unresolved"
        if recv and name:
            if recv in scope and scope[recv] in ("param", "local"):
                q = self._ptypes_of(f).get(recv)     # lexically params/locals shadow imports;
                if q is not None:                    # a typed param resolves, others never do
                    t = f"{q}.{name}"
                    if self._exists(t):
                        return [t], "proj"
                return [], "unresolved"
            if recv in scope and scope[recv] == "import":
                mod = self._import_module(recv)
                if mod is not None:
                    t = f"{mod}.{name}"
                    if self._exists(t):
                        return [t], "proj"
                    return [], "unresolved"
                return [], "ext"                # node_modules stdlib (fs, path, ...) or unknown package
            if recv in scope and scope[recv] == "global":
                return [], "ext"                # JSON.*, Promise.*, console.* ...
            if f["class"] and recv == f["class"].rsplit(".", 1)[-1]:
                return [f"{f['class']}.{name}"], "proj"
            return [], "unresolved"
        return [], "unresolved"

    def _resolve_type(self, name: str) -> str | None:
        """An annotation name to a class q (same-file class, or an imported one), else None. Builtins
        resolve nowhere (they are neither), so they can never fabricate targets."""
        for c in self.classes:
            if c["name"] == name:
                return c["q"]
        for im in self.imports:
            if name in im["names"]:
                mod = self._registry_spec(im["source"])
                if mod is not None:
                    orig = im["names"][name]
                    return f"{mod}.{name if orig == '*' else orig}"
        return None

    def _imported_name(self, local: str) -> str:
        for im in self.imports:
            if local in im["names"]:
                return im["names"][local] if im["names"][local] != "*" else local
        return local

    def _exists(self, q: str) -> bool:
        for f in self._registry.values():
            if any(g["q"] == q for g in f.functions):
                return True
        return False

    def _bases_of(self, cls: str) -> list[str]:
        """Base-class qs: imported bases resolve to their source module, else same-module."""
        for c in self.classes:
            if c["q"] == cls:
                out = []
                for b in c["bases"]:
                    if "." in b or "(" in b:
                        out.append(b)           # ns.Base / mix(Base): opaque (v0: existence check fails safe)
                        continue
                    mod = self._import_module(b)
                    if mod is not None:
                        out.append(f"{mod}.{self._imported_name(b)}")
                    else:
                        out.append(f"{self.module}.{b}")
                return out
        return []

    def _import_module(self, local: str) -> str | None:
        """The in-tree module ``local`` was imported from, else None (external package)."""
        for im in self.imports:
            if local in im["names"]:
                return self._registry_spec(im["source"])
        return None

    def collect_requires(self):
        """CommonJS ``require("spec")`` bindings as import rows (whole tree, any depth)."""
        for d in _walk(self.tree.root_node):
            if d.type != "call_expression" or d.parent is None:
                continue
            head = _head(d)
            if head is None or head.type != "identifier" or _text(head, self.src) != "require":
                continue
            args = _one(d, "arguments")
            first = next((c for c in _ceff(args) if c.is_named), None) if args is not None else None
            if first is None or first.type != "string":
                continue
            spec = _text(first, self.src).strip("\"'`")
            p = d.parent
            names: dict[str, str] = {}
            if p.type == "variable_declarator" and _head(p) is not None:
                head = _head(p)
                if head.type == "identifier":
                    names[_text(head, self.src)] = "*"
                else:
                    for nm in _pattern_names(head, self.src):
                        names[nm] = nm
            self.imports.append({"source": spec, "names": names, "side_effect": not names})

    # -- resolution ------------------------------------------------------------

    _WORKER_SOURCES = frozenset({"worker_threads", "node:worker_threads"})
    _FORK_SOURCES = frozenset({"cluster", "node:cluster", "child_process", "node:child_process"})

    def _import_source(self, local: str) -> str | None:
        for im in self.imports:
            if local in im["names"]:
                return im["source"]
        return None

    def _from_worker_threads(self, local: str) -> bool:
        src = self._import_source(local)
        return src is not None and (src in self._WORKER_SOURCES or src.split("/")[-1] in self._WORKER_SOURCES)

    def _special(self, f, n, recv: str | None, name: str | None, args, is_new: bool) -> bool | None:
        """Special-form rows (starts/SAB/messages); True when handled (no call row). Primitives are
        import-gated (a user shadow never fires): Worker/cluster/fork need their node: import,
        Atomics/SAB/MessageChannel/TypedArrays need no shadowing."""
        line = _line(n)
        arglist = [c for c in _ceff(args) if c.is_named] if args is not None else []
        first = arglist[0] if arglist else None
        if is_new and name == "Worker" and recv in (None, "") and \
                self._import_source("Worker") in self._WORKER_SOURCES:
            self.starts.append(self._start_row(f, line, "worker_threads.Worker", "thread", n,
                                               self._lit(first),
                                               self._worker_data_of(f, arglist[1] if len(arglist) > 1 else None)))
            return True
        if is_new and name == "Worker" and recv and self._import_source(recv) in self._WORKER_SOURCES:
            self.starts.append(self._start_row(f, line, "worker_threads.Worker", "thread", n,
                                               self._lit(first),
                                               self._worker_data_of(f, arglist[1] if len(arglist) > 1 else None)))
            return True
        fork_api = self._fork_api(recv, name)
        if name == "fork" and fork_api is not None:
            self.starts.append(self._start_row(f, line, fork_api, "process", n, self._lit(first), {}))
            return True
        if is_new and name == "SharedArrayBuffer" and self._unshadowed(f, "SharedArrayBuffer"):
            key = f"{self.module}.sab.{line}"
            self.shared.append({"kind": "alloc", "key": key, "file": self.rel, "function": f["q"],
                                "line": line, "var": self._assigned_var(n)})
            return True
        if is_new and name in self._TYPED_ARRAYS and self._unshadowed(f, name):
            src = _text(first, self.src)[:80] if first is not None else ""
            sab, wdkey = self._resolve_operand(f, first)
            self.shared.append({"kind": "view", "file": self.rel, "function": f["q"], "line": line,
                                "var": self._assigned_var(n), "source": src, "sab": sab, "wdkey": wdkey})
            return True
        if recv == "Atomics" and name and self._unshadowed(f, "Atomics"):
            sab, wdkey = self._resolve_operand(f, first)
            self.shared.append({"kind": "atomic", "file": self.rel, "function": f["q"], "line": line,
                                "op": name, "recv_var": _text(first, self.src)[:80] if first is not None else "",
                                "sab": sab, "wdkey": wdkey, "blocking": name == "wait"})
            return True
        if is_new and name == "MessageChannel" and (self._unshadowed(f, "MessageChannel") or
                self._import_source("MessageChannel") in self._WORKER_SOURCES):
            self.messages.append({"kind": "channel", "file": self.rel, "function": f["q"], "line": line,
                                  "ports": self._destructured(n)})
            return True
        wvars, cvars, pvars, chvars = self._flow_vars(f)
        parent = {"parentPort"} if self._import_source("parentPort") in self._WORKER_SOURCES else set()
        kind = self._recv_kind(f, recv, wvars, cvars, pvars, chvars, parent)
        if name == "postMessage" and kind in ("worker", "child", "port", "parent"):
            self.messages.append({"kind": "send", "file": self.rel, "function": f["q"], "line": line,
                                  "port": recv, "via": kind})
            return True
        if name == "on" and (kind in ("worker", "child", "port", "parent") or recv == "process") and \
                arglist and _text(arglist[0], self.src).strip("\"'`") == "message":
            via = kind if kind is not None else "child"
            self.messages.append({"kind": "handler", "file": self.rel, "function": f["q"], "line": line,
                                  "port": recv, "via": via,
                                  "callback": self._callback_q(f, arglist[1] if len(arglist) > 1 else None)})
            return True
        if name == "send" and (kind == "child" or recv == "process"):
            self.messages.append({"kind": "send", "file": self.rel, "function": f["q"], "line": line,
                                  "port": recv, "via": "child"})
            return True
        return None

    def _recv_kind(self, f, recv: str | None, wvars, cvars, pvars, chvars, parent) -> str | None:
        """A call receiver's flow kind (worker/child/port/parent): simple names from the var sets,
        ``this.X`` from the class fields, ``X.port1/port2`` from channel holders."""
        if recv in parent:
            return "parent"
        if recv in cvars:
            return "child"
        if recv in pvars:
            return "port"
        if recv in wvars:
            return "worker"
        if recv and "." in recv:
            ps = recv.split(".")
            if ps[0] == "this" and len(ps) == 2 and f.get("class"):
                k = self._fields.get(f["class"], {}).get(ps[1], ("local",))[0]
                return k if k in ("worker", "child", "port") else None
            if len(ps) == 2 and ps[1] in ("port1", "port2") and ps[0] in chvars:
                return "port"
            if len(ps) == 3 and ps[0] == "this" and ps[2] in ("port1", "port2") and f.get("class"):
                k = self._fields.get(f["class"], {}).get(ps[1], ("local",))[0]
                return "port" if k == "channel" else None
        return None

    def resolve_starts(self):
        """Worker entries to their file's ``$init`` target (a worker runs the entry file top to bottom).
        Entries are ``./``-specs or already-joined rels (``__filename``); anything unresolvable keeps empty
        targets. Process starts (child_process/cluster) keep empty targets: separate heaps pair nothing
        here (process contexts get heap-aware pairing elsewhere)."""
        for s in self.starts:
            if s["kind"] != "thread" or not isinstance(s.get("entry"), str):
                continue
            e = s["entry"]
            mod = self._registry_spec(e) if e.startswith(".") else self._registry_rel(e)
            if mod is None or mod not in self._registry:
                continue
            t = f"{mod}.$init"
            if any(g["q"] == t for g in self._registry[mod].functions):
                s["targets"] = [t]

    def _start_row(self, f, line, api, kind, n, entry, worker_data):
        worker = ""
        p = n.parent
        while p is not None and p.type not in ("variable_declarator", "assignment_expression"):
            if p.type in self._FN_TYPES or p.type == "program":
                break
            p = p.parent
        if p is not None and p.type in ("variable_declarator", "assignment_expression"):
            head = _head(p)
            if head is not None and head.type == "identifier":
                worker = _text(head, self.src)
        return {"api": api, "kind": kind, "file": self.rel, "function": f["q"], "line": line,
                "entry": entry, "worker_data": worker_data, "worker": worker, "executor": "",
                "targets": [], "text": _text(n, self.src)[:160], "workers": 1}

    def _declarator_head(self, n):
        p = n.parent
        while p is not None and p.type not in ("variable_declarator",):
            if p.type in self._FN_TYPES or p.type == "program":
                return None
            p = p.parent
        return _head(p) if p is not None else None

    def _destructured(self, n) -> list:
        head = self._declarator_head(n)
        return sorted(_pattern_names(head, self.src)) if head is not None else []

    # Flow kinds: workers/children/ports/channels plus the shared-memory shapes. Terminal kinds
    # name no variable, except ("view", "this.<field>") (resolved against the class fields).
    def _flow_vars(self, f, threaded: bool = True):
        """(worker, child, port, channel vars) assigned in ``f`` (intra-procedural, import-gated). With
        ``threaded`` (default) the function's threaded params join by kind; ``False`` keeps locals only, for
        the one-level threading itself (a caller's params stay unknown to its callers)."""
        if "_flow" not in f:
            f["_flow"] = self._local_flow_vars(f)
        wvars, cvars, pvars, chvars = (set(s) for s in f["_flow"])
        if threaded:
            for pm, k in f.get("_params", {}).items():
                {"worker": wvars, "child": cvars, "port": pvars, "channel": chvars}.get(k[0], set()).add(pm)
        return wvars, cvars, pvars, chvars

    def _local_flow_vars(self, f):
        wvars, cvars, pvars, chvars = set(), set(), set(), set()
        for d in _walk(f["node"]):
            if d.type not in ("call_expression", "new_expression"):
                continue
            stop = _key(f["node"])
            if any(_key(a) != stop and a.type in self._FN_TYPES for a in self._ancestors_of(d, f["node"])):
                continue
            eff = [c for c in _ceff(d) if c.type != "new"]
            if not eff:
                continue
            head, inew = _unwrap(eff[0]), d.type == "new_expression"
            if head is None:
                continue
            nm = _text(head, self.src) if head.type == "identifier" else None
            recv = None
            if head.type == "member_expression":
                parts = [c for c in _ceff(head) if c.type not in _MEMBER_SEPS]
                parts = [_unwrap(p) or p for p in parts]
                if len(parts) >= 2:
                    recv, nm = _text(parts[0], self.src), _text(parts[-1], self.src)
            var = self._assigned_var(d)
            if inew and nm == "Worker" and (recv is None or self._import_source(recv) in self._WORKER_SOURCES) \
                    and (recv is not None or self._import_source("Worker") in self._WORKER_SOURCES):
                if var and "." not in var:
                    wvars.add(var)              # this.X holders live in the class fields, not here
            elif nm == "fork" and self._fork_api(recv, nm) is not None:
                if var and "." not in var:
                    cvars.add(var)
            elif inew and nm == "MessageChannel" and (self._unshadowed(f, "MessageChannel") or
                    self._import_source("MessageChannel") in self._WORKER_SOURCES):
                head = self._declarator_head(d)
                if head is None or head.type == "identifier":
                    if var and "." not in var:
                        chvars.add(var)         # the channel itself (its .port1/.port2 are the ports)
                else:
                    for v in self._destructured(d):
                        pvars.add(v)
        return wvars, cvars, pvars, chvars

    def _ancestors_of(self, n, stop):
        a = n.parent
        stopk = _key(stop)
        while a is not None and _key(a) != stopk:
            yield a
            a = a.parent

    def _callback_q(self, f, n) -> str:
        if n is None:
            return ""
        nk = _key(n)
        for g in self.functions:
            if _key(g["node"]) == nk and (g["q"].startswith(f["q"] + ".") or g["q"].startswith(f["q"] + "$")):
                return g["q"]
        return ""

    def _unshadowed(self, f, name: str) -> bool:
        return self._scope_of(f).get(name) in (None, "global")

    def _fork_api(self, recv: str | None, name: str | None) -> str | None:
        """'cluster.fork' / 'child_process.fork' for an import-legit fork, else None."""
        if name != "fork":
            return None
        if recv in (None, ""):
            src = self._import_source("fork")
        elif recv:
            src = self._import_source(recv)
        else:
            return None
        if src is None:
            return None
        short = src.split("/")[-1]
        if short not in self._FORK_SOURCES and src not in self._FORK_SOURCES:
            return None
        key = short if short in self._FORK_SOURCES else src
        return "cluster.fork" if "cluster" in key else "child_process.fork"

    def _worker_data_of(self, f, n) -> dict:
        """The ``workerData`` value of a Worker options object ({} when absent/unreadable), with SAB
        vars resolved to alloc keys via the starting function's flow."""
        if n is None:
            return {}
        if n.type == "identifier":
            return self._worker_data(n)
        if n.type != "object":
            return {}
        for c in _kids(n, "pair"):
            ks = _kids(c, "property_identifier", "identifier", "string")
            if ks and _text(ks[0], self.src).strip("\"'`") == "workerData":
                kk = {_key(x) for x in ks}
                vs = [x for x in _ceff(c) if _key(x) not in kk and x.type != ":"]
                if not vs:
                    return {}
                out = self._worker_data(vs[0])
                flow = f.get("_memflow", {})
                for k, v in list(out.items()):
                    if v.startswith("var:"):
                        val = self._resolve_flow(flow, v[len("var:"):])
                        if val[0] == "sab":
                            out[k] = f"sab:{val[1]}"
                return out
        return {}

    def _class_name(self, n) -> str | None:
        if n.type in ("class_declaration", "class", "class_expression"):
            return _ident(_one(n, "identifier", "type_identifier"), self.src)
        return None

    def _enclosing(self, d, by_node) -> str:
        """Nearest enclosing registered function q, else the module."""
        a = d.parent
        while a is not None:
            if _key(a) in by_node:
                return by_node[_key(a)]["q"]
            a = a.parent
        return self.module

    def _this_class(self, d) -> str:
        """The class whose ``this`` applies (through arrows and methods; functions/objects rebind)."""
        a = d.parent
        while a is not None:
            if a.type in ("class_declaration", "class", "class_expression"):
                nm = self._class_name(a)
                return self._q(nm) if nm is not None else ""
            if a.type in ("function_declaration", "generator_function_declaration", "function_expression",
                          "generator_function", "object", "pair", "static_init_block"):
                return ""
            a = a.parent
        return ""

    def _nested_name(self, d):
        """(name, kind) for a swept function, or (None, 'func') for a synthetic."""
        parent = d.parent
        if parent is not None and parent.type == "variable_declarator":
            head = _head(parent)
            if head is not None and head.type == "identifier":
                return _text(head, self.src), "func"
        if parent is not None and parent.type == "assignment_expression":
            head = _head(parent)
            t = _text(head, self.src) if head is not None else ""
            if "." in t:
                return t.split(".")[-1], "func"
        if d.type == "method_definition":
            nm = _ident(_one(d, *_ATTR), self.src)
            return nm, "method"
        if d.type in ("function_declaration", "generator_function_declaration"):
            return _ident(_one(d, "identifier"), self.src), "func"
        if parent is not None and parent.type == "export_statement":
            return "default", "func"
        if parent is not None and parent.type == "pair":
            ks = _kids(parent, "property_identifier", "identifier", "string")
            if ks:
                return _text(ks[0], self.src).strip("\"'`"), "method"
        return None, "func"


# -- assembly ------------------------------------------------------------------

def _sort_key(row: dict):
    return (row.get("file", ""), row.get("line", 0), row.get("q", row.get("target", "")))


def extract_tree(root: str | Path) -> dict:
    """The raw v2 document of the Node tree at ``root`` (deterministic: sorted everything)."""
    import importlib.metadata as _md
    for dist, pin in PINS.items():
        if _md.version(dist) != pin:
            raise NodeExtractError(f"{dist}=={pin} is required (have {_md.version(dist)}); refusing to emit")
    root = Path(root).resolve()
    files: dict[str, _File] = {}
    error_files: list[str] = []
    for rel in iter_files(root):
        try:
            src = (root / rel).read_bytes()
        except OSError:
            continue
        try:
            tree = _parsers_for(Path(rel).suffix).parse(src)
        except (ValueError, KeyError):
            continue                              # unknown suffix (defensive; walk only yields known ones)
        if tree.root_node.has_error:
            error_files.append(rel)
        files[rel] = _File(rel, src, tree, module_key(rel))
    registry = {f.module: f for f in files.values()}
    for f in files.values():
        f._registry = registry
    for f in files.values():                # cross-file ctors before threading/walks
        f.resolve_cross_ctors()
    functions, classes, starts, shared, messages = [], [], [], [], []
    counts = {"resolved": 0, "external": 0, "unresolved": 0}
    imports: dict[str, list] = {}
    calls_by_callee: dict = {}
    for rel in sorted(files):                # threading sees construction across files
        for key, sites in files[rel]._calls_by_callee().items():
            calls_by_callee.setdefault(key, []).extend(sites)
    for rel in sorted(files):
        files[rel].thread_flows(calls_by_callee)
    for rel in sorted(files):
        files[rel].rethread_params(calls_by_callee)
    varrows: list[dict] = []
    deferred: list[dict] = []
    removals: list[dict] = []
    destroys: list[dict] = []
    for rel in sorted(files):
        f = files[rel]
        f.walk_bodies()
        f.resolve_captured()
        f.resolve_starts()
        deferred.extend({**r, "file": rel} for r in f.deferred)
        removals.extend({**r, "file": rel} for r in f.removals)
        destroys.extend({**r, "file": rel} for r in f.destroys)
        for nm, ln in sorted(f.lets.items()):
            varrows.append({"name": f"{f.module}.{nm}", "file": rel, "line": ln})
        for g in f.functions:
            g.pop("_memflow", None)
            functions.append(f.fn_row(g))
        classes.extend(f.class_row(c) for c in f.classes)
        starts.extend(f.starts)
        shared.extend(f.shared)
        messages.extend(f.messages)
        for k in counts:
            counts[k] += f.counts[k]
        imports[rel] = sorted({im["source"] for im in f.imports})
    functions.sort(key=lambda r: r["q"])
    classes.sort(key=lambda r: r["name"])
    starts.sort(key=_sort_key)
    shared.sort(key=lambda r: (r.get("file", ""), r.get("line", 0), r.get("kind", "")))
    messages.sort(key=lambda r: (r.get("file", ""), r.get("line", 0), r.get("kind", "")))
    for fn in functions:
        fn["calls"].sort(key=lambda c: (c["line"], c["method"], c["text"]))
        fn["accesses"].sort(key=lambda a: (a["line"], a["state"], a["rw"]))
    return {"dxfacts_raw": 2, "language": "node",
            "tool": {"tree-sitter": PINS["tree-sitter"],
                     "tree-sitter-javascript": PINS["tree-sitter-javascript"],
                     "tree-sitter-typescript": PINS["tree-sitter-typescript"]},
            "files": [{"path": rel, "package": _pkg_of(rel), "error": None} for rel in sorted(files)],
            "error_files": sorted(error_files),
            "functions": functions, "classes": classes, "starts": starts, "vars": varrows,
            "guards": {rel: files[rel].guard_rows for rel in sorted(files)},
            "deferred": sorted(deferred, key=lambda r: (r["scheduler"], r["line"], r["callback"])),
            "removals": sorted(removals, key=lambda r: (r["scheduler"], r["line"])),
            "destroys": sorted(destroys, key=lambda r: (r["scheduler"], r["line"])),
            "shared": {"allocs": [r for r in shared if r["kind"] == "alloc"],
                       "views": [r for r in shared if r["kind"] == "view"],
                       "ops": [r for r in shared if r["kind"] == "atomic"]},
            "messages": {"channels": [r for r in messages if r["kind"] == "channel"],
                         "sends": [r for r in messages if r["kind"] == "send"],
                         "handlers": [r for r in messages if r["kind"] == "handler"]},
            "imports": imports,
            "calls": dict(counts)}


def _pkg_of(rel: str) -> str:
    parts = rel.replace("\\", "/").split("/")[:-1]
    return ".".join(parts)

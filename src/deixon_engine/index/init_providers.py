"""Init-track fact providers behind the ``_init_rule_candidates`` seam.

Each provider implements the surface the init-track rules read -- methods, the
initializer's name, transitive/direct writes, readers, zero-defaults, dividers,
comparisons (see ``_PythonInitFacts`` in ``index/patterns.py``) -- from its own
language's parse, so the rules never touch that language's AST. Providers
register in ``index.python.INIT_PROVIDERS`` by index language; a future Lean
provider plugs in the same way.

Conformance: every provider must satisfy the synthetic-provider contract pinned
by ``tests/test_v2_init_seam.py`` (R1/R2/R3 over the surface, no AST), and each
language carries ground-truth fixtures under ``tests/fixtures/<lang>/inittrack``.

Known limits: a class's methods outside its own file are missed (sharpest in Go,
whose methods roam files), and every miss costs candidates, never adds a bogus
one. Go additionally skips structs with neither ``NewT`` nor a single interface-named
constructor resolving to them, single-variable ranges do
not alias, ``go``-launched calls add none of their callee's writes (a goroutine
does not initialise at construction), and type aliases are not followed.
"""

from __future__ import annotations

import re

from .python import INIT_PROVIDERS

try:
    import tree_sitter as _ts
except ImportError:                                  # pragma: no cover - env without tree-sitter
    _ts = None

# Local grammar loader (``skeleton/extract_ts`` has its own; this module sits below
# the skeleton, so it cannot import it).
_GRAMMARS = ("java", "go", "javascript", "typescript", "tsx")


def _load(lang: str):
    if _ts is None:
        return None
    try:
        if lang == "java":
            import tree_sitter_java as g
            return _ts.Language(g.language())
        if lang == "go":
            import tree_sitter_go as g
            return _ts.Language(g.language())
        if lang == "javascript":
            import tree_sitter_javascript as g
            return _ts.Language(g.language())
        if lang in ("typescript", "tsx"):
            import tree_sitter_typescript as g
            return _ts.Language(g.language_tsx() if lang == "tsx" else g.language_typescript())
        return None
    except ImportError:
        return None


_PARSERS: dict[str, object] = {}


def _parse(lang: str, text: str):
    """The parse tree and source bytes, or None (no grammar here)."""
    if lang not in _PARSERS:
        g = _load(lang)
        _PARSERS[lang] = _ts.Parser(g) if g is not None else None
    p = _PARSERS[lang]
    if p is None:
        return None
    src = text.encode("utf-8", "replace")
    return p.parse(src), src


def _line(n) -> int:
    return n.start_point[0] + 1


def _text(n, src: bytes) -> str:
    return src[n.start_byte:n.end_byte].decode("utf-8", "replace")


def _named(n):
    return [c for c in n.children if c.is_named]


def _walk(n):
    yield n
    for c in n.children:
        if c.is_named:
            yield from _walk(c)


def _has_error(n) -> bool:
    return any(x.type == "ERROR" or x.is_missing for x in _walk(n))


_ZERO_INT = re.compile(r"0[lL]?$")
_ZERO_JS = re.compile(r"0n?$")

# Nested named types are never the class under analysis, and their members are not ours.
_JAVA_NESTED = {"class_declaration", "interface_declaration", "enum_declaration",
                "record_declaration", "annotation_type_declaration"}
# Positions holding only types, constants or member names from other receivers.
_JAVA_SKIP = {"type_identifier", "generic_type", "array_type", "primitive_type", "void_type",
              "scoped_type_identifier", "wildcard", "type_arguments", "type_parameters",
              "type_parameter", "type_bound", "scoped_identifier", "annotation", "marker",
              "modifiers", "method_reference", "break_statement", "continue_statement",
              "formal_parameter", "spread_parameter", "switch_label", "this", "super",
              "import_declaration", "package_declaration"}


def _decl_parts(decl, src):
    """A variable declarator's (name, value or None)."""
    name = decl.child_by_field_name("name")
    if name is None:
        ids = [c for c in _named(decl) if c.type == "identifier"]
        name = ids[0] if ids else None
    value = decl.child_by_field_name("value")
    if value is None:
        rest = [c for c in _named(decl) if name is None or not _same(c, name)]
        value = rest[0] if rest else None
    return (_text(name, src) if name is not None else ""), value


class _JavaFacts:
    """One Java class's init facts: the provider surface over a tree-sitter parse.

    The initializer is the synthesized ``<init>``: field initializers, instance
    initializer blocks and every constructor, unioned (javac copies the first two
    into each constructor, so the union is what always runs). Static fields,
    blocks and methods are not instance state and stay out. Records, enums and
    interfaces cannot fire the rules (no reassignable instance fields paired
    with writers) and are skipped by ``java_facts``.
    """

    initializer = "<init>"

    def __init__(self, src: bytes, cls):
        self._src = src
        self.fields: set[str] = set()
        static: set[str] = set()
        self.methods: dict[str, int] = {}
        bodies: dict[str, list] = {}
        baseline: list = []
        seeded = set()
        body = cls.child_by_field_name("body")
        members = _named(body) if body is not None else []
        for m in members:
            if m.type == "field_declaration":
                mods = next((c for c in _named(m) if c.type == "modifiers"), None)
                is_static = mods is not None and "static" in _text(mods, src).split()
                for d in [c for c in _named(m) if c.type == "variable_declarator"]:
                    fname, value = _decl_parts(d, src)
                    if not fname:
                        continue
                    (static if is_static else self.fields).add(fname)
                    if not is_static and value is not None:
                        seeded.add(fname)
                        if value.type == "decimal_integer_literal" \
                                and _ZERO_INT.fullmatch(_text(value, src)):
                            baseline.append((fname, None))
            elif m.type == "method_declaration":
                nm = m.child_by_field_name("name")
                if nm is None:
                    continue
                name = _text(nm, src)
                self.methods.setdefault(name, _line(m))
                bd = m.child_by_field_name("body")
                if bd is not None and bd.type == "block":
                    bodies.setdefault(name, []).append(bd)
            elif m.type == "constructor_declaration":
                bd = m.child_by_field_name("body")
                if bd is not None and bd.type in ("block", "constructor_body"):
                    baseline.append((None, bd))
            elif m.type == "block":
                baseline.append((None, m))          # instance initializer block
        first_ctor = next((m for m in members if m.type == "constructor_declaration"), None)
        self.methods.setdefault("<init>", _line(first_ctor) if first_ctor is not None else _line(cls))
        bodies.setdefault("<init>", [])
        self._dw: dict[str, set[str]] = {}
        self._reads: dict[str, set[str]] = {}
        self._calls: dict[str, set[str]] = {}
        self._zero: set[str] = set()
        self._divs: dict[str, set[str]] = {}
        self._cmp: dict[str, set[str]] = {}
        for name, bds in bodies.items():
            dw, reads, calls = set(), set(), set()
            for bd in bds:
                self._method(bd, dw, reads, calls, name)
            self._dw[name], self._reads[name], self._calls[name] = dw, reads, calls
        for fname, bd in baseline:
            if fname is not None:
                self._zero.add(fname)
            else:
                dw = self._dw.setdefault("<init>", set())
                self._method(bd, dw, self._reads.setdefault("<init>", set()),
                             self._calls.setdefault("<init>", set()), "<init>")
        self._dw["<init>"] = self._dw.get("<init>", set()) | seeded
        for f in list(self._zero):
            if f in static or f not in self.fields:
                self._zero.discard(f)

    def writes(self, m: str) -> set[str]:
        out, seen, work = set(), set(), [m]
        while work:
            cur = work.pop()
            if cur in seen or cur not in self.methods:
                continue
            seen.add(cur)
            out |= self._dw.get(cur, set())
            work.extend(g for g in self._calls.get(cur, ()) if g in self.methods)
        return out

    def direct_writes(self, m: str) -> set[str]:
        return set(self._dw.get(m, ()))

    def readers(self, f: str, besides=()) -> list[str]:
        return sorted(m for m in self.methods if f in self._reads.get(m, ()) and m not in besides)

    @property
    def zero(self) -> set[str]:
        return set(self._zero)

    @property
    def divs(self) -> dict[str, set[str]]:
        return {f: set(ms) for f, ms in self._divs.items()}

    @property
    def cmp(self) -> dict[str, set[str]]:
        return {m: set(fs) for m, fs in self._cmp.items()}

    def _binders(self, body):
        """A body's local names and its loop-variable -> field aliases.

        Method-wide by design: a name bound anywhere in the body shadows the
        field everywhere in it (a local hiding a field in a disjoint block
        costs that field's refs there; hiding a field is a lint in most shops).
        """
        locals_, alias = set(), set()

        def collect(n):
            if n.type in _JAVA_NESTED or n.type in _JAVA_SKIP:
                return
            if n.type == "variable_declarator":
                fname, _ = _decl_parts(n, self._src)
                if fname:
                    locals_.add(fname)
            elif n.type == "enhanced_for_statement":
                kids = _named(n)
                ivars = [c for c in kids if c.type == "identifier"]
                if ivars:
                    locals_.add(_text(ivars[0], self._src))
            elif n.type == "instanceof_expression":
                kids = [c for c in _named(n) if c.type not in _JAVA_SKIP]
                for c in kids[1:]:
                    locals_.update(_text(x, self._src) for x in _walk(c) if x.type == "identifier")
            for c in _named(n):
                collect(c)

        collect(body)
        # second pass: a loop variable over exactly one field aliases it (Python's zip rule)
        for n in _walk(body):
            if n.type != "enhanced_for_statement":
                continue
            kids = _named(n)
            ivars = [c for c in kids if c.type == "identifier"]
            if not ivars:
                continue
            rest = kids[kids.index(ivars[0]) + 1:-1] or []
            fs = set()
            for c in rest:
                fs |= self._refs_in(c, locals_)
            if len(fs) == 1:
                alias.add((_text(ivars[0], self._src), next(iter(fs))))
        return locals_, dict(alias)

    def _refs_in(self, node, locals_):
        """Field names read under ``node`` (this-qualified or bare and unshadowed)."""
        out = set()

        def visit(n, skip_decl=False):
            if n.type in _JAVA_NESTED or n.type in _JAVA_SKIP:
                return
            if n.type == "field_access":
                obj = n.child_by_field_name("object")
                fld = n.child_by_field_name("field")
                if obj is not None and obj.type == "this" and fld is not None:
                    t = _text(fld, self._src)
                    if t in self.fields:
                        out.add(t)
                    return
                if obj is not None:
                    visit(obj)
                return
            if n.type == "object_creation_expression" and any(c.type == "class_body" for c in _named(n)):
                for c in _named(n):
                    if c.type != "class_body":
                        visit(c)
                return
            if n.type == "identifier" and not skip_decl:
                if _text(n, self._src) in self.fields and _text(n, self._src) not in locals_:
                    out.add(_text(n, self._src))
                return
            if n.type in ("variable_declarator", "method_invocation"):
                nm = n.child_by_field_name("name")
                for c in _named(n):            # declarations and callee names are not reads
                    if c.type != "identifier" or nm is None or not _same(c, nm):
                        visit(c)
                return
            for c in _named(n):
                visit(c)

        visit(node)
        return out

    def _field_of(self, expr, locals_, alias):
        """The field ``expr`` is (this.f, a bare unshadowed field, or a loop alias)."""
        if expr.type == "field_access":
            obj = expr.child_by_field_name("object")
            fld = expr.child_by_field_name("field")
            if obj is not None and obj.type == "this" and fld is not None:
                t = _text(fld, self._src)
                return t if t in self.fields else None
            return None
        if expr.type == "identifier":
            t = _text(expr, self._src)
            if t in self.fields and t not in locals_:
                return t
            return alias.get(t)
        if expr.type == "array_access":
            kids = _named(expr)
            return self._field_of(kids[0], locals_, alias) if kids else None
        return None

    def _method(self, body, dw, reads, calls, mname):
        locals_, alias = self._binders(body)
        pending = []

        def ref(name, write):
            if name in self.fields:
                (dw if write else reads).add(name)

        def walk(n, write):
            t = n.type
            if t in _JAVA_NESTED or t in _JAVA_SKIP:
                return
            if t == "object_creation_expression" and any(c.type == "class_body" for c in _named(n)):
                for c in _named(n):
                    if c.type != "class_body":
                        walk(c, False)
                return
            if t == "assignment_expression":
                left = n.child_by_field_name("left")
                right = n.child_by_field_name("right")
                if left is None or right is None:
                    kids = _named(n)
                    left, right = (kids + [None, None])[:2]
                if left is not None:
                    walk(left, True)
                if right is not None:
                    walk(right, False)
                if mname == "<init>" and left is not None and right is not None \
                        and right.type == "decimal_integer_literal" \
                        and _ZERO_INT.fullmatch(_text(right, self._src)) \
                        and _op(n) == "=":
                    f = self._field_of(left, locals_, {})
                    if f is not None:
                        self._zero.add(f)
                return
            if t == "update_expression":
                arg = next((c for c in _named(n)
                            if c.type in ("identifier", "field_access", "array_access")), None)
                if arg is not None:
                    walk(arg, True)
                return
            if t == "variable_declarator":
                _, value = _decl_parts(n, self._src)
                if value is not None:
                    walk(value, False)
                return
            if t == "method_invocation":
                nm = n.child_by_field_name("name")
                obj = n.child_by_field_name("object")
                if nm is None:
                    ids = [c for c in _named(n) if c.type == "identifier"]
                    nm = ids[-1] if ids else None
                if obj is None:
                    obj = next((c for c in _named(n)
                                if (nm is None or not _same(c, nm))
                                and c.type != "argument_list"), None)
                if nm is not None:
                    callee = _text(nm, self._src)
                    if callee in self.methods and (obj is None or obj.type == "this") \
                            and callee not in locals_:
                        calls.add(callee)
                if obj is not None and obj.type != "this":
                    walk(obj, False)
                args = next((c for c in _named(n) if c.type == "argument_list"), None)
                if args is not None:
                    walk(args, False)
                return
            if t == "field_access":
                obj = n.child_by_field_name("object")
                fld = n.child_by_field_name("field")
                if obj is not None and obj.type == "this" and fld is not None:
                    ref(_text(fld, self._src), write)
                elif obj is not None:
                    walk(obj, False)
                return
            if t == "array_access":
                kids = _named(n)
                if kids:
                    walk(kids[0], write)
                    for c in kids[1:]:
                        walk(c, False)
                return
            if t == "identifier":
                name = _text(n, self._src)
                if name in self.fields and name not in locals_:
                    ref(name, write)
                return
            if t == "binary_expression":
                left = n.child_by_field_name("left")
                right = n.child_by_field_name("right")
                if left is None or right is None:
                    kids = _named(n)
                    left, right = (kids + [None, None])[:2]
                op = _op(n)
                if op in ("/", "%") and right is not None:
                    f = self._field_of(right, locals_, {})
                    if f is not None:
                        pending.append((n, f))
                elif op in ("==", "!="):
                    for side in (left, right):
                        if side is None:
                            continue
                        f = self._field_of(side, locals_, alias)
                        if f is not None:
                            self._cmp.setdefault(mname, set()).add(f)
                if left is not None:
                    walk(left, False)
                if right is not None:
                    walk(right, False)
                return
            if t == "instanceof_expression":
                kids = _named(n)
                if kids:                       # the value; the type/pattern binds, never reads
                    walk(kids[0], False)
                return
            if t == "labeled_statement":
                kids = [c for c in _named(n) if c.type != "identifier"]
                for c in kids:
                    walk(c, write)
                return
            for c in _named(n):
                walk(c, write)

        walk(body, False)
        for node, f in pending:
            if _open_division(body, node, f, lambda t: self._refs_in(t, locals_),
                              lambda e: self._field_of(e, locals_, {})):
                self._divs.setdefault(f, set()).add(mname)


def _op(n) -> str:
    return next((c.type for c in n.children if not c.is_named), "")


def _contains(outer, inner) -> bool:
    return outer.start_byte <= inner.start_byte and inner.end_byte <= outer.end_byte


def _same(a, b) -> bool:
    """Node identity by bytes: the bindings mint a fresh wrapper per access, so ``is`` lies."""
    return a is not None and b is not None and a.start_byte == b.start_byte and a.end_byte == b.end_byte


def _runs_now(fn) -> bool:
    """Whether a function literal runs at this site: directly called, and (Go) neither
    deferred nor goroutined. A ``new`` literal is a fresh object, never this instance."""
    q, p = fn, fn.parent
    while p is not None and p.type == "parenthesized_expression":
        q, p = p, p.parent
    if p is None or p.type not in ("call_expression",):
        return False
    kids = _named(p)
    if not kids or not _same(kids[0], q):
        return False
    g = p.parent
    return g is None or g.type not in ("go_statement", "defer_statement")


def _top_statements(body):
    """A body's top-level statements (Go wraps them in one ``statement_list``)."""
    kids = _named(body)
    if len(kids) == 1 and kids[0].type == "statement_list":
        return _named(kids[0])
    return kids


def _assigns_to(st, field, field_of) -> bool:
    """Whether the top-level statement ``st`` assigns ``field`` with plain ``=``.

    Java/JS wrap the assignment in an ``expression_statement``; Go's
    ``assignment_statement`` (and its ``:=``, whose field targets do assign) stands alone.
    """
    if st.type == "expression_statement":
        kids = _named(st)
        e = kids[0] if kids else None
        if e is None or e.type != "assignment_expression" or _op(e) != "=":
            return False
        left = e.child_by_field_name("left")
        if left is None:
            ek = _named(e)
            left = ek[0] if ek else None
        return left is not None and field_of(left) == field
    if st.type in ("assignment_statement", "short_var_declaration"):
        if not any(c.type == "=" for c in st.children if not c.is_named):
            return False
        lists = [c for c in _named(st) if c.type == "expression_list"]
        if not lists:
            return False
        return any(field_of(x) == field for x in _named(lists[0]))
    return False


def _guard_via_fields(p, child):
    """A (test, true-side) pair for C-like guards (if/while/ternary/``&&``), or None."""
    if p.type == "if_statement":
        test = p.child_by_field_name("condition")
        cons = p.child_by_field_name("consequence")
    elif p.type == "while_statement":
        test = p.child_by_field_name("condition")
        cons = p.child_by_field_name("body")
    elif p.type == "ternary_expression":
        test = p.child_by_field_name("condition")
        cons = p.child_by_field_name("consequence")
    elif p.type == "binary_expression" and _op(p) == "&&":
        left = p.child_by_field_name("left")
        right = p.child_by_field_name("right")
        if left is None or right is None:
            kids = _named(p)
            left, right = (kids + [None, None])[:2]
        test, cons = left, right
    else:
        return None
    if test is None or cons is None or not _contains(cons, child):
        return None
    return test, cons


def _open_division(body, node, field, refs_in, field_of, guard_of=_guard_via_fields) -> bool:
    """Whether the division ``node`` by ``field`` can divide by the default: not on the
    true side of a test of the field (``guard_of`` finds each ancestor's test and true
    side), and not after a top-level statement assigning it (``patterns._open_division``,
    shared by every reader; no ``%`` string formatting exists here, so that carve-out
    is absent)."""
    child, p = node, node.parent
    while p is not None and p != body:
        g = guard_of(p, child)
        if g is not None and field in refs_in(g[0]):
            return False
        child, p = p, p.parent
    tops = _top_statements(body)
    top = next((st for st in tops if _contains(st, node)), None)
    for st in tops[:tops.index(top)] if top is not None else []:
        if _assigns_to(st, field, field_of):
            return False
    return True


# Suffix -> Node grammar (mirrors ``skeleton/extract_ts._SUFFIX_GRAMMAR``; this module
# sits below the skeleton, so the map is duplicated, not imported).
_NODE_SUFFIX_GRAMMAR = {
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".jsx": "tsx", ".tsx": "tsx",
}

_NODE_CLASS_TYPES = {"class_declaration", "abstract_class_declaration", "class"}
_NODE_FIELD_TYPES = {"field_definition", "public_field_definition"}
_NODE_NESTED = _NODE_CLASS_TYPES | {"interface_declaration", "type_alias_declaration",
                                    "enum_declaration", "namespace_declaration", "module_declaration"}
# Positions holding only types, decorators, labels or member names from other receivers.
_NODE_SKIP = {"type_annotation", "type_identifier", "predefined_type", "generic_type",
              "type_arguments", "type_parameters", "type_parameter", "type_predicate",
              "type_query", "type_list", "decorator", "accessibility_modifier",
              "implements_clause", "extends_clause", "class_heritage",
              "break_statement", "continue_statement",
              "statement_identifier", "this", "super", "import_statement", "export_statement"}


def _find_class(tree, src, start, simple):
    cands = [n for n in _walk(tree.root_node) if n.type == "class_declaration"]
    if simple:
        for n in cands:
            nm = n.child_by_field_name("name")
            if _line(n) == start and nm is not None and _text(nm, src) == simple:
                return n
        for n in cands:                        # extractor/tree-sitter start drift: name wins
            nm = n.child_by_field_name("name")
            if nm is not None and _text(nm, src) == simple:
                return n
        return None
    for n in cands:
        if _line(n) == start:
            return n
    return None


def _has_anon(n, tok: str) -> bool:
    return any(c.type == tok for c in n.children if not c.is_named)


def _node_literal(n, src):
    """A string node's unquoted value, or None (not a plain quoted string)."""
    if n.type == "string":
        t = _text(n, src)
        if len(t) >= 2 and t[0] == t[-1] and t[0] in ("'", '"'):
            return t[1:-1]
        return None
    if n.type == "computed_property_name":
        strs = [c for c in _named(n) if c.type == "string"]
        return _node_literal(strs[0], src) if len(strs) == 1 else None
    return None


def _node_member_name(m, src):
    """A field or method member's name (identifiers, `#`-privates, literal computed
    names), or None (a computed name no static read can match)."""
    for c in _named(m):
        if c.type in ("property_identifier", "private_property_identifier"):
            return _text(c, src)
    for c in _named(m):
        if c.type == "computed_property_name":
            return _node_literal(c, src)
    return None


def _node_field_value(m, src):
    kids = [c for c in _named(m)
            if c.type not in ("property_identifier", "private_property_identifier", "decorator",
                              "accessibility_modifier", "type_annotation", "computed_property_name")]
    return kids[-1] if kids else None


class _NodeFacts:
    """One JS/TS class's init facts: the provider surface over a tree-sitter parse.

    The initializer is ``constructor``: field initializers plus the constructor body
    (TypeScript parameter properties join both). Static fields, blocks and methods are
    not instance state and stay out; ambient (``declare``) fields never run and stay out.

    Two deliberate differences from the Java reader, both from language semantics:

    - Bare names never resolve: classes are strict-mode, so a bare ``freq`` is a
      local, parameter or outer binding, never the field. There is no locals pass;
      only ``this``-access (and string-literal subscripts, and loop aliases for
      comparisons) name fields.
    - Nested functions walk inline in methods (Python parity) but are skipped in the
      baseline: a field arrow runs on call, not at construction, so its writes must
      not join the baseline (a bogus zero there would fire a bogus R2).
    """

    initializer = "constructor"

    def __init__(self, src: bytes, cls):
        self._src = src
        self.fields: set[str] = set()
        static: set[str] = set()
        self.methods: dict[str, int] = {}
        bodies: dict[str, list] = {}
        field_values: list = []
        seeded = set()
        zero_pre = set()
        ctor_params = []
        ctor_line, first_field_line = None, None
        body = next((c for c in _named(cls) if c.type == "class_body"), None)
        members = _named(body) if body is not None else []
        for m in members:
            if m.type in _NODE_FIELD_TYPES:
                if _has_anon(m, "static"):
                    nm = _node_member_name(m, src)
                    if nm:
                        static.add(nm)
                    continue
                if _has_anon(m, "declare"):
                    continue                       # ambient: no runtime, no state
                fname = _node_member_name(m, src)
                if not fname:
                    continue
                self.fields.add(fname)
                first_field_line = _line(m) if first_field_line is None else first_field_line
                value = _node_field_value(m, src)
                if value is not None:
                    seeded.add(fname)
                    field_values.append(value)
                    if value.type == "number" and _ZERO_JS.fullmatch(_text(value, src)):
                        zero_pre.add(fname)
            elif m.type == "method_definition":
                nm = _node_member_name(m, src)
                if nm is None:
                    continue
                self.methods.setdefault(nm, _line(m))
                if _has_anon(m, "static"):
                    continue                       # static bodies never touch instance state
                bd = next((c for c in _named(m) if c.type == "statement_block"), None)
                if bd is not None:
                    bodies.setdefault(nm, []).append((m, bd))
                if nm == "constructor":
                    ctor_line = _line(m) if ctor_line is None else ctor_line
                    ctor_params = [c for c in _named(m) if c.type == "formal_parameters"]
            elif m.type in ("method_signature", "abstract_method_signature"):
                nm = _node_member_name(m, src)
                if nm is not None:                 # overload/abstract: named, no body
                    self.methods.setdefault(nm, _line(m))
        if ctor_line is not None:
            self.methods.setdefault("constructor", ctor_line)
        elif self.fields:
            self.methods.setdefault("constructor", first_field_line)
        for params in ctor_params:                 # TS parameter properties are fields
            for p in _named(params):
                if p.type not in ("required_parameter", "optional_parameter"):
                    continue
                has_prop = any(c.type == "accessibility_modifier" for c in _named(p)) \
                    or _has_anon(p, "readonly")
                ids = [c for c in _named(p) if c.type == "identifier"]
                if has_prop and ids:
                    self.fields.add(_text(ids[0], src))
                    seeded.add(_text(ids[0], src))
                    for c in _named(p):
                        if c.type == "number" and _ZERO_JS.fullmatch(_text(c, src)):
                            zero_pre.add(_text(ids[0], src))
        bodies.setdefault("constructor", [])
        self._dw: dict[str, set[str]] = {}
        self._reads: dict[str, set[str]] = {}
        self._calls: dict[str, set[str]] = {}
        self._zero: set[str] = set(zero_pre)
        self._divs: dict[str, set[str]] = {}
        self._cmp: dict[str, set[str]] = {}
        for name, bds in bodies.items():
            dw, reads, calls = set(), set(), set()
            for holder, bd in bds:
                self._method(holder, bd, dw, reads, calls, name, baseline=(name == "constructor"))
            self._dw[name], self._reads[name], self._calls[name] = dw, reads, calls
        dw = self._dw.setdefault("constructor", set())
        for value in field_values:
            self._method(None, value, dw, self._reads.setdefault("constructor", set()),
                         self._calls.setdefault("constructor", set()), "constructor", baseline=True)
        self._dw["constructor"] = self._dw.get("constructor", set()) | seeded
        for f in list(self._zero):
            if f in static or f not in self.fields:
                self._zero.discard(f)

    def writes(self, m: str) -> set[str]:
        out, seen, work = set(), set(), [m]
        while work:
            cur = work.pop()
            if cur in seen or cur not in self.methods:
                continue
            seen.add(cur)
            out |= self._dw.get(cur, set())
            work.extend(g for g in self._calls.get(cur, ()) if g in self.methods)
        return out

    def direct_writes(self, m: str) -> set[str]:
        return set(self._dw.get(m, ()))

    def readers(self, f: str, besides=()) -> list[str]:
        return sorted(m for m in self.methods if f in self._reads.get(m, ()) and m not in besides)

    @property
    def zero(self) -> set[str]:
        return set(self._zero)

    @property
    def divs(self) -> dict[str, set[str]]:
        return {f: set(ms) for f, ms in self._divs.items()}

    @property
    def cmp(self) -> dict[str, set[str]]:
        return {m: set(fs) for m, fs in self._cmp.items()}

    def _refs_in(self, node):
        """Field names read under ``node`` (``this``-access or literal subscripts)."""
        out = set()

        def visit(n):
            if n.type in _NODE_NESTED or n.type in _NODE_SKIP:
                return
            if n.type == "member_expression":
                obj, prop = _node_member_parts(n, self._src)
                if obj is not None and obj.type == "this" and prop in self.fields:
                    out.add(prop)
                    return
                if obj is not None and obj.type != "super":
                    visit(obj)
                return
            if n.type == "subscript_expression":
                kids = _named(n)
                if kids and kids[0].type == "this" and len(kids) > 1:
                    lit = _node_literal(kids[1], self._src)
                    if lit in self.fields:
                        out.add(lit)
                        return
                    visit(kids[1])
                    return
                for c in kids:
                    visit(c)
                return
            for c in _named(n):
                visit(c)

        visit(node)
        return out

    def _field_of(self, expr, alias):
        """The field ``expr`` is (``this``-access, literal subscript, or loop alias)."""
        if expr.type == "parenthesized_expression":
            kids = _named(expr)
            return self._field_of(kids[0], alias) if kids else None
        if expr.type == "member_expression":
            obj, prop = _node_member_parts(expr, self._src)
            if obj is not None and obj.type == "this" and prop in self.fields:
                return prop
            return None
        if expr.type == "subscript_expression":
            kids = _named(expr)
            if kids and kids[0].type == "this" and len(kids) > 1:
                lit = _node_literal(kids[1], self._src)
                return lit if lit in self.fields else None
            return None
        if expr.type == "identifier":
            return alias.get(_text(expr, self._src))
        return None

    def _method(self, holder, body, dw, reads, calls, mname, baseline):
        alias = {}
        for n in _walk(body):
            if n.type != "for_in_statement" or not _has_anon(n, "of"):
                continue                           # for-in binds keys, not values
            kids = _named(n)
            if len(kids) < 3 or kids[-3].type != "identifier":
                continue                           # destructured targets do not alias
            fs = self._refs_in(kids[-2])
            if len(fs) == 1:
                alias[_text(kids[-3], self._src)] = next(iter(fs))
        pending = []

        def ref(name, write):
            if name in self.fields:
                (dw if write else reads).add(name)

        def walk(n, write):
            t = n.type
            if t in _NODE_NESTED or t in _NODE_SKIP:
                return
            if baseline and t in ("arrow_function", "function_expression", "function_declaration",
                                  "method_definition") and not _runs_now(n):
                return                             # definition-site code runs on call, not at build
            if t == "assignment_expression":
                left = n.child_by_field_name("left")
                right = n.child_by_field_name("right")
                if left is None or right is None:
                    kids = _named(n)
                    left, right = (kids + [None, None])[:2]
                if left is not None:
                    walk(left, True)
                if right is not None:
                    walk(right, False)
                if baseline and left is not None and right is not None \
                        and right.type == "number" and _ZERO_JS.fullmatch(_text(right, self._src)) \
                        and _op(n) == "=":
                    f = self._field_of(left, {})
                    if f is not None:
                        self._zero.add(f)
                return
            if t == "update_expression":
                kids = _named(n)
                if kids:
                    walk(kids[0], True)
                return
            if t == "variable_declarator":
                kids = _named(n)
                if len(kids) > 1:
                    walk(kids[-1], False)
                return
            if t == "call_expression":
                kids = _named(n)
                if kids:
                    callee = _node_callee(kids[0], self._src)
                    if callee in self.methods:
                        calls.add(callee)
                    walk(kids[0], False)
                    for c in kids[1:]:
                        walk(c, False)
                return
            if t == "new_expression":
                kids = _named(n)
                for i, c in enumerate(kids):
                    if i == 0 and c.type not in ("member_expression", "subscript_expression"):
                        continue                   # the callee name itself
                    walk(c, False)
                return
            if t == "member_expression":
                obj, prop = _node_member_parts(n, self._src)
                if obj is not None and obj.type == "this":
                    ref(prop, write)
                elif obj is not None and obj.type != "super":
                    walk(obj, False)
                return
            if t == "subscript_expression":
                kids = _named(n)
                if kids and kids[0].type == "this" and len(kids) > 1:
                    lit = _node_literal(kids[1], self._src)
                    if lit is not None:
                        ref(lit, write)
                    else:
                        walk(kids[1], False)
                else:
                    for c in kids:
                        walk(c, False)
                return
            if t == "binary_expression":
                left = n.child_by_field_name("left")
                right = n.child_by_field_name("right")
                if left is None or right is None:
                    kids = _named(n)
                    left, right = (kids + [None, None])[:2]
                op = _op(n)
                if op in ("/", "%") and right is not None:
                    f = self._field_of(right, {})
                    if f is not None:
                        pending.append((n, f))
                elif op in ("==", "!=", "===", "!=="):
                    for side in (left, right):
                        if side is None:
                            continue
                        f = self._field_of(side, alias)
                        if f is not None:
                            self._cmp.setdefault(mname, set()).add(f)
                if left is not None:
                    walk(left, False)
                if right is not None:
                    walk(right, False)
                return
            if t == "unary_expression":
                if _has_anon(n, "delete"):
                    return                         # Python ignores `del` targets too
                for c in _named(n):
                    walk(c, False)
                return
            if t == "for_in_statement":
                kids = _named(n)
                if len(kids) >= 3:
                    tgt = kids[-3]
                    if tgt.type in ("member_expression", "subscript_expression"):
                        walk(tgt, True)            # `for (this.f of …)` assigns the field
                    elif tgt.type != "identifier":
                        walk(tgt, False)           # patterns: defaults and keys read
                    walk(kids[-2], False)
                    walk(kids[-1], False)
                else:
                    for c in kids:
                        walk(c, False)
                return
            for c in _named(n):
                walk(c, write)

        if holder is not None:                     # parameter defaults read at call time
            for params in _named(holder):
                if params.type == "formal_parameters":
                    for c in _named(params):
                        if c.type != "identifier":
                            walk(c, False)
        walk(body, False)
        for node, f in pending:
            if _open_division(body, node, f, self._refs_in, lambda e: self._field_of(e, {})):
                self._divs.setdefault(f, set()).add(mname)


def _node_member_parts(n, src):
    """A member expression's (object, property name or None)."""
    obj = n.child_by_field_name("object")
    prop = n.child_by_field_name("property")
    if obj is None or prop is None:
        kids = [c for c in _named(n) if c.type != "optional_chain"]
        if obj is None and kids:
            obj = kids[0]
        if prop is None and kids:
            prop = kids[-1]
    name = None
    if prop is not None and prop.type in ("property_identifier", "private_property_identifier"):
        name = _text(prop, src)
    return obj, name


def _go_base(text: str) -> str:
    """A Go type text's base name (``*pkg.T[P]`` -> ``T``)."""
    return text.strip().lstrip("*").split("[", 1)[0].rsplit(".", 1)[-1].strip()


class _GoFacts:
    """One Go struct's init facts: the provider surface over a tree-sitter parse.

    The initializer is the conventional ``NewT`` constructor (``func NewT(...)`` with
    ``T`` among its results); failing that, the file's single ``New*`` whose results omit
    ``T`` but whose return sites construct only ``T`` (interface-named constructors), with
    ``initializer`` set to its real name. A struct with neither has no provider. Field writes
    are receiver stores plus, in the baseline, composite-literal keys and stores to locals
    holding a constructed ``T`` (tracked straight-line; rebinding untracks).

    Bare names never resolve (a bare ``freq`` is a local or package name, never the
    field), so there is no locals pass. Nested functions walk inline in methods but
    are skipped in the baseline, except directly-called literals, which run now.
    Known per-file limits (shared by every reader, sharpest in Go, whose methods
    roam files): methods and ``NewT`` outside the class's file are missed, and every
    miss costs candidates, never adds a bogus one.
    """

    def __init__(self, src: bytes, tree, name, fields):
        self._src = src
        self._tname = name
        self.initializer = "New" + name
        self.fields: set[str] = set(fields)
        self.methods: dict[str, int] = {}
        analyzed: list = []                    # (name, body, receiver or None, baseline)
        found_newt = False
        for n in _walk(tree.root_node):
            if n.type == "method_declaration":
                recv, rname = _go_receiver(n, src)
                if recv is None or _go_base(recv) != name:
                    continue
                mn = next((c for c in _named(n) if c.type == "field_identifier"), None)
                bd = next((c for c in _named(n) if c.type == "block"), None)
                if mn is None:
                    continue
                mname = _text(mn, src)
                self.methods.setdefault(mname, _line(n))
                if bd is not None and not _has_error(bd):
                    analyzed.append((mname, bd, rname, False, n))
            elif n.type == "function_declaration":
                kids = _named(n)
                nm = next((c for c in kids if c.type == "identifier"), None)
                if nm is None or _text(nm, src) != "New" + name:
                    continue
                if not _go_results_mention(n, src, name):
                    continue
                self.methods.setdefault("New" + name, _line(n))
                found_newt = True
                bd = next((c for c in _named(n) if c.type == "block"), None)
                if bd is None or _has_error(bd):
                    self._broken_baseline = True
                else:
                    analyzed.append(("New" + name, bd, None, True, n))
        if not found_newt and "New" + name not in self.methods:
            hit = _go_interface_ctor(tree.root_node, src, name)
            if hit is not None:
                fname, fn, bd = hit
                self.initializer = fname
                self.methods.setdefault(fname, _line(fn))
                if _has_error(bd):
                    self._broken_baseline = True
                else:
                    analyzed.append((fname, bd, None, True, fn))
        self._dw: dict[str, set[str]] = {}
        self._reads: dict[str, set[str]] = {}
        self._calls: dict[str, set[str]] = {}
        self._zero: set[str] = set()
        self._divs: dict[str, set[str]] = {}
        self._cmp: dict[str, set[str]] = {}
        for mname, bd, recv, baseline, holder in analyzed:
            dw, reads, calls = set(), set(), set()
            self._method(bd, dw, reads, calls, mname, baseline, recv)
            self._dw.setdefault(mname, set()).update(dw)
            self._reads.setdefault(mname, set()).update(reads)
            self._calls.setdefault(mname, set()).update(calls)

    def writes(self, m: str) -> set[str]:
        out, seen, work = set(), set(), [m]
        while work:
            cur = work.pop()
            if cur in seen or cur not in self.methods:
                continue
            seen.add(cur)
            out |= self._dw.get(cur, set())
            work.extend(g for g in self._calls.get(cur, ()) if g in self.methods)
        return out

    def direct_writes(self, m: str) -> set[str]:
        return set(self._dw.get(m, ()))

    def readers(self, f: str, besides=()) -> list[str]:
        return sorted(m for m in self.methods if f in self._reads.get(m, ()) and m not in besides)

    @property
    def zero(self) -> set[str]:
        return set(self._zero)

    @property
    def divs(self) -> dict[str, set[str]]:
        return {f: set(ms) for f, ms in self._divs.items()}

    @property
    def cmp(self) -> dict[str, set[str]]:
        return {m: set(fs) for m, fs in self._cmp.items()}

    def _names(self, recv, tracked):
        return ({recv} if recv else set()) | set(tracked)

    def _refs_in(self, node, recv, tracked):
        """Field names read under ``node`` (receiver/tracked access chains)."""
        out, names = set(), self._names(recv, tracked)

        def visit(n):
            if n.type in ("selector_expression", "index_expression", "slice_expression"):
                base, seg = _go_parts(n, self._src)
                if base in names and seg in self.fields:
                    out.add(seg)
            for c in _named(n):
                visit(c)

        visit(node)
        return out

    def _field_of(self, expr, recv, tracked, alias):
        """The field ``expr`` is (receiver/tracked access, or loop alias)."""
        if expr.type == "parenthesized_expression":
            kids = _named(expr)
            return self._field_of(kids[0], recv, tracked, alias) if kids else None
        if expr.type in ("selector_expression", "index_expression", "slice_expression"):
            base, seg = _go_parts(expr, self._src)
            if base in self._names(recv, tracked) and seg in self.fields:
                return seg
            return None
        if expr.type == "identifier":
            return alias.get(_text(expr, self._src))
        return None

    def _bind(self, t, v, tracked, mvalues, baseline, recv):
        """Rebind the ``:=``/``=``/``var`` target ``t`` to the value ``v`` (or untrack)."""
        if t.type != "identifier":
            return
        name = _text(t, self._src)
        if name == "_":
            return
        if v is not None:
            m = _go_method_value(v, self._src, self._names(recv, tracked), self.methods)
            if m is not None:
                mvalues[name] = m
                tracked.pop(name, None)
                return
            if _go_is_construction(v, self._src, self._tname):
                if baseline:
                    tracked[name] = True
                else:
                    tracked.pop(name, None)
                mvalues.pop(name, None)
                return
            if v.type == "identifier":
                other = _text(v, self._src)
                if other in tracked and baseline:
                    tracked[name] = True
                else:
                    tracked.pop(name, None)
                if other in mvalues:
                    mvalues[name] = mvalues[other]
                else:
                    mvalues.pop(name, None)
                return
        tracked.pop(name, None)
        mvalues.pop(name, None)

    def _resolve_target(self, x, recv, tracked):
        """An assignment target's field (receiver/tracked first segment), else None."""
        if x.type in ("selector_expression", "index_expression", "slice_expression"):
            base, seg = _go_parts(x, self._src)
            if base in self._names(recv, tracked) and seg in self.fields:
                return seg
        return None

    def _method(self, body, dw, reads, calls, mname, baseline, recv):
        alias, tracked, mvalues, pending = {}, {}, {}, []

        def ref(name, write):
            if name in self.fields:
                (dw if write else reads).add(name)

        def target(x):
            f = self._resolve_target(x, recv, tracked)
            if f is not None:
                dw.add(f)
                for idx in _go_indices(x):
                    walk(idx, False)
            else:
                walk(x, False)

        def walk(n, write):
            t = n.type
            if t in ("func_literal", "function_declaration") and baseline and not _runs_now(n):
                return
            if t in ("short_var_declaration", "assignment_statement"):
                plain = t == "short_var_declaration" or \
                    any(c.type == "=" for c in n.children if not c.is_named)
                lists = [c for c in _named(n) if c.type == "expression_list"]
                tgts = _named(lists[0]) if lists else []
                vals = _named(lists[1]) if len(lists) > 1 else []
                pairs = list(zip(tgts, vals)) if len(tgts) == len(vals) \
                    else [(x, None) for x in tgts]
                for x, v in pairs:
                    if x.type in ("selector_expression", "index_expression", "slice_expression"):
                        target(x)
                        if baseline and plain and v is not None and v.type == "int_literal" \
                                and _text(v, self._src) == "0":
                            f = self._field_of(x, recv, tracked, {})
                            if f is not None:
                                self._zero.add(f)
                    elif plain:
                        self._bind(x, v, tracked, mvalues, baseline, recv)
                for v in vals:
                    walk(v, False)
                return
            if t == "var_spec":
                kids = _named(n)
                ids = [c for c in kids if c.type == "identifier"]
                lists = [c for c in kids if c.type == "expression_list"]
                has_eq = any(c.type == "=" for c in n.children if not c.is_named)
                if has_eq and lists:
                    vals = _named(lists[-1])
                    pairs = list(zip(ids, vals)) if len(ids) == len(vals) \
                        else [(i, None) for i in ids]
                    for i, v in pairs:
                        self._bind(i, v, tracked, mvalues, baseline, recv)
                    for v in vals:
                        walk(v, False)
                elif not has_eq:
                    tys = [c for c in kids if c.type != "identifier"]
                    ttext = _text(tys[0], self._src) if tys else ""
                    is_ptr = ttext.lstrip().startswith("*")
                    for i in ids:
                        nm = _text(i, self._src)
                        if nm == "_":
                            continue
                        if _go_base(ttext) == self._tname and not is_ptr and baseline:
                            tracked[nm] = True
                        else:
                            tracked.pop(nm, None)
                            mvalues.pop(nm, None)
                return
            if t in ("inc_statement", "dec_statement"):
                kids = _named(n)
                if kids:
                    target(kids[0])
                return
            if t == "call_expression":
                kids = _named(n)
                if not kids:
                    return
                fn = kids[0]
                while fn.type == "parenthesized_expression":
                    inner = _named(fn)
                    fn = inner[0] if inner else None
                    if fn is None:
                        return
                if fn.type == "func_literal":
                    if not baseline or _runs_now(fn):
                        walk(fn, False)
                    for c in kids[1:]:
                        walk(c, False)
                    return
                # A ``go`` call starts a goroutine: its callee runs later, not during
                # construction, so it adds nothing to the caller's synchronous writes.
                launched = n.parent is not None and n.parent.type == "go_statement"
                base, seg = _go_direct_call(fn, self._src)
                if not launched and base in self._names(recv, tracked) and seg in self.methods:
                    calls.add(seg)
                elif fn.type == "identifier":
                    callee = _text(fn, self._src)
                    if callee in mvalues:
                        if not launched:
                            calls.add(mvalues[callee])
                    elif callee in _GO_MUTATING_BUILTINS:
                        args = next((c for c in kids[1:] if c.type == "argument_list"), None)
                        first = _named(args)[0] if args is not None and _named(args) else None
                        if first is not None:
                            f = self._field_of(first, recv, tracked, {})
                            if f is not None:
                                dw.add(f)
                walk(fn, False)
                for c in kids[1:]:
                    walk(c, False)
                return
            if t == "receive_statement":
                kids = _named(n)
                ops = [c.type for c in n.children if not c.is_named]
                if ":=" in ops or "=" in ops:
                    opbyte = next(c.start_byte for c in n.children
                                  if not c.is_named and c.type in (":=", "="))
                    for c in kids:
                        if c.end_byte <= opbyte:
                            tgts = _named(c) if c.type == "expression_list" else [c]
                            for x in tgts:
                                if x.type in ("selector_expression", "index_expression",
                                              "slice_expression"):
                                    target(x)
                                elif x.type == "identifier":
                                    self._bind(x, None, tracked, mvalues, baseline, recv)
                        else:
                            walk(c, False)
                else:
                    for c in kids:
                        walk(c, False)
                return
            if t in ("selector_expression", "index_expression", "slice_expression"):
                base, seg = _go_parts(n, self._src)
                if base in self._names(recv, tracked) and seg in self.fields:
                    ref(seg, write)
                for c in _named(n):
                    walk(c, False)
                return
            if t == "composite_literal":
                lit = next((c for c in _named(n) if c.type == "literal_value"), None)
                if baseline and _go_composite_base(n, self._src) == self._tname and lit is not None:
                    elems = _named(lit)
                    keyed = [e for e in elems if e.type == "keyed_element"]
                    if elems and len(keyed) != len(elems):
                        dw.update(self.fields)     # unkeyed: every field initialized
                    for e in keyed:
                        parts = [c for c in _named(e) if c.type == "literal_element"]
                        if len(parts) >= 2:
                            kid = _named(parts[0])
                            key = _text(kid[0], self._src) \
                                if kid and kid[0].type == "identifier" else None
                            if key in self.fields:
                                dw.add(key)
                                vk = _named(parts[1])
                                if vk and vk[0].type == "int_literal" \
                                        and _text(vk[0], self._src) == "0":
                                    self._zero.add(key)
                for c in _named(n):
                    walk(c, False)
                return
            if t == "binary_expression":
                left = n.child_by_field_name("left")
                right = n.child_by_field_name("right")
                if left is None or right is None:
                    kids = _named(n)
                    left, right = (kids + [None, None])[:2]
                op = _op(n)
                if op in ("/", "%") and right is not None:
                    f = self._field_of(right, recv, tracked, {})
                    if f is not None:
                        pending.append((n, f, frozenset(tracked)))
                elif op in ("==", "!="):
                    for side in (left, right):
                        if side is None:
                            continue
                        f = self._field_of(side, recv, tracked, alias)
                        if f is not None:
                            self._cmp.setdefault(mname, set()).add(f)
                if left is not None:
                    walk(left, False)
                if right is not None:
                    walk(right, False)
                return
            if t == "range_clause":
                kids = _named(n)
                lists = [c for c in kids if c.type == "expression_list"]
                if lists:
                    varnames = [c for c in _named(lists[0]) if c.type == "identifier"]
                    if len(varnames) == 2 and _text(varnames[1], self._src) != "_":
                        fs = self._refs_in(kids[-1], recv, tracked)
                        if len(fs) == 1:
                            alias[_text(varnames[1], self._src)] = next(iter(fs))
                for c in kids:
                    walk(c, False)
                return
            for c in _named(n):
                walk(c, write)

        walk(body, False)
        for node, f, snap in pending:
            if _open_division(body, node, f, lambda t: self._refs_in(t, recv, snap),
                              lambda e: self._field_of(e, recv, snap, {}), _guard_go):
                self._divs.setdefault(f, set()).add(mname)


def _node_callee(fn, src):
    """A call target's method name (``this``-access or literal subscript), else None."""
    while fn.type == "parenthesized_expression":
        kids = _named(fn)
        fn = kids[0] if kids else None
        if fn is None:
            return None
    if fn.type == "member_expression":
        obj, prop = _node_member_parts(fn, src)
        if obj is not None and obj.type == "this":
            return prop
        return None
    if fn.type == "subscript_expression":
        kids = _named(fn)
        if kids and kids[0].type == "this" and len(kids) > 1:
            return _node_literal(kids[1], src)
        return None
    return None


def _node_class_name(n, src):
    for c in _named(n):
        if c.type in ("identifier", "type_identifier"):
            return _text(c, src)
    p = n.parent                       # `const C = class …`: the declarator names it
    while p is not None and p.type != "variable_declarator":
        p = p.parent
    if p is not None:
        for c in _named(p):
            if c.type == "identifier":
                return _text(c, src)
    return None


def _find_node_class(tree, src, start, simple):
    cands = [n for n in _walk(tree.root_node) if n.type in _NODE_CLASS_TYPES]
    if simple:
        for n in cands:
            if _line(n) == start and _node_class_name(n, src) == simple:
                return n
        for n in cands:                        # extractor/tree-sitter start drift: name wins
            if _node_class_name(n, src) == simple:
                return n
        return None
    for n in cands:
        if _line(n) == start:
            return n
    return None


def java_facts(source: str, start: int, simple_name: str | None = None, path=None):
    """One Java class's init facts, or None (no grammar, no class at ``start``,
    or the class subtree has a parse error: partial facts must not feed rules).
    ``path`` is accepted for registry uniformity and ignored (one Java grammar)."""
    parsed = _parse("java", source)
    if parsed is None:
        return None
    tree, src = parsed
    cls = _find_class(tree, src, start, simple_name)
    if cls is None or _has_error(cls):
        return None
    return _JavaFacts(src, cls)


def node_facts(source: str, start: int, simple_name: str | None = None, path: str = ""):
    """One JS/TS class's init facts, or None (no grammar for the suffix, no class at
    ``start``, or the class subtree has a parse error: partial facts must not feed rules)."""
    suffix = "." + path.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    grammar = _NODE_SUFFIX_GRAMMAR.get(suffix)
    if grammar is None:
        return None
    parsed = _parse(grammar, source)
    if parsed is None:
        return None
    tree, src = parsed
    cls = _find_node_class(tree, src, start, simple_name)
    if cls is None or _has_error(cls):
        return None
    return _NodeFacts(src, cls)


_GO_BARE_TYPE = re.compile(r"[A-Za-z_]\w*(\[.*\])?$")


def _go_receiver(n, src):
    """A method declaration's (receiver type text, receiver name) or (None, None)."""
    pls = [c for c in _named(n) if c.type == "parameter_list"]
    if not pls:
        return None, None
    decls = [c for c in _named(pls[0]) if c.type == "parameter_declaration"]
    if not decls:
        return None, None
    ids = [c for c in _named(decls[0]) if c.type == "identifier"]
    tys = [c for c in _named(decls[0]) if c.type != "identifier"]
    if not ids or not tys:
        return None, None
    return _text(tys[-1], src), _text(ids[0], src)


def _go_results_mention(n, src, name, fname=None):
    """Whether the results name the unqualified ``T``. Seeks ``fname`` (default
    ``NewT``) first: pass a candidate's own name — seeking ``NewT`` for a
    differently-named candidate reports False without looking at the results."""
    kids = _named(n)
    try:
        start = next(i for i, c in enumerate(kids)
                     if c.type == "identifier" and _text(c, src) == (fname or "New" + name)) + 1
    except StopIteration:
        return False
    for c in kids[start:]:
        if c.type == "block":
            break
        for x in _walk(c):
            if x.type == "type_identifier" and _text(x, src) == name:
                p, qualified = x.parent, False
                while p is not None and p != c:
                    if p.type == "qualified_type":
                        qualified = True
                        break
                    p = p.parent
                if not qualified:
                    return True
    return False


def _go_parts(expr, src):
    """A selector/index/slice chain's (base identifier or None, first segment or None)."""
    cur, seg = expr, None
    while True:
        kids = _named(cur)
        if cur.type == "selector_expression":
            if len(kids) < 2 or kids[-1].type != "field_identifier":
                return None, None
            seg = _text(kids[-1], src)
            cur = kids[0]
        elif cur.type in ("index_expression", "slice_expression"):
            if not kids:
                return None, None
            cur = kids[0]
        elif cur.type == "identifier":
            return _text(cur, src), seg
        else:
            return None, None


def _go_direct_call(fn, src):
    """A call target's (base, method) for direct ``recv.m`` calls, else (None, None)."""
    while fn.type == "parenthesized_expression":
        kids = _named(fn)
        fn = kids[0] if kids else None
        if fn is None:
            return None, None
    if fn.type != "selector_expression":
        return None, None
    kids = _named(fn)
    if len(kids) < 2 or kids[0].type != "identifier" or kids[-1].type != "field_identifier":
        return None, None
    return _text(kids[0], src), _text(kids[-1], src)


def _go_composite_base(comp, src):
    """A composite literal's struct name, if it is a bare ``T`` (``T[P]`` allowed)."""
    text = "".join(_text(c, src) for c in _named(comp) if c.type != "literal_value")
    text = "".join(text.split())
    m = _GO_BARE_TYPE.fullmatch(text)
    return m.group(0).split("[", 1)[0] if m else None


def _go_is_construction(v, src, name):
    """Whether the value builds a ``T``: a ``T`` literal, ``&`` of one, or ``new(T)``."""
    if v.type == "composite_literal":
        return _go_composite_base(v, src) == name
    if v.type == "unary_expression":
        kids = [c for c in _named(v)]
        return len(kids) == 1 and kids[0].type == "composite_literal" \
            and _go_composite_base(kids[0], src) == name
    if v.type == "call_expression":
        kids = _named(v)
        if not kids or kids[0].type != "identifier" or _text(kids[0], src) != "new":
            return False
        args = next((c for c in kids[1:] if c.type == "argument_list"), None)
        targs = _named(args) if args is not None else []
        return len(targs) == 1 and not targs[0].type.startswith("pointer") \
            and _GO_BARE_TYPE.fullmatch("".join(_text(targs[0], src).split())) is not None \
            and _go_base(_text(targs[0], src)) == name
    return False


def _go_literal_base(expr, src):
    """A composite literal's struct through ``&`` and parens, else None. Mirrors
    ``_go_is_construction`` minus ``new(T)``: ``new`` is not a composite literal
    (``decisions/2026-12-03-e10-scope.md``), so it never evidences a return site,
    while in-body ``new(T)`` keeps tracking as today."""
    while expr.type == "parenthesized_expression":
        kids = _named(expr)
        expr = kids[0] if kids else None
        if expr is None:
            return None
    if expr.type == "composite_literal":
        return _go_composite_base(expr, src)
    if expr.type == "unary_expression":
        kids = [c for c in _named(expr)]
        if len(kids) == 1 and kids[0].type == "composite_literal":
            return _go_composite_base(kids[0], src)
    return None


def _go_ident_builds(body, src, ident):
    """The struct an identifier's assignments build: its composite-literal base when the
    body holds exactly one value-assignment to it and that value is a literal, else None.
    Only rebinding counts (``:=``/``=``/``var x = v``); field and index stores through the
    identifier are not assignments, and neither is a valueless ``var x T`` (condition 1,
    mirroring ``_bind``). Aliasing and ``new()`` disqualify (no chains, no ``new``)."""
    found, count = None, 0
    for n in _walk(body):
        pairs = []
        if n.type in ("short_var_declaration", "assignment_statement"):
            if n.type == "assignment_statement" and not \
                    any(c.type == "=" for c in n.children if not c.is_named):
                continue
            lists = [c for c in _named(n) if c.type == "expression_list"]
            tgts = _named(lists[0]) if lists else []
            vals = _named(lists[1]) if len(lists) > 1 else []
            pairs = list(zip(tgts, vals)) if len(tgts) == len(vals) \
                else [(x, None) for x in tgts]
        elif n.type == "var_spec":
            if not any(c.type == "=" for c in n.children if not c.is_named):
                continue
            kids = _named(n)
            ids = [c for c in kids if c.type == "identifier"]
            lists = [c for c in kids if c.type == "expression_list"]
            vals = _named(lists[-1]) if lists else []
            pairs = list(zip(ids, vals)) if len(ids) == len(vals) \
                else [(i, None) for i in ids]
        for x, v in pairs:
            if x.type == "identifier" and _text(x, src) == ident:
                count += 1
                if v is not None and found is None:
                    found = _go_literal_base(v, src)
    return found if count == 1 and found is not None else None


def _go_returns_construct(fn, src, name):
    """Whether every non-nil return site of the func constructs ``T`` (and at least one
    does): a first result expression that is a ``T`` composite literal, or an identifier
    whose single assignment builds ``T``. ``nil`` is tolerated (error paths); bare returns
    disqualify (a bare path returns whatever the named results hold, so a mixed bare/value
    func may return a non-``T``); anything else disqualifies. Returns
    inside nested func literals are not the func's returns."""
    bd = next((c for c in _named(fn) if c.type == "block"), None)
    if bd is None:
        return False

    def sites(node):
        for c in _named(node):
            if c.type in ("func_literal", "function_declaration"):
                continue
            if c.type == "return_statement":
                yield c
            yield from sites(c)

    seen = False
    for n in sites(bd):
        kids = [c for c in _named(n)]
        if not kids:
            return False                   # bare return: named results may hold a non-T
        first = kids[0]
        if first.type == "expression_list":
            inner = _named(first)
            if not inner:
                return False               # no values at all: same as bare
            first = inner[0]
        if first.type == "nil":
            continue
        if first.type == "identifier":
            if _go_ident_builds(bd, src, _text(first, src)) != name:
                return False
            seen = True
        elif _go_literal_base(first, src) == name:
            seen = True
        else:
            return False
    return seen


def _go_interface_ctor(root, src, name):
    """The file's single interface-named constructor for ``T``: a ``func New*`` whose
    results do not mention ``T`` and whose return sites construct exactly ``T`` — or None
    (none, or several: ambiguity binds nothing)."""
    hits = []
    for n in _walk(root):
        if n.type != "function_declaration":
            continue
        kids = _named(n)
        nm = next((c for c in kids if c.type == "identifier"), None)
        if nm is None:
            continue
        fname = _text(nm, src)
        if not fname.startswith("New") or len(fname) <= 3:
            continue
        if _go_results_mention(n, src, name, fname):
            continue
        bd = next((c for c in kids if c.type == "block"), None)
        if bd is None or not _go_returns_construct(n, src, name):
            continue
        hits.append((fname, n, bd))
    return hits[0] if len(hits) == 1 else None


def _go_indices(n):
    """Index expressions along an access chain (they read, even on write targets)."""
    out = []
    cur = n
    while cur.type in ("selector_expression", "index_expression", "slice_expression"):
        kids = _named(cur)
        if cur.type == "selector_expression":
            if not kids:
                return out
            cur = kids[0]
        else:
            out.extend(kids[1:])
            if not kids:
                return out
            cur = kids[0]
    return out


def _go_method_value(v, src, names, methods):
    """The method a ``recv.m`` value names (a bound method value), else None."""
    base, seg = (None, None)
    if v.type == "selector_expression":
        base, seg = _go_parts(v, src)
    if base in names and seg in methods:
        # direct only: `s.a.m` is a's method, not ours
        kids = _named(v)
        if len(kids) >= 2 and kids[0].type == "identifier":
            return seg
    return None


def _guard_go(p, child):
    """Go guards: ``if`` and condition-loops positionally, ``&&`` as in C."""
    if p.type == "for_statement":
        kids = _named(p)
        if any(c.type == "range_clause" for c in kids):
            return None
        blocks = [c for c in kids if c.type == "block"]
        if not blocks or not _contains(blocks[0], child):
            return None
        slots = [c for c in kids if c.type != "block"]
        cond = None
        if len(slots) == 1 and slots[0].type != "empty_statement":
            cond = slots[0]
        elif len(slots) >= 3 and slots[1].type != "empty_statement":
            cond = slots[1]
        return (cond, blocks[0]) if cond is not None else None
    if p.type == "if_statement":
        kids = _named(p)
        blocks = [c for c in kids if c.type == "block"]
        if not blocks or not _contains(blocks[0], child):
            return None
        init_types = {"short_var_declaration", "assignment_statement", "expression_statement",
                      "empty_statement"}
        cond = next((c for c in kids if c.type != "block" and c.type not in init_types), None)
        return (cond, blocks[0]) if cond is not None else None
    return _guard_via_fields(p, child)


_GO_MUTATING_BUILTINS = frozenset({"delete", "clear", "copy"})


def _go_struct_fields(st, src):
    out = set()
    fl = next((c for c in _named(st) if c.type == "field_declaration_list"), None)
    if fl is None:
        return out
    for d in _named(fl):
        if d.type != "field_declaration":
            continue
        ids = [c for c in _named(d) if c.type == "field_identifier"]
        if ids:
            out.update(_text(i, src) for i in ids if _text(i, src) != "_")
        else:                                                  # embedded: its type name
            for x in _walk(d):
                if x.type == "type_identifier":
                    if _text(x, src) != "_":
                        out.add(_text(x, src))
                    break
    return out


def _find_go_struct(tree, src, start, simple):
    specs = []
    for n in _walk(tree.root_node):
        if n.type != "type_declaration":
            continue
        for s in _named(n):
            if s.type != "type_spec":
                continue
            nm = next((c for c in _named(s) if c.type == "type_identifier"), None)
            st = next((c for c in _named(s) if c.type == "struct_type"), None)
            if nm is not None and st is not None:
                specs.append((_text(nm, src), _line(n), _line(s), st))
    if simple:
        for name, dl, sl, st in specs:
            if name == simple and start in (dl, sl):
                return st, name
        for name, dl, sl, st in specs:
            if name == simple:
                return st, name
        return None, None
    for name, dl, sl, st in specs:
        if start in (dl, sl):
            return st, name
    return None, None


def go_facts(source: str, start: int, simple_name: str | None = None, path=None):
    """One Go struct's init facts, or None (no grammar, no struct at ``start``, no
    ``NewT`` or interface-named constructor, or a parse error in the struct or the
    constructor: partial facts must not feed rules). ``path`` is accepted for registry
    uniformity and ignored (one Go grammar)."""
    parsed = _parse("go", source)
    if parsed is None:
        return None
    tree, src = parsed
    st, name = _find_go_struct(tree, src, start, simple_name)
    if st is None or _has_error(st):
        return None
    facts = _GoFacts(src, tree, name, _go_struct_fields(st, src))
    if facts.initializer not in facts.methods or getattr(facts, "_broken_baseline", False):
        return None
    return facts


# Registration at import (the rules reach providers only through INIT_PROVIDERS).
INIT_PROVIDERS["java"] = java_facts
INIT_PROVIDERS["node"] = node_facts
INIT_PROVIDERS["go"] = go_facts
# A Lean provider plugs in here the same way.


def provider_for(language: str):
    """The init-track provider for an index language, or None (no provider yet)."""
    return INIT_PROVIDERS.get(language)

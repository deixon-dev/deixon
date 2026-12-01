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


def _open_division(body, node, field, refs_in, field_of) -> bool:
    """Whether the division ``node`` by ``field`` can divide by the default: not on the
    true side of a test of the field, not right of a ``&&`` whose left tests it, and not
    after a top-level statement assigning it (``patterns._open_division``, shared by the
    Java and Node readers; neither language has ``%`` string formatting, so that
    carve-out is absent)."""
    child, p = node, node.parent
    while p is not None and p != body:
        if p.type == "if_statement":
            test = p.child_by_field_name("condition")
            cons = p.child_by_field_name("consequence")
            if cons is not None and _contains(cons, child) and test is not None \
                    and field in refs_in(test):
                return False
        elif p.type == "while_statement":
            test = p.child_by_field_name("condition")
            bd = p.child_by_field_name("body")
            if bd is not None and _contains(bd, child) and test is not None \
                    and field in refs_in(test):
                return False
        elif p.type == "ternary_expression":
            test = p.child_by_field_name("condition")
            cons = p.child_by_field_name("consequence")
            if cons is not None and _contains(cons, child) and test is not None \
                    and field in refs_in(test):
                return False
        elif p.type == "binary_expression" and _op(p) == "&&":
            left = p.child_by_field_name("left")
            right = p.child_by_field_name("right")
            if left is None or right is None:
                kids = _named(p)
                left, right = (kids + [None, None])[:2]
            if right is not None and _contains(right, child) and left is not None \
                    and field in refs_in(left):
                return False
        child, p = p, p.parent
    tops = [c for c in _named(body)]
    top = next((st for st in tops if _contains(st, node)), None)
    for st in tops[:tops.index(top)] if top is not None else []:
        if st.type == "expression_statement":
            kids = _named(st)
            e = kids[0] if kids else None
            if e is not None and e.type == "assignment_expression" and _op(e) == "=":
                left = e.child_by_field_name("left")
                if left is None:
                    ek = _named(e)
                    left = ek[0] if ek else None
                if left is not None and field_of(left) == field:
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
                                  "method_definition"):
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


# Registration at import (the rules reach providers only through INIT_PROVIDERS).
INIT_PROVIDERS["java"] = java_facts
INIT_PROVIDERS["node"] = node_facts
# "go" follows; a Lean provider plugs in here the same way.


def provider_for(language: str):
    """The init-track provider for an index language, or None (no provider yet)."""
    return INIT_PROVIDERS.get(language)

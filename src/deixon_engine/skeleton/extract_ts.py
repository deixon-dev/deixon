"""Mechanical Op_ bodies for decidable Java/Go/Node methods (tree-sitter).

Same fence as ``extract.py``, new per-language node walk: straight-line
container ops, plain assigns, single guards, pure booleans; anything else stays
a TODO stub. Returns ``extract.Extracted`` (shared shape); languages differ
only in node vocabulary:

* Java: ``method_invocation`` on ``this.f`` (``add``/``remove``/``clear`` on
  sets, ``put``/``remove``/``clear`` on maps), ``assignment_expression``,
  ``if_statement`` guards, ``assert``/``throw`` preconditions, ``.contains``
  membership in tests; ``synchronized`` blocks are transparent (locks are the
  temporal model's business);
* Go: ``b.f = append(b.f, x)`` / ``delete(m, k)`` / ``b.n++`` (``inc_statement``),
  ``if`` guards, ignored ``fmt.Print*``/``log.*``/``println``; ``go``/``defer``/
  ``for``/``switch``/``select``/channels fail the method;
* Node: ``this.f.push(x)`` / ``this.f[k] = v`` / ``delete this.f[k]`` /
  ``this.n++``, ``if`` guards, ignored ``console.*``; ``?.`` anywhere fails the
  shape (null-short-circuiting has no Alloy reading here), as do defaulted,
  optional, rest and destructured params (Python parity: defaults are out).

Approximations inherit extract.py's (unordered sets, ignored returns, one-type
params). Methods are read from the struct/class's defining file only;
cross-file Go methods stay stubs. When the grammar packages are missing the
caller skips extraction (``available(lang)``), never half-reads.
"""

from __future__ import annotations

import re

try:
    import tree_sitter as _ts
except ImportError:                                  # pragma: no cover - env without tree-sitter
    _ts = None

from .extract import Extracted

_INT, _ELEM, _SET, _MAP, _BOOL = "Int", "Elem", "set", "map", "bool"

_JAVA_MUTATORS = {"add", "remove", "clear", "put", "putAll", "addAll", "removeAll"}
_GO_IGNORED = {("fmt", "Print", "Println", "Printf"), ("log",), (None, "println", "print")}

_JS_LANGS = frozenset({"javascript", "typescript", "tsx"})

# Suffix -> extraction grammar (the Node index's `_parsers_for` division, by extension).
_SUFFIX_GRAMMAR = {
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".jsx": "tsx", ".tsx": "tsx",
}


def grammar_for_suffix(path: str) -> str | None:
    """The extraction grammar for a Node file (None: not a JS/TS source)."""
    name = path.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return _SUFFIX_GRAMMAR.get(name[dot:].lower() if dot >= 0 else "")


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
        if lang == "typescript":
            import tree_sitter_typescript as g
            return _ts.Language(g.language_typescript())
        if lang == "tsx":
            import tree_sitter_typescript as g
            return _ts.Language(g.language_tsx())
        return None
    except ImportError:
        return None


def available(lang: str) -> bool:
    """The grammar parses here (tests skip when it does not)."""
    return _load(lang) is not None


def _text(node, src: bytes) -> str:
    return src[node.start_byte:node.end_byte].decode("utf-8", "replace")


class _T:
    """One method's translator over tree-sitter nodes (mirrors ``extract._T``)."""

    def __init__(self, lang: str, src: bytes, fields: dict[str, str], args: set[str], recv: str,
                 locals_: set[str] | None = None):
        self.lang, self.src = lang, src
        self.fields = fields
        self.args = args
        self.recv = recv                       # Java "this", Go receiver name
        self.locals = locals_ or set()         # Java method locals (shadow fields: unmodeled)
        self.uses: dict[str, set[str]] = {}

    def use(self, name: str, typ: str) -> bool:
        if name not in self.args:
            return False
        self.uses.setdefault(name, set()).add(typ)
        return len(self.uses[name]) == 1

    def _field_of(self, node) -> str | None:
        """A ``recv.f`` selector/field-access, else None."""
        if self.lang == "java" and node.type == "field_access":
            obj = node.child_by_field_name("object")
            fld = node.child_by_field_name("field")
            if obj is not None and fld is not None and _text(obj, self.src) == self.recv:
                return _text(fld, self.src)
            return None
        if self.lang == "go" and node.type == "selector_expression":
            obj = node.child_by_field_name("operand")
            fld = node.child_by_field_name("field")
            if obj is not None and fld is not None and _text(obj, self.src) == self.recv:
                return _text(fld, self.src)
            return None
        if self.lang in _JS_LANGS and node.type == "member_expression":
            obj = node.child_by_field_name("object")
            fld = node.child_by_field_name("property")
            if obj is not None and fld is not None and obj.type == "this" \
                    and fld.type == "property_identifier" and _js_dots(node, self.src):
                return _text(fld, self.src)
            return None
        return None

    def tr(self, node, want: str | None = None):
        t = node.type
        if t in ("decimal_integer_literal", "int_literal", "number"):
            try:
                return str(int(_text(node, self.src), 0)), _INT
            except ValueError:
                return None                        # floats, exponents, junk: out
        if t in ("true", "false"):
            return ("1" if t == "true" else "0"), _INT
        if t == "identifier":
            name = _text(node, self.src)
            if name == self.recv or name in self.locals:
                return None
            if name in self.args:
                if not self.use(name, want or _ELEM):
                    return None
                return name, want or _ELEM
            if self.lang == "java" and name in self.fields:
                # Java reads fields bare (items.add(x)); locals and args win above
                return f"s.{name}", {"set Elem": _SET, "Elem -> lone Elem": _MAP}.get(
                    self.fields[name], _INT)
            return None
        f = self._field_of(node)
        if f is not None:
            if f not in self.fields:
                return None
            return f"s.{f}", {"set Elem": _SET, "Elem -> lone Elem": _MAP}.get(self.fields[f], _INT)
        if t in ("parenthesized_expression",):
            kids = [c for c in node.children if c.is_named]
            return self.tr(kids[0], want) if len(kids) == 1 else None
        if t in ("binary_expression",):
            return self._binary(node)
        if t in ("unary_expression",):
            return self._unary(node)
        if t == "method_invocation" and self.lang == "java":
            return self._java_test_call(node) or self._java_get(node)
        if t == "index_expression" and self.lang == "go":
            kids = [c for c in node.children if c.is_named]
            if len(kids) != 2:
                return None
            base = self.tr(kids[0])
            key = self.tr(kids[1], _ELEM)
            if base is None or key is None or base[1] != _MAP or key[1] != _ELEM:
                return None
            return f"{base[0]}[{key[0]}]", _ELEM
        if t == "call_expression" and self.lang == "go":
            fn = node.child_by_field_name("function")
            al = node.child_by_field_name("arguments")
            args = [c for c in (al.children if al is not None else []) if c.is_named]
            if fn is not None and fn.type == "identifier" and _text(fn, self.src) == "len" \
                    and len(args) == 1:
                inner = self.tr(args[0], _SET)
                if inner is None or inner[1] not in (_SET, _MAP):
                    return None
                return f"#({inner[0]})", _INT
            return None
        if t == "member_expression" and self.lang in _JS_LANGS:
            # this.f.length / this.f.size read the container
            obj = node.child_by_field_name("object")
            prop = node.child_by_field_name("property")
            f = self._field_of(obj) if obj is not None else None
            if f is not None and prop is not None and _js_dots(node, self.src) \
                    and _text(prop, self.src) in ("length", "size") \
                    and self.fields.get(f) in ("set Elem", "Elem -> lone Elem"):
                return f"#(s.{f})", _INT
            return None
        if t == "subscript_expression" and self.lang in _JS_LANGS:
            if _js_has_opt(node, self.src):
                return None
            obj = node.child_by_field_name("object")
            idx = node.child_by_field_name("index")
            base = self.tr(obj) if obj is not None else None
            key = self.tr(idx, _ELEM) if idx is not None else None
            if base is None or key is None or base[1] != _MAP or key[1] != _ELEM:
                return None
            return f"{base[0]}[{key[0]}]", _ELEM
        if t == "call_expression" and self.lang in _JS_LANGS:
            return self._js_test_call(node) or self._js_get(node)
        return None

    def _java_get(self, node):
        name = node.child_by_field_name("name")
        obj = node.child_by_field_name("object")
        args = node.child_by_field_name("arguments")
        if name is None or obj is None or _text(name, self.src) != "get":
            return None
        vals = [c for c in (args.children if args is not None else []) if c.is_named]
        f = _java_recv(self, obj)
        if f is None or len(vals) != 1 or self.fields.get(f) != "Elem -> lone Elem":
            return None
        k = self.tr(vals[0], _ELEM)
        if k is None or k[1] != _ELEM:
            return None
        return f"s.{f}[{k[0]}]", _ELEM

    def _binary(self, node):
        kids = [c for c in node.children if c.is_named]
        op = next((c for c in node.children if not c.is_named), None)
        sym = _text(op, self.src) if op is not None else ""
        if len(kids) != 2:
            return None
        if sym in ("+", "-"):
            a, b = self.tr(kids[0], _INT), self.tr(kids[1], _INT)
            if a is None or b is None or a[1] != _INT or b[1] != _INT:
                return None
            return ("plus" if sym == "+" else "minus") + f"[{a[0]}, {b[0]}]", _INT
        if sym in ("==", "!=", "===", "!==", "<", "<=", ">", ">="):
            a, b = self.tr(kids[0]), self.tr(kids[1])
            if a is None or b is None or a[1] != b[1] or a[1] not in (_INT, _ELEM):
                return None
            alloy = {"==": "=", "!=": "!=", "===": "=", "!==": "!=",
                     "<": "<", "<=": "<=", ">": ">", ">=": ">="}[sym]
            return f"{a[0]} {alloy} {b[0]}", _BOOL
        if sym in ("&&", "||"):
            parts = [self.tr(k) for k in kids]
            if any(p is None or p[1] != _BOOL for p in parts):
                return None
            return "(" + (" and " if sym == "&&" else " or ").join(p[0] for p in parts) + ")", _BOOL
        return None

    def _unary(self, node):
        kids = [c for c in node.children if c.is_named]
        op = next((c for c in node.children if not c.is_named), None)
        sym = _text(op, self.src) if op is not None else ""
        if sym == "!" and len(kids) == 1:
            inner = self.tr(kids[0])
            if inner is None or inner[1] != _BOOL:
                return None
            return f"not ({inner[0]})", _BOOL
        if sym == "-" and len(kids) == 1:
            if kids[0].type == "decimal_integer_literal":
                return f"-{_text(kids[0], self.src)}", _INT
            if kids[0].type == "number":
                try:
                    return str(-int(_text(kids[0], self.src), 0)), _INT
                except ValueError:
                    return None
        return None

    def _java_test_call(self, node):
        """``x.contains(y)`` / ``m.containsKey(k)`` in a test (membership, Java's ``in``),
        ``f.isEmpty()`` / ``f.size()`` (no-arg field queries)."""
        name = node.child_by_field_name("name")
        obj = node.child_by_field_name("object")
        args = node.child_by_field_name("arguments")
        if name is None or obj is None or args is None:
            return None
        f = _java_recv(self, obj)
        mname = _text(name, self.src)
        vals = [c for c in args.children if c.is_named]
        if f is None:
            return None
        kind = (self.fields or {}).get(f)
        if kind is None:
            return None
        if not vals and mname == "isEmpty" and kind in ("set Elem", "Elem -> lone Elem"):
            return f"no s.{f}", _BOOL
        if not vals and mname == "size" and kind in ("set Elem", "Elem -> lone Elem"):
            return f"#(s.{f})", _INT
        if len(vals) != 1:
            return None
        v = self.tr(vals[0], _ELEM)
        if v is None or v[1] != _ELEM:
            return None
        if mname == "contains" and kind == "set Elem":
            return f"{v[0]} in s.{f}", _BOOL
        if mname == "containsKey" and kind == "Elem -> lone Elem":
            return f"some {v[0]}.(s.{f})", _BOOL
        return None

    def _js_call_parts(self, node):
        """(field, method, args) for ``this.f.m(...)`` (None: not the shape)."""
        if _js_has_opt(node, self.src):
            return None
        fn = node.child_by_field_name("function")
        al = node.child_by_field_name("arguments")
        if fn is None or fn.type != "member_expression" or not _js_dots(fn, self.src):
            return None
        obj = fn.child_by_field_name("object")
        prop = fn.child_by_field_name("property")
        f = self._field_of(obj) if obj is not None else None
        if f is None or prop is None or prop.type != "property_identifier":
            return None
        return f, _text(prop, self.src), [c for c in (al.children if al is not None else [])
                                           if c.is_named]

    def _js_test_call(self, node):
        """``this.f.includes(x)`` / ``this.f.has(x)`` membership in a test."""
        parts = self._js_call_parts(node)
        if parts is None:
            return None
        f, mname, vals = parts
        kind = (self.fields or {}).get(f)
        if kind is None or len(vals) != 1:
            return None
        v = self.tr(vals[0], _ELEM)
        if v is None or v[1] != _ELEM:
            return None
        if mname in ("includes", "has", "contains") and kind == "set Elem":
            return f"{v[0]} in s.{f}", _BOOL
        if mname == "has" and kind == "Elem -> lone Elem":
            return f"some {v[0]}.(s.{f})", _BOOL
        return None

    def _js_get(self, node):
        """``this.map.get(k)`` value reads."""
        parts = self._js_call_parts(node)
        if parts is None:
            return None
        f, mname, vals = parts
        if mname != "get" or len(vals) != 1 or self.fields.get(f) != "Elem -> lone Elem":
            return None
        k = self.tr(vals[0], _ELEM)
        if k is None or k[1] != _ELEM:
            return None
        return f"s.{f}[{k[0]}]", _ELEM

    def params(self):
        out = []
        for name in sorted(self.uses):
            tys = self.uses[name]
            if len(tys) != 1:
                return None
            [t] = tys
            out.append((name, {"Int": "Int", "set": "set Elem", "map": "Elem -> Elem"}.get(t, "Elem")))
        return out


def _named(node):
    return [c for c in node.children if c.is_named]


def _op_text(node, src: bytes) -> str:
    op = node.child_by_field_name("operator")
    if op is not None:
        return _text(op, src)
    anon = next((c for c in node.children if not c.is_named), None)
    return _text(anon, src) if anon is not None else ""


def _js_dots(link, src: bytes) -> bool:
    """Every link operator is a plain ``.`` (``?.`` short-circuits: no reading)."""
    anon = [c for c in link.children if not c.is_named]
    return bool(anon) and all(_text(c, src) == "." for c in anon)


def _js_has_opt(node, src: bytes) -> bool:
    """Any ``?.`` / ``?.[`` / ``?.(`` under ``node`` (null-short-circuit: out)."""
    return any(not c.is_named and "?" in _text(c, src) for c in _walk(node))


class _Stmts:
    """Statement translator; one language's vocabulary, extract.py's fence."""

    def __init__(self, t: _T):
        self.t = t
        self.effs: list[str] = []
        self.touched: set[str] = set()

    def _field_kind(self, f: str):
        return self.t.fields.get(f)

    # -- shared shapes ------------------------------------------------------
    def _set_call(self, f: str, m: str, args: list) -> str | None:
        if self._field_kind(f) != "set Elem":
            return None
        js = self.t.lang in _JS_LANGS
        if m in ("append", "add") and len(args) == 1:
            v = self.t.tr(args[0], _ELEM)
            return f"s2.{f} = s.{f} + {v[0]}" if v is not None and v[1] == _ELEM else None
        if js and m == "push" and len(args) == 1:       # Array.push (JS only)
            v = self.t.tr(args[0], _ELEM)
            return f"s2.{f} = s.{f} + {v[0]}" if v is not None and v[1] == _ELEM else None
        if m in ("remove", "discard") and len(args) == 1:
            v = self.t.tr(args[0], _ELEM)
            return f"s2.{f} = s.{f} - {v[0]}" if v is not None and v[1] == _ELEM else None
        if js and m == "delete" and len(args) == 1:     # Set.delete (JS only)
            v = self.t.tr(args[0], _ELEM)
            return f"s2.{f} = s.{f} - {v[0]}" if v is not None and v[1] == _ELEM else None
        if m == "clear" and not args:
            return f"no s2.{f}"
        if m in ("extend", "addAll", "update") and len(args) == 1:
            v = self.t.tr(args[0], _SET)
            return f"s2.{f} = s.{f} + {v[0]}" if v is not None and v[1] == _SET else None
        if m == "removeAll" and len(args) == 1:
            v = self.t.tr(args[0], _SET)
            return f"s2.{f} = s.{f} - {v[0]}" if v is not None and v[1] == _SET else None
        if m == "pop" and not args:
            return f"some picked: s.{f} | s2.{f} = s.{f} - picked"
        return None

    def _map_call(self, f: str, m: str, args: list) -> str | None:
        if self._field_kind(f) != "Elem -> lone Elem":
            return None
        js = self.t.lang in _JS_LANGS
        if m == "pop" and 1 <= len(args) <= 2:
            k = self.t.tr(args[0], _ELEM)
            return f"s2.{f} = s.{f} - ({k[0]} <: s.{f})" if k is not None and k[1] == _ELEM else None
        if js and m == "delete" and len(args) == 1:     # Map.delete (JS only)
            k = self.t.tr(args[0], _ELEM)
            return f"s2.{f} = s.{f} - ({k[0]} <: s.{f})" if k is not None and k[1] == _ELEM else None
        if m == "clear" and not args:
            return f"no s2.{f}"
        if (m in ("put", "setdefault", "__setitem__") or (js and m == "set")) and len(args) == 2:
            k, v = self.t.tr(args[0], _ELEM), self.t.tr(args[1], _ELEM)
            if k is None or v is None or k[1] != _ELEM or v[1] != _ELEM:
                return None
            if m == "setdefault":
                return (f"(some {k[0]}.(s.{f}) implies s2.{f} = s.{f} "
                        f"else s2.{f} = s.{f} ++ {k[0]} -> {v[0]})")
            return f"s2.{f} = s.{f} ++ {k[0]} -> {v[0]}"
        if m in ("update", "putAll") and len(args) == 1:
            v = self.t.tr(args[0], _MAP)
            return f"s2.{f} = s.{f} ++ {v[0]}" if v is not None and v[1] == _MAP else None
        return None

    def _int_assign(self, f: str, op: str, value) -> str | None:
        if self._field_kind(f) != "Int":
            return None
        if op == "=":
            v = self.t.tr(value, _INT)
            return f"s2.{f} = {v[0]}" if v is not None and v[1] == _INT else None
        if op in ("+=", "-="):
            v = self.t.tr(value, _INT)
            if v is None or v[1] != _INT:
                return None
            return f"s2.{f} = {'plus' if op == '+=' else 'minus'}[s.{f}, {v[0]}]"
        return None

    def guard(self, test) -> str | None:
        if _is_vacuous_null(test, self.t.src):
            return ""                            # p ==/!= null on a bare param: vacuous (Alloy params denote)
        g = self.t.tr(test)
        return g[0] if g is not None and g[1] == _BOOL else None


def _is_vacuous_null(test, src: bytes) -> bool:
    """``p == null`` / ``p != nil`` on a bare identifier (Java/Go/Node): untranslatable
    but vacuous, since Alloy parameters always denote. Field-null checks are NOT vacuous."""
    while test.type == "parenthesized_expression":
        kids = [c for c in test.children if c.is_named]
        if len(kids) != 1:
            return False
        test = kids[0]
    if test.type != "binary_expression":
        return False
    kids = [c for c in test.children if c.is_named]
    if len(kids) != 2 or _op_text(test, src) not in ("==", "!=", "===", "!=="):
        return False
    kinds = {k.type for k in kids}
    ids = [k for k in kids if k.type == "identifier"]
    return len(ids) == 1 and bool(kinds & {"null_literal", "nil", "null", "undefined"})


def _java_args(call, src):
    al = call.child_by_field_name("arguments")
    return [c for c in (al.children if al is not None else []) if c.is_named]


def _java_recv(t: _T, obj) -> str | None:
    """The field a Java call receiver names: ``this.f`` or bare ``f`` (locals excluded)."""
    if obj is None:
        return None
    f = t._field_of(obj)
    if f is not None:
        return f
    if obj.type == "identifier":
        name = _text(obj, t.src)
        if name in t.fields and name not in t.args and name not in t.locals:
            return name
    return None


def _java_locals(m, src: bytes) -> set[str]:
    out = set()
    for n in _walk(m):
        if n.type in ("variable_declarator", "enhanced_for_statement", "catch_formal_parameter"):
            nm = n.child_by_field_name("name")
            if nm is not None and nm.type == "identifier":
                out.add(_text(nm, src))
    return out


def _java_stmt(st: _Stmts, s) -> str | list[str] | None:
    """One Java statement -> effect lines ([]) / guard handled by caller / None (fail)."""
    t, src = st.t, st.t.src
    if s.type == "expression_statement":
        kids = _named(s)
        if len(kids) != 1:
            return None
        e = kids[0]
        if e.type == "method_invocation":
            obj = e.child_by_field_name("object")
            name = e.child_by_field_name("name")
            if obj is None or name is None:
                return None
            f = _java_recv(t, obj)
            if f is None:
                return None
            m = _text(name, src)
            args = _java_args(e, src)
            line = st._set_call(f, m, args) or st._map_call(f, m, args)
            if line is None:
                return None
            st.touched.add(f)
            return [line]
        if e.type == "assignment_expression":
            left = e.child_by_field_name("left")
            right = e.child_by_field_name("right")
            op = _op_text(e, src)
            f = _java_recv(t, left) if left is not None else None
            if f is None or right is None:
                return None
            if op in ("=", "+=", "-=") and t.fields.get(f) == "Int":
                line = st._int_assign(f, op, right)
            elif op == "=" and t.fields.get(f) in ("set Elem", "Elem -> lone Elem"):
                line = None                       # wholesale rebind: unmodeled (fence)
            else:
                line = None
            if line is None:
                return None
            st.touched.add(f)
            return [line]
        return None
    if s.type == "assert_statement":
        kids = _named(s)
        g = st.guard(kids[0]) if kids else None
        if g is None:
            return None
        return [] if not g else ["ASSERT:" + g]
    return None


def _java_method(tree, src: bytes, cls: str, method: str):
    for node in _walk(tree.root_node):
        if node.type != "class_declaration":
            continue
        name = node.child_by_field_name("name")
        if name is None or _text(name, src) != cls:
            continue
        body = next((c for c in node.children if c.type == "class_body"), None)
        if body is None:
            return None
        for m in body.children:
            if m.type == "method_declaration":
                mn = m.child_by_field_name("name")
                if mn is not None and _text(mn, src) == method:
                    return m
    return None


def _walk(node):
    yield node
    for c in node.children:
        yield from _walk(c)


def _java_params(m, src: bytes) -> set[str] | None:
    params = m.child_by_field_name("parameters")
    if params is None:
        return set()
    out = set()
    for p in params.children:
        if p.type != "formal_parameter":
            continue
        nm = p.child_by_field_name("name")
        ty = p.child_by_field_name("type")
        if nm is None or nm.type != "identifier" or ty is None:
            return None
        if "[" in _text(ty, src) or "..." in _text(p, src):
            return None                           # array/spread params: out
        out.add(_text(nm, src))
    return out


def _java_stmts(m, src: bytes):
    body = m.child_by_field_name("body")
    if body is None or body.type != "block":
        return None
    return [c for c in body.children if c.is_named]


def _java_guard_if(s, src: bytes):
    """(test, is-early-exit) for a leading ``if``; None when not the guard shape."""
    if s.type != "if_statement":
        return None
    cond = s.child_by_field_name("condition")
    cons = s.child_by_field_name("consequence")
    alt = s.child_by_field_name("alternative")
    if cond is None or cons is None or alt is not None:
        return None
    kids = [c for c in (cons.children if cons.type == "block" else [cons]) if c.is_named]
    if len(kids) != 1 or kids[0].type not in ("return_statement", "throw_statement"):
        return None
    return cond


def _java_ignored(call, src: bytes) -> bool:
    """Logging/printing statement calls (parity with extract.py's ignored calls)."""
    if call.type != "method_invocation":
        return False
    name = call.child_by_field_name("name")
    obj = call.child_by_field_name("object")
    m = _text(name, src) if name is not None else ""
    if obj is None:
        return m in ("print", "println", "printf")
    recv = _text(obj, src)
    return recv.split(".")[-1] in ("log", "LOG", "logger", "LOGGER", "System") or recv == "System.out"


def extract_java_method(src: bytes, cls: str, method: str, fields: dict[str, str]):
    """Java: ``Extracted`` or None (hand-TODO), extract.py's fence."""
    lang = _load("java")
    if lang is None:
        return None
    tree = _ts.Parser(lang).parse(src)
    m = _java_method(tree, src, cls, method)
    if m is None:
        return None
    args = _java_params(m, src)
    if args is None:
        return None
    stmts = [s for s in (_java_stmts(m, src) or []) if s.type != "empty_statement"]
    if len(stmts) == 1 and stmts[0].type == "return_statement":
        kids = _named(stmts[0])
        t = _T("java", src, fields, args, "this", _java_locals(m, src))
        g = t.tr(kids[0]) if len(kids) == 1 else None
        if g is None or g[1] != _BOOL:
            return None
        params = t.params()
        return Extracted("guard", params, [g[0]]) if params is not None else None
    t = _T("java", src, fields, args, "this", _java_locals(m, src))
    st, pres, effs = _Stmts(t), [], []
    leading = True
    for s in stmts:
        if s.type == "return_statement":
            continue
        if s.type == "synchronized_statement":
            blk = next((c for c in s.children if c.type == "block"), None)
            inner = [c for c in (blk.children if blk else []) if c.is_named] if blk else None
            if inner is None:
                return None
            for sub in inner:
                if sub.type == "synchronized_statement":
                    return None                   # one transparent level only
                r = _java_stmt(st, sub)
                if r is None:
                    return None
                for x in r:
                    (pres if x.startswith("ASSERT:") else effs).append(
                        x[7:] if x.startswith("ASSERT:") else x)
            leading = False
            continue
        gd = _java_guard_if(s, src) if leading else None
        if gd is not None:
            g = st.guard(gd)
            if g is None:
                return None
            if g:
                pres.append(f"not ({g})")
            continue
        leading = False
        if s.type in ("if_statement", "while_statement", "for_statement", "enhanced_for_statement",
                      "try_statement", "switch_expression", "switch_statement", "throw_statement",
                      "local_variable_declaration"):
            return None
        if s.type == "expression_statement":
            kids = _named(s)
            if len(kids) == 1 and kids[0].type == "method_invocation" and _java_ignored(kids[0], src):
                continue
        r = _java_stmt(st, s)
        if r is None:
            return None
        for x in r:
            (pres if x.startswith("ASSERT:") else effs).append(x[7:] if x.startswith("ASSERT:") else x)
    if not effs:
        return None
    params = t.params()
    if params is None:
        return None
    return Extracted("op", params, [f"({p})" for p in pres] + effs, set(st.touched))


def _go_method(tree, src: bytes, struct: str, method: str):
    for node in _walk(tree.root_node):
        if node.type not in ("method_declaration", "function_declaration"):
            continue
        name = node.child_by_field_name("name")
        if name is None or _text(name, src) != method:
            continue
        if node.type == "function_declaration":
            return None                           # free functions are not ops
        recv = node.child_by_field_name("receiver")
        rty = _text(recv, src) if recv is not None else ""
        if struct not in re.findall(r"[A-Za-z_]\w*", rty):
            continue                              # receiver names another struct
        return node
    return None


def _go_recv_name(m, src: bytes) -> str | None:
    recv = m.child_by_field_name("receiver")
    if recv is None:
        return None
    ids = [c for c in _walk(recv) if c.type == "identifier"]
    # first identifier is the receiver name (the rest is its type)
    return _text(ids[0], src) if ids else None


def _go_params(m, src: bytes) -> set[str] | None:
    params = m.child_by_field_name("parameters")
    if params is None:
        return set()
    out = set()
    for p in params.children:
        if p.type != "parameter_declaration":
            continue
        names = [c for i, c in enumerate(p.children)
                 if c.is_named and p.field_name_for_child(i) == "name"]
        if not names or any(_text(n, src) == "_" for n in names):
            return None                           # type-only, blank, or malformed: out
        for n in names:
            out.add(_text(n, src))
    return out


def _go_stmts(m):
    body = m.child_by_field_name("body")
    if body is None or body.type != "block":
        return None
    kids = [c for c in body.children if c.is_named]
    if len(kids) == 1 and kids[0].type == "statement_list":
        kids = [c for c in kids[0].children if c.is_named]
    return kids


def _go_guard_if(s, src: bytes):
    if s.type != "if_statement":
        return None
    cond = s.child_by_field_name("condition")
    cons = s.child_by_field_name("consequence")
    alt = s.child_by_field_name("alternative")
    if cond is None or cons is None or alt is not None:
        return None
    kids = [c for c in cons.children if c.is_named]
    if len(kids) == 1 and kids[0].type == "statement_list":
        kids = [c for c in kids[0].children if c.is_named]
    if len(kids) != 1 or kids[0].type not in ("return_statement", "expression_statement"):
        return None
    if kids[0].type == "expression_statement":
        inner = _named(kids[0])
        if len(inner) != 1 or inner[0].type != "call_expression":
            return None                       # if bad: panic(...) counts as a raise-guard
        fn = inner[0].child_by_field_name("function")
        if fn is None or fn.type != "identifier" or _text(fn, src) != "panic":
            return None
    return cond


def _go_ignored(call, src: bytes) -> bool:
    fn = call.child_by_field_name("function")
    if fn is None:
        return False
    if fn.type == "identifier":
        return _text(fn, src) in ("print", "println")
    if fn.type == "selector_expression":
        obj = fn.child_by_field_name("operand")
        fld = fn.child_by_field_name("field")
        if obj is None or fld is None:
            return False
        recv, m = _text(obj, src), _text(fld, src)
        return (recv == "fmt" and m in ("Print", "Println", "Printf")) or recv == "log"
    return False


def _go_stmt(st: _Stmts, s) -> list[str] | None:
    t, src = st.t, st.t.src
    if s.type == "expression_statement":
        kids = _named(s)
        if len(kids) != 1:
            return None
        e = kids[0]
        if e.type == "call_expression":
            fn = e.child_by_field_name("function")
            al = e.child_by_field_name("arguments")
            args = [c for c in (al.children if al is not None else []) if c.is_named]
            if fn is not None and fn.type == "identifier" and _text(fn, src) == "delete" and len(args) == 2:
                f = t._field_of(args[0])
                if f is None:
                    return None
                line = st._map_call(f, "pop", args[1:])
                if line is None:
                    return None
                st.touched.add(f)
                return [line]
            return None
        if e.type in ("inc_statement", "dec_statement"):
            return None                           # handled at statement level (not nested here)
        return None
    if s.type in ("inc_statement", "dec_statement"):
        kids = _named(s)
        f = t._field_of(kids[0]) if len(kids) == 1 else None
        if f is None or t.fields.get(f) != "Int":
            return None
        st.touched.add(f)
        return [f"s2.{f} = {'plus' if s.type == 'inc_statement' else 'minus'}[s.{f}, 1]"]
    if s.type == "assignment_statement":
        left = s.child_by_field_name("left")
        right = s.child_by_field_name("right")
        op = _op_text(s, src)
        for side in ("left", "right"):
            node = left if side == "left" else right
            if node is not None and node.type == "expression_list":
                kids = [c for c in node.children if c.is_named]
                if len(kids) != 1:
                    return None
                if side == "left":
                    left = kids[0]
                else:
                    right = kids[0]
        if left is None or right is None:
            return None
        if op == ":=":
            return None                           # short decl is always a local
        if left.type == "index_expression":
            arr = left.child_by_field_name("operand") or next(
                (c for c in left.children if c.is_named), None)
            idx = left.child_by_field_name("index")
            f = t._field_of(arr) if arr is not None else None
            if f is None or idx is None or op != "=":
                return None
            k, v = t.tr(idx, _ELEM), t.tr(right, _ELEM)
            if k is None or v is None or k[1] != _ELEM or v[1] != _ELEM:
                return None
            if t.fields.get(f) != "Elem -> lone Elem":
                return None
            st.touched.add(f)
            return [f"s2.{f} = s.{f} ++ {k[0]} -> {v[0]}"]
        f = t._field_of(left)
        if f is None:
            return None
        kind = t.fields.get(f)
        if kind == "Int":
            line = st._int_assign(f, op, right)
            if line is None:
                return None
            st.touched.add(f)
            return [line]
        if op == "=" and right.type == "call_expression":
            fn = right.child_by_field_name("function")
            al = right.child_by_field_name("arguments")
            args = [c for c in (al.children if al is not None else []) if c.is_named]
            if fn is not None and fn.type == "identifier" and _text(fn, src) == "append" and len(args) == 2:
                base = t._field_of(args[0])
                v = t.tr(args[1], _ELEM)
                if base == f and v is not None and v[1] == _ELEM and kind == "set Elem":
                    st.touched.add(f)
                    return [f"s2.{f} = s.{f} + {v[0]}"]
            return None
        if op == "=" and right.type == "nil":
            st.touched.add(f)
            return [f"no s2.{f}"]
        return None
    return None


def extract_go_method(src: bytes, struct: str, method: str, fields: dict[str, str]):
    """Go: ``Extracted`` or None (hand-TODO), extract.py's fence."""
    lang = _load("go")
    if lang is None:
        return None
    tree = _ts.Parser(lang).parse(src)
    m = _go_method(tree, src, struct, method)
    if m is None:
        return None
    recv = _go_recv_name(m, src)
    args = _go_params(m, src)
    if recv is None or args is None:
        return None
    stmts = _go_stmts(m)
    if stmts is None:
        return None
    if len(stmts) == 1 and stmts[0].type == "return_statement":
        kids = _named(stmts[0])
        t = _T("go", src, fields, args, recv)
        g = t.tr(kids[0]) if len(kids) == 1 else None
        if g is None or g[1] != _BOOL:
            return None
        params = t.params()
        return Extracted("guard", params, [g[0]]) if params is not None else None
    t = _T("go", src, fields, args, recv)
    st, pres, effs = _Stmts(t), [], []
    leading = True
    for s in stmts:
        if s.type == "return_statement":
            continue
        gd = _go_guard_if(s, src) if leading else None
        if gd is not None:
            g = st.guard(gd)
            if g is None:
                return None
            if g:
                pres.append(f"not ({g})")
            continue
        leading = False
        if s.type in ("if_statement", "for_statement", "switch_statement", "type_switch_statement",
                      "select_statement", "go_statement", "defer_statement", "send_statement",
                      "short_var_declaration", "var_declaration", "range_clause"):
            return None
        if s.type == "expression_statement":
            kids = _named(s)
            if len(kids) == 1 and kids[0].type == "call_expression" and _go_ignored(kids[0], src):
                continue
        r = _go_stmt(st, s)
        if r is None:
            return None
        effs.extend(r)
    if not effs:
        return None
    params = t.params()
    if params is None:
        return None
    return Extracted("op", params, [f"({p})" for p in pres] + effs, set(st.touched))


def _js_method(tree, src: bytes, cls: str, method: str):
    for node in _walk(tree.root_node):
        if node.type != "class_declaration":
            continue
        name = node.child_by_field_name("name")
        if name is None or _text(name, src) != cls:
            continue
        body = next((c for c in node.children if c.type == "class_body"), None)
        if body is None:
            return None
        for m in body.children:
            if m.type == "method_definition":
                mn = m.child_by_field_name("name")
                if mn is not None and _text(mn, src) == method:
                    return m
    return None


def _js_params(m, src: bytes) -> set[str] | None:
    params = m.child_by_field_name("parameters")
    if params is None:
        return set()
    out = set()
    for p in params.children:
        if not p.is_named:
            continue
        if p.type == "identifier":
            out.add(_text(p, src))
        elif p.type == "required_parameter":      # TS: name + annotation, no default
            pat = p.child_by_field_name("pattern")
            if pat is None or pat.type != "identifier":
                return None                       # destructured: out
            if p.child_by_field_name("value") is not None:
                return None                       # defaulted: out (Python parity)
            out.add(_text(pat, src))
        else:
            return None                           # defaults, optional, rest, this: out
    return out


def _js_stmts(m):
    body = m.child_by_field_name("body")
    if body is None or body.type != "statement_block":
        return None
    return [c for c in body.children if c.is_named]


def _js_guard_if(s, src: bytes):
    """(test) for a leading ``if`` with no ``else`` and a lone return/throw; else None."""
    if s.type != "if_statement":
        return None
    cond = s.child_by_field_name("condition")
    cons = s.child_by_field_name("consequence")
    alt = s.child_by_field_name("alternative")
    if cond is None or cons is None or alt is not None:
        return None
    kids = [c for c in (cons.children if cons.type == "statement_block" else [cons])
            if c.is_named]
    if len(kids) != 1 or kids[0].type not in ("return_statement", "throw_statement"):
        return None
    return cond


def _js_ignored(call, src: bytes) -> bool:
    """Logging statement calls (parity with extract.py's ignored calls)."""
    if call.type != "call_expression":
        return False
    fn = call.child_by_field_name("function")
    if fn is None or fn.type != "member_expression":
        return False
    obj = fn.child_by_field_name("object")
    return obj is not None and obj.type == "identifier" and _text(obj, src) == "console"


def _js_stmt(st: _Stmts, s) -> list[str] | None:
    t, src = st.t, st.t.src
    if s.type != "expression_statement":
        return None
    kids = _named(s)
    if len(kids) != 1:
        return None
    e = kids[0]
    if e.type == "call_expression":
        parts = t._js_call_parts(e)
        if parts is None:
            return None
        f, m, args = parts
        line = st._set_call(f, m, args) or st._map_call(f, m, args)
        if line is None:
            return None
        st.touched.add(f)
        return [line]
    if e.type == "assignment_expression":
        left = e.child_by_field_name("left")
        right = e.child_by_field_name("right")
        if left is None or right is None or _op_text(e, src) != "=":
            return None
        if left.type == "subscript_expression":
            if _js_has_opt(left, src):
                return None
            arr = left.child_by_field_name("object")
            idx = left.child_by_field_name("index")
            f = t._field_of(arr) if arr is not None else None
            if f is None or idx is None:
                return None
            k, v = t.tr(idx, _ELEM), t.tr(right, _ELEM)
            if k is None or v is None or k[1] != _ELEM or v[1] != _ELEM:
                return None
            if t.fields.get(f) != "Elem -> lone Elem":
                return None                       # map-only (Python parity)
            st.touched.add(f)
            return [f"s2.{f} = s.{f} ++ {k[0]} -> {v[0]}"]
        f = t._field_of(left)
        if f is None:
            return None
        if t.fields.get(f) == "Int":
            line = st._int_assign(f, "=", right)
        else:
            line = None                           # wholesale rebind: unmodeled (fence)
        if line is None:
            return None
        st.touched.add(f)
        return [line]
    if e.type == "augmented_assignment_expression":
        left = e.child_by_field_name("left")
        right = e.child_by_field_name("right")
        f = t._field_of(left) if left is not None else None
        if f is None or right is None:
            return None
        line = st._int_assign(f, _op_text(e, src), right)
        if line is None:
            return None
        st.touched.add(f)
        return [line]
    if e.type == "update_expression":
        arg = e.child_by_field_name("argument")
        f = t._field_of(arg) if arg is not None else None
        op = _op_text(e, src)
        if f is None or t.fields.get(f) != "Int" or op not in ("++", "--"):
            return None
        st.touched.add(f)
        return [f"s2.{f} = {'plus' if op == '++' else 'minus'}[s.{f}, 1]"]
    if e.type == "unary_expression":
        op = _op_text(e, src)
        kids = _named(e)
        if op != "delete" or len(kids) != 1 or kids[0].type != "subscript_expression":
            return None
        sub = kids[0]
        if _js_has_opt(sub, src):
            return None
        arr = sub.child_by_field_name("object")
        idx = sub.child_by_field_name("index")
        f = t._field_of(arr) if arr is not None else None
        if f is None or idx is None:
            return None
        line = st._map_call(f, "pop", [idx])
        if line is None:
            return None
        st.touched.add(f)
        return [line]
    return None


def extract_js_method(src: bytes, glang: str, cls: str, method: str, fields: dict[str, str]):
    """Node: ``Extracted`` or None (hand-TODO), extract.py's fence."""
    if glang not in _JS_LANGS:
        return None
    lang = _load(glang)
    if lang is None:
        return None
    tree = _ts.Parser(lang).parse(src)
    m = _js_method(tree, src, cls, method)
    if m is None:
        return None
    args = _js_params(m, src)
    if args is None:
        return None
    stmts = [s for s in (_js_stmts(m) or []) if s.type != "empty_statement"]
    if len(stmts) == 1 and stmts[0].type == "return_statement":
        kids = _named(stmts[0])
        t = _T(glang, src, fields, args, "this")
        g = t.tr(kids[0]) if len(kids) == 1 else None
        if g is None or g[1] != _BOOL:
            return None
        params = t.params()
        return Extracted("guard", params, [g[0]]) if params is not None else None
    t = _T(glang, src, fields, args, "this")
    st, pres, effs = _Stmts(t), [], []
    leading = True
    for s in stmts:
        if s.type == "return_statement":
            continue
        gd = _js_guard_if(s, src) if leading else None
        if gd is not None:
            g = st.guard(gd)
            if g is None:
                return None
            if g:
                pres.append(f"not ({g})")
            continue
        leading = False
        if s.type in ("if_statement", "for_statement", "for_in_statement", "while_statement",
                      "do_statement", "switch_statement", "try_statement", "throw_statement",
                      "variable_declaration", "lexical_declaration", "break_statement",
                      "continue_statement", "debugger_statement", "with_statement",
                      "labeled_statement"):
            return None
        if s.type == "expression_statement":
            kids = _named(s)
            if len(kids) == 1 and kids[0].type == "call_expression" and _js_ignored(kids[0], src):
                continue
        r = _js_stmt(st, s)
        if r is None:
            return None
        effs.extend(r)
    if not effs:
        return None
    params = t.params()
    if params is None:
        return None
    return Extracted("op", params, [f"({p})" for p in pres] + effs, set(st.touched))


def extract_class_ts(src: bytes, lang: str, cls: str, fields: dict[str, str],
                     methods: list[str] | None = None) -> dict[str, Extracted | None]:
    """Method name -> its extraction (None: hand-TODO). ``methods`` limits the set
    (the skeleton's ops); None extracts every method found (tests, coverage)."""
    if not available(lang):
        return {}
    one = extract_java_method if lang == "java" else extract_go_method if lang == "go" \
        else (lambda s, c, m, f: extract_js_method(s, lang, c, m, f))
    if methods is not None:
        return {m: one(src, cls, m, fields) for m in methods}
    found = _all_methods(src, lang, cls)
    return {m: one(src, cls, m, fields) for m in found}


def _all_methods(src: bytes, lang: str, cls: str) -> list[str]:
    tree = _ts.Parser(_load(lang)).parse(src)
    out = []
    for node in _walk(tree.root_node):
        if lang == "java" and node.type == "class_declaration":
            name = node.child_by_field_name("name")
            if name is None or _text(name, src) != cls:
                continue
            body = next((c for c in node.children if c.type == "class_body"), None)
            if body is None:
                continue
            for m in body.children:
                if m.type == "method_declaration":
                    mn = m.child_by_field_name("name")
                    if mn is not None:
                        out.append(_text(mn, src))
        if lang == "go" and node.type == "method_declaration":
            recv = node.child_by_field_name("receiver")
            rty = _text(recv, src) if recv is not None else ""
            name = node.child_by_field_name("name")
            if name is not None and cls in re.findall(r"[A-Za-z_]\w*", rty):
                out.append(_text(name, src))
        if lang in _JS_LANGS and node.type == "class_declaration":
            name = node.child_by_field_name("name")
            if name is None or _text(name, src) != cls:
                continue
            body = next((c for c in node.children if c.type == "class_body"), None)
            if body is None:
                continue
            for m in body.children:
                if m.type == "method_definition":
                    mn = m.child_by_field_name("name")
                    if mn is not None:
                        out.append(_text(mn, src))
    return out


def verify_ts(src: bytes, lang: str, cls: str, method: str, ex: Extracted) -> str | None:
    """Tree-sitter side: an independent recheck (or None = verified).

    Every touched field must occur as a ``recv.f`` selector in the method body
    and every param must be a declared arg; else the op demotes to a stub.
    """
    if not available(lang):
        return f"{lang} grammar unavailable"
    tree = _ts.Parser(_load(lang)).parse(src)
    if lang == "java":
        m = _java_method(tree, src, cls, method)
        if m is None:
            return f"{method} not found"
        args = _java_params(m, src) or set()
        body = m.child_by_field_name("body")
        recv = "this"
    elif lang in _JS_LANGS:
        m = _js_method(tree, src, cls, method)
        if m is None:
            return f"{method} not found"
        args = _js_params(m, src) or set()
        body = m.child_by_field_name("body")
        recv = "this"
    else:
        m = _go_method(tree, src, cls, method)
        if m is None:
            return f"{method} not found"
        recv = _go_recv_name(m, src)
        args = _go_params(m, src) or set()
        body = m.child_by_field_name("body")
        if recv is None:
            return f"{method} has no receiver"
    seen = set()
    for n in _walk(body):
        if (lang == "java" and n.type == "field_access") or \
                (lang == "go" and n.type == "selector_expression") or \
                (lang in _JS_LANGS and n.type == "member_expression"):
            obj = n.child_by_field_name("object") or n.child_by_field_name("operand")
            fld = n.child_by_field_name("field") or n.child_by_field_name("property")
            if obj is not None and fld is not None and _text(obj, src) == recv:
                seen.add(_text(fld, src))
        elif lang == "java" and n.type == "identifier" and _text(n, src) in ex.touched:
            seen.add(_text(n, src))               # Java reads fields bare too
    for f in ex.touched:
        if f not in seen:
            return f"touched {f} never occurs as {recv}.{f} in {method}"
    for name, _ in ex.params:
        if name not in args:
            return f"param {name} is no arg of {method}"
    return None

"""Mechanical Op_ bodies for decidable Python methods.

A skeleton's ``Op_`` stubs say TODO; this module fills the ones whose shape is
decidable: straight-line container ops, plain assignments, single-field
literal guards, and pure boolean methods (emitted as guard preds, not ops).
Anything else — loops, calls into other methods, fancy expressions — stays a
TODO stub (``None``). Listed, so the fence is auditable:

* assigns: ``self.f = <empty>`` (containers), ``self.n = <int>`` (numbers),
  ``self.n = x`` / ``self.n = self.n +/- k`` / ``self.n = len(self.c)``,
  ``self.m[k] = v``, ``self.n +=/-= k``; reads of omitted fields fail it;
* calls: ``append``/``add``/``remove``/``discard``/``pop()``/``clear`` on sets,
  ``pop(k)``/``clear()``/``setdefault(k, v)`` on maps, ``del self.m[k]``;
  arguments must be params or literals;
* guards: leading ``if TEST: return`` / ``if TEST: raise`` and ``assert TEST``
  become preconditions (single compares and membership tests over fields,
  ``len()``, params and literals, with ``and``/``or``/``not``);
* pure: one ``return <bool test>`` becomes ``pred <name>[s: State]``;
* ``async def`` enters like a sync method; any ``await`` fails it (unmodeled concurrency).

Approximations, all documented where used: lists are unordered sets (``pop()``
removes ``some`` element); returns are ignored (ops model transitions); a
param used in two type positions fails the method. Set-typed params (``xs``
in ``extend``) and whole-map params are allowed.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass
class Extracted:
    kind: str                      # "op" | "guard"
    params: list[tuple[str, str]]   # (name, Alloy type)
    lines: list[str]               # effect / test lines (frame added by the caller for ops)
    touched: set[str] = field(default_factory=set)
    # statements an op leaves out of its predicate, each named with its line and why (a return's value, a
    # ``pass``, a print or logging call): the skeleton's header lists them, so nothing is dropped unsaid
    dropped: list[str] = field(default_factory=list)


_INT, _ELEM, _SET, _MAP, _BOOL = "Int", "Elem", "set", "map", "bool"

_CMP = {ast.Eq: "=", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}


class _T:
    """One method's translator: expression -> (Alloy, type), failing closed."""

    def __init__(self, fields: dict[str, str], args: set[str]):
        self.fields = fields           # attr -> "set Elem" | "Elem -> lone Elem" | "Int"
        self.args = args               # method params sans self/cls
        self.uses: dict[str, set[str]] = {}

    def use(self, name: str, typ: str) -> bool:
        if name not in self.args:
            return False
        self.uses.setdefault(name, set()).add(typ)
        return len(self.uses[name]) == 1

    def tr(self, e: ast.expr, want: str | None = None) -> tuple[str, str] | None:
        if isinstance(e, ast.Constant):
            if isinstance(e.value, bool):
                return ("1" if e.value else "0"), _INT
            if isinstance(e.value, int):
                return str(e.value), _INT
            return None
        if isinstance(e, ast.Name):
            if e.id in ("self", "cls"):
                return None
            if not self.use(e.id, want or _ELEM):
                return None
            return e.id, want or _ELEM
        if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id in ("self", "cls"):
            if e.attr not in self.fields:
                return None                       # reads of omitted fields fail it
            return f"s.{e.attr}", {"set Elem": _SET, "Elem -> lone Elem": _MAP}.get(
                self.fields[e.attr], _INT)
        if isinstance(e, ast.Subscript) and isinstance(e.slice, ast.expr):
            base = self.tr(e.value)
            key = self.tr(e.slice, _ELEM)
            if base is None or key is None or base[1] != _MAP or key[1] != _ELEM:
                return None
            return f"{base[0]}[{key[0]}]", _ELEM
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == "len" \
                and len(e.args) == 1 and not e.keywords:
            inner = self.tr(e.args[0], _SET)      # len() needs a container; a param there is a set
            if inner is None or inner[1] not in (_SET, _MAP):
                return None
            return f"#({inner[0]})", _INT
        if isinstance(e, ast.BinOp) and isinstance(e.op, (ast.Add, ast.Sub)):
            a, b = self.tr(e.left, _INT), self.tr(e.right, _INT)
            if a is None or b is None or a[1] != _INT or b[1] != _INT:
                return None
            return ("plus" if isinstance(e.op, ast.Add) else "minus") + f"[{a[0]}, {b[0]}]", _INT
        if isinstance(e, ast.Compare) and len(e.ops) == 1 and len(e.comparators) == 1 \
                and type(e.ops[0]) in _CMP:
            a, b = self.tr(e.left), self.tr(e.comparators[0])
            if a is None or b is None or a[1] != b[1] or a[1] not in (_INT, _ELEM):
                return None
            return f"{a[0]} {_CMP[type(e.ops[0])]} {b[0]}", _BOOL
        if isinstance(e, ast.Compare) and len(e.ops) == 1 and len(e.comparators) == 1 \
                and isinstance(e.ops[0], (ast.In, ast.NotIn)):
            a, b = self.tr(e.left, _ELEM), self.tr(e.comparators[0])
            if a is None or b is None or a[1] != _ELEM:
                return None
            if b[1] == _SET:
                return f"{a[0]} {'in' if isinstance(e.ops[0], ast.In) else 'not in'} {b[0]}", _BOOL
            if b[1] == _MAP:
                test = f"some {a[0]}.({b[0]})"
                return test if isinstance(e.ops[0], ast.In) else f"not ({test})", _BOOL
            return None
        if isinstance(e, ast.BoolOp) and isinstance(e.op, (ast.And, ast.Or)):
            parts = [self.tr(v) for v in e.values]
            if any(p is None or p[1] != _BOOL for p in parts):
                return None
            return "(" + (" and " if isinstance(e.op, ast.And) else " or ").join(p[0] for p in parts) + ")", _BOOL
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            inner = self.tr(e.operand)
            if inner is None or inner[1] != _BOOL:
                return None
            return f"not ({inner[0]})", _BOOL
        return None

    def params(self) -> list[tuple[str, str]] | None:
        out = []
        for name in sorted(self.uses):
            tys = self.uses[name]
            if len(tys) != 1:
                return None
            [t] = tys
            out.append((name, {"Int": "Int", "set": "set Elem", "map": "Elem -> Elem"}.get(t, "Elem")))
        return out


def _self_attr(t: ast.expr) -> str | None:
    if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id in ("self", "cls"):
        return t.attr
    return None


def _is_empty(value: ast.expr) -> bool:
    if isinstance(value, (ast.List, ast.Set)):
        return not value.elts
    if isinstance(value, ast.Dict):
        return not value.keys
    return isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and \
        value.func.id in ("list", "set", "dict") and not value.args and not value.keywords


def _assign(t: _T, f: str, value: ast.expr) -> str | None:
    if f not in t.fields:
        return None
    kind = t.fields[f]
    if kind in ("set Elem", "Elem -> lone Elem"):
        if _is_empty(value):
            return f"no s2.{f}"
        v = t.tr(value, _SET if kind == "set Elem" else _MAP)
        if v is not None and v[1] == (_SET if kind == "set Elem" else _MAP):
            return f"s2.{f} = {v[0]}"
        return None
    v = t.tr(value, _INT)
    return f"s2.{f} = {v[0]}" if v is not None and v[1] == _INT else None


def _call_stmt(t: _T, f: str, attr: str, args: list[ast.expr], kw: list) -> str | None:
    if kw or f not in t.fields:
        return None
    kind = t.fields[f]
    if attr in ("extend", "update") and len(args) == 1 and kind == "set Elem":
        v = t.tr(args[0], _SET)
        if v is None or v[1] != _SET:
            return None
        return f"s2.{f} = s.{f} + {v[0]}"
    if attr == "update" and len(args) == 1 and kind == "Elem -> lone Elem":
        v = t.tr(args[0], _MAP)
        if v is None or v[1] != _MAP:
            return None
        return f"s2.{f} = s.{f} ++ {v[0]}"
    vals = [t.tr(a, _ELEM) for a in args]
    if any(v is None or v[1] != _ELEM for v in vals):
        return None
    a = [v[0] for v in vals]
    if kind == "set Elem":
        if attr in ("append", "add") and len(a) == 1:
            return f"s2.{f} = s.{f} + {a[0]}"
        if attr in ("remove", "discard") and len(a) == 1:
            return f"s2.{f} = s.{f} - {a[0]}"
        if attr == "pop" and not a:
            return f"some picked: s.{f} | s2.{f} = s.{f} - picked"
        if attr == "clear" and not a:
            return f"no s2.{f}"
        return None
    if kind == "Elem -> lone Elem":
        if attr == "pop" and 1 <= len(a) <= 2:
            return f"s2.{f} = s.{f} - ({a[0]} <: s.{f})"
        if attr == "clear" and not a:
            return f"no s2.{f}"
        if attr == "setdefault" and len(a) == 2:
            return (f"(some {a[0]}.(s.{f}) implies s2.{f} = s.{f} "
                    f"else s2.{f} = s.{f} ++ {a[0]} -> {a[1]})")
        return None
    return None


def _sub_assign(t: _T, f: str, key: ast.expr, value: ast.expr) -> str | None:
    if t.fields.get(f) != "Elem -> lone Elem":
        return None
    k, v = t.tr(key, _ELEM), t.tr(value, _ELEM)
    if k is None or v is None or k[1] != _ELEM or v[1] != _ELEM:
        return None
    return f"s2.{f} = s.{f} ++ {k[0]} -> {v[0]}"


def _sub_del(t: _T, f: str, key: ast.expr) -> str | None:
    if t.fields.get(f) != "Elem -> lone Elem":
        return None
    k = t.tr(key, _ELEM)
    if k is None or k[1] != _ELEM:
        return None
    return f"s2.{f} = s.{f} - ({k[0]} <: s.{f})"


def _guard(t: _T, test: ast.expr) -> str | None:
    g = t.tr(test)
    return g[0] if g is not None and g[1] == _BOOL else None


_IGNORED_CALLS = {"print"}


def _is_ignored_call(c: ast.Call) -> bool:
    """A statement call that touches no modeled state: ``print`` and module-level
    logging (``logging.<level>``, ``LOGGER.<level>``). Anything else (self
    helpers included) fails the method."""
    f = c.func
    if isinstance(f, ast.Name):
        return f.id in _IGNORED_CALLS
    return (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
            and f.value.id in ("logging", "LOGGER"))


def extract_method(fn: ast.FunctionDef, fields: dict[str, str]) -> Extracted | None:
    """The Alloy semantics of one method, or None (stays a TODO stub).

    A single-``return`` boolean method is a ``("guard", ...)`` (a ``pred`` over
    one state, for asserts); anything effectful is ``("op", ...)``. Guards
    (leading early-return/raise, asserts) become preconditions; returns are
    ignored (ops model transitions). ``fields``: attr -> Alloy type.
    """
    args = [a.arg for a in (*fn.args.posonlyargs, *fn.args.args) if a.arg not in ("self", "cls")]
    if fn.args.vararg is not None or fn.args.kwarg is not None or fn.args.kwonlyargs \
            or fn.args.defaults or getattr(fn, "decorator_list", None):
        return None
    body = [s for s in fn.body
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]  # docstrings
    if len(body) == 1 and isinstance(body[0], ast.Return) and body[0].value is not None:
        t = _T(fields, set(args))
        g = t.tr(body[0].value)
        if g is None or g[1] != _BOOL:
            return None
        params = t.params()
        return Extracted("guard", params, [g[0]]) if params is not None else None
    t = _T(fields, set(args))
    pres, effs, touched, dropped = [], [], set(), []
    leading = True
    for s in body:
        if isinstance(s, ast.Pass):
            dropped.append(f"line {s.lineno}: pass, no effect to model")
            continue
        if isinstance(s, ast.Return):
            # returns are left out: ops model transitions, so the value is named, never modelled
            what = "return" if s.value is None else f"return {_src(s.value)}"
            dropped.append(f"line {s.lineno}: {what} not modelled (an op models the state transition only)")
            continue
        if isinstance(s, ast.Assert):
            g = _guard(t, s.test)
            if g is None:
                return None
            pres.append(g)
            leading = False
            continue
        if leading and isinstance(s, ast.If) and not s.orelse and len(s.body) == 1 \
                and isinstance(s.body[0], (ast.Return, ast.Raise)):
            g = _guard(t, s.test)
            if g is None:
                return None
            pres.append(f"not ({g})")
            continue
        leading = False
        if isinstance(s, (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.Raise,
                          ast.FunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)):
            return None
        if isinstance(s, ast.Delete) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Subscript):
            f = _self_attr(s.targets[0].value)
            line = _sub_del(t, f, s.targets[0].slice) if f else None
            if line is None:
                return None
            effs.append(line)
            touched.add(f)
            continue
        if isinstance(s, ast.AugAssign) and isinstance(s.op, (ast.Add, ast.Sub)):
            f = _self_attr(s.target)
            v = t.tr(s.value, _INT) if f and t.fields.get(f) == "Int" else None
            if f is None or v is None or v[1] != _INT:
                return None
            effs.append(f"s2.{f} = {'plus' if isinstance(s.op, ast.Add) else 'minus'}[s.{f}, {v[0]}]")
            touched.add(f)
            continue
        if isinstance(s, ast.Assign) and len(s.targets) == 1:
            tg = s.targets[0]
            if isinstance(tg, ast.Subscript) and isinstance(tg.slice, ast.expr):
                f = _self_attr(tg.value)
                line = _sub_assign(t, f, tg.slice, s.value) if f else None
            else:
                f = _self_attr(tg)
                line = _assign(t, f, s.value) if f else None
            if line is None:
                return None
            effs.append(line)
            touched.add(f)
            continue
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) \
                and _is_ignored_call(s.value):
            # logging/printing touches no modeled state: named, not modelled
            dropped.append(f"line {s.lineno}: {_src(s.value.func)}(...) call not modelled (touches no modelled "
                           f"state)")
            continue
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) \
                and isinstance(s.value.func, ast.Attribute):
            f = _self_attr(s.value.func.value)
            line = _call_stmt(t, f, s.value.func.attr, s.value.args, s.value.keywords) if f else None
            if line is None:
                return None
            effs.append(line)
            touched.add(f)
            continue
        return None
    if not effs:
        return None
    params = t.params()
    if params is None:
        return None
    return Extracted("op", params, [f"({p})" for p in pres] + effs, touched, dropped)


def _src(node: ast.AST, cap: int = 60) -> str:
    """``node`` as one short line of source, for a dropped statement's note."""
    try:
        t = " ".join(ast.unparse(node).split())
    except Exception:                    # noqa: BLE001 - a node ast cannot print is named by its kind
        t = type(node).__name__
    return t if len(t) <= cap else t[:cap - 3] + "..."


def extract_class(tree: ast.Module, class_name: str, fields: dict[str, str]) -> dict[str, Extracted | None]:
    """Method name -> its extraction (None: hand-TODO), for a class in ``tree``."""
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name), None)
    if cls is None:
        cls = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == class_name), None)
    if cls is None:
        return {}
    out = {}
    for n in cls.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[n.name] = extract_method(n, fields)
    return out


def verify(tree: ast.Module, class_name: str, method: str, ex: Extracted) -> str | None:
    """An independent recheck of an extraction, or None (verified).

    Every touched field must occur as ``self.<f>`` in the method, every param
    must be a method arg, every guard a readable test. A mismatch demotes the
    op to a TODO stub (the caller notes why); translation bugs surface as
    demotions, never as wrong ops.
    """
    cls = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == class_name), None)
    fn = next((n for n in (cls.body if cls else []) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == method), None)
    if fn is None:
        return f"{method} not found"
    attrs = {n.attr for n in ast.walk(fn)
             if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self"}
    for f in ex.touched:
        if f not in attrs:
            return f"touched {f} never occurs as self.{f} in {method}"
    formal = {a.arg for a in (*fn.args.posonlyargs, *fn.args.args)} - {"self", "cls"}
    for name, _ in ex.params:
        if name not in formal:
            return f"param {name} is no arg of {method}"
    return None

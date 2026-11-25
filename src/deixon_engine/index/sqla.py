"""SQLAlchemy models and single-row reads.

Mirrors ``index/django.py``'s shape at a smaller scope: declarative models
(classic ``Column`` and 2.0 ``mapped_column`` styles) for the schema reader,
and ``.one()``-family call chains for ``lone-read`` sites. Full ORM dataflow
(SQLAlchemy queries as sql-read/write sites) is not built yet: only models and single-row reads are emitted here.

Recognised per column: type name, ``primary_key``/``nullable``/``unique``,
``ForeignKey("t.c", ondelete=...)``, literal ``Enum(...)`` values.
``__table_args__``: ``UniqueConstraint`` only (anything else is recorded
unmodelled on the model).
``relationship()`` assigns are skipped (not columns). SQLModel's ``Field()``
is not recognised.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass
class SqlaColumn:
    name: str
    type: str
    nullable: bool = True
    primary_key: bool = False
    unique: bool = False
    references: tuple[str, str] | None = None     # (table, column), lowered
    on_delete: str | None = None
    check_in: list[str] | None = None


@dataclass
class SqlaModel:
    qual: str
    table: str                                    # lowered
    file: str
    columns: dict[str, SqlaColumn]
    uniques: list[tuple[str, ...]] = field(default_factory=list)
    unmodelled: list[str] = field(default_factory=list)


def _imports_sqla(tree: ast.Module) -> bool:
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in ("sqlalchemy", "flask_sqlalchemy"):
            return True
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] in ("sqlalchemy", "flask_sqlalchemy")
                                             for a in n.names):
            return True
    return False


def _const(node):
    return node.value if isinstance(node, ast.Constant) else None


def _call_name(node) -> str:
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
    return ""


def _dotted(node) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _type_name(node) -> str:
    """A column type as written (Integer, String, Enum, ...), upper-cased by the caller."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _call_name(node)
    if isinstance(node, ast.Subscript):
        return _type_name(node.value)
    return ""


def _kwargs(call: ast.Call) -> dict:
    return {k.arg: k.value for k in call.keywords if k.arg}


def _is_true(node) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _is_false(node) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _fk(call: ast.Call) -> tuple[tuple[str, str] | None, str | None]:
    """(table, column) + ondelete of a ForeignKey(...) call, else (None, None)."""
    if _call_name(call) != "ForeignKey" or not call.args:
        return None, None
    target = _const(call.args[0])
    if not isinstance(target, str) or "." not in target:
        return None, None
    t, c = target.rsplit(".", 1)
    od = _const(_kwargs(call).get("ondelete"))
    return (t.lower(), c.lower()), (od.lower() if isinstance(od, str) else None)


def _enum_values(call: ast.Call) -> list[str] | None:
    if _call_name(call) != "Enum" or not call.args:
        return None
    vals = [_const(a) for a in call.args]
    if any(not isinstance(v, str) for v in vals):
        return None                        # Enum(PyClass): values not literal, skip
    return sorted(vals)


def _column(attr: str, call: ast.Call) -> SqlaColumn | None:
    """A classic ``x = Column(...)`` / 2.0 ``x = mapped_column(...)`` assign."""
    name = _call_name(call)
    if name not in ("Column", "mapped_column"):
        return None
    args = list(call.args)
    typ = ""
    if args and not isinstance(args[0], ast.Call):
        typ = _type_name(args.pop(0))
    elif args and _call_name(args[0]) not in ("ForeignKey", "Enum"):
        typ = _type_name(args.pop(0))
    col = SqlaColumn(attr.lower(), (typ or "unknown").upper())
    for a in args:
        if not isinstance(a, ast.Call):
            continue
        ref, od = _fk(a)
        if ref is not None:
            col.references, col.on_delete = ref, od
        vals = _enum_values(a)
        if vals is not None:
            col.check_in = vals
            col.type = "ENUM"
    kw = _kwargs(call)
    if "primary_key" in kw:
        col.primary_key = _is_true(kw["primary_key"])
    if "nullable" in kw:
        if _is_true(kw["nullable"]):
            col.nullable = True
        elif _is_false(kw["nullable"]):
            col.nullable = False
    if "unique" in kw:
        col.unique = _is_true(kw["unique"])
    if col.primary_key:
        col.nullable, col.unique = False, False
    return col


def _table_name(node: ast.ClassDef) -> str | None:
    for s in node.body:
        if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name) \
                and s.targets[0].id == "__tablename__":
            v = _const(s.value)
            return v.lower() if isinstance(v, str) else None
    return None


def _mapped_ann(ann: ast.expr) -> str:
    """The type inside ``Mapped[...]`` (2.0 bare annotations)."""
    if isinstance(ann, ast.Subscript) and _type_name(ann.value) == "Mapped":
        return _type_name(ann.slice).upper() or "UNKNOWN"
    return ""


def sqla_models(files: list[tuple[str, str, ast.Module]]) -> dict[str, SqlaModel]:
    """Every SQLAlchemy declarative model in ``files`` ((rel, dotted, tree)), by qualified name."""
    out = {}
    for rel, dotted, tree in files:
        if not _imports_sqla(tree):
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            table = _table_name(node)
            if table is None:
                continue
            qual = f"{dotted}.{node.name}"
            cols: dict[str, SqlaColumn] = {}
            uniques: list[tuple[str, ...]] = []
            unmodelled: list[str] = []
            for s in node.body:
                if isinstance(s, ast.Assign) and len(s.targets) == 1 \
                        and isinstance(s.targets[0], ast.Name):
                    name = s.targets[0].id
                    if name == "__table_args__":
                        vals = s.value.elts if isinstance(s.value, (ast.Tuple, ast.List)) else [s.value]
                        for v in vals:
                            if isinstance(v, ast.Call) and _call_name(v) == "UniqueConstraint":
                                uq = tuple(a.value.lower() for a in v.args
                                           if isinstance(a, ast.Constant) and isinstance(a.value, str))
                                if uq and len(uq) == len(v.args):
                                    uniques.append(uq)
                                else:
                                    unmodelled.append("UniqueConstraint with non-literal columns")
                            elif isinstance(v, ast.Dict):
                                continue                      # mysql/etc dialect kwargs
                            else:
                                unmodelled.append(f"__table_args__ {ast.unparse(v)[:60]}")
                        continue
                    if name.startswith("__") or not isinstance(s.value, ast.Call):
                        continue
                    if _call_name(s.value) == "relationship":
                        continue
                    c = _column(name, s.value)
                    if c is not None:
                        cols[c.name] = c
                elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) \
                        and not s.target.id.startswith("__"):
                    name = s.target.id
                    if s.value is not None and isinstance(s.value, ast.Call) \
                            and _call_name(s.value) == "mapped_column":
                        c = _column(name, s.value)            # 2.0: x: Mapped[...] = mapped_column(...)
                        if c is not None:
                            if c.type == "UNKNOWN":
                                c.type = _mapped_ann(s.annotation) or "UNKNOWN"
                            cols[c.name] = c
                    elif s.value is None and _mapped_ann(s.annotation):
                        cols[name.lower()] = SqlaColumn(name.lower(), _mapped_ann(s.annotation))
            out[qual] = SqlaModel(qual, table, rel, cols, uniques, unmodelled)
    return out


_ONE_CALLS = {"one", "one_or_none", "scalar_one", "scalar_one_or_none"}


def _chain_calls(call: ast.Call) -> list[ast.Call]:
    """The ``a.b(...).c(...)`` chain, outermost first."""
    out, node = [], call
    while isinstance(node, ast.Call):
        out.append(node)
        node = node.func.value if isinstance(node.func, ast.Attribute) else None
    return out


def _one_target_model(chain: list[ast.Call]) -> str:
    """The model class of a ``query(M)`` / ``select(M)`` link, else ""."""
    links = list(chain)
    for c in chain:
        if _call_name(c) == "scalars" and c.args and isinstance(c.args[0], ast.Call):
            links += _chain_calls(c.args[0])       # scalars(select(M).where(...))
    for c in links:
        name = _call_name(c)
        if name in ("query", "select") and c.args:
            first = c.args[0]
            if isinstance(first, ast.Name):
                return first.id
            if isinstance(first, ast.Attribute):
                return first.attr
    return ""


def _filter_cols(call: ast.Call, model: str) -> tuple[set[str], set[str]]:
    """(param columns, literal conds) of one ``filter*`` link: ``filter_by`` kwargs
    (unqualified by SQLAlchemy semantics), ``filter``/``where`` ``==`` compares on the
    queried model (and ``and_()`` of them); ``or_`` and anything else contribute
    nothing and poison nothing (conservative: fewer cols, never wrong)."""
    params, lits = set(), set()

    def cond(e: ast.expr) -> None:
        if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.And):
            for v in e.values:
                cond(v)
            return
        if not (isinstance(e, ast.Compare) and len(e.ops) == 1 and isinstance(e.ops[0], ast.Eq)):
            return
        left, right = e.left, e.comparators[0]
        col, val = None, None
        for side, other in ((left, right), (right, left)):
            if isinstance(side, ast.Attribute) and isinstance(side.value, ast.Name) \
                    and side.value.id == model:
                col, val = side.attr.lower(), _const(other)
        if col is None:
            return
        if isinstance(val, str):
            lits.add(f"{col}={val}")
        else:
            params.add(col)

    name = _call_name(call)
    if name == "filter_by":
        for k in call.keywords:
            if k.arg is None:
                continue
            v = _const(k.value)
            if isinstance(v, str):
                lits.add(f"{k.arg.lower()}={v}")
            else:
                params.add(k.arg.lower())
    elif name in ("filter", "where"):
        for a in call.args:
            if isinstance(a, ast.Call) and _call_name(a) == "and_":
                for x in a.args:
                    cond(x)
            else:
                cond(a)
    return params, lits


class _OneVisitor(ast.NodeVisitor):
    """``lone-read`` sites for ``.one()``-family chains over SQLAlchemy models."""

    def __init__(self, module: str, dotted: str, rel: str, models: dict[str, SqlaModel], emit):
        self.module, self.dotted, self.rel = module, dotted, rel
        self.by_short = {}
        for q, m in models.items():
            self.by_short.setdefault(q.rsplit(".", 1)[-1], []).append(m)
        self.emit = emit
        self.func = dotted

    def visit_FunctionDef(self, node):
        prev, self.func = self.func, f"{self.func}.{node.name}"
        self.generic_visit(node)
        self.func = prev

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        prev, self.func = self.func, f"{self.func}.{node.name}"
        self.generic_visit(node)
        self.func = prev

    def visit_Call(self, node: ast.Call):
        name = _call_name(node)
        if isinstance(node.func, ast.Attribute) and name in _ONE_CALLS:
            chain = _chain_calls(node)
            for c in list(chain):
                if _call_name(c) == "scalars" and c.args and isinstance(c.args[0], ast.Call):
                    chain += _chain_calls(c.args[0])
            model = _one_target_model(chain)
            cands = self.by_short.get(model, [])
            if len(cands) == 1:
                params: set[str] = set()
                lits: set[str] = set()
                for c in chain:
                    p, l = _filter_cols(c, model)
                    params |= p
                    lits |= l
                if params or lits:
                    note = ",".join(sorted(params)) + ("|" + ",".join(sorted(lits)) if lits else "")
                    self.emit("lone-read", self.module, self.func, self.rel, node.lineno,
                              cands[0].table, note)
        self.generic_visit(node)


def orm_sites(files: list[tuple[str, str, str, ast.Module]], models: dict[str, SqlaModel], emit) -> None:
    """Emit the ``lone-read`` sites of ``files`` ((module, dotted, rel, tree)) through
    ``emit(kind, module, function, file, line, target, note)``."""
    for module, dotted, rel, tree in files:
        if _imports_sqla(tree):
            _OneVisitor(module, dotted, rel, models, emit).visit(tree)

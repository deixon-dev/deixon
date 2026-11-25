"""Django models and ORM calls, read statically.

Without this module the Python index saw SQL only in raw strings, so a Django service had no SQL sites, no row
locks, no single-row reads and no schema. Two things here:

- **The model registry** (``django_models``): a class whose bases reach ``models.Model`` (directly, or through
  project classes) is a model. Per model: app label (the package holding ``models.py`` or a ``models/``
  package, or ``Meta.app_label``), table (``Meta.db_table``, else ``<app_label>_<lowercased name>``), whether
  it is abstract, and its fields: column (``<name>_id`` for ``ForeignKey``/``OneToOneField``), ``null``,
  ``unique``, ``primary_key``, literal ``choices``, and the reference with ``on_delete``. An abstract base's
  fields are inherited; ``unique_together`` and ``UniqueConstraint`` (with its ``condition`` as text) are kept.
- **ORM sites** (``orm_sites``), in the shapes raw SQL gives (``index/python.py`` ``_sql``):
  - ``X.objects…update(c=…)`` is an ``sql-write`` of ``table.c`` (note ``update``, or ``update f()`` for an
    ``F()`` value); ``create``/``bulk_create``/``get_or_create``/``update_or_create`` write each keyword
    (``insert``); ``…delete()`` writes ``table.*`` (``delete``). A literal on a status-like column is also a
    ``status-write``;
  - any other chain end is an ``sql-read`` of the table; a chain with ``select_for_update(`` reads
    ``for update`` and is a ``lock`` site (``sql``, ``database``), as raw ``FOR UPDATE`` is;
  - ``X.objects…get(a=…, b="lit")`` is a ``lone-read`` (note ``a|b=lit``): the code assumes one row;
  - in a module that imports Django or one of the project's models, ``<obj>.save()``/``.delete()``/``.refresh_from_db()`` is an ORM write or
    read; its table is known when ``obj`` was bound in the same function from ``X.objects…``, ``X(…)`` or is
    ``self`` in a model, and ``update_fields=[…]`` names the columns; otherwise the table is ``?``;
  - in a module that imports Celery (or a project module named for it, ``from .celeryconf import app``), a
    function decorated ``@shared_task``, ``@<app>.task`` or ``@task`` is a ``consumer`` site (note
    ``celery task``); ``CELERY_TASK_ACKS_LATE = True``, ``task_acks_late = True`` or
    ``acks_late=True`` on a task decorator is a ``queue-config`` site (``acks_late``, ``true``);
  - a ``db-rmw`` site is a model field read back into its own new value (``x.c = x.c - n``, ``x.c -= n``,
    ``….update(c=x.c + 1)``) on an instance whose model is known (bound from ``X.objects…``/``X(…)``, a parameter
    annotated with the model, or ``self``), then written by ``x.save()`` (``update_fields`` naming ``c``, or
    none) or that ``update``, in a function with no ``select_for_update``. Target ``<model>.<field>``, note
    ``<var>|<save() or update()>|<write line>``. An ``F()`` value is not one: the database computes it.

Only chains through ``.objects`` or a manager the model declares count. A queryset passed as a value to
another function is not followed, and SQLAlchemy is not read.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

_STATUS = re.compile(r"^(status|state|\w+_status|\w+_state)$")
_MODEL_BASES = {"models.Model", "django.db.models.Model", "db.models.Model"}
_REF_FIELDS = {"ForeignKey", "OneToOneField"}
_ON_DELETE = {"CASCADE": "cascade", "SET_NULL": "set null", "PROTECT": "restrict", "RESTRICT": "restrict",
              "DO_NOTHING": "no action", "SET_DEFAULT": "set default", "SET": "set"}
_INSERT = {"create", "bulk_create", "get_or_create", "update_or_create"}
_ACKS_LATE = {"CELERY_TASK_ACKS_LATE", "task_acks_late", "CELERY_ACKS_LATE"}


@dataclass(frozen=True)
class DjangoField:
    name: str
    column: str
    kind: str                       # the field class: CharField, ForeignKey, ...
    null: bool = False
    unique: bool = False
    primary_key: bool = False
    choices: tuple[str, ...] | None = None
    ref: str | None = None          # qualified name of the referenced model
    on_delete: str | None = None


@dataclass
class DjangoModel:
    qual: str                       # dotted class name: tickets.models.Seat
    name: str
    app_label: str
    table: str
    abstract: bool
    file: str                       # path relative to the root
    line: int
    fields: dict[str, DjangoField] = field(default_factory=dict)
    uniques: list[tuple[str, ...]] = field(default_factory=list)                       # column names
    partial_uniques: list[tuple[str, tuple[str, ...], str]] = field(default_factory=list)   # (name, cols, cond)
    managers: set[str] = field(default_factory=lambda: {"objects"})
    bases: list[str] = field(default_factory=list)

    def column(self, name: str) -> str | None:
        """The column a field name or lookup names (``customer`` -> ``customer_id``, ``pk`` -> the key)."""
        name = name.split("__")[0] if name.endswith(("__exact", "__iexact")) or "__" not in name else ""
        if not name:
            return None
        if name == "pk":
            return next((f.column for f in self.fields.values() if f.primary_key), "id")
        f = self.fields.get(name)
        if f is not None:
            return f.column
        return name if any(x.column == name for x in self.fields.values()) else None


def _name(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _name(node.value)
        return f"{inner}.{node.attr}" if inner else node.attr
    if isinstance(node, ast.Call):
        return _name(node.func)
    return ""


def _const(node):
    return node.value if isinstance(node, ast.Constant) else None


def _kw(call: ast.Call, name: str):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _imports_django(tree: ast.Module) -> bool:
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "django":
            return True
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] == "django" for a in n.names):
            return True
    return False


def _imports_celery(tree: ast.Module) -> bool:
    """Celery is imported, directly or through a project module named for it (``from .celeryconf import app``):
    only then is ``@task``/``@<app>.task`` a Celery task (a ``@huey.task()`` is not)."""
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and "celery" in (n.module or "").lower():
            return True
        if isinstance(n, ast.Import) and any("celery" in a.name.lower() for a in n.names):
            return True
    return False


def _imports_model_name(tree: ast.Module) -> bool:
    """``from django.db.models import Model``: a bare ``Model`` base is Django's."""
    return any(isinstance(n, ast.ImportFrom) and n.module == "django.db.models" and any(a.name == "Model"
               for a in n.names) for n in ast.walk(tree))


def _app_label(rel: str) -> str:
    p = PurePosixPath(rel)
    parts = p.parts[:-1]
    if p.stem == "models" and parts:
        return parts[-1]
    if "models" in parts:
        i = len(parts) - 1 - parts[::-1].index("models")
        if i > 0:
            return parts[i - 1]
    return parts[-1] if parts else p.stem


def _meta(cls: ast.ClassDef) -> ast.ClassDef | None:
    return next((n for n in cls.body if isinstance(n, ast.ClassDef) and n.name == "Meta"), None)


def _meta_value(meta: ast.ClassDef | None, name: str):
    if meta is None:
        return None
    for n in meta.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            return n.value
    return None


def _str_list(node) -> list[str] | None:
    if isinstance(node, (ast.List, ast.Tuple)):
        out = [_const(e) for e in node.elts]
        return out if all(isinstance(x, str) for x in out) else None
    return None


def _choices(node) -> tuple[str, ...] | None:
    if not isinstance(node, (ast.List, ast.Tuple)):
        return None
    keys = []
    for e in node.elts:
        if isinstance(e, (ast.List, ast.Tuple)) and e.elts and isinstance(_const(e.elts[0]), (str, int)):
            keys.append(str(_const(e.elts[0])))
        else:
            return None
    return tuple(sorted(keys)) or None


def django_models(files: list[tuple[str, str, ast.Module]]) -> dict[str, DjangoModel]:
    """Every Django model in ``files`` ((rel, dotted, tree)), by qualified name. Abstract models included."""
    classes: dict[str, tuple[str, str, ast.ClassDef, ast.Module]] = {}
    for rel, dotted, tree in files:
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes[f"{dotted}.{node.name}"] = (rel, dotted, node, tree)
    by_name: dict[str, list[str]] = {}
    for q in classes:
        by_name.setdefault(q.rsplit(".", 1)[1], []).append(q)

    def base_quals(q: str) -> list[str]:
        rel, dotted, node, tree = classes[q]
        out = []
        for b in node.bases:
            text = _name(b)
            last = text.rsplit(".", 1)[-1]
            hits = by_name.get(last, [])
            same = [h for h in hits if h.rsplit(".", 1)[0] == dotted]
            pick = same or (hits if len(hits) == 1 else [])
            if pick and pick[0] != q:
                out.append(pick[0])
        return out

    is_model: dict[str, bool] = {}
    for q, (rel, dotted, node, tree) in classes.items():
        texts = {_name(b) for b in node.bases}
        is_model[q] = bool(texts & _MODEL_BASES) or ("Model" in texts and _imports_model_name(tree))
    changed = True
    while changed:
        changed = False
        for q in classes:
            if not is_model[q] and any(is_model.get(b) for b in base_quals(q)):
                is_model[q] = changed = True

    models: dict[str, DjangoModel] = {}
    for q in sorted(classes):
        if not is_model[q]:
            continue
        rel, dotted, node, tree = classes[q]
        meta = _meta(node)
        abstract = _const(_meta_value(meta, "abstract")) is True
        label = _const(_meta_value(meta, "app_label")) or _app_label(rel)
        table = _const(_meta_value(meta, "db_table")) or f"{label}_{node.name.lower()}"
        models[q] = DjangoModel(q, node.name, label, table, abstract, rel, node.lineno, bases=base_quals(q))

    def resolve(target, here: DjangoModel) -> str | None:
        if isinstance(target, ast.Constant) and isinstance(target.value, str):
            if target.value == "self":
                return here.qual
            name = target.value.rsplit(".", 1)[-1]
            label = target.value.rsplit(".", 1)[0] if "." in target.value else here.app_label
        else:
            name, label = _name(target).rsplit(".", 1)[-1], here.app_label
        hits = [m.qual for m in models.values() if m.name == name]
        same = [h for h in hits if models[h].app_label == label]
        return same[0] if len(same) == 1 else hits[0] if len(hits) == 1 else None

    def own(m: DjangoModel) -> None:
        node = classes[m.qual][2]
        for st in node.body:
            if not isinstance(st, ast.Assign) or len(st.targets) != 1 or not isinstance(st.targets[0], ast.Name):
                continue
            name, v = st.targets[0].id, st.value
            if not isinstance(v, ast.Call):
                continue
            kind = _name(v.func).rsplit(".", 1)[-1]
            if kind.endswith("Manager") or (isinstance(v.func, ast.Attribute) and v.func.attr == "as_manager"):
                m.managers.add(name)
                continue
            if kind == "ManyToManyField" or not (kind.endswith("Field") or kind in _REF_FIELDS):
                continue
            ref = on_delete = None
            if kind in _REF_FIELDS and (v.args or _kw(v, "to") is not None):
                ref = resolve(v.args[0] if v.args else _kw(v, "to"), m)
                od = _kw(v, "on_delete") or (v.args[1] if len(v.args) > 1 else None)
                on_delete = _ON_DELETE.get(_name(od).rsplit(".", 1)[-1]) if od is not None else None
            column = _const(_kw(v, "db_column")) or (f"{name}_id" if kind in _REF_FIELDS else name)
            m.fields[name] = DjangoField(
                name, column, kind, null=_const(_kw(v, "null")) is True,
                unique=_const(_kw(v, "unique")) is True or kind == "OneToOneField",
                primary_key=_const(_kw(v, "primary_key")) is True,
                choices=_choices(_kw(v, "choices")), ref=ref, on_delete=on_delete)
        meta = _meta(node)
        ut = _meta_value(meta, "unique_together")
        groups = ([ut] if _str_list(ut) is not None else list(getattr(ut, "elts", []) or [])) if ut is not None \
            else []
        for g in groups:
            names = _str_list(g)
            if names:
                m.uniques.append(tuple(m.column(n) or n for n in names))
        cons = _meta_value(meta, "constraints")
        for c in getattr(cons, "elts", []) or []:
            if isinstance(c, ast.Call) and _name(c.func).rsplit(".", 1)[-1] == "UniqueConstraint":
                names = _str_list(_kw(c, "fields")) or []
                cols = tuple(m.column(n) or n for n in names)
                cond = _kw(c, "condition")
                if not cols:
                    continue
                if cond is not None:
                    cname = _const(_kw(c, "name")) or "uq_" + "_".join(cols)
                    m.partial_uniques.append((cname, cols, ast.unparse(cond)))
                else:
                    m.uniques.append(cols)

    for m in models.values():
        own(m)
    done: set[str] = set()

    def inherit(m: DjangoModel) -> None:      # abstract bases' fields and constraints, nearest base last
        if m.qual in done:
            return
        done.add(m.qual)
        for b in m.bases:
            base = models.get(b)
            if base is None or not base.abstract:
                continue
            inherit(base)
            for k, f in base.fields.items():
                m.fields.setdefault(k, f)
            m.uniques += [u for u in base.uniques if u not in m.uniques]
            m.managers |= base.managers

    for m in models.values():
        inherit(m)
    for m in models.values():
        if not any(f.primary_key for f in m.fields.values()):
            m.fields = {"id": DjangoField("id", "id", "AutoField", primary_key=True), **m.fields}
    return models


# ----------------------------------------------------------------------------- ORM sites

class _OrmVisitor(ast.NodeVisitor):
    def __init__(self, module: str, dotted: str, rel: str, tree: ast.Module, models: dict[str, DjangoModel],
                 emit):
        self.module, self.dotted, self.rel, self.models, self.emit = module, dotted, rel, models, emit
        names = {m.name for m in models.values()}
        # a module that imports Django, or imports one of the project's models by name
        self.django = _imports_django(tree) or any(
            isinstance(n, ast.ImportFrom) and any(a.name in names for a in n.names) for n in ast.walk(tree))
        self.celery = _imports_celery(tree)
        self.scope: list[str] = []
        self.classes: list[str] = []         # qualified names of enclosing classes
        self.bound: list[dict[str, DjangoModel]] = [{}]
        # per function: (field read-back assignments, saves, [locked]) for the db-rmw sites
        self.rmw: list[tuple[list, list, list]] = []
        self.by_name: dict[str, list[DjangoModel]] = {}
        for m in models.values():
            self.by_name.setdefault(m.name, []).append(m)
        self.label = _app_label(rel)

    def func(self) -> str:
        return ".".join([self.dotted] + self.scope) if self.scope else self.dotted

    def site(self, kind: str, line: int, target: str = "", note: str = "") -> None:
        self.emit(kind, self.module, self.func(), self.rel, line, target, note)

    def model_named(self, name: str) -> DjangoModel | None:
        hits = [m for m in self.by_name.get(name, []) if not m.abstract]
        if len(hits) == 1:
            return hits[0]
        same = [m for m in hits if m.app_label == self.label]
        return same[0] if len(same) == 1 else None

    # -- scopes --------------------------------------------------------------------------------
    def visit_ClassDef(self, node: ast.ClassDef):
        self.scope.append(node.name)
        self.classes.append(".".join([self.dotted] + self.scope))
        self.generic_visit(node)
        self.classes.pop()
        self.scope.pop()

    def _function(self, node):
        for dec in node.decorator_list:
            name = _name(dec.func if isinstance(dec, ast.Call) else dec)
            last = name.rsplit(".", 1)[-1]
            if (last == "shared_task" or last == "task") and self.celery:
                self.scope.append(node.name)
                self.site("consumer", node.lineno, self.func(), "celery task")
                if isinstance(dec, ast.Call) and _const(_kw(dec, "acks_late")) is True:
                    self.site("queue-config", dec.lineno, "acks_late", "true")
                self.scope.pop()
        self.scope.append(node.name)
        bound: dict[str, DjangoModel] = {}
        own = self.models.get(self.classes[-1]) if self.classes and len(self.scope) == len(self.classes) + 1 else None
        if own is not None and not own.abstract and node.args.args and node.args.args[0].arg == "self":
            bound["self"] = own
        for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            ann = a.annotation
            text = ann.value if isinstance(ann, ast.Constant) and isinstance(ann.value, str) else _name(ann) \
                if ann is not None else ""
            m = self.model_named(text.rsplit(".", 1)[-1]) if text else None
            if m is not None:
                bound[a.arg] = m
        self.bound.append(bound)
        self.rmw.append(([], [], [False]))
        self.generic_visit(node)
        self._close_function(node)
        self.rmw.pop()
        self.bound.pop()
        self.scope.pop()

    def _close_function(self, node) -> None:
        """A field read back into its own write, then saved, with no ``select_for_update`` in the function."""
        assigns, saves, locked = self.rmw[-1]
        if locked[0]:
            return
        for obj, model, fname, line in assigns:
            for sobj, fields, sline, how in saves:
                if sobj == obj and sline >= line and (fields is None or fname in fields):
                    self.site("db-rmw", line, f"{model.qual}.{fname}", f"{obj}|{how}|{sline}")
                    break

    def _note_rmw(self, target, value, line: int) -> None:
        if not self.rmw or not isinstance(target, ast.Attribute) or not isinstance(target.value, ast.Name):
            return
        obj, fname = target.value.id, target.attr
        model = self.bound[-1].get(obj)
        if model is None or model.abstract or fname not in model.fields or model.fields[fname].primary_key:
            return
        reads = value is None or any(isinstance(n, ast.Attribute) and n.attr == fname and isinstance(n.value, ast.Name)
                                     and n.value.id == obj for n in ast.walk(value))
        if reads:
            self.rmw[-1][0].append((obj, model, fname, line))

    def visit_AugAssign(self, node: ast.AugAssign):
        self._note_rmw(node.target, None, node.lineno)
        self.generic_visit(node)

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_Assign(self, node: ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id in _ACKS_LATE and _const(node.value) is True:
                self.site("queue-config", node.lineno, "acks_late", "true")
            if isinstance(t, ast.Attribute) and t.attr in _ACKS_LATE and _const(node.value) is True:
                self.site("queue-config", node.lineno, "acks_late", "true")
        for t in node.targets:
            self._note_rmw(t, node.value, node.lineno)
        m = self._model_of_value(node.value)
        if m is not None:
            for t in node.targets:
                if isinstance(t, ast.Name):
                    self.bound[-1][t.id] = m
        self.generic_visit(node)

    # -- chains --------------------------------------------------------------------------------
    def _chain(self, call: ast.Call):
        """(model or None, manager seen, [(method, call), ...] outermost last) for ``X.objects.a().b()``;
        None when the chain does not go through a manager."""
        steps = []
        node = call
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            steps.append((node.func.attr, node))
            node = node.func.value
        if not isinstance(node, ast.Attribute):
            return None
        root, manager = node.value, node.attr
        name = _name(root).rsplit(".", 1)[-1]
        model = self.model_named(name) if name else None
        if model is None and (manager != "objects" or not self.django):
            return None
        if model is not None and manager not in model.managers:
            return None
        return model, list(reversed(steps))

    def _model_of_value(self, v) -> DjangoModel | None:
        if not isinstance(v, ast.Call):
            return None
        ch = self._chain(v)
        if ch is not None:
            model, steps = ch
            if model is not None and steps and steps[-1][0] in ("get", "first", "last", "create", "latest",
                                                                "earliest", "get_or_create", "update_or_create"):
                return model
            return None
        if isinstance(v.func, ast.Name):
            return self.model_named(v.func.id)
        return None

    def visit_Call(self, node: ast.Call):
        self._outer(node)
        # inner calls of a chain are part of it: visit only arguments and non-chain receivers
        inner = node
        while isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute):
            for a in list(inner.args) + [k.value for k in inner.keywords]:
                self.visit(a)
            inner = inner.func.value
        if inner is node:
            self.generic_visit(node)
        else:
            self.visit(inner)

    def _outer(self, call: ast.Call) -> None:
        ch = self._chain(call)
        if ch is not None:
            self._orm_chain(call, *ch)
            return
        if not self.django or not isinstance(call.func, ast.Attribute):
            return
        attr = call.func.attr
        if attr not in ("save", "delete", "refresh_from_db"):
            return
        recv = call.func.value
        model = None
        if isinstance(recv, ast.Name):
            model = self.bound[-1].get(recv.id)
            if recv.id == "self" and self.classes:
                model = self.models.get(self.classes[-1])
        elif isinstance(recv, ast.Call) and _name(recv.func) == "super" and self.classes:
            model = self.models.get(self.classes[-1])
        if model is not None and model.abstract:
            model = None
        table = model.table if model is not None else "?"
        if attr == "refresh_from_db":
            self.site("sql-read", call.lineno, table, "")
        elif attr == "delete":
            self.site("sql-write", call.lineno, f"{table}.*", "delete")
        else:
            cols = _str_list(_kw(call, "update_fields"))
            if self.rmw and isinstance(recv, ast.Name):
                self.rmw[-1][1].append((recv.id, set(cols) if cols else None, call.lineno, "save()"))
            if cols:
                for c in cols:
                    col = (model.column(c) if model is not None else None) or c
                    self.site("sql-write", call.lineno, f"{table}.{col}", "update")
            else:
                self.site("sql-write", call.lineno, f"{table}.*", "save")

    def _orm_chain(self, call: ast.Call, model: DjangoModel | None, steps) -> None:
        table = model.table if model is not None else "?"
        names = [s for s, _ in steps]
        locked = "select_for_update" in names
        if locked and self.rmw:
            self.rmw[-1][2][0] = True
        last, lcall = steps[-1] if steps else ("", call)

        def col(name: str) -> str | None:
            return model.column(name) if model is not None else (name if "__" not in name else None)

        def writes(note: str) -> None:
            for k in lcall.keywords:
                if k.arg is None or k.arg in ("defaults", "batch_size", "ignore_conflicts", "update_fields",
                                              "update_conflicts", "unique_fields", "create_defaults"):
                    continue
                c = col(k.arg)
                if c is None:
                    continue
                f_expr = any(isinstance(n, ast.Call) and _name(n.func).rsplit(".", 1)[-1] == "F"
                             for n in ast.walk(k.value))
                self.site("sql-write", call.lineno, f"{table}.{c}", f"{note} f()" if f_expr else note)
                if note == "update" and not f_expr and self.rmw and model is not None:
                    # ``X.objects.filter(pk=x.pk).update(c=x.c + 1)``: the value was read with the row earlier
                    for n in ast.walk(k.value):
                        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.attr == k.arg \
                                and self.bound[-1].get(n.value.id) is model:
                            self.rmw[-1][0].append((n.value.id, model, k.arg, call.lineno))
                            self.rmw[-1][1].append((n.value.id, {k.arg}, call.lineno, "update()"))
                            break
                lit = _const(k.value)
                if isinstance(lit, str) and _STATUS.match(c):
                    self.site("status-write", call.lineno, f"{table}.{c}", lit)

        if last == "save":
            self.site("sql-write", call.lineno, f"{table}.*", "save")
        elif last == "update":
            writes("update")
        elif last in _INSERT:
            writes("insert")
            if last != "create" and last != "bulk_create":
                self.site("sql-read", call.lineno, table, "for update" if locked else "")
        elif last == "delete":
            self.site("sql-write", call.lineno, f"{table}.*", "delete")
        else:
            self.site("sql-read", call.lineno, table, "for update" if locked else "")
            if last == "get":
                params, lits = set(), set()
                for k in lcall.keywords:
                    if k.arg is None:
                        continue
                    c = col(k.arg)
                    if c is None:
                        continue
                    v = _const(k.value)
                    if isinstance(v, str):
                        lits.add(f"{c}={v}")
                    else:
                        params.add(c)
                if params or lits:
                    self.site("lone-read", call.lineno, table,
                              ",".join(sorted(params)) + ("|" + ",".join(sorted(lits)) if lits else ""))
        if locked:
            self.site("lock", call.lineno, "sql", "database")


def orm_sites(files: list[tuple[str, str, str, ast.Module]], models: dict[str, DjangoModel], emit) -> None:
    """Emit the ORM and Celery sites of ``files`` ((module, dotted, rel, tree)) through ``emit(kind, module,
    function, file, line, target, note)``."""
    for module, dotted, rel, tree in files:
        _OrmVisitor(module, dotted, rel, tree, models, emit).visit(tree)

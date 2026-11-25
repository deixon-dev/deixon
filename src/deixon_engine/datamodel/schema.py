"""Read a relational schema from the code: ``CREATE TABLE`` statements in Python string
literals and in ``.sql`` files (migrations).

Recognised per column: type, ``NOT NULL``, ``PRIMARY KEY``, ``UNIQUE``,
``REFERENCES t(c)`` with ``ON DELETE …``, and ``CHECK (c IN (…))``; per table:
``UNIQUE (a, b)`` and ``FOREIGN KEY (a) REFERENCES t(c)``. Every constraint keeps its
source, ``<file>#<table>.<column or constraint>``, which generated facts cite.

Django models (``index/django.py``) are read as tables after every SQL source, which wins on a
name clash: column per field (``<name>_id`` for a reference), ``NOT NULL`` unless ``null=True``,
``unique``/``primary_key``, literal ``choices`` as the column's allowed values, the reference with its
``on_delete``, and ``unique_together``/``UniqueConstraint`` (a ``condition`` makes it partial). The source is the
model's file. SQLAlchemy models (``index/sqla.py``) are read last, same shape: a table per
declarative model unless an SQL or Django source defined it. Strings: enum atoms only (see
``datamodel/model.py``, "The string boundary").
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..index.python import SKIP_DIRS, CodeIndex

_CREATE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"`]?(\w+)[\"`]?\s*\((.*?)\)\s*;", re.I | re.S)
_ENUM = re.compile(r"CREATE\s+TYPE\s+(\w+)\s+AS\s+ENUM\s*\(([^)]*)\)", re.I | re.S)
_UINDEX = re.compile(r"CREATE\s+UNIQUE\s+INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s+ON\s+(\w+)\s*\(([^)]*)\)"
                     r"(?:\s+WHERE\s+(.*?))?\s*;", re.I | re.S)


def _strip_sql_comments(text: str) -> str:
    return re.sub(r"--[^\n]*", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))


@dataclass
class Column:
    name: str
    type: str
    not_null: bool = False
    primary_key: bool = False
    unique: bool = False
    references: tuple[str, str] | None = None
    on_delete: str | None = None
    check_in: list[str] | None = None
    enum_type: str | None = None
    choices_only: bool = False      # ``check_in`` is a Django field's ``choices``, not a database CHECK


@dataclass
class Table:
    name: str
    source: str                                  # file the CREATE TABLE is in
    columns: dict[str, Column] = field(default_factory=dict)
    uniques: list[tuple[str, ...]] = field(default_factory=list)
    partial_uniques: list[tuple[str, tuple[str, ...], str]] = field(default_factory=list)   # (name, cols, WHERE)
    unmodelled: list[str] = field(default_factory=list)    # constraints read but not modelled (general CHECKs)

    def ref(self, what: str) -> str:
        return f"{self.source}#{self.name}.{what}"


@dataclass
class Schema:
    tables: dict[str, Table]
    warnings: list[str] = field(default_factory=list)   # what the reader could not do, said out loud

    def resolve(self, ref: str) -> bool:
        """Does a cited source ``file#table.what`` exist in the schema read from that file?"""
        m = re.fullmatch(r"(.+)#(\w+)\.(\w+)", ref)
        if not m:
            return False
        t = self.tables.get(m.group(2))
        if t is None or t.source != m.group(1):
            return False
        what = m.group(3)
        return what in t.columns or what in {"uq_" + "_".join(u) for u in t.uniques} or \
            what in {n for n, _, _ in t.partial_uniques} or \
            any(what == f"fk_{c.name}" and c.references for c in t.columns.values())


def _split_top(body: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


def parse_enums(text: str) -> dict[str, list[str]]:
    text = _strip_sql_comments(text)
    return {m.group(1).lower(): [v.strip().strip("'\"") for v in m.group(2).split(",") if v.strip()]
            for m in _ENUM.finditer(text)}


def parse_ddl(text: str, source: str, enums: dict[str, list[str]] | None = None) -> list[Table]:
    tables = []
    text = _strip_sql_comments(text)
    for m in _CREATE.finditer(text + ("" if text.rstrip().endswith(";") else ";")):
        t = Table(m.group(1).lower(), source)
        for item in _split_top(m.group(2)):
            item = re.sub(r"^\s*CONSTRAINT\s+\w+\s+", "", item, flags=re.I)     # named table constraints
            low = item.lower()
            if low.startswith("check"):
                t.unmodelled.append(" ".join(item.split()))
                continue
            if low.startswith(("unique", "primary key")):
                cols = re.search(r"\(([^)]*)\)", item)
                if cols:
                    names = tuple(c.strip().strip('"`').lower() for c in cols.group(1).split(","))
                    if low.startswith("unique"):
                        t.uniques.append(names)
                    elif len(names) == 1 and names[0] in t.columns:
                        t.columns[names[0]].primary_key = True
                continue
            if low.startswith("foreign key"):
                fk = re.search(r"foreign\s+key\s*\(\s*(\w+)\s*\)\s*references\s+(\w+)\s*\(\s*(\w+)\s*\)(.*)", item, re.I)
                if fk and fk.group(1).lower() in t.columns:
                    c = t.columns[fk.group(1).lower()]
                    c.references = (fk.group(2).lower(), fk.group(3).lower())
                    od = re.search(r"on\s+delete\s+(cascade|set\s+null|restrict|no\s+action)", fk.group(4), re.I)
                    c.on_delete = od.group(1).lower() if od else None
                continue
            if low.startswith(("constraint", "check")):
                continue
            cm = re.match(r"[\"`]?(\w+)[\"`]?\s+(\w+)", item)
            if not cm:
                continue
            col = Column(cm.group(1).lower(), cm.group(2).upper())
            col.not_null = bool(re.search(r"\bnot\s+null\b", item, re.I))
            col.primary_key = bool(re.search(r"\bprimary\s+key\b", item, re.I))
            col.unique = bool(re.search(r"\bunique\b", item, re.I))
            ref = re.search(r"\breferences\s+(\w+)(?:\s*\(\s*(\w+)\s*\))?", item, re.I)
            if ref:
                col.references = (ref.group(1).lower(), (ref.group(2) or "id").lower())
                od = re.search(r"on\s+delete\s+(cascade|set\s+null|restrict|no\s+action)", item, re.I)
                col.on_delete = od.group(1).lower() if od else None
            chk = re.search(r"\bcheck\s*\(\s*\w+\s+in\s*\(([^)]*)\)", item, re.I)
            if chk:
                col.check_in = sorted(v.strip().strip("'\"") for v in chk.group(1).split(","))
            elif enums and col.type.lower() in enums:
                col.enum_type = col.type.lower()
                col.check_in = sorted(enums[col.type.lower()])
            t.columns[col.name] = col
        tables.append(t)
    return tables


_FUNC = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(\w+)\s*\([^)]*\).*?AS\s+\$(\w*)\$(.*?)\$\2\$",
                   re.I | re.S)
_TRIGGER = re.compile(r"CREATE\s+TRIGGER\s+(\w+)\s+BEFORE\s+DELETE\s+ON\s+(\w+).*?EXECUTE\s+(?:PROCEDURE|FUNCTION)\s+"
                      r"(\w+)\s*\(", re.I | re.S)


def _apply_delete_triggers(tables: dict[str, "Table"], sql_files) -> None:
    """A ``BEFORE DELETE`` trigger whose function nulls (``UPDATE t SET c = NULL WHERE c =
    OLD.id``) or deletes (``DELETE FROM t WHERE c = OLD.id``) the referencing rows acts as
    ``ON DELETE SET NULL`` / ``CASCADE`` on that reference. Read from the current schema
    files first, so a trigger a migration later dropped and re-created is taken as current."""
    funcs: dict[str, str] = {}
    triggers: list[tuple[str, str, str]] = []
    for relp, text in sorted(sql_files, key=lambda x: _is_migration(x[0])):
        for m in _FUNC.finditer(text):
            funcs.setdefault(m.group(1).lower(), m.group(3))
        for m in _TRIGGER.finditer(_strip_sql_comments(text)):
            triggers.append((m.group(1).lower(), m.group(2).lower(), m.group(3).lower()))
    for trig, target, fn in triggers:
        body = funcs.get(fn, "")
        for m in re.finditer(r"UPDATE\s+(\w+)\s+SET\s+(\w+)\s*=\s*NULL\s+WHERE\s+(\w+)\s*=\s*OLD\.\w+", body, re.I):
            t = tables.get(m.group(1).lower())
            c = t.columns.get(m.group(2).lower()) if t else None
            if c is not None and c.references and c.references[0] == target and not c.on_delete:
                c.on_delete = f"set null (trigger {trig})"
        for m in re.finditer(r"DELETE\s+FROM\s+(\w+)\s+WHERE\s+(\w+)\s*=\s*OLD\.\w+", body, re.I):
            t = tables.get(m.group(1).lower())
            c = t.columns.get(m.group(2).lower()) if t else None
            if c is not None and c.references and c.references[0] == target and not c.on_delete:
                c.on_delete = f"cascade (trigger {trig})"


def _django_tables(index: CodeIndex, tables: dict[str, "Table"]) -> None:
    """A table per concrete Django model the index registered, unless an SQL source defined it."""
    models = getattr(index, "django_models", {}) or {}
    for m in sorted(models.values(), key=lambda m: m.qual):
        if m.abstract or m.table.lower() in tables:
            continue
        t = Table(m.table.lower(), m.file)
        for f in m.fields.values():
            c = Column(f.column.lower(), f.kind.upper(), not_null=not f.null, primary_key=f.primary_key,
                       unique=f.unique and not f.primary_key)
            target = models.get(f.ref) if f.ref else None
            if target is not None:
                pk = next((x.column for x in target.fields.values() if x.primary_key), "id")
                c.references, c.on_delete = (target.table.lower(), pk.lower()), f.on_delete
            if f.choices:
                c.check_in, c.choices_only = sorted(f.choices), True
            t.columns[c.name] = c
        t.uniques = [tuple(x.lower() for x in u) for u in m.uniques]
        t.partial_uniques = [(n.lower(), tuple(x.lower() for x in cols), cond) for n, cols, cond in m.partial_uniques]
        tables[t.name] = t


def _sqla_tables(index: CodeIndex, tables: dict[str, "Table"]) -> None:
    """A table per SQLAlchemy declarative model the index registered, unless an SQL or
    Django source defined it (precedence SQL > Django > SQLAlchemy)."""
    models = getattr(index, "sqla_models", {}) or {}
    for m in sorted(models.values(), key=lambda m: m.qual):
        if m.table in tables:
            continue
        t = Table(m.table, m.file)
        for f in m.columns.values():
            c = Column(f.name, f.type, not_null=not f.nullable, primary_key=f.primary_key,
                       unique=f.unique and not f.primary_key)
            if f.references is not None:
                c.references, c.on_delete = f.references, f.on_delete
            if f.check_in:
                c.check_in = sorted(f.check_in)
            t.columns[c.name] = c
        t.uniques = [tuple(u) for u in m.uniques]
        t.unmodelled = list(m.unmodelled)
        tables[t.name] = t


def _is_migration(rel: Path) -> bool:
    return any(part.lower() in ("migrations", "migration", "alembic", "versions") for part in rel.parts[:-1])


def _migration_warnings(tables: dict[str, "Table"], sql_files) -> list[str]:
    """Tables read from a migration are read as first created: later migrations are not
    replayed. Say so per table, naming the later migrations that change it."""
    out = []
    for name, t in sorted(tables.items()):
        if not _is_migration(Path(t.source)):
            continue
        later = sorted(relp.as_posix() for relp, text in sql_files
                       if _is_migration(relp) and relp.as_posix() > t.source
                       and re.search(rf"\b(?:ALTER\s+TABLE|CREATE\s+(?:UNIQUE\s+)?INDEX\s+\w+\s+ON)\s+"
                                     rf"(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?{re.escape(name)}\b",
                                     _strip_sql_comments(text), re.I))
        msg = (f"{name}: schema read from migration {t.source} as first created; migrations are not replayed")
        if later:
            msg += f", so changes in {len(later)} later migration(s) are missing ({', '.join(later)})"
        out.append(msg)
    return out


def read_schema(index: CodeIndex) -> Schema:
    """Tables from Python string literals and ``.sql`` files.

    Precedence: a full schema file wins over migrations, which are history. Migrations
    are read only for tables no other source defines, oldest first, and their ALTERs are
    not applied: a schema kept only as migrations is read as first created, and the
    report says so through the table's source.
    """
    tables: dict[str, Table] = {}
    root = index.root
    sql_files = []
    for sql in sorted(root.rglob("*.sql")):
        relp = sql.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in relp.parts[:-1]):
            continue
        sql_files.append((relp, sql.read_text()))
    enums: dict[str, list[str]] = {}
    for relp, text in sorted(sql_files, key=lambda x: _is_migration(x[0])):
        for k, v in parse_enums(text).items():
            enums.setdefault(k, v)
    for rel in sorted({f for m in index.modules.values() for f in m.files}):
        try:
            tree = index.source_ast(rel)        # the Python 2 rewrite for a file in ``index.py2_files``
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "CREATE TABLE" in node.value.upper():
                for t in parse_ddl(node.value, rel, enums):
                    tables.setdefault(t.name, t)
    for relp, text in sorted(sql_files, key=lambda x: (_is_migration(x[0]), x[0].as_posix())):
        for t in parse_ddl(text, relp.as_posix(), enums):
            tables.setdefault(t.name, t)
    # a table some migration drops, and no non-migration source defines, no longer exists
    dropped = {m.group(1).lower() for relp, text in sql_files if _is_migration(relp)
               for m in re.finditer(r"DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?(\w+)", _strip_sql_comments(text), re.I)}
    for name in sorted(dropped):
        if name in tables and _is_migration(Path(tables[name].source)):
            del tables[name]
    _django_tables(index, tables)
    _sqla_tables(index, tables)
    warnings = _migration_warnings(tables, sql_files)
    _apply_delete_triggers(tables, sql_files)
    for relp, text in sorted(sql_files, key=lambda x: (_is_migration(x[0]), x[0].as_posix())):
        for m in _UINDEX.finditer(_strip_sql_comments(text)):
            t = tables.get(m.group(2).lower())
            if t is None or t.source != relp.as_posix():
                continue
            cols = tuple(c.strip().strip('"').lower() for c in m.group(3).split(","))
            if any(n == m.group(1).lower() for n, _, _ in t.partial_uniques) or (not m.group(4) and cols in t.uniques):
                continue
            if m.group(4):
                t.partial_uniques.append((m.group(1).lower(), cols, " ".join(m.group(4).split())))
            else:
                t.uniques.append(cols)
    return Schema(dict(sorted(tables.items())), warnings)

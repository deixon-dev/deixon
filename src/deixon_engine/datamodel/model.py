"""The mechanical Alloy data model and the data-model check.

Generated from the schema (``schema.py``), deterministically:

- each table is a sig; a reference column is a field — ``one`` when the database enforces
  it (``REFERENCES``) and it is ``NOT NULL``, ``lone`` when it is nullable or a reference
  by name only (``payment_id`` beside a ``payments`` table, with no ``REFERENCES``);
- a ``CHECK (c IN (…))`` column is an enum;
- every enforced constraint that is not already a declaration (``UNIQUE``) is a fact,
  tagged ``@code <file>#<table>.<constraint>`` — its source, which ``Schema.resolve``
  checks exists.

Candidate asserts state what the code assumes, read from the code index, each tagged
``@origin generated`` so the agent can keep or drop it:

- a reference by name only into a table some code path deletes from can dangle;
- a ``fetchone()`` over a reference column assumes at most one row per value; the
  solver reports it when the schema's facts do not enforce that.

Some checks need no solver and are reported directly: a status value the code writes that
the column's ``CHECK`` forbids is a contradiction between schema and code.

Every finding here is a **structural weakness**, not a bug.

The string boundary: strings enter the model only as enum atoms (a
``CHECK (c IN (...))``, a Django ``choices``, a literal SQLAlchemy ``Enum``).
Regexes, lengths, formats and string content are out: Alloy cannot say them,
so the reader records them unmodelled (``Table.unmodelled``) instead of
approximating them. A property about string content belongs in a test, not
in this model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..alloy.names import escape as names_escape
from ..errors import Refusal
from ..gates import check_alloy
from ..index.python import CodeIndex
from ..render import render_instance
from .schema import Schema, Table, read_schema
from ..layout import state_path

VERSION = "1"


def _sig(table: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in table.split("_"))


def _ident(text: str) -> str:
    return re.sub(r"\W+", "_", text).strip("_")


@dataclass
class Reference:
    table: str
    column: str
    target: str
    enforced: bool
    nullable: bool
    source: str


@dataclass
class DataModelFinding:
    kind: str            # schema-code contradiction | dangling reference | cardinality assumption
    detail: str
    sources: list[str]
    counterexample: list[str] = field(default_factory=list)
    check: str = ""


@dataclass
class DataModel:
    text: str
    references: list[Reference]
    facts: dict[str, str]                 # fact name -> cited source
    candidates: dict[str, str]            # assert name -> why it was generated
    contradictions: list[DataModelFinding]
    unmodelled: list[str] = field(default_factory=list)   # constraints read but not modelled
    subjects: dict[str, tuple[str, list[str]]] = field(default_factory=dict)  # assert -> (table sig, sources)


def references(schema: Schema) -> list[Reference]:
    out = []
    for t in schema.tables.values():
        for c in t.columns.values():
            if c.references and c.references[0] in schema.tables:
                out.append(Reference(t.name, c.name, c.references[0], True, not c.not_null, t.ref(c.name)))
            elif c.name.endswith("_id") and not c.primary_key:
                stem = c.name[:-3]
                target = next((n for n in (stem + "s", stem + "es", stem) if n in schema.tables), None)
                if target is None:      # a prefixed table name: procrastinate_jobs for job_id
                    hits = [n for n in schema.tables if n.endswith(("_" + stem + "s", "_" + stem + "es", "_" + stem))]
                    target = hits[0] if len(hits) == 1 else None
                if target:
                    out.append(Reference(t.name, c.name, target, False, True, t.ref(c.name)))
    return sorted(out, key=lambda r: (r.table, r.column))


def _lone_reads(index: CodeIndex) -> list[tuple]:
    """(site, param columns, {column: literal}) for each single-row read."""
    out = []
    for s in index.of("lone-read"):
        params, _, lits = (s.note or "").partition("|")
        cols = {c for c in params.split(",") if c}
        conds = dict(x.split("=", 1) for x in lits.split(",") if "=" in x)
        out.append((s, cols, conds))
    return out


def generate(index: CodeIndex, schema: Schema | None = None) -> DataModel:
    schema = schema or read_schema(index)
    if not schema.tables:
        raise Refusal("no schema found: no CREATE TABLE in the code or in .sql files, and no Django or "
                      "SQLAlchemy model")
    refs = references(schema)
    by_table: dict[str, list[Reference]] = {}
    for r in refs:
        by_table.setdefault(r.table, []).append(r)
    deleted = {}
    for s in index.of("sql-write"):
        if s.note == "delete":
            deleted.setdefault(s.target[:-2], []).append(s.function)
    reads = _lone_reads(index)

    # plain (non-reference, non-enum) columns are modelled only where a uniqueness constraint or
    # a single-row read depends on them: their values are atoms of a per-column sig
    scalars: dict[str, set[str]] = {}
    for t in schema.tables.values():
        ref_cols = {r.column for r in by_table.get(t.name, [])}
        wanted = {c for u in t.uniques for c in u} | {c for _, cols, _ in t.partial_uniques for c in cols}
        wanted |= {c for s, cols, _ in reads if s.target == t.name for c in cols}
        wanted |= {c.name for c in t.columns.values() if c.unique}
        scalars[t.name] = {c for c in wanted if c in t.columns and c not in ref_cols
                           and not t.columns[c].check_in and not t.columns[c].primary_key}

    # A column's name is the schema's; a field's name must also be one Alloy accepts. A column named
    # for a keyword (a `no` column, say) would be a parse error, so its field gets a trailing `_` --
    # escaped by deixon, which chose the name, rather than refused, so the model still exists. Every
    # fact and assert below uses the escaped name, and the header lists each one.
    field: dict[tuple[str, str], str] = {}
    escaped: list[str] = []
    for t in schema.tables.values():
        taken: set[str] = set()
        for c in sorted(t.columns.values(), key=lambda c: c.name):
            safe = names_escape(c.name, taken)
            taken.add(safe)
            field[(t.name, c.name)] = safe
            if safe != c.name:
                escaped.append(f"{t.name}.{c.name} is `{safe}`")

    def fld(table: str, col: str) -> str:
        return field[(table, col)]

    def val_sig(table, col):
        return f"{_sig(table)}{_sig(col)}Value"

    def enum_atom(table, col, v):
        return f"{_sig(table)}{_sig(col)}_{_ident(v)}"

    lines = [f"-- GENERATED data model by deixon_engine datamodel v{VERSION}, from: "
             + ", ".join(sorted({t.source for t in schema.tables.values()})),
             "-- Tables are sigs. A reference is `one` when enforced and NOT NULL, `lone` when nullable or",
             "-- a reference by name only. Plain columns appear only where a uniqueness constraint or a",
             "-- single-row read depends on them. Enforced constraints that are not declarations are facts",
             "-- citing their source. Candidate asserts state what the code assumes.", ""]
    if escaped:
        lines.insert(-1, "-- Field names Alloy reserves carry a trailing `_` (" + "; ".join(escaped)
                     + "); the database names are unchanged.")
    for t in schema.tables.values():
        for c in sorted(t.columns.values(), key=lambda c: c.name):
            if c.check_in:
                enum = f"{_sig(t.name)}{_sig(c.name)}"
                lines.append(f"-- @origin generated  @code {t.ref(c.name)}")
                lines.append(f"abstract sig {enum} {{}}")
                lines.append(f"one sig {', '.join(enum + '_' + _ident(v) for v in c.check_in)} extends {enum} {{}}")
                lines.append("")
        for col in sorted(scalars[t.name]):
            lines += [f"-- @origin generated  @code {t.ref(col)}", f"sig {val_sig(t.name, col)} {{}}", ""]
    for t in schema.tables.values():
        fields = []
        for r in by_table.get(t.name, []):
            mult = "one" if (r.enforced and not r.nullable) else "lone"
            fields.append(f"{fld(t.name, r.column)}: {mult} {_sig(r.target)}")
        for c in sorted(t.columns.values(), key=lambda c: c.name):
            if c.check_in:
                fields.append(f"{fld(t.name, c.name)}: {'one' if c.not_null else 'lone'} "
                              f"{_sig(t.name)}{_sig(c.name)}")
            elif c.name in scalars[t.name]:
                fields.append(f"{fld(t.name, c.name)}: {'one' if c.not_null else 'lone'} "
                              f"{val_sig(t.name, c.name)}")
        lines.append(f"-- @origin generated  @code {t.source}#{t.name}.{next(iter(t.columns), 'id')}")
        lines.append(f"sig {_sig(t.name)} {{" + (" " + ", ".join(fields) + " " if fields else "") + "}")
        lines.append("")
    facts: dict[str, str] = {}
    unmodelled: list[str] = []
    for t in schema.tables.values():
        modelled = {r.column for r in by_table.get(t.name, [])} | scalars[t.name]
        for u in t.uniques:
            if not set(u) <= modelled:
                unmodelled.append(f"{t.name} UNIQUE {u}: a column is not modelled")
                continue
            name = f"uq_{t.name}_{'_'.join(u)}"
            src = t.ref("uq_" + "_".join(u))
            cond = " and ".join(f"a.{fld(t.name, c)} = b.{fld(t.name, c)} and some a.{fld(t.name, c)}" for c in u)
            lines += [f"-- @origin generated  @code {src}", f"fact {name} {{ all disj a, b: {_sig(t.name)} | not ({cond}) }}", ""]
            facts[name] = src
        for c in t.columns.values():
            if c.unique and c.name in modelled:
                name = f"uq_{t.name}_{c.name}"
                lines += [f"-- @origin generated  @code {t.ref(c.name)}",
                          f"fact {name} {{ all disj a, b: {_sig(t.name)} | "
                          f"no a.{fld(t.name, c.name)} & b.{fld(t.name, c.name)} }}", ""]
                facts[name] = t.ref(c.name)
        for iname, cols, where in t.partial_uniques:
            w = re.fullmatch(r"\(?\s*(\w+)\s*=\s*'(\w+)'(?:::\w+)?\s*\)?", where.strip())
            ec = t.columns.get(w.group(1).lower()) if w else None
            if not (w and ec is not None and ec.check_in and w.group(2) in ec.check_in and set(cols) <= modelled):
                unmodelled.append(f"{t.name} unique index {iname} WHERE {where}: condition not modelled")
                continue
            atom = enum_atom(t.name, ec.name, w.group(2))
            same = " and ".join(f"a.{fld(t.name, c)} = b.{fld(t.name, c)} and some a.{fld(t.name, c)}" for c in cols)
            name = f"uq_{t.name}_{iname}"
            lines += [f"-- @origin generated  @code {t.ref(iname)}  (unique while {ec.name} = '{w.group(2)}')",
                      f"fact {name} {{ all disj a, b: {_sig(t.name)} | not (a.{fld(t.name, ec.name)} = {atom} and "
                      f"b.{fld(t.name, ec.name)} = {atom} and {same}) }}", ""]
            facts[name] = t.ref(iname)
        unmodelled += [f"{t.name} {c}" for c in t.unmodelled]
    lines.append("-- @origin generated")
    lines.append("run Witness { " + " and ".join(f"some {_sig(t)}" for t in schema.tables) + " } for 3")
    lines.append("")

    candidates: dict[str, str] = {}
    subjects: dict[str, tuple[str, list[str]]] = {}
    for r in refs:
        if r.nullable and r.target in deleted and not r.enforced:
            name = f"NoDangling{_sig(r.table)}{_sig(r.column)}"
            why = (f"{r.table}.{r.column} names {r.target} by convention only (no REFERENCES), and "
                   f"{', '.join(sorted(set(deleted[r.target])))} deletes from {r.target}")
            lines += [f"-- @origin generated  candidate: {why}",
                      f"assert {name} {{ all x: {_sig(r.table)} | some x.{fld(r.table, r.column)} }}", f"check {name} for 3", ""]
            candidates[name] = why
            subjects[name] = (_sig(r.table), [r.source])
    for s, cols, conds in reads:
        t = schema.tables.get(s.target)
        if t is None or not cols:
            continue
        items = []
        for col in sorted(cols):
            r = next((r for r in refs if r.table == s.target and r.column == col), None)
            if r is not None:
                items.append((col, _sig(r.target), r.source))
            elif col in scalars[t.name]:
                items.append((col, val_sig(t.name, col), t.ref(col)))
            else:
                items = []
                break                       # one unmodelled column drops the tuple
        if not items:
            continue
        # generated even when the schema makes the columns unique: the solver, not this
        # generator, decides whether the cited facts enforce what the code assumes
        extra, label = "", ""
        for ccol, lit in sorted(conds.items()):
            c = t.columns.get(ccol)
            if c is not None and c.check_in and lit in c.check_in:
                extra += f" and x.{fld(t.name, ccol)} = {enum_atom(t.name, ccol, lit)}"
                label += f"When{_sig(ccol)}{_sig(_ident(lit))}"
        if len(items) == 1:
            col, dom, src = items[0]
            name = f"Lone{_sig(t.name)}Per{_sig(col)}{label}"
            body = f"all v: {dom} | lone {{ x: {_sig(t.name)} | x.{fld(t.name, col)} = v{extra} }}"
            sources = [src, f"{s.file}:{s.line}"]
            per = col
        else:
            # a multi-column single-row read assumes one row per tuple
            quants = ", ".join(f"v{i}: {dom}" for i, (_, dom, _) in enumerate(items))
            cond = " and ".join(f"x.{fld(t.name, col)} = v{i}" for i, (col, _, _) in enumerate(items))
            name = f"Lone{_sig(t.name)}Per{'_'.join(_sig(col) for col, _, _ in items)}{label}"
            body = f"all {quants} | lone {{ x: {_sig(t.name)} | {cond}{extra} }}"
            sources = [src for _, _, src in items] + [f"{s.file}:{s.line}"]
            per = "(" + ", ".join(col for col, _, _ in items) + ")"
        if name in candidates:
            continue
        why = f"{s.function} reads one {t.name} row per {per}" + (f" where {conds}" if conds else "") + " (single-row read)"
        lines += [f"-- @origin generated  candidate: {why}",
                  f"assert {name} {{ {body} }}",
                  f"check {name} for 3", ""]
        candidates[name] = why
        subjects[name] = (_sig(t.name), sources)

    contradictions = []
    for t in schema.tables.values():
        for c in t.columns.values():
            if c.check_in:
                for s in index.of("status-write"):
                    if s.target == f"{t.name}.{c.name}" and s.note and s.note not in c.check_in:
                        contradictions.append(DataModelFinding(
                            "schema-code contradiction",
                            f"{s.function} writes {t.name}.{c.name} = '{s.note}', outside the model field's choices "
                            f"(allowed: {', '.join(c.check_in)}); Django does not enforce choices in the database "
                            f"(only in forms and full_clean), so the row is stored with a value other code does not "
                            f"expect" if c.choices_only else
                            f"{s.function} writes {t.name}.{c.name} = '{s.note}', which the schema's CHECK forbids "
                            f"(allowed: {', '.join(c.check_in)}); the write fails at run time",
                            [t.ref(c.name), f"{s.file}:{s.line}"]))
    for r in refs:
        c = schema.tables[r.table].columns[r.column]
        if r.enforced and r.target in deleted and (c.on_delete or "no action") in ("no action", "restrict"):
            contradictions.append(DataModelFinding(
                "delete refused by a reference",
                f"{', '.join(sorted(set(deleted[r.target])))} deletes from {r.target}, but {r.table}.{r.column} "
                f"references it with no ON DELETE rule: deleting a referenced row fails",
                [r.source]))
    dm = DataModel("\n".join(lines) + "\n", refs, facts, candidates, contradictions)
    dm.unmodelled = unmodelled
    dm.subjects = subjects
    return dm


@dataclass
class DataModelReport:
    model_path: str
    tables: list[str]
    facts: dict[str, str]
    unresolved_sources: list[str]
    findings: list[DataModelFinding]
    verdict: dict
    unmodelled: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # e.g. schema read from unreplayed migrations


def check_data_model(index: CodeIndex, *, out_dir: str | Path | None = None, timeout: float = 120) -> DataModelReport:
    schema = read_schema(index)
    dm = generate(index, schema)
    unresolved = sorted(src for src in dm.facts.values() if not schema.resolve(src))
    out = Path(out_dir) if out_dir else state_path(index.root, "datamodel")
    out.mkdir(parents=True, exist_ok=True)
    path = out / "DataModel.als"
    path.write_text(dm.text)
    verdict, commands = check_alloy(path, profile="none (data model)", neighbours={}, mode="code",
                                    timeout=timeout, falsify=False)
    findings = list(dm.contradictions)
    for c in commands:
        if c.check and c.counterexample and c.label in dm.candidates:
            kind = "dangling reference" if c.label.startswith("NoDangling") else "cardinality assumption"
            subject, sources = dm.subjects[c.label]
            # only the rows of the table the assert is about; enum atoms and unrelated tables are noise
            cex = [l for l in render_instance(c.instance or {}) if l.startswith((subject + ":", subject + "."))]
            findings.append(DataModelFinding(kind, dm.candidates[c.label], sources, cex, c.label))
    from dataclasses import asdict
    return DataModelReport(path.relative_to(index.root).as_posix() if path.is_relative_to(index.root) else str(path),
                           list(schema.tables), dm.facts, unresolved, findings, asdict(verdict), dm.unmodelled,
                           schema.warnings)

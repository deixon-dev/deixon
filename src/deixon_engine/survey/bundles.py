"""Change-shape bundle matching: a diff -> fired bundles + guardrail properties.

Bundles live in ``catalogue/bundles.yaml`` (the blessed set). ``load_bundles``
validates them the way ``catalogue.load`` validates meta-patterns: unique ids,
every property a real catalogue id, every site kind one the index really emits,
every idiom compilable, every condition known. ``match_bundles`` fires site
triggers from index sites in the diff's new-side hunk ranges (deletion-only
hunks match nothing: triggers are added constructs) and idiom triggers from the
diff's added lines. Conditional properties carry ``met`` (True/False/"unknown",
OR over the match's evidence); "unknown" stays included, recall-first.
"""

from __future__ import annotations

import ast
import re
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..catalogue import load as load_catalogue
from ..errors import Refusal
from ..index.python import CodeIndex
from .slices import _HUNK, _function_ranges, _innermost, parse_hunks

PATH = Path(__file__).resolve().parent.parent / "catalogue" / "bundles.yaml"

CONDITIONS = ("handler-has-await-or-yield",)


class BundleError(Refusal):
    pass


@dataclass(frozen=True)
class SiteTrigger:
    kind: str
    exclude_targets: tuple[str, ...] = ()
    only_notes: tuple[str, ...] | None = None


@dataclass(frozen=True)
class PropertyEntry:
    id: str
    when: str | None = None


@dataclass(frozen=True)
class Bundle:
    id: str
    summary: str
    site_triggers: tuple[SiteTrigger, ...] = ()
    line_idioms: tuple[re.Pattern, ...] = ()
    properties: tuple[PropertyEntry, ...] = ()


def _site_vocabulary(source: str | None = None) -> set[str]:
    """Site kinds the index really emits: every string literal in a ``site("kind", ...)`` call."""
    if source is None:
        source = (Path(__file__).resolve().parent.parent / "index" / "python.py").read_text()
    src = source
    kinds = set()
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_site = (isinstance(func, ast.Attribute) and func.attr == "site") or (
            isinstance(func, ast.Name) and func.id == "site"
        )
        if is_site and node.args and isinstance(node.args[0], ast.Constant):
            kinds.add(node.args[0].value)
    if not kinds:
        raise BundleError("cannot recover site-kind vocabulary from index/python.py")
    return kinds


def load_bundles(path: str | Path = PATH) -> tuple[Bundle, ...]:
    """Validate and load the bundle file. Unknown ids, site kinds, idioms, or conditions fail loudly."""
    with open(path) as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or not isinstance(data.get("bundles"), list):
        raise BundleError(f"{path}: expected mapping with 'bundles' list")
    return _bundles_from_data(data["bundles"], str(path))


def _bundles_from_data(items: list, where_file: str) -> tuple[Bundle, ...]:
    """Shared validator: core bundles and overlay bundles pass the same checks."""
    known_ids = {p.id for p in load_catalogue()}
    site_kinds = _site_vocabulary()
    out, seen = [], set()
    for i, b in enumerate(items):
        where = f"{where_file} bundle #{i}"
        if not isinstance(b, dict):
            raise BundleError(f"{where}: expected mapping")
        bid = b.get("id")
        if not isinstance(bid, str) or not bid:
            raise BundleError(f"{where}: 'id' must be a non-empty string")
        if bid in seen:
            raise BundleError(f"{where}: duplicate bundle id '{bid}'")
        seen.add(bid)
        triggers = b.get("triggers") or {}
        site_triggers = []
        for t in triggers.get("sites") or []:
            kind = t.get("kind")
            if kind not in site_kinds:
                raise BundleError(f"{where} ({bid}): unknown site kind '{kind}'")
            site_triggers.append(SiteTrigger(kind, tuple(t.get("exclude_targets") or ()),
                                             tuple(t["only_notes"]) if t.get("only_notes") else None))
        idioms = []
        for raw in triggers.get("line_idioms") or []:
            try:
                idioms.append(re.compile(raw))
            except re.error as e:
                raise BundleError(f"{where} ({bid}): bad idiom {raw!r}: {e}")
        props = []
        for p in b.get("properties") or []:
            pid, when = (p, None) if isinstance(p, str) else (p.get("id"), p.get("when"))
            if pid not in known_ids:
                raise BundleError(f"{where} ({bid}): unknown catalogue id '{pid}'")
            if when is not None and when not in CONDITIONS:
                raise BundleError(f"{where} ({bid}): unknown condition '{when}'")
            props.append(PropertyEntry(pid, when))
        out.append(Bundle(bid, b.get("summary", ""), tuple(site_triggers), tuple(idioms), tuple(props)))
    return tuple(out)


def added_lines(diff: str) -> list[tuple[str, int, str]]:
    """(file, new-side lineno, text) for every added line of a unified diff."""
    out: list[tuple[str, int, str]] = []
    path, lineno = None, 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            new = line[4:].strip()
            path = new[2:] if new.startswith("b/") else None
        elif line.startswith("@@") and path:
            m = _HUNK.match(line)
            lineno = int(m.group(3)) if m else 0
        elif path and lineno:
            if line.startswith("+") and not line.startswith("+++"):
                out.append((path, lineno, line[1:]))
                lineno += 1
            elif line.startswith("-") and not line.startswith("---"):
                pass
            else:
                lineno += 1
    return out


def _suspension_points(node: ast.AST) -> bool:
    """Await/yield points in a function body, excluding nested scopes (their points are not this
    function's). ``async for``/``async with`` count: they suspend like an await."""
    for child in ast.walk(node):
        if child is not node and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(child, (ast.Await, ast.Yield, ast.YieldFrom, ast.AsyncFor, ast.AsyncWith)):
            return True
    return False


def _names_from_added_text(text: str) -> list[str] | None:
    """First call's Name arguments in the added line; None when the line doesn't parse as a call
    (a partial line: the caller falls back to the tree)."""
    try:
        tree = ast.parse(textwrap.dedent(text))
    except (SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            return [a.id for a in node.args if isinstance(a, ast.Name)]
    return None


def _handler_suspends(source: str, line: int, text: str) -> bool | None:
    """Does the handler registered at (line, text) have await/yield points? None when unresolvable."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    defs: dict[str, ast.AST] = {}
    ranges = _function_ranges(source)

    def walk(nodes, prefix):
        for n in nodes:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs[prefix + n.name] = n
                walk(n.body, prefix + n.name + ".")
            elif isinstance(n, ast.ClassDef):
                walk(n.body, prefix + n.name + ".")
            elif hasattr(n, "body") and isinstance(getattr(n, "body"), list):
                walk(n.body, prefix)
    walk(tree.body, "")
    stripped = text.strip()
    if stripped.startswith("@"):
        for q, node in defs.items():
            for d in node.decorator_list:
                if getattr(d, "lineno", None) == line:
                    return _suspension_points(node)
        return None
    names = _names_from_added_text(text)
    if names is None:
        target = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and node.lineno <= line <= (node.end_lineno or line):
                if target is None or node.lineno >= target.lineno:
                    target = node
        if target is None:
            return None
        names = [a.id for a in target.args if isinstance(a, ast.Name)]
    if not names:
        return None
    name = names[0]
    enclosing = _innermost(ranges, line) or ""
    prefixes = [".".join(enclosing.split(".")[:-1])] if "." in enclosing else []
    for cand in [f"{p}.{name}" for p in prefixes if p] + [name]:
        if cand in defs:
            return _suspension_points(defs[cand])
    return None


def match_bundles(diff: str, index: CodeIndex, bundles: tuple[Bundle, ...] | None = None) -> list[dict]:
    """Fire bundles against ``diff`` (unified, ``-U0``). Deterministic; bundle-file order.

    Each match: {id, summary, properties: [{id, when, met}], evidence: [{file, line, ...}]}.
    ``met`` is True/False/"unknown" (OR over evidence); "unknown" stays included.
    """
    bundles = load_bundles() if bundles is None else bundles
    hunks = parse_hunks(diff, "new")
    root = Path(index.root)
    matches = []
    for b in bundles:
        evidence: list[dict] = []
        for path, hs in hunks.items():
            for s, c in hs:
                if c == 0:
                    continue  # deletion-only: triggers are added constructs
                for site in index.sites:
                    if site.file != path or not (s <= site.line < s + c):
                        continue
                    for t in b.site_triggers:
                        if site.kind != t.kind or site.target in t.exclude_targets:
                            continue
                        if t.only_notes is not None and site.note not in t.only_notes:
                            continue
                        evidence.append({"file": path, "line": site.line, "site": site.kind,
                                         "target": site.target, "function": site.function})
                        break
        if b.line_idioms:
            for path, lineno, text in added_lines(diff):
                if any(rx.search(text) for rx in b.line_idioms):
                    evidence.append({"file": path, "line": lineno, "text": text[:200]})
        if not evidence:
            continue
        sources: dict[str, str | None] = {}
        props = []
        for p in b.properties:
            if p.when is None:
                props.append({"id": p.id, "when": None, "met": True})
                continue
            detail = []
            for e in evidence:
                if e["file"] not in sources:
                    try:
                        sources[e["file"]] = (root / e["file"]).read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        sources[e["file"]] = None
                src = sources[e["file"]]
                met = _handler_suspends(src, e["line"], e.get("text", "")) if src is not None else None
                detail.append({"file": e["file"], "line": e["line"], "met": met})
            met = True if any(d["met"] is True for d in detail) else ("unknown" if any(d["met"] is None for d in detail) else False)
            props.append({"id": p.id, "when": p.when, "met": met, "detail": detail})
        matches.append({"id": b.id, "summary": b.summary, "properties": props, "evidence": evidence})
    return matches

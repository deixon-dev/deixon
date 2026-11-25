"""Where each step of a spec happens in the code, found statically (no import, no execution).

A step is an action's name, lower-cased (``dxshim.scheduler.schedule_from_trace``). Its location
is the line a thread is parked at just before the step runs, as a replay harness's ``points()``
names it. Two sources, which must not both name one step:

- an ``@at`` tag on the action (``trace/tags.py``):
  ``\\* @at kazoo/recipe/lock.py: self.node = None within Lock._inner_release``;
- a points file beside the spec, ``<Spec>.points.json``:
  ``{"clear": {"file": "kazoo/recipe/lock.py", "fragment": "self.node = None",
  "within": "Lock._inner_release", "occurrence": 1}}`` (``within`` and ``occurrence`` optional).

A fragment is found as ``dxshim.scheduler.locate(..., within=, occurrence=, strict=True)`` finds it
at run time, but by reading the file: ``within`` (a qualified name, ``Class.method`` or the full
dotted name) limits the search to that definition's lines, found with ``ast``; a fragment that
matches several lines needs ``occurrence``. A file outside the repository root is refused.
One deliberate difference from ``locate``: comment text is skipped, so a comment quoting the
fragment neither matches nor counts toward ``occurrence``.

A name defined more than once in a file (``Resource.acquire``, defined again under
``if os.environ.get('DEBUG_POOL'):``) names the one definition whose lines contain the fragment; when
the fragment is in several of them, ``within Resource.acquire.2`` (or ``#2``) picks the second definition in
file order. A trailing number cannot be a Python name, so it is never ambiguous.
"""

from __future__ import annotations

import ast
import io
import json
import re
import tokenize
from dataclasses import dataclass
from pathlib import Path

from ..errors import Refusal
from ..index import py2 as _py2
from ..index.node import NODE_SOURCE_SUFFIXES
from ..index.python import tree_overload_stubs
from .tags import At


class PointError(Refusal):
    """A step location does not resolve to exactly one line of the code."""


@dataclass(frozen=True)
class Point:
    step: str
    file: str                   # relative to the repository root, posix
    line: int
    fragment: str
    within: str | None
    source: str                 # "@at on <Action>" or "<Spec>.points.json"


def _definition_lines(tree: ast.Module, within: str) -> list[tuple[int, int]]:
    """(first, last) line of the definitions whose qualified name in the file is ``within``; failing
    that, of those whose qualified name ends with it (a nested definition)."""
    parts = within.split(".")
    exact, suffix = [], []

    stubs = tree_overload_stubs(tree)     # @overload stubs are not definitions; the implementation is

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if id(child) in stubs:
                continue
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = prefix + [child.name]
                span = (min([d.lineno for d in child.decorator_list] + [child.lineno]),
                        child.end_lineno or child.lineno)
                if q == parts:
                    exact.append(span)
                elif q[-len(parts):] == parts:
                    suffix.append(span)
                walk(child, q)
            else:
                walk(child, prefix)
    walk(tree, [])
    return exact or suffix


def _code_lines(source: str) -> list[str] | None:
    """Each line of ``source`` with its trailing comment cut, so a fragment never matches inside a
    comment; None when the file does not tokenize (Python 2-only syntax: the caller matches raw lines, as
    before). A ``#`` inside a string is string text, not a comment (``tokenize`` knows the difference)."""
    lines = source.splitlines()
    try:
        cuts = {}
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                cuts.setdefault(tok.start[0], tok.start[1])
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return None
    return [line[:cuts[i]] if i in cuts else line for i, line in enumerate(lines, 1)]


def resolve_point(root: str | Path, file: str, fragment: str, *, within: str | None = None,
                  occurrence: int | None = None) -> int:
    """The one line of ``file`` containing ``fragment`` (inside ``within``; the n-th with ``occurrence``).

    The fragment matches code only: comment text is skipped, so a comment quoting the fragment
    neither steals the match nor forces ``occurrence``. A fragment containing ``#`` itself reaches into a
    comment, so it matches raw lines, as does a file that does not tokenize."""
    root = Path(root).resolve()
    path = (root / file).resolve()
    if root not in path.parents:
        raise PointError(f"{file} is outside the repository root {root}")
    try:
        source = path.read_text(errors="replace")
    except OSError as exc:
        raise PointError(f"cannot read {file}: {exc.strerror or exc}") from exc
    lines = source.splitlines()
    java = file.endswith(".java")
    node = file.endswith(NODE_SOURCE_SUFFIXES)
    if java:
        # comments and literals blanked, newlines kept (index/java_ranges); a fragment quoting a literal
        # matches raw lines
        from ..index.java_ranges import _blank
        code = _blank(source).splitlines()
        code += [""] * (len(lines) - len(code))
        match = lines if '"' in fragment or "'" in fragment else code
    else:
        code = _code_lines(source)
        match = lines if code is None or "#" in fragment else code
    span = (1, len(lines))
    where = file
    if within and java:
        name, nth, spans = _java_spans(source, file, within)
        if not spans:
            raise PointError(f"{file} has no method or constructor {name!r}")
        span, where = _pick_span(spans, nth, name, within, file, fragment, match)
    elif within and node:
        name, nth, spans = _node_spans(source, file, within)
        if not spans:
            raise PointError(f"{file} has no function {name!r}")
        span, where = _pick_span(spans, nth, name, within, file, fragment, match)
    elif within:
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError) as exc:
            # Python 2 code: the line-preserving rewrite (index/py2.py) gives each definition's lines; the
            # fragment is still matched against the file as written (the same lines), which is what a spec quotes
            p2 = _py2.parse(source, filename=file)
            if p2 is None:
                raise PointError(f"{file} does not parse ({getattr(exc, 'msg', exc)}), so 'within {within}' "
                                 "cannot be found") from exc
            tree = p2.tree
        # a module prefix (kazoo.recipe.lock.Lock.release, for kazoo/recipe/lock.py) is accepted and dropped
        mod_parts = list(Path(file).with_suffix("").parts)
        if mod_parts and mod_parts[-1] == "__init__":
            mod_parts.pop()
        # ``Name.2`` / ``Name#2``: the second of several definitions with one name, in file order
        m = re.fullmatch(r"(.+?)(?:\.|#)(\d+)", within)
        name, nth = (m.group(1), int(m.group(2))) if m else (within, None)
        parts = name.split(".")
        for k in range(min(len(mod_parts), len(parts) - 1), 0, -1):
            if parts[:k] == mod_parts[-k:]:
                parts = parts[k:]
                break
        spans = sorted(_definition_lines(tree, ".".join(parts)))
        if not spans:
            raise PointError(f"{file} has no definition {name!r}")
        span, where = _pick_span(spans, nth, name, within, file, fragment, match)
    hits = [i for i in range(span[0], span[1] + 1) if fragment in match[i - 1]]
    return _one_hit(hits, span, lines, match, fragment, where, occurrence)


def _java_spans(source: str, file: str, within: str) -> tuple[str, int | None, list[tuple[int, int]]]:
    """``within`` in a Java file: (name, nth, spans) of the methods named so (overloads share a name), by
    ``index/java_ranges``. ``within`` is dotted: the package and the file's top-level type are dropped
    (``org.x.Lock.acquire``, ``Lock.acquire`` and ``acquire`` name ``acquire`` in ``Lock.java``)."""
    from ..index.java_ranges import java_ranges
    m = re.fullmatch(r"(.+?)(?:\.|#)(\d+)", within)
    name, nth = (m.group(1), int(m.group(2))) if m else (within, None)
    top = Path(file).stem
    parts = name.split(".")
    if top in parts[:-1]:
        parts = parts[len(parts) - 1 - parts[::-1].index(top):]
    rel = ".".join(parts[1:]) if parts and parts[0] == top else ".".join(parts)
    spans = sorted((a, b) for a, b, n in java_ranges(source, top) if n == rel)
    return name, nth, spans


def _node_spans(source: str, file: str, within: str) -> tuple[str, int | None, list[tuple[int, int]]]:
    """``within`` in a JS/TS file: (name, nth, spans) of the functions named so, by
    ``index/node_ranges`` (the extractor's own names, minus the module). Leading module parts (the
    file's relpath) are dropped, as the Python branch drops its module prefix."""
    from ..index.node_ranges import node_ranges
    m = re.fullmatch(r"(.+?)(?:\.|#)(\d+)", within)
    name, nth = (m.group(1), int(m.group(2))) if m else (within, None)
    mod_parts = list(Path(file).with_suffix("").parts)
    parts = name.split(".")
    for k in range(min(len(mod_parts), len(parts) - 1), 0, -1):
        if parts[:k] == mod_parts[-k:]:
            parts = parts[k:]
            break
    rel = ".".join(parts)
    ext = "." + file.rsplit(".", 1)[-1] if "." in file else ".js"
    spans = sorted((a, b) for a, b, n in node_ranges(source, ext) if n == rel)
    return name, nth, spans


def _pick_span(spans, nth, name, within, file, fragment, match):
    """The one span ``within`` means: the nth, or the one holding the fragment when several share the name."""
    defs = ", ".join(f"{name}.{i} (lines {a}-{b})" for i, (a, b) in enumerate(spans, 1))
    if nth is not None:
        if not 1 <= nth <= len(spans):
            raise PointError(f"{within!r} asks for definition {nth} of {name!r}, but {file} has "
                             f"{len(spans)}: {defs}")
        span = spans[nth - 1]
    elif len(spans) > 1:
        # the definition whose lines hold the fragment: the others cannot be meant
        holding = [sp for sp in spans if any(fragment in match[i - 1] for i in range(sp[0], sp[1] + 1))]
        if len(holding) != 1:
            raise PointError(
                f"{file} has {len(spans)} definitions named {name!r} and "
                + ("none" if not holding else f"{len(holding)}") + f" of them contain {fragment!r}; "
                f"name one by its place in the file: {defs}")
        span = holding[0]
    else:
        span = spans[0]
    where = f"{within} in {file}" + (f" (lines {span[0]}-{span[1]})" if len(spans) > 1 else "")
    return span, where


def _one_hit(hits, span, lines, match, fragment, where, occurrence) -> int:
    if not hits:
        if match is not lines and any(fragment in lines[i - 1] for i in range(span[0], span[1] + 1)):
            only = [i for i in range(span[0], span[1] + 1) if fragment in lines[i - 1]]
            raise PointError(f"no code line of {where} contains {fragment!r}: only comments match "
                             f"(lines {', '.join(map(str, only))})")
        raise PointError(f"no line of {where} contains {fragment!r}")
    if occurrence is not None:
        if not 1 <= occurrence <= len(hits):
            raise PointError(f"occurrence {occurrence} of {fragment!r} asked, but {where} has {len(hits)}")
        return hits[occurrence - 1]
    if len(hits) > 1:
        raise PointError(f"{fragment!r} is ambiguous in {where}: lines {', '.join(map(str, hits))} match; "
                         "add 'within <function>' or 'occurrence <n>'")
    return hits[0]


def points_file(spec: str | Path) -> Path:
    spec = Path(spec)
    return spec.with_name(f"{spec.stem}.points.json")


def _from_at(root, step: str, at: At, source: str) -> Point:
    if at.error:
        raise PointError(f"{source}: {at.error}")
    line = resolve_point(root, at.file, at.fragment, within=at.within, occurrence=at.occurrence)
    return Point(step, at.file, line, at.fragment, at.within, source)


def step_points(root: str | Path, spec: str | Path, mod=None) -> dict[str, Point]:
    """Every step location the spec names, by step (``@at`` tags and ``<Spec>.points.json``)."""
    from ..tla.text import load_module
    mod = mod or load_module(spec)
    out: dict[str, Point] = {}
    for name, d in mod.definitions.items():
        if len(d.tags.at) > 1:
            raise PointError(f"{name} carries {len(d.tags.at)} @at tags; a step has one location")
        if d.tags.at:
            out[name.lower()] = _from_at(root, name.lower(), d.tags.at[0], f"@at on {name}")
    pf = points_file(spec)
    if pf.exists():
        try:
            data = json.loads(pf.read_text(errors="replace"))
        except json.JSONDecodeError as exc:
            raise PointError(f"{pf.name} is not JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise PointError(f"{pf.name} must map each step to {{file, fragment, within?, occurrence?}}")
        for step, p in data.items():
            if step.startswith("_"):
                continue                      # "_comment" and other notes
            if not isinstance(p, dict) or not isinstance(p.get("file"), str) or not isinstance(p.get("fragment"), str):
                raise PointError(f"{pf.name}: step {step!r} needs a file and a fragment")
            unknown = set(p) - {"file", "fragment", "within", "occurrence", "note"}
            if unknown:
                raise PointError(f"{pf.name}: step {step!r} has unknown key(s) {sorted(unknown)}")
            if step.lower() in out:
                raise PointError(f"step {step!r} is located twice: {out[step.lower()].source} and {pf.name}; "
                                 "keep one (one source per fact)")
            at = At(p["file"], p["fragment"], p.get("within"), p.get("occurrence"))
            out[step.lower()] = _from_at(root, step.lower(), at, pf.name)
    return out

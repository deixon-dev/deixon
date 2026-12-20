"""Read a TLA+ module's structure: declarations, top-level definitions and their tags.

Deliberately a reader, not a parser: SANY decides validity. This only locates
definitions by the conventions generated specs follow (a definition starts at column 0
with ``Name ==`` or ``Name(args) ==``), so lints can reason about them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import SpecError
from ..trace.tags import Tags, parse_tags

from ..trace.tags import _TAG_NAMES

_TAG_LEAD = re.compile(_TAG_NAMES)        # one list of tag names (trace/tags.py), so a new tag reaches the loader
_COMMENT_MARK = re.compile(r"^[\s\\*(/-]*")


def tag_lines(comment: str) -> str:
    """``comment`` with every line blanked whose first token (after the comment marker: ``\\*``, ``(*``, a
    bullet) is not a tag. A tag in an explanatory sentence ("kq is not @external because ...") is prose; only
    a line that starts with a tag carries tags (and every tag on it counts). Line structure is kept."""
    return "\n".join(ln if _TAG_LEAD.match(_COMMENT_MARK.sub("", ln)) else "" for ln in comment.split("\n"))


def tla_tags(comment: str) -> Tags:
    """The tags of a TLA+ comment: ``parse_tags`` over the lines that start with a tag (``tag_lines``)."""
    return parse_tags(tag_lines(comment))


def strip_comments(text: str) -> tuple[str, list[tuple[int, int, str]]]:
    """Blank out comments (keeping line structure) and return them with their spans.

    Handles ``\\*`` line comments and nested ``(* *)`` block comments, skipping strings.
    """
    out = list(text)
    comments: list[tuple[int, int, str]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if text.startswith("\\*", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments.append((i, j, text[i:j]))
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        if text.startswith("(*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if text.startswith("(*", j):
                    depth, j = depth + 1, j + 2
                elif text.startswith("*)", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            comments.append((i, j, text[i:j]))
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
            continue
        i += 1
    return "".join(out), comments


_DEF = re.compile(r"^([A-Za-z_]\w*)\s*(\([^)]*\)|\[[^\]]*\])?\s*==(?!=)", re.M)
_MODULE = re.compile(r"-{4,}\s*MODULE\s+(\w+)\s*-{4,}")
_END = re.compile(r"^={4,}", re.M)


@dataclass
class Definition:
    name: str
    params: str
    body: str           # comment-free text after ``==``
    line: int           # 1-based line of the definition
    body_start: int = 0  # offsets of the body in the module text (comment-free == original offsets)
    body_end: int = 0
    tags: Tags = field(default_factory=Tags)
    comment: str = ""   # comment text immediately above the definition


@dataclass
class TlaModule:
    path: Path | None
    name: str
    extends: list[str]
    variables: list[str]
    constants: list[str]
    definitions: dict[str, Definition]
    text: str
    code: str  # comment-free text
    comments: list[tuple[int, int, str]]
    # tags written in a VARIABLES/CONSTANTS block: declared name -> (line, tags)
    declaration_tags: dict[str, tuple[int, Tags]] = field(default_factory=dict)
    # top-level definitions written more than once: the last body wins ``definitions``, and every name
    # defined twice is recorded here with each of its line numbers so a lint refuses rather than last-wins.
    duplicate_definitions: list[tuple[str, list[int]]] = field(default_factory=list)

    def definition(self, name: str) -> Definition | None:
        return self.definitions.get(name)

    def ghosts(self) -> set[str]:
        """Variables tagged ``@ghost`` anywhere in the module's comments (``@ghost v ...``), and those whose
        declaration carries a bare ``@ghost``."""
        out: set[str] = set()
        for _, _, c in self.comments:
            out |= set(tla_tags(c).ghost)
        out |= {v for v, (_, t) in self.declaration_tags.items() if t.ghost_bare}
        return out & set(self.variables)

    def variable_kinds(self) -> dict[str, list[str]]:
        """Each declared variable's kinds (deixon_engine/skills/model-slice.md, "Classifying variables"):
        ``python-state`` (``@code``), ``external`` (``@external``), ``ghost`` (``@ghost``) and ``unclassifiable``
        (``@unclassifiable: why``, a reason the author gives for state no tag form reaches: still not compared to the
        code, and never a pass). Empty: unclassified; more than one: a conflict the lint refuses."""
        ghosts = self.ghosts()
        out: dict[str, list[str]] = {}
        for v in self.variables:
            t = self.declaration_tags.get(v, (0, Tags()))[1]
            excused = any(why.strip() for why in t.unclassifiable)     # a blank excuse classifies nothing
            out[v] = [k for k, on in (("python-state", bool(t.code)), ("external", bool(t.external)),
                                      ("ghost", v in ghosts), ("unclassifiable", excused)) if on]
        return out


def _decl_blocks(code: str, keyword: str):
    return re.finditer(rf"^\s*{keyword}S?\b(.*?)(?=^\S|\Z)", code, re.M | re.S)


def _decl_list(code: str, keyword: str) -> list[str]:
    names: list[str] = []
    for m in _decl_blocks(code, keyword):
        chunk = re.sub(r"\([^)]*\)", "", m.group(1))
        names += [w for w in re.findall(r"[A-Za-z_]\w*", chunk)]
    return names


def _declaration_tags(code: str, comments) -> tuple[dict[str, tuple[int, Tags]], set[int]]:
    """Tags of comments inside VARIABLES/CONSTANTS blocks, keyed by the name each annotates.

    A comment annotates the next name declared after it in the block (the last one if none
    follows). Returns the tags and the start offsets of the comments consumed.
    """
    out: dict[str, tuple[int, Tags]] = {}
    used: set[int] = set()
    for kw in ("VARIABLE", "CONSTANT"):
        for m in _decl_blocks(code, kw):
            names = [(n.start(), n.group(0)) for n in re.finditer(r"[A-Za-z_]\w*", code[m.start(1):m.end()])]
            names = [(m.start(1) + s, n) for s, n in names]
            # the block starts at its keyword, or at the comments directly above it
            start = m.start() + len(m.group(0)) - len(m.group(0).lstrip())
            for c in sorted(comments, reverse=True):
                if c[1] <= start and not code[c[1]:start].strip():
                    start = c[0]
            # the block ends at the first blank line after its last name: comments directly below the last
            # name annotate it, but a comment past a blank line (above the next definition; the block's
            # regex runs on through comment-blanked lines) is that definition's
            stop = m.end()
            if names:
                starts = {c[0] for c in comments}
                pos = code.find("\n", names[-1][0])
                while 0 <= pos < m.end():
                    nxt = code.find("\n", pos + 1)
                    end = nxt if nxt >= 0 else len(code)
                    if not code[pos + 1:end].strip() and not any(pos + 1 <= s0 < end for s0 in starts):
                        stop = pos + 1
                        break
                    pos = nxt
            for c in comments:
                if not (start <= c[0] < stop) or not names:
                    continue
                used.add(c[0])
                at, name = next(((s, n) for s, n in names if s >= c[1]), names[-1])
                tags = tla_tags(c[2])
                if not tags.empty() or tags.origin or tags.ghost or tags.ghost_bare or tags.unclassifiable \
                        or tags.actor:
                    if name in out:           # several comment lines on one declaration: all their tags
                        out[name] = (out[name][0], out[name][1].merged(tags))
                    else:
                        out[name] = (code.count("\n", 0, at) + 1, tags)
    return out, used


def read_module(text: str, path: Path | None = None) -> TlaModule:
    if "\x00" in text:
        raise SpecError(f"{path.name if path else 'the spec'}: a NUL byte in a TLA+ spec is refused, never "
                        "passed to the checker")
    code, comments = strip_comments(text)
    mod = _MODULE.search(code)
    name = mod.group(1) if mod else (path.stem if path else "")
    end = _END.search(code)
    body_end = end.start() if end else len(code)
    ext = re.search(r"^\s*EXTENDS\s+(.*)$", code, re.M)
    extends = [w.strip() for w in ext.group(1).split(",")] if ext else []
    variables = _decl_list(code, "VARIABLE")
    constants = _decl_list(code, "CONSTANT")
    decl_tags, decl_comments = _declaration_tags(code, comments)

    starts = [m for m in _DEF.finditer(code) if m.start() < body_end]
    defs: dict[str, Definition] = {}
    name_lines: dict[str, list[int]] = {}
    for idx, m in enumerate(starts):
        stop = starts[idx + 1].start() if idx + 1 < len(starts) else body_end
        # do not run a body into a following declaration or separator line
        tail = re.search(r"^(VARIABLES?|CONSTANTS?|ASSUME|THEOREM|-{4,})\b", code[m.end():stop], re.M)
        if tail:
            stop = m.end() + tail.start()
        line = code.count("\n", 0, m.start()) + 1
        # comments ending on the lines directly above this definition belong to it
        prev_end = starts[idx - 1].end() if idx else 0
        above = [c for c in comments if prev_end <= c[0] < m.start() and c[0] not in decl_comments]
        comment = "\n".join(c[2] for c in above)
        raw = code[m.end():stop]
        lead = len(raw) - len(raw.lstrip())
        dname = m.group(1)
        name_lines.setdefault(dname, []).append(line)
        defs[dname] = Definition(dname, m.group(2) or "", raw.strip(), line,
                                 m.end() + lead, m.end() + len(raw.rstrip()), tla_tags(comment), comment)
    dupes = [(n, ls) for n, ls in name_lines.items() if len(ls) > 1]
    return TlaModule(path, name, extends, variables, constants, defs, text, code, comments, decl_tags,
                     dupes)


def load_module(path: str | Path) -> TlaModule:
    p = Path(path)
    text = p.read_text()
    if not _MODULE.search(strip_comments(text)[0]):
        raise SpecError(f"{p.name}: no '---- MODULE' header, so the checker has no module to read")
    return read_module(text, p)


def top_level_conjuncts(body: str) -> list[str]:
    """Split a formula on its outermost ``/\\`` (bullets or infix), respecting brackets."""
    return _split_top(body, "/\\")


def top_level_disjuncts(body: str) -> list[str]:
    return _split_top(body, "\\/")


def _bullet_column(s: str, op: str) -> int | None:
    """The column of a bulleted list's bullets: the leftmost line (after the first) that starts
    with ``op``. A stripped body loses its first line's column; later items keep theirs."""
    cols = [len(m.group(1)) for m in re.finditer(rf"\n([ \t]*){re.escape(op)}", s)]
    return min(cols) if cols else None


def _nested(cur: list[str], s: str, i: int, col: int) -> bool:
    r"""Is the ``op`` at ``s[i]`` inside a junction list nested in the current item? True when the item so far starts
    with a junction bullet (``\/`` or ``/\``), or holds a line starting with one deeper than the list's column, and
    this ``op`` is not itself a bullet at or left of that column."""
    line_start = s.rfind("\n", 0, i) + 1
    at_bullet = not s[line_start:i].strip()
    if at_bullet and i - line_start <= col:
        return False
    item = "".join(cur)
    if item.lstrip().startswith(("\\/", "/\\")):
        return True
    return any(len(m.group(1)) > col for m in re.finditer(r"\n([ \t]*)(?:\\/|/\\)", item))


def _split_top(body: str, op: str) -> list[str]:
    parts, depth, cur, i = [], 0, [], 0
    s = body.strip()
    col = None
    if s.startswith(op):
        s = s[len(op):]
        col = _bullet_column(s, op)
    while i < len(s):
        ch = s[i]
        if ch in "([{" or s.startswith("<<", i):
            depth += 1
            cur.append(s[i:i + 2] if s.startswith("<<", i) else ch)
            i += 2 if s.startswith("<<", i) else 1
            continue
        if ch in ")]}" or s.startswith(">>", i):
            depth -= 1
            cur.append(s[i:i + 2] if s.startswith(">>", i) else ch)
            i += 2 if s.startswith(">>", i) else 1
            continue
        if depth == 0 and s.startswith(op, i):
            if col is not None and _nested(cur, s, i, col):
                # inside a bulleted item that opens a junction list of its own (``/\ \/ /\ a ...``, or a
                # bullet deeper than the list's column), only a bullet at or left of the list's column ends the item
                cur.append(op)
                i += len(op)
                continue
            parts.append("".join(cur))
            cur, i = [], i + len(op)
            continue
        if depth == 0 and re.match(r"(LET|IF|CASE)\b", s[i:]) and (i == 0 or not s[i - 1].isalnum()):
            # the construct runs to the end, or, in a bulleted list, to the next bullet at the
            # list's column: TLA+ ends an item where a bullet appears at or left of that column
            nxt = re.compile(rf"\n[ \t]{{0,{col}}}{re.escape(op)}").search(s, i) if col is not None else None
            j = nxt.start() if nxt else len(s)
            parts.append("".join(cur) + s[i:j])
            cur = []
            i = j
            continue
        cur.append(ch)
        i += 1
    if cur:
        parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


def identifiers(expr: str) -> set[str]:
    return set(re.findall(r"(?<![\\\w])[A-Za-z_]\w*", expr))


def primed_variables(expr: str) -> set[str]:
    """Variables assigned a next-state value (``x'``), excluding those only in UNCHANGED."""
    return set(re.findall(r"\b([A-Za-z_]\w*)'", expr))


def _reads_unprimed(body: str, var: str) -> bool:
    """Whether ``var`` is read (not primed, not a record field) in ``body``. Binder
    shadowing (``\\E x``) and parameters read as reads: conservative, toward fewer flags."""
    return re.search(rf"(?<![\w'.]){re.escape(var)}(?![\w'])", body) is not None


def ghost_candidates(text: str, cfg) -> dict[str, str]:
    """Variables that look checking-only: unclassified, primed in a behavior action,
    read unprimed only in checking definitions (the cfg's invariants/properties).
    Conservative by construction (see ``_reads_unprimed``): a flag means mark
    ``@ghost`` or classify — never silently trusted. {var: reason}."""
    mod = read_module(text)
    checking = {n for n in list(cfg.invariants) + list(cfg.properties) if n in mod.definitions}
    behavior = [n for n in mod.definitions if n not in checking]
    init = cfg.init or "Init"         # initial predicates constrain, never read
    kinds = mod.variable_kinds()
    out = {}
    for var in mod.variables:
        if kinds.get(var):
            continue
        bodies = {n: mod.definitions[n].body for n in behavior}
        reads = {n: b for n, b in bodies.items() if n != init}
        primed_in = sorted(n for n, b in bodies.items() if var in primed_variables(b))
        read_in_behavior = [n for n, b in reads.items() if _reads_unprimed(b, var)]
        if not primed_in or read_in_behavior:
            continue
        read_in_checking = sorted(n for n in checking if _reads_unprimed(mod.definitions[n].body, var))
        if not read_in_checking:
            continue                      # dead or write-only: not an auxiliary
        out[var] = (f"written in {', '.join(primed_in)}; "
                    f"read only in {', '.join(read_in_checking)}")
    return out

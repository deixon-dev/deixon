"""Read an Alloy model's paragraphs: facts, asserts, preds, sigs and commands, with spans.

A reader, not a parser: Alloy decides validity. Spans let the engine build variants of a
model (a fact removed, an assert isolated) without re-printing it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..trace.tags import Tags, parse_tags


def strip_comments(text: str) -> tuple[str, list[tuple[int, int, str]]]:
    out = list(text)
    comments: list[tuple[int, int, str]] = []
    i, n = 0, len(text)
    while i < n:
        if text.startswith("--", i) or text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments.append((i, j, text[i:j]))
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            comments.append((i, j, text[i:j]))
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
            continue
        i += 1
    return "".join(out), comments


@dataclass
class Paragraph:
    kind: str            # fact | assert | pred | fun | sig | sigfact | run | check
    name: str            # "" for anonymous facts/commands
    start: int           # span in the original text (inclusive start, exclusive end)
    end: int
    body: str            # comment-free text inside the braces (or the command text)
    line: int
    tags: Tags = field(default_factory=Tags)
    target: str = ""     # for run/check: the named pred/assert, if any


@dataclass
class AlloyModel:
    path: Path | None
    text: str
    code: str
    paragraphs: list[Paragraph]

    def of(self, kind: str) -> list[Paragraph]:
        return [p for p in self.paragraphs if p.kind == kind]

    def named(self, kind: str, name: str) -> Paragraph | None:
        return next((p for p in self.paragraphs if p.kind == kind and p.name == name), None)

    def without(self, spans: list[tuple[int, int]]) -> str:
        """The model text with the given spans blanked out (line structure kept)."""
        chars = list(self.text)
        for s, e in spans:
            for k in range(s, e):
                if chars[k] != "\n":
                    chars[k] = " "
        return "".join(chars)


def _match_brace(code: str, open_idx: int) -> int:
    depth = 0
    for k in range(open_idx, len(code)):
        if code[k] == "{":
            depth += 1
        elif code[k] == "}":
            depth -= 1
            if depth == 0:
                return k + 1
    return len(code)


_HEAD = re.compile(r"\b(fact|assert|pred|fun|run|check)\b\s*([A-Za-z_][\w$]*)?", re.M)
_SIG = re.compile(r"\b((?:abstract\s+|one\s+|lone\s+|some\s+|private\s+|var\s+)*)sig\s+([^{]+)\{", re.M)


def _tags_before(comments, code_start: int, prev_end: int) -> Tags:
    text = "\n".join(c[2] for c in comments if prev_end <= c[0] < code_start)
    return parse_tags(text)


def read_model(text: str, path: Path | None = None) -> AlloyModel:
    code, comments = strip_comments(text)
    paras: list[Paragraph] = []
    taken: list[tuple[int, int]] = []

    def inside(i: int) -> bool:
        return any(s <= i < e for s, e in taken)

    for m in _SIG.finditer(code):
        if inside(m.start()):
            continue
        brace = m.end() - 1
        end = _match_brace(code, brace)
        names = [w for w in re.split(r"[\s,]+", m.group(2).split(" extends ")[0].split(" in ")[0]) if w]
        line = code.count("\n", 0, m.start()) + 1
        paras.append(Paragraph("sig", ",".join(names), m.start(), end, code[brace + 1:end - 1], line))
        # an appended fact block: sig X { ... } { constraint }
        after = re.match(r"\s*\{", code[end:])
        if after:
            ob = end + after.end() - 1
            fe = _match_brace(code, ob)
            paras.append(Paragraph("sigfact", ",".join(names), ob, fe, code[ob + 1:fe - 1],
                                   code.count("\n", 0, ob) + 1))
            end = fe
        taken.append((m.start(), end))

    prev_end = 0
    for m in _HEAD.finditer(code):
        if inside(m.start()):
            continue
        kind, name = m.group(1), m.group(2) or ""
        line = code.count("\n", 0, m.start()) + 1
        tags = _tags_before(comments, m.start(), prev_end)
        if kind in ("run", "check"):
            # either `run Name ...` or `run { ... } ...`; the command ends at end of line
            # (or after its block)
            rest = code[m.end():]
            if rest.lstrip().startswith("{"):
                ob = m.end() + (len(rest) - len(rest.lstrip()))
                cb = _match_brace(code, ob)
                eol = code.find("\n", cb)
            else:
                eol = code.find("\n", m.end())
            eol = len(code) if eol < 0 else eol
            target = name if name and not re.match(r"for\b", name) else ""
            paras.append(Paragraph(kind, name, m.start(), eol, code[m.start():eol].strip(), line, tags, target))
            taken.append((m.start(), eol))
            prev_end = eol
            continue
        ob = code.find("{", m.end())
        if ob < 0:
            continue
        end = _match_brace(code, ob)
        paras.append(Paragraph(kind, name, m.start(), end, code[ob + 1:end - 1].strip(), line, tags))
        taken.append((m.start(), end))
        prev_end = end
    paras.sort(key=lambda p: p.start)
    # Tags belong to the paragraph directly below them: each paragraph takes the comments
    # between the end of the previous paragraph (of any kind) and its own start.
    prev = 0
    for p in paras:
        if p.kind != "sigfact":
            p.tags = _tags_before(comments, p.start, prev)
        prev = max(prev, p.end)
    return AlloyModel(path, text, code, paras)


def load_model(path: str | Path) -> AlloyModel:
    p = Path(path)
    return read_model(p.read_text(), p)


def normalise(formula: str) -> str:
    return re.sub(r"\s+", " ", formula).strip()

"""Method line ranges of a Java source text, without a Java parser (history reads every past version of a file,
so this must work in Python, on any revision, and never fail).

Comments, string, text-block and character literals are blanked (newlines kept); then braces are matched. A ``{``
whose header since the last ``;``, ``{`` or ``}`` declares a type (``class``/``interface``/``enum``/``record``
NAME) opens a type; one whose header ends in ``NAME(...)`` (optionally ``throws ...``), NAME not a statement
keyword (annotations removed first), directly inside a type's body, opens a method, named NAME, or ``<init>`` when NAME is the type's name. The
names are qualified by the enclosing types below the file's top-level type of the file's own name, as the Java
extractor names functions: ``Outer.java``'s ``Outer.Inner.run`` is ``Inner.run`` here, its ``Outer.go`` is ``go``.
Types other than the file's own top-level type are left out (their functions are not in the file's module).
"""
from __future__ import annotations

import re

_TYPE = re.compile(r"\b(class|interface|enum|record)\s+([A-Za-z_$][\w$]*)")
_METHOD = re.compile(r"([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*(?:throws\s+[\w$.,\s<>?]+)?\s*$")
_ANNOTATION = re.compile(r"@[\w$.]+(\s*\([^()]*\))?")
_KEYWORDS = {"if", "for", "while", "switch", "catch", "synchronized", "try", "do", "else", "return", "new", "case",
             "assert", "throw", "super", "this"}


def _blank(src: str) -> str:
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join(ch if ch == "\n" else " " for ch in src[i:j]))
            i = j
        elif src.startswith('"""', i):
            j = src.find('"""', i + 3)
            j = n if j < 0 else j + 3
            out.append("".join(ch if ch == "\n" else " " for ch in src[i:j]))
            i = j
        elif c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            out.append(" " * (j - i))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def java_ranges(source: str, file_type: str) -> list[tuple[int, int, str]]:
    """(start line, end line, name) of every method and constructor of the top-level type ``file_type``."""
    text = _blank(source)
    out: list[tuple[int, int, str]] = []
    stack: list[tuple] = []          # (kind "type"|"method"|"block", name, start line)
    line, last = 1, 0
    for i, c in enumerate(text):
        if c == "\n":
            line += 1
        elif c == "{":
            header = _ANNOTATION.sub(lambda a: " " * len(a.group(0)), text[last:i])
            in_type_body = bool(stack) and stack[-1][0] == "type"
            t = _TYPE.search(header)
            m = _METHOD.search(header) if in_type_body else None
            if t and not m:
                stack.append(("type", t.group(2), line))
            elif m and m.group(1) not in _KEYWORDS:
                raw = text[last:i]                 # annotations count, as decorators do for Python
                lead = len(raw) - len(raw.lstrip())
                start = line - raw[lead:].count("\n")
                stack.append(("method", m.group(1), start))
            else:
                stack.append(("block", "", line))
            last = i + 1
        elif c == "}":
            if stack:
                kind, name, start = stack.pop()
                if kind == "method":
                    types = [s[1] for s in stack if s[0] == "type"]
                    if types and types[0] == file_type:
                        q = "<init>" if name == types[-1] else name
                        out.append((start, line, ".".join(types[1:] + [q])))
            last = i + 1
        elif c == ";":
            last = i + 1
    return out


def java_type_at(source: str, file_type: str, line: int) -> str | None:
    """The enclosing type of ``line`` below the file's top-level type ``file_type``, as a dotted path ("" for the
    top-level type itself, ``Inner`` for a nested one), or None when the line is outside it."""
    text = _blank(source)
    stack: list[tuple] = []
    cur, last, best = 1, 0, None
    for i, c in enumerate(text):
        if c == "\n":
            cur += 1
            if cur > line:
                break
        elif c == "{":
            header = _ANNOTATION.sub(lambda a: " " * len(a.group(0)), text[last:i])
            t = _TYPE.search(header)
            stack.append(("type", t.group(2)) if t and not (stack and stack[-1][0] == "type" and _METHOD.search(header))
                         else ("block", ""))
            last = i + 1
        elif c == "}":
            if stack:
                stack.pop()
            last = i + 1
        elif c == ";":
            last = i + 1
    types = [n for k, n in stack if k == "type"]
    if not types or types[0] != file_type:
        return best
    return ".".join(types[1:])

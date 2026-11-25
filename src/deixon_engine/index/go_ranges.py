"""Func/method line ranges of a Go source text, without a Go parser (history reads every past version of a
file, so this must work in Python, on any revision, and never fail).

Comments, interpreted and raw string literals and rune literals are blanked (newlines kept); then braces are
matched. A ``{`` at brace depth 0 whose header declares ``func Name(`` opens a function named ``Name``; one
declaring ``func (r Recv) Name(`` opens a method named ``Recv.Name`` (pointer, package qualifier and type
arguments stripped). Func literals live below depth 0 and are left out, as are type declarations.
"""
from __future__ import annotations

import re

_FUNC = re.compile(r"func\s+(?:\(\s*\w+\s+([^)]*?)\s*\)\s*)?([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*\(")


def _blank(src: str) -> str:
    out, i, n = [], 0, len(src)
    while i < n:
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
        elif src[i] == "`":
            j = src.find("`", i + 1)
            j = n if j < 0 else j + 1
            out.append("".join(ch if ch == "\n" else " " for ch in src[i:j]))
            i = j
        elif src[i] in "\"'":
            c = src[i]
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            out.append(" " * (j - i))
            i = j
        else:
            out.append(src[i])
            i += 1
    return "".join(out)


def _recv(raw: str) -> str:
    t = raw.strip().lstrip("*").rsplit(".", 1)[-1]
    return t.split("[", 1)[0].strip() or "?"


def go_ranges(source: str) -> list[tuple[int, int, str]]:
    """(start line, end line, name) of every func and method in ``source`` (``Func``, ``Recv.Method``)."""
    text = _blank(source)
    out: list[tuple[int, int, str]] = []
    stack: list[tuple] = []          # (kind "func"|"block", name, start line)
    line, last = 1, 0
    for i, c in enumerate(text):
        if c == "\n":
            line += 1
        elif c == "{":
            m = _FUNC.search(text[last:i].strip()) if not stack else None
            if m:
                recv, name = m.group(1), m.group(2)
                stack.append(("func", f"{_recv(recv)}.{name}" if recv else name, line))
            else:
                stack.append(("block", "", line))
            last = i + 1
        elif c == "}":
            if stack:
                kind, name, start = stack.pop()
                if kind == "func" and not stack:
                    out.append((start, line, name))
            last = i + 1
        elif c == ";":
            last = i + 1
    return out

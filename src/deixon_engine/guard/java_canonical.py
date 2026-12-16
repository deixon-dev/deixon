"""The guard's canonical form for Java method bodies (``guard.canonical`` for Python ASTs).

A body is its tokens. Comments are dropped, and whitespace does not count. The operations ``guard.canonical`` asks of
a body have Java forms here:
- ``canon_id``: identifiers renamed ``v0``, ``v1``, ... in first-use order, except keywords and the kept state names
  (``keep_attrs``: the guarded state's own field names, which are semantics). With ``shape``, string, character and
  number literals become ``LIT``; ``true``, ``false`` and ``null`` keep their value, since they steer control flow;
- ``statement_multiset``: the body's top-level statements, each shape-normalised;
- ``statement_signature_multiset``: per top-level statement, (its kind, the kept names read, the kept names assigned),
  with any other name as ``*``;
- ``callees``: names followed by ``(`` that resolve, by their last part, to one known function.

It is coarser than the Python AST form: a statement is a token run, not a tree.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import tokencanon as tc

KEYWORDS = frozenset("""abstract assert boolean break byte case catch char class const continue default do double else enum
extends final finally float for goto if implements import instanceof int interface long native new package private
protected public return short static strictfp super switch synchronized this throw throws transient try void volatile
while var record yield sealed permits non-sealed true false null""".split())
STATEMENT_KINDS = frozenset("if for while do switch try return throw synchronized break continue yield assert".split())
ASSIGN = frozenset("= += -= *= /= %= &= |= ^= <<= >>= >>>=".split())
_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<text>\"\"\".*?\"\"\")
  | (?P<str>"(?:\\.|[^"\\\n])*")
  | (?P<chr>'(?:\\.|[^'\\\n])+')
  | (?P<num>0[xX][0-9a-fA-F_]+[lL]?|0[bB][01_]+[lL]?|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?[lLfFdD]?)
  | (?P<id>[A-Za-z_$][\w$]*)
  | (?P<op>>>>=|<<=|>>=|>>>|->|::|\+\+|--|&&|\|\||==|!=|<=|>=|\+=|-=|\*=|/=|%=|&=|\|=|\^=|\.\.\.|[^\s\w])
""", re.S | re.X)


@dataclass(frozen=True)
class JavaBody(tc.TokenBody):
    """One Java method's (or lambda's) body, as tokens: (kind, text), kind in id, kw, lit, op."""


def tokens(text: str) -> list[tuple[str, str]]:
    out = []
    for m in _TOKEN.finditer(text):
        k = m.lastgroup
        if k in ("ws", "comment"):
            continue
        t = m.group()
        if k == "id":
            out.append(("kw" if t in KEYWORDS else "id", t))
        elif k in ("text", "str", "chr", "num"):
            out.append(("lit", t))
        else:
            out.append(("op", t))
    return out


def canon_id(body: JavaBody, shape: bool = True, keep_attrs: set | None = None) -> str:
    return tc.canon_id(body, shape=shape, keep_attrs=keep_attrs)


def statements(toks) -> list[list[tuple[str, str]]]:
    """The top-level statements of a body's tokens."""
    return tc.split_statements(toks, terminator=";", continue_after=("else", "catch", "finally", ";", ".", ",", ")"),
                               do_while=True)


def statement_multiset(body: JavaBody, keep_attrs: set | None = None, shape: bool = True) -> Counter:
    return tc.statement_multiset(body, keep_attrs, shape=shape, terminator=";",
                                 continue_after=("else", "catch", "finally", ";", ".", ",", ")"), do_while=True)


def statement_signature_multiset(body: JavaBody, keep_attrs: set | None = None) -> Counter:
    return tc.statement_signature_multiset(body, keep_attrs, statement_kinds=STATEMENT_KINDS, assigns=ASSIGN,
                                           terminator=";",
                                           continue_after=("else", "catch", "finally", ";", ".", ",", ")"),
                                           do_while=True)


def callees(body: JavaBody, known: set) -> set:
    return tc.callees(body, known)


def _block(toks, start: int) -> list[tuple[str, str]]:
    """The tokens inside the braces opening at ``start``."""
    return tc.block(toks, start)


_LAMBDA = re.compile(r"\$lambda@(\d+):(\d+)$")


def _method_body(toks) -> list[tuple[str, str]]:
    """A method declaration's body: the block after its parameter list (none for an abstract method)."""
    paren = 0
    for i, (_, t) in enumerate(toks):
        if t == "(":
            paren += 1
        elif t == ")":
            paren -= 1
        elif t == ";" and paren == 0:
            return []
        elif t == "{" and paren == 0:
            return _block(toks, i)
    return []


def _lambda_body(toks) -> list[tuple[str, str]]:
    """A lambda's body: the block after ``->``, or its expression up to the end of the enclosing argument."""
    for i, (_, t) in enumerate(toks):
        if t == "->":
            if i + 1 < len(toks) and toks[i + 1][1] == "{":
                return _block(toks, i + 1)
            depth, out = 0, []
            for tok in toks[i + 1:]:
                if tok[1] in ("(", "[", "{"):
                    depth += 1
                elif tok[1] in (")", "]", "}"):
                    if depth == 0:
                        break
                    depth -= 1
                elif tok[1] in (",", ";") and depth == 0:
                    break
                out.append(tok)
            return out
    return []


def function_bodies(root: Path, index) -> dict[str, JavaBody]:
    """Dotted method name -> its body, for every method (and lambda) of a Java index."""
    out: dict[str, JavaBody] = {}
    lines_of: dict[str, list[str]] = {}
    for name, sym in sorted(index.symbols.items()):
        if sym.kind != "method":
            continue
        if sym.file not in lines_of:
            try:
                lines_of[sym.file] = (Path(root) / sym.file).read_text(errors="replace").splitlines()
            except OSError:
                lines_of[sym.file] = []
        lines = lines_of[sym.file]
        m = _LAMBDA.search(name)
        if m:
            ln, col = int(m.group(1)), int(m.group(2))
            text = "\n".join(lines[ln - 1:sym.end])
            text = text[col - 1:] if lines[ln - 1:ln] else text
            body = _lambda_body(tokens(text))
        else:
            body = _method_body(tokens("\n".join(lines[sym.start - 1:sym.end])))
        out[name] = JavaBody(name, tuple(body))
    return out

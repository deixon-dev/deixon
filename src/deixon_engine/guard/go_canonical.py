"""The guard's canonical form for Go function bodies (``tokencanon``'s shared machine).

A body is its tokens (``GoBody``). The tokenizer reads Go: keywords, backtick raw strings (which may span lines),
interpreted strings, rune literals, numbers (hex/octal/binary, underscores, imaginary), ``<-``, ``:=``, ``...``,
``&^``. Newlines become ``;`` tokens by Go's semicolon-insertion rule (after an operand, ``break``/``continue``/
``fallthrough``/``return``, ``++``/``--``, ``)``/``]``/``}``), so the shared statement splitter — terminator ``;``,
continuations ``("else",)``, empties dropped — reads Go statements. Coarser than an AST, like Java's: a statement is
a token run, not a tree.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import tokencanon as tc

KEYWORDS = frozenset("""break case chan const continue default defer else fallthrough for func go goto if import
interface map package range return select struct switch type var true false nil iota""".split())
STATEMENT_KINDS = frozenset("if for switch select range go defer return break continue fallthrough goto".split())
ASSIGN = frozenset("= := += -= *= /= %= &= |= ^= <<= >>= &^=".split())
_TOKEN = re.compile(r"""
    (?P<nl>\n)
  | (?P<ws>[ \t\r]+)
  | (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<raw>`[^`]*`)
  | (?P<str>"(?:\\.|[^"\\\n])*")
  | (?P<chr>'(?:\\.|[^'\\\n])+')
  | (?P<num>(?:0[xX][0-9a-fA-F_]+|0[oO]?[0-7_]+|0[bB][01_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?)[iI]?)
  | (?P<id>[A-Za-z_][\w]*)
  | (?P<op><-|:=|\.\.\.|&?\^|>>=|<<=|\+=|-=|\*=|/=|%=|&=|\|=|\+\+|--|&&|\|\||==|!=|<=|>=|[^\s\w])
""", re.S | re.X)
_SEMICOLON_AFTER_KW = frozenset("break continue fallthrough return".split())
_SEMICOLON_AFTER_OP = frozenset(("++", "--", ")", "]", "}"))


@dataclass(frozen=True)
class GoBody(tc.TokenBody):
    """One Go function's (or literal's) body, as tokens: (kind, text), kind in id, kw, lit, op."""


def tokens(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m in _TOKEN.finditer(text):
        k = m.lastgroup
        if k in ("ws", "comment"):
            continue
        if k == "nl":
            prev = out[-1] if out else None
            if prev is not None and (prev[0] == "id" or prev[0] == "lit"
                                     or (prev[0] == "kw" and prev[1] in _SEMICOLON_AFTER_KW)
                                     or (prev[0] == "op" and prev[1] in _SEMICOLON_AFTER_OP)):
                out.append(("op", ";"))
            continue
        t = m.group()
        if k == "id":
            out.append(("kw" if t in KEYWORDS else "id", t))
        elif k in ("raw", "str", "chr", "num"):
            out.append(("lit", t))
        else:
            out.append(("op", t))
    return out


def statements(toks) -> list[list[tuple[str, str]]]:
    """The top-level statements of a body's tokens."""
    return tc.split_statements(toks, terminator=";", continue_after=("else",), skip_empty=True)


def canon_id(body: GoBody, shape: bool = True, keep_attrs: set | None = None) -> str:
    return tc.canon_id(body, shape=shape, keep_attrs=keep_attrs)


def statement_multiset(body: GoBody, keep_attrs: set | None = None, shape: bool = True) -> Counter:
    return tc.statement_multiset(body, keep_attrs, shape=shape, terminator=";",
                                 continue_after=("else",), skip_empty=True)


def statement_signature_multiset(body: GoBody, keep_attrs: set | None = None) -> Counter:
    return tc.statement_signature_multiset(body, keep_attrs, statement_kinds=STATEMENT_KINDS, assigns=ASSIGN,
                                           terminator=";", continue_after=("else",), skip_empty=True)


def callees(body: GoBody, known: set) -> set:
    return tc.callees(body, known)


_LAMBDA = re.compile(r"\$func@(\d+):(\d+)$")


def _func_body(toks) -> list[tuple[str, str]]:
    """A func declaration or literal's body: the block of the first ``{`` at paren depth 0 (none when the span holds
    no body, as for an assembly declaration)."""
    paren = 0
    for i, (_, t) in enumerate(toks):
        if t == "(":
            paren += 1
        elif t == ")":
            paren -= 1
        elif t == "{" and paren == 0:
            return tc.block(toks, i)
    return []


def function_bodies(root: Path, index) -> dict[str, GoBody]:
    """Dotted function name -> its body, for every function (and literal) of a Go index."""
    out: dict[str, GoBody] = {}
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
            body = _func_body(tokens(text))
        else:
            body = _func_body(tokens("\n".join(lines[sym.start - 1:sym.end])))
        out[name] = GoBody(name, tuple(body))
    return out

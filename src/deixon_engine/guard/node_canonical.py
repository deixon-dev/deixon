"""The guard's canonical form for JS/TS function bodies (``tokencanon``'s shared machine).

A body is its tokens (``NodeBody``). The tokenizer reads JS/TS: keywords (both languages), strings
(single/double/template — a template's ``${}`` spans are tokenized as code, the literal parts kept whole),
numbers (hex/octal/binary, separators, bigint ``n``), ``?.``, ``??``, ``=>``, ``...``, ``**``. Regex literals
are NOT lexed (``/`` always divides: deterministic, still moves on change). Newlines become ``;`` by an
ASI-like rule (after an operand, ``++``/``--``, ``)``/``]``/``}``, ``return``/``throw``/``break``/``continue``)
with a one-token lookahead that keeps leading-operator continuations joined. Coarser than an AST, like
Java's and Go's: a statement is a token run, not a tree.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import tokencanon as tc

KEYWORDS = frozenset("""break case catch class const continue debugger default delete do else export extends
finally for function if import in instanceof let new of return static super switch this throw try typeof var void
while with yield await async get set static abstract any boolean declare enum implements interface keyof never
number object private protected public readonly string symbol type undefined unique unknown satisfies asserts
infer override accessor using out""".split())
STATEMENT_KINDS = frozenset("if for while do switch case catch try return throw break continue yield await "
                            "async function class".split())
ASSIGN = frozenset("= += -= *= /= %= **= <<= >>= >>>= &= |= ^= &&= ||= ??=".split())
_TOKEN = re.compile(r"""
    (?P<nl>\n)
  | (?P<ws>[ \t\r]+)
  | (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<str>'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*")
  | (?P<num>(?:0[xX][0-9a-fA-F_]+|0[oO]?[0-7_]+|0[bB][01_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?n?))
  | (?P<id>[A-Za-z_$][\w$]*)
  | (?P<op>\?\.\[?|\?\?=?|=>|\.\.\.|\*\*=?|>>>=|<<=|>>=|\+=|-=|\*=|/=|%=|&&=|\|\|=|&=|\|=|\^=|&&|\|\||==|===|!=|!==|<=|>=|<<|>>|[^\s\w])
""", re.S | re.X)
_SEMICOLON_AFTER_KW = frozenset("return throw break continue".split())
_SEMICOLON_AFTER_OP = frozenset(("++", "--", ")", "]", "}"))
_CONTINUER_KW = frozenset("else catch finally while".split())


@dataclass(frozen=True)
class NodeBody(tc.TokenBody):
    """One JS/TS function's body, as tokens: (kind, text), kind in id, kw, lit, op."""


def _template_end(text: str, pos: int) -> int:
    """Just past the closing backtick of the template starting at ``pos`` (nesting-aware)."""
    i = pos + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "`":
            return i + 1
        if text[i] == "$" and text[i + 1:i + 2] == "{":
            depth, i = 1, i + 2
            while i < len(text) and depth:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == "`":
                    i = _template_end(text, i)
                    continue
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                i += 1
            continue
        i += 1
    return len(text)


def _split_template(text: str) -> list[tuple[str, str]]:
    """A template literal's tokens (both backticks included): literal chunks whole, ``${}`` spans
    tokenized as code between ``${`` / ``}`` markers."""
    out: list[tuple[str, str]] = []
    i, buf = 1, ""
    end = len(text) - (1 if text.endswith("`") else 0)
    while i < end:
        if text[i] == "\\":
            buf += text[i:i + 2]
            i += 2
        elif text[i] == "$" and text[i + 1:i + 2] == "{":
            if buf:
                out.append(("lit", "`" + buf))
                buf = ""
            depth, j = 1, i + 2
            while j < end and depth:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            out.append(("op", "${"))
            out.extend(t for t in tokens(text[i + 2:j - 1]) if t != ("op", ";"))
            out.append(("op", "}"))
            i = j
        else:
            buf += text[i]
            i += 1
    out.append(("lit", "`" + buf + ("`" if text.endswith("`") else "")))
    return out


def _raw_tokens(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        if text[pos] == "`":
            end = _template_end(text, pos)
            out.extend(_split_template(text[pos:end]))
            pos = end
            continue
        m = _TOKEN.match(text, pos)
        if m is None:                              # unreachable (op matches anything left)
            pos += 1
            continue
        k = m.lastgroup
        if k in ("ws", "comment"):
            pass
        elif k == "nl":
            out.append(("nl", "\n"))
        else:
            t = m.group()
            if k == "id":
                out.append(("kw" if t in KEYWORDS else "id", t))
            elif k in ("str", "num"):
                out.append(("lit", t))
            else:
                out.append(("op", t))
        pos = m.end()
    return out


def tokens(text: str) -> list[tuple[str, str]]:
    raw = _raw_tokens(text)
    out: list[tuple[str, str]] = []
    for i, (k, t) in enumerate(raw):
        if k != "nl":
            out.append((k, t))
            continue
        prev = out[-1] if out else None
        operandish = prev is not None and (prev[0] == "id" or prev[0] == "lit"
                                           or (prev[0] == "kw" and prev[1] in _SEMICOLON_AFTER_KW)
                                           or (prev[0] == "op" and prev[1] in _SEMICOLON_AFTER_OP))
        nxt = next(((kk, tt) for kk, tt in raw[i + 1:] if kk != "nl"), None)
        continued = nxt is not None and (nxt[0] == "op" or (nxt[0] == "kw" and nxt[1] in _CONTINUER_KW))
        if operandish and not continued:
            out.append(("op", ";"))
    return out


def statements(toks) -> list[list[tuple[str, str]]]:
    """The top-level statements of a body's tokens."""
    return tc.split_statements(toks, terminator=";", continue_after=("else",), skip_empty=True)


def canon_id(body: NodeBody, shape: bool = True, keep_attrs: set | None = None) -> str:
    return tc.canon_id(body, shape=shape, keep_attrs=keep_attrs)


def statement_multiset(body: NodeBody, keep_attrs: set | None = None, shape: bool = True) -> Counter:
    return tc.statement_multiset(body, keep_attrs, shape=shape, terminator=";",
                                 continue_after=("else",), skip_empty=True)


def statement_signature_multiset(body: NodeBody, keep_attrs: set | None = None) -> Counter:
    return tc.statement_signature_multiset(body, keep_attrs, statement_kinds=STATEMENT_KINDS, assigns=ASSIGN,
                                           terminator=";", continue_after=("else",), skip_empty=True)


def callees(body: NodeBody, known: set) -> set:
    return tc.callees(body, known)


def _func_body(toks) -> list[tuple[str, str]]:
    """A function body: the block of the first ``{`` at paren depth 0; a concise arrow's expression after
    ``=>``; [] when the span holds neither."""
    paren = 0
    for i, (_, t) in enumerate(toks):
        if t == "(":
            paren += 1
        elif t == ")":
            paren -= 1
        elif t == "{" and paren == 0:
            return tc.block(toks, i)
    if any(t == "=>" for _, t in toks):
        at = next(i for i, (_, t) in enumerate(toks) if t == "=>")
        return [t for t in toks[at + 1:] if t != ("op", ";")]
    return []


def function_bodies(root: Path, index) -> dict[str, NodeBody]:
    """Dotted function name -> its body, for every method of a Node index (spans, not names: anonymous
    callbacks need no ``$func@line:col`` spelling)."""
    out: dict[str, NodeBody] = {}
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
        text = "\n".join(lines[sym.start - 1:sym.end])
        out[name] = NodeBody(name, tuple(_func_body(tokens(text))))
    return out

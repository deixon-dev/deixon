"""Python 2 tolerant parsing: a *line-preserving* rewrite of Python 2 syntax into Python 3 syntax, so ``ast``
can read code this interpreter cannot parse as it is (2004-2014 era projects).

Used when ``ast.parse`` of the original text fails, or when it succeeds only through PEP 758 (below). Nothing is executed. Every rewrite keeps the line count
and the line of every token; columns are kept where the rewrite does not change a token's length (``<>``,
backticks open as ``repr(``, ``print x`` -> ``print(x)`` keeps ``x``'s column). The rewrites, each recorded by
name when it applied:

- ``long-suffix``: ``123L`` / ``0xffL`` -> ``123`` / ``0xff``;
- ``octal``: ``0755`` -> ``0o755``;
- ``except-comma``: ``except X, e:`` -> ``except X as e:``; also in a file that *parses*, where Python 3.14 (PEP
  758) reads that form as a tuple of exception types and leaves ``e`` unbound (``except_bindings``);
- ``print-statement``: ``print x, y`` -> ``print(x, y)``; ``print x,`` -> ``print(x, end=' ')``;
  ``print >>f, x`` -> ``print(x, file=f)``; a bare ``print`` -> ``print()``;
- ``backticks``: ```x``` -> ``repr(x)``;
- ``ur-prefix``: ``ur'...'`` / ``UR'...'`` -> ``r'...'`` (the raw meaning is kept, so a backslash escape that
  Python 3 rejects in a plain string still reads);
- ``exec-statement``: ``exec code in ns`` -> ``exec(code, ns)``;
- ``raise-comma``: ``raise E, msg`` -> ``raise E(msg)``; ``raise E, msg, tb`` -> ``raise E(msg).with_traceback(tb)``;
- ``async-await-names``: ``async`` / ``await`` used as identifiers (keywords since Python 3.7) -> ``async_`` /
  ``await_`` (only in a file with no ``async def``); the renames are recorded, and ``name_lines`` gives the lines
  of the original text where a name occurs as code;
- ``tabs``: indentation with tabs -> ``expandtabs(8)`` (Python 2's rule), only when the rest did not suffice;
- ``ne-operator``: ``<>`` -> ``!=``.

The rewrite works on a lossless token stream from a small lexer (strings, comments, numbers, names, operators
and whitespace kept byte for byte); when that lexer cannot read the text (an unterminated string), a per-line
regex fallback rewrites the number forms, ``<>``, ``except X, e`` and simple print statements.

**Implicit relative imports** (Python 2): inside a package, ``import x`` / ``from x import y`` names the sibling
module ``pkg.x`` when it exists and no top-level module ``x`` does; ``implicit_relative`` resolves one, unless the
file has ``from __future__ import absolute_import``, or the implicit reading would fail (``implicit_import_works``:
the sibling does not bind an imported name, or a ``x.attr`` the file uses), which makes it Python 3
code importing the absolute module.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

_MULTI_OPS = ("**=", "//=", ">>=", "<<=", "...", "->", "<>", "!=", "==", "<=", ">=", "**", "//", ">>", "<<",
              "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "@=", ":=")
_STR_PREFIX = re.compile(r"(?i)(?:[rub]|ur|ru|br|rb|f|fr|rf)(?=['\"])")
_COMPOUND = {"if", "elif", "else", "for", "while", "try", "except", "finally", "with", "def", "class"}
_OPEN, _CLOSE = frozenset("([{"), frozenset(")]}")


@dataclass
class Py2Parse:
    tree: ast.Module
    text: str                                   # the rewritten text the tree was parsed from
    rewrites: list[str]                         # names of the rewrites that changed the text, sorted
    renames: dict[str, str] = field(default_factory=dict)   # identifier -> its new name (async -> async_)
    lexer: str = "tokens"                       # "tokens" | "lines" (the regex fallback)

    def record(self) -> dict:
        return {"rewrites": list(self.rewrites), "renames": dict(self.renames), "lexer": self.lexer}


class _LexError(Exception):
    pass


# -- lexer ------------------------------------------------------------------------------------------
def _lex(text: str) -> list[list]:
    """Tokens as ``[type, text]`` (types: ws nl cont comment str num name op); ``"".join`` gives ``text`` back."""
    out: list[list] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\f":
            j = i
            while j < n and text[j] in " \t\f":
                j += 1
            out.append(["ws", text[i:j]])
            i = j
        elif c == "\r" or c == "\n":
            j = i + (2 if text.startswith("\r\n", i) else 1)
            out.append(["nl", text[i:j]])
            i = j
        elif c == "\\" and i + 1 < n and text[i + 1] in "\r\n":
            j = i + 1 + (2 if text.startswith("\r\n", i + 1) else 1)
            out.append(["cont", text[i:j]])
            i = j
        elif c == "#":
            j = i
            while j < n and text[j] not in "\r\n":
                j += 1
            out.append(["comment", text[i:j]])
            i = j
        elif c in "'\"" or (c.isalpha() and _STR_PREFIX.match(text, i)):
            m = _STR_PREFIX.match(text, i) if c not in "'\"" else None
            j = m.end() if m else i
            q = text[j]
            triple = text.startswith(q * 3, j)
            delim = q * 3 if triple else q
            k = j + len(delim)
            while True:
                if k >= n:
                    raise _LexError(f"unterminated string at offset {i}")
                ch = text[k]
                if ch == "\\":
                    k += 2
                    continue
                if not triple and ch in "\r\n":
                    raise _LexError(f"unterminated string at offset {i}")
                if text.startswith(delim, k):
                    k += len(delim)
                    break
                k += 1
            out.append(["str", text[i:k]])
            i = k
        elif c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit()):
            j = i + 1
            while j < n:
                if text[j] in "eE" and j + 1 < n and text[j + 1] in "+-" and not text[i:j].lower().startswith("0x"):
                    j += 2
                elif text[j].isalnum() or text[j] in "._":
                    j += 1
                else:
                    break
            out.append(["num", text[i:j]])
            i = j
        elif c.isalpha() or c == "_" or ord(c) > 127:
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_" or ord(text[j]) > 127):
                j += 1
            out.append(["name", text[i:j]])
            i = j
        else:
            op = next((o for o in _MULTI_OPS if text.startswith(o, i)), c)
            out.append(["op", op])
            i += len(op)
    return out


def _significant(t) -> bool:
    return t[0] not in ("ws", "nl", "cont", "comment", "blank")


# -- token-level rewrites ------------------------------------------------------------------------------
_LONG = re.compile(r"^(0[xX][0-9a-fA-F]+|0[oObB]?[0-9]+|[0-9]+)[lL]$")
_OCTAL = re.compile(r"^0([0-7]+)$")


def _token_rewrites(toks: list[list], applied: set, renames: dict, rename_async: bool) -> None:
    ticks = 0
    for t in toks:
        kind, s = t
        if kind == "num":
            m = _LONG.match(s)
            if m:
                s = m.group(1)
                applied.add("long-suffix")
            m = _OCTAL.match(s)
            if m and m.group(1).strip("0"):
                s = "0o" + m.group(1)
                applied.add("octal")
            t[1] = s
        elif kind == "str":
            m = _STR_PREFIX.match(s)
            if m and {"u", "r"} <= set(m.group(0).lower()):
                t[1] = "r" + s[m.end():]
                applied.add("ur-prefix")
        elif kind == "op" and s == "<>":
            t[1] = "!="
            applied.add("ne-operator")
        elif kind == "op" and s == "`":
            t[1] = "repr(" if ticks % 2 == 0 else ")"
            ticks += 1
            applied.add("backticks")
        elif kind == "name" and rename_async and s in ("async", "await"):
            t[1] = s + "_"
            renames[s] = s + "_"
            applied.add("async-await-names")


def _statements(toks: list[list]):
    """(start, end) index ranges of simple statements: split on logical lines, ``;`` at depth 0, and the first
    ``:`` at depth 0 of a compound header (``if x: print y``)."""
    depth = 0
    start = 0
    header = None              # first significant name of the current logical line
    colon_seen = False
    for i, (kind, s) in enumerate(toks):
        if kind == "op" and s in _OPEN:
            depth += 1
        elif kind == "op" and s in _CLOSE:
            depth = max(0, depth - 1)
        if depth:
            continue
        if kind == "nl":
            yield start, i
            start, header, colon_seen = i + 1, None, False
        elif kind == "op" and s == ";":
            yield start, i
            start = i + 1
        elif kind == "op" and s == ":" and header in _COMPOUND and not colon_seen:
            colon_seen = True
            yield start, i + 1
            start = i + 1
        elif header is None and _significant(toks[i]):
            header = s if kind == "name" else ""
    yield start, len(toks)


def _split_depth0(toks: list[list], lo: int, hi: int, sep) -> list[int]:
    out, depth = [], 0
    for i in range(lo, hi):
        kind, s = toks[i]
        if kind == "op" and s in _OPEN:
            depth += 1
        elif kind == "op" and s in _CLOSE:
            depth -= 1
        elif depth == 0 and sep(toks[i]):
            out.append(i)
    return out


def _text_of(toks, lo, hi) -> str:
    return "".join(t[1] for t in toks[lo:hi])


def _blank(toks, lo, hi) -> None:
    """Empty the tokens in [lo, hi) but keep their newlines (so line numbers stay)."""
    for i in range(lo, hi):
        if toks[i][0] in ("nl", "cont"):
            continue
        toks[i][1] = re.sub(r"[^\r\n]", "", toks[i][1])
        toks[i][0] = "blank"


def _put(tok: list, text: str) -> None:
    """Prepend rewritten text to a (blanked) token; it reads as one opaque significant token afterwards."""
    tok[1] = text + tok[1]
    tok[0] = "rw"


def _tuple_params(toks: list[list], open_i: int, applied: set, counter: list) -> list[str]:
    """Replace each parenthesized parameter of the parameter list opening at ``open_i`` (``def f(self, (a, b))``)
    by one name ``_py2_argsN``; return the unpacking statements ``(a, b) = _py2_argsN``."""
    out = []
    depth, prev = 0, None
    i = open_i
    while i < len(toks):
        kind, s = toks[i]
        if kind == "op" and s in _OPEN:
            if depth == 1 and s == "(" and prev in ("(", ","):
                d, j = 0, i
                while j < len(toks):
                    if toks[j][0] == "op" and toks[j][1] in _OPEN:
                        d += 1
                    elif toks[j][0] == "op" and toks[j][1] in _CLOSE:
                        d -= 1
                        if d == 0:
                            break
                    j += 1
                name = f"_py2_args{counter[0]}"
                counter[0] += 1
                out.append(f"{_text_of(toks, i, j + 1).strip()} = {name}")
                _blank(toks, i, j + 1)
                _put(toks[i], name)
                applied.add("tuple-parameters")
                prev = ")"
                i = j + 1
                continue
            depth += 1
        elif kind == "op" and s in _CLOSE:
            depth -= 1
            if depth == 0:
                break
        if _significant(toks[i]):
            prev = s if kind == "op" else "x"
        i += 1
    return out


def _statement_rewrites(toks: list[list], applied: set) -> None:
    counter = [0]
    for i, t in enumerate(toks):                       # ``lambda (k, v): ...``: the tuple becomes one name
        if t == ["name", "lambda"]:
            j = next((k for k in range(i + 1, len(toks)) if _significant(toks[k])), None)
            if j is not None and toks[j] == ["op", "("]:
                d, k = 0, j
                while k < len(toks):
                    if toks[k][0] == "op" and toks[k][1] in _OPEN:
                        d += 1
                    elif toks[k][0] == "op" and toks[k][1] in _CLOSE:
                        d -= 1
                        if d == 0:
                            break
                    k += 1
                _blank(toks, j, k + 1)
                _put(toks[j], f"_py2_args{counter[0]}")
                counter[0] += 1
                applied.add("tuple-parameters")
    pending: list[str] = []
    for lo, hi in list(_statements(toks)):
        sig = [i for i in range(lo, hi) if _significant(toks[i])]
        if not sig:
            continue
        first, last = sig[0], sig[-1]
        kind, word = toks[first]
        if pending:
            # the unpacking goes before the body's first statement, on its line, when that is a simple statement
            if not (kind == "name" and word in _COMPOUND):
                toks[first][1] = "; ".join(pending) + "; " + toks[first][1]
            pending = []
        if kind == "name" and word == "def" and len(sig) > 2 and toks[sig[2]] == ["op", "("]:
            pending = _tuple_params(toks, sig[2], applied, counter)
            continue
        if kind != "name":
            continue
        nxt = sig[1] if len(sig) > 1 else None
        nxt_tok = toks[nxt] if nxt is not None else None
        if word == "print" and (nxt_tok is None or not (
                nxt_tok[0] == "op" and nxt_tok[1] in ("(", "=", ".", "[", ")", ",", ";", ":", "+=", "-=", "*=",
                                                      "/=", "%=", "|=", "&=", "^=", ">>=", "<<=", "**=", "//="))):
            _print(toks, first, sig, applied)
        elif word == "exec" and nxt_tok is not None and not (nxt_tok[0] == "op" and nxt_tok[1] in ("(", "=", ".", "[", ")", ",", ";", ":")):
            ins = _split_depth0(toks, nxt, last + 1, lambda t: t == ["name", "in"])
            if ins:
                code = _text_of(toks, nxt, ins[0]).rstrip()
                ns = _text_of(toks, ins[0] + 1, last + 1).strip()
                _blank(toks, nxt, last + 1)
                _put(toks[nxt], f"({code}, {ns})")
            else:
                toks[nxt][1] = "(" + toks[nxt][1]
                toks[last][1] = toks[last][1] + ")"
            toks[first][1] = "exec"
            if first + 1 < nxt and toks[first + 1][0] == "ws":
                toks[first + 1][1] = ""
            applied.add("exec-statement")
        elif word == "raise" and nxt is not None:
            commas = _split_depth0(toks, nxt, last + 1, lambda t: t == ["op", ","])
            if commas:
                exc = _text_of(toks, nxt, commas[0]).strip()
                if len(commas) == 1:
                    msg = _text_of(toks, commas[0] + 1, last + 1).strip()
                    rep = f"{exc}({msg})"
                else:
                    msg = _text_of(toks, commas[0] + 1, commas[1]).strip()
                    tb = _text_of(toks, commas[1] + 1, last + 1).strip()
                    rep = f"{exc}({msg}).with_traceback({tb})"
                _blank(toks, nxt, last + 1)
                _put(toks[nxt], rep)
                applied.add("raise-comma")
        elif word == "except" and nxt is not None:
            colon = _split_depth0(toks, nxt, hi, lambda t: t == ["op", ":"])
            end = colon[0] if colon else last + 1
            commas = _split_depth0(toks, nxt, end, lambda t: t == ["op", ","])
            if commas:
                toks[commas[0]][1] = " as"
                applied.add("except-comma")


def _print(toks: list[list], first: int, sig: list[int], applied: set) -> None:
    applied.add("print-statement")
    last = sig[-1]
    if len(sig) == 1:
        toks[first][1] = "print()"
        return
    body = sig[1]
    dest = None
    if toks[body] == ["op", ">>"]:
        commas = _split_depth0(toks, body + 1, last + 1, lambda t: t == ["op", ","])
        dend = commas[0] if commas else last + 1
        dest = _text_of(toks, body + 1, dend).strip()
        _blank(toks, body, dend + (1 if commas else 0))
        rest = [i for i in sig if i > dend]
        if not rest:
            toks[first][1] = f"print(file={dest})"
            return
        body = rest[0]
    trailing = toks[last] == ["op", ","] and last != body
    close_at = last
    if trailing:                                     # ``print x,``: no newline; close after ``x``
        toks[last][1] = ""
        close_at = max(i for i in sig if i < last)
    extra = (", end=' '" if trailing else "") + (f", file={dest}" if dest else "")
    toks[close_at][1] = toks[close_at][1] + extra + ")"
    # open: turn the first whitespace after ``print`` into ``(`` so the arguments keep their columns
    gap = toks[first + 1] if first + 1 < len(toks) else None
    if gap is not None and gap[0] == "ws" and gap[1] and first + 1 < body:
        gap[1] = "(" + gap[1][1:]
    else:
        toks[first][1] = "print("


# -- line-regex fallback -------------------------------------------------------------------------------
_L_LONG = re.compile(r"(?<![\w.])(0[xX][0-9a-fA-F]+|[0-9]+)[lL]\b")
_L_OCT = re.compile(r"(?<![\w.])0([0-7]*[1-7][0-7]*)\b(?![.eEjJ])")
_L_EXCEPT = re.compile(r"^(\s*except\s+[^,:()]+(?:\([^)]*\))?)\s*,\s*([\w.]+)\s*:")
_L_PRINT = re.compile(r"^(\s*)print(\s+)(?![(=])(.*?)\s*$")


def _line_rewrites(text: str, applied: set) -> str:
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        eol = line[len(body):]
        if "#" not in body and "'" not in body and '"' not in body:
            new = _L_LONG.sub(r"\1", body)
            if new != body:
                applied.add("long-suffix")
            n2 = _L_OCT.sub(r"0o\1", new)
            if n2 != new:
                applied.add("octal")
            new = n2
            if "<>" in new:
                new = new.replace("<>", "!=")
                applied.add("ne-operator")
        else:
            new = body
        m = _L_EXCEPT.match(new)
        if m:
            new = f"{m.group(1)} as {m.group(2)}:" + new[m.end():]
            applied.add("except-comma")
        m = _L_PRINT.match(new)
        if m and not m.group(3).endswith(("\\", "(", "[", "{", ",")) and not m.group(3).startswith(">>"):
            new = f"{m.group(1)}print({m.group(3)})"
            applied.add("print-statement")
        out.append(new + eol)
    return "".join(out)


# -- driver --------------------------------------------------------------------------------------------
def _expand_tabs(text: str) -> str:
    out = []
    for line in text.splitlines(keepends=True):
        m = re.match(r"[ \t]*", line)
        lead = m.group(0)
        out.append(lead.expandtabs(8) + line[len(lead):] if "\t" in lead else line)
    return "".join(out)


def rewrite(text: str, tabs: bool = False) -> tuple[str, list[str], dict, str]:
    """(rewritten text, rewrites applied, renames, lexer used). The line count never changes."""
    applied: set = set()
    renames: dict = {}
    src = text
    if tabs and re.search(r"^[ ]*\t", src, re.M):
        src = _expand_tabs(src)
        applied.add("tabs")
    try:
        toks = _lex(src)
        rename_async = not re.search(r"\basync\s+(?:def|with|for)\b", src)
        _token_rewrites(toks, applied, renames, rename_async)
        _statement_rewrites(toks, applied)
        out, lexer = "".join(t[1] for t in toks), "tokens"
    except _LexError:
        out, lexer = _line_rewrites(src, applied), "lines"
    if out.count("\n") != text.count("\n"):          # never shift a line
        raise AssertionError("python 2 rewrite changed the line count")
    return out, sorted(applied), renames, lexer


def _token_lines(text: str):
    """``(kind, text, first line)`` per token of ``text`` (the lexer above), or None when it cannot read it."""
    try:
        toks = _lex(text)
    except _LexError:
        return None
    line, out = 1, []
    for kind, s in toks:
        out.append((kind, s, line))
        line += _breaks(s)
    return out


def _breaks(s: str) -> int:
    return s.count("\n") + s.count("\r") - s.count("\r\n")


def name_lines(text: str, names) -> dict[str, list[int]]:
    """The lines where each of ``names`` occurs as a *code* name token in ``text`` (never inside a string or a
    comment): where the ``async-await-names`` rewrite renamed it. Empty when the lexer cannot read the text."""
    toks = _token_lines(text) or []
    out: dict[str, list[int]] = {}
    for kind, s, line in toks:
        if kind == "name" and s in names:
            out.setdefault(s, [])
            if line not in out[s]:
                out[s].append(line)
    return out


def literal_lines(text: str) -> set[int] | None:
    """The lines whose first non-blank character lies inside a string literal or a comment (a docstring's
    ``print x`` example, a commented-out ``except X, e:``): text there is not code, so it is not Python 2 evidence.
    None when the lexer cannot read the text."""
    toks = _token_lines(text)
    if toks is None:
        return None
    out: set[int] = set()
    at_start = True                              # no significant token yet on the current line
    for kind, s, line in toks:
        if kind == "nl":
            at_start = True
            continue
        if kind in ("ws", "cont"):
            continue
        if kind == "comment" and at_start:
            out.add(line)
        elif kind == "str":
            if at_start:
                out.add(line)
            out.update(range(line + 1, line + 1 + _breaks(s)))   # every later line of the string starts in it
        at_start = False
    return out


def except_bindings(tree: ast.Module, text: str) -> list[ast.ExceptHandler]:
    """Handlers of a file that *parses* which are Python 2's ``except X, e:``. Since Python 3.14 (PEP 758) that
    form reads as ``except (X, e):``, a tuple of exception types, so the file no longer fails to parse and ``e``
    stays unbound. A handler is the binding form when its type is an unparenthesised two-element tuple whose last
    element is a lower-case name that the handler's body uses as a variable and nothing in the module defines
    (the detection of ``survey/census.py``'s ``_py2_except_tuples``, plus the unparenthesised test)."""
    defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}
    defined |= {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    lines = text.splitlines(keepends=True)
    out = []
    for h in ast.walk(tree):
        if not (isinstance(h, ast.ExceptHandler) and h.name is None and isinstance(h.type, ast.Tuple)
                and len(h.type.elts) == 2 and isinstance(h.type.elts[-1], ast.Name)):
            continue
        name = h.type.elts[-1].id
        if not name.islower() or name in defined:
            continue
        line = lines[h.type.lineno - 1].encode("utf-8") if h.type.lineno <= len(lines) else b""
        if line[h.type.col_offset:h.type.col_offset + 1] == b"(":      # ``except (X, e):`` is a real tuple
            continue
        if any(isinstance(n, ast.Name) and n.id == name for st in h.body for n in ast.walk(st)):
            out.append(h)
    return out


def _rewrite_except_bindings(text: str, handlers: list[ast.ExceptHandler]) -> str:
    """``except X, e:`` -> ``except X as e:`` for each handler: the first ``,`` between the two tuple elements
    becomes `` as``. Lines are kept; only the columns after the comma on that line move."""
    lines = text.splitlines(keepends=True)
    for h in sorted(handlers, key=lambda h: (h.type.elts[0].end_lineno, h.type.elts[0].end_col_offset), reverse=True):
        a, b = h.type.elts
        ln = a.end_lineno - 1
        raw = lines[ln].encode("utf-8")
        stop = b.col_offset if b.lineno == a.end_lineno else len(raw)
        k = raw.find(b",", a.end_col_offset, stop)
        if k < 0:
            continue
        lines[ln] = (raw[:k] + b" as" + raw[k + 1:]).decode("utf-8")
    return "".join(lines)


def _pep758(text: str, tree: ast.Module, filename: str) -> Py2Parse | None:
    """The ``except-comma`` rewrite of a file that parsed only because PEP 758 reads ``except X, e:`` as a tuple;
    None when the file has no such handler (or the rewrite does not parse)."""
    handlers = except_bindings(tree, text)
    if not handlers:
        return None
    new = _rewrite_except_bindings(text, handlers)
    if new == text or new.count("\n") != text.count("\n"):
        return None
    try:
        return Py2Parse(ast.parse(new, filename=filename), new, ["except-comma"])
    except (SyntaxError, ValueError):
        return None


def parse(text: str, filename: str = "<unknown>") -> Py2Parse | None:
    """Parse ``text`` with ``ast``; when that fails, through the Python 2 rewrite (``rewrites`` empty when the
    original parsed as Python 3 meant it). A file that parses only because Python 3.14 reads ``except X, e:`` as a
    tuple of types (PEP 758) gets the ``except-comma`` rewrite too (``except_bindings``). None when the rewritten
    text still does not parse."""
    try:
        tree = ast.parse(text, filename=filename)
    except (SyntaxError, ValueError):
        tree = None
    if tree is not None:
        return _pep758(text, tree, filename) or Py2Parse(tree, text, [])
    for tabs in (False, True):
        try:
            new, applied, renames, lexer = rewrite(text, tabs=tabs)
        except AssertionError:
            return None
        try:
            return Py2Parse(ast.parse(new, filename=filename), new, applied, renames, lexer)
        except (SyntaxError, ValueError):
            continue
    return None


def has_absolute_import(tree: ast.Module) -> bool:
    return any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and n.level == 0
               and any(a.name == "absolute_import" for a in n.names) for n in tree.body)


def implicit_relative(name: str, dotted: str, is_pkg: bool, known: "set[str] | dict", absolute: bool = False,
                      works=None) -> str:
    """The module an absolute ``import name`` / ``from name import ...`` inside file ``dotted`` names, with
    Python 2's implicit relative import: the sibling ``<package>.name`` when it is a known module and no
    top-level ``name`` is (``known``: every dotted module and package name in the clone). Else ``name``.

    ``works``: optional ``callable(sibling) -> bool``; when it returns False the implicit reading would fail
    (``implicit_import_works``), so the import is the absolute module."""
    if absolute or not name:
        return name
    parts = dotted.split(".") if is_pkg else dotted.split(".")[:-1]
    if not parts:
        return name
    top = name.split(".")[0]
    if top in known:
        return name
    cand = ".".join(parts + [name])
    if cand in known or any(k.startswith(cand + ".") for k in known):
        if works is not None and works(cand) is False:
            return name
        return cand
    return name


def _module_level(nodes):
    """Module-level statements, through ``if`` / ``try`` / ``with`` blocks and ``except`` handlers."""
    for n in nodes:
        if isinstance(n, (ast.If, ast.Try, ast.With)) or (hasattr(ast, "TryStar") and isinstance(n, ast.TryStar)):
            for block in ("body", "orelse", "finalbody"):
                yield from _module_level(getattr(n, block, []) or [])
            for h in getattr(n, "handlers", []) or []:
                yield from _module_level(h.body)
        else:
            yield n


def module_binds(tree: ast.Module, name: str) -> "bool | None":
    """Does the module ``tree`` bind ``name`` at module level: a ``def``, a class, an import (not ``*``), an
    assignment to it or a tuple holding it, or a function's ``global name``? None when a star import in the module
    makes that unknowable. The rule of ``ConcurrencyFacts._module_binds`` (index/concurrency.py), which
    reads the same bindings from its own symbol table; the submodule case is the caller's (``known``)."""
    names: set[str] = set()
    for n in _module_level(tree.body):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.Import):
            names |= {a.asname or a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            names |= {a.asname or a.name for a in n.names if a.name != "*"}
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                names |= {e.id for e in (t.elts if isinstance(t, ast.Tuple) else [t]) if isinstance(e, ast.Name)}
    if name in names:
        return True
    if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(tree)):
        return None
    if any(isinstance(n, ast.Global) and name in n.names for n in ast.walk(tree)):
        return True
    return False


def attribute_uses(tree: ast.Module, key: str) -> set[str]:
    """The attributes the file reads or writes on the bare name ``key`` (``threading.Thread`` -> ``Thread``)."""
    return {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name) and n.value.id == key}


def implicit_import_works(sibling: str, name: str, names, alias, known, tree_of, file_tree) -> bool:
    """Would Python 2's implicit relative import of ``sibling`` work?

    ``from name import a, b`` (``names``) needs the sibling to bind every imported name (or have it as a
    submodule), else Python 2 raises ImportError and the file is Python 3 code importing the absolute module
    (``from threading import Thread`` beside a sibling ``pkg/threading.py`` that has no ``Thread``).
    ``import name`` (``names`` None; ``alias`` its ``as`` name) needs every attribute the file uses on the bound
    name (``file_tree``) to be bound by the module that name holds. A star import in the sibling, or a sibling the
    index could not parse, is unknowable and keeps the implicit reading. ``tree_of(dotted)`` gives a module's
    tree or None; ``known``: every dotted module and package name."""
    def binds(module: str, attr: str) -> "bool | None":
        if f"{module}.{attr}" in known:
            return True
        tree = tree_of(module)
        return None if tree is None else module_binds(tree, attr)
    if names is not None:
        return not any(a != "*" and binds(sibling, a) is False for a in names)
    if file_tree is None:
        return True
    top = name.split(".")[0]
    key = alias or top
    held = sibling if alias else sibling[:len(sibling) - len(name)] + top
    return not any(binds(held, u) is False for u in attribute_uses(file_tree, key))

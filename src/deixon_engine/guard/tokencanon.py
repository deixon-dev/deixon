"""The guard's canonical form over token bodies, shared by Java and Go.

A body is its tokens (``TokenBody``: ``(kind, text)`` with kind in id, kw,
lit, op). Comments are dropped, whitespace does not count. ``canon_id``
renames identifiers ``v0``, ``v1``, ... in first-use order except keywords
and the kept state names; with ``shape``, literals become ``LIT``;
``true``/``false``/``nil``/``null`` keep their value since they steer
control flow. ``statement_multiset`` splits top-level statements;
``statement_signature_multiset`` reads (kind, reads, writes) per
statement; ``callees`` resolves ``name(`` against known functions.

The machine is language-neutral; tokenizers (``java_canonical.tokens``,
``go_canonical.tokens``) and the statement-split parameters (terminator
set, continuations, empty handling) are per language. Split from
``java_canonical`` verbatim: Java outputs are byte-identical.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class TokenBody:
    """One function or lambda body, as tokens: (kind, text), kind in id, kw, lit, op."""

    name: str
    tokens: tuple[tuple[str, str], ...]


def normalize(toks, shape: bool, keep: set | None, names: dict | None = None,
              strict: bool = False) -> list[str]:
    names = {} if names is None else names
    out = []
    for k, t in toks:
        if k == "id" and not strict and (keep is None or t not in keep):
            t = names.setdefault(t, f"v{len(names)}")
        elif k == "lit" and shape:
            t = "LIT"
        out.append(t)
    return out


def canon_id(body: TokenBody, shape: bool = True, keep_attrs: set | None = None) -> str:
    keep = keep_attrs if keep_attrs is not None else set()
    # ``shape=False`` is the strict identity: literals kept, and identifiers kept
    # verbatim (a token body has no local/attribute distinction to rename apart).
    return hashlib.sha256(" ".join(normalize(body.tokens, shape, keep, strict=not shape)).encode()).hexdigest()[:16]


def split_statements(toks, *, terminator: str = ";", continue_after=(), do_while: bool = False,
                     skip_empty: bool = False) -> list[list[tuple[str, str]]]:
    """The top-level statements of a body's tokens. A statement ends at
    ``terminator`` at depth 0, or at a brace group closing to 0 unless the
    next token continues it (``else``, ...). Java: ``;`` with its
    continuations and do-while; Go: synthesized ``;`` newlines with
    ``("else",)``, dropping empties (blank lines)."""
    out, cur, paren, brace = [], [], 0, 0
    for i, tok in enumerate(toks):
        t = tok[1] if tok[0] == "op" else None
        cur.append(tok)
        if t in ("(", "["):
            paren += 1
        elif t in (")", "]"):
            paren -= 1
        elif t == "{":
            brace += 1
        elif t == "}":
            brace -= 1
            if brace == 0 and paren == 0:
                nxt = toks[i + 1][1] if i + 1 < len(toks) else None
                is_do_while = do_while and nxt == "while" and cur[0][1] == "do"
                if nxt not in continue_after and not is_do_while:
                    if cur and (not skip_empty or any(x[0] != "op" or x[1] != terminator for x in cur)):
                        out.append(cur)
                    cur = []
        elif t == terminator and paren == 0 and brace == 0:
            if cur and (not skip_empty or any(x[0] != "op" or x[1] != terminator for x in cur)):
                out.append(cur)
            cur = []
    if cur and (not skip_empty or any(x[0] != "op" or x[1] != terminator for x in cur)):
        out.append(cur)
    return out


def statement_multiset(body: TokenBody, keep_attrs: set | None = None, *, shape: bool = True,
                       terminator: str = ";", continue_after=(), do_while: bool = False,
                       skip_empty: bool = False) -> Counter:
    keep = keep_attrs if keep_attrs is not None else set()
    return Counter(" ".join(normalize(s, shape, keep, strict=not shape))
                   for s in split_statements(body.tokens, terminator=terminator, continue_after=continue_after,
                                             do_while=do_while, skip_empty=skip_empty))


def statement_signature_multiset(body: TokenBody, keep_attrs: set | None = None, *,
                                 statement_kinds=frozenset(), assigns=frozenset(), terminator: str = ";",
                                 continue_after=(), do_while: bool = False, skip_empty: bool = False) -> Counter:
    out = Counter()
    stmts = split_statements(body.tokens, terminator=terminator, continue_after=continue_after, do_while=do_while,
                             skip_empty=skip_empty)
    for s in stmts:
        kind = s[0][1] if s[0][1] in statement_kinds else "expr"
        reads, writes = set(), set()
        for i, (k, t) in enumerate(s):
            if k != "id":
                continue
            field = (i > 0 and s[i - 1][1] == ".") or (keep_attrs is not None and t in keep_attrs)
            nxt = s[i + 1][1] if i + 1 < len(s) else None
            prev = s[i - 1][1] if i > 0 else None
            name = t if keep_attrs is None or t in keep_attrs else "*"
            if nxt in assigns or nxt in ("++", "--") or prev in ("++", "--"):
                writes.add(name)
            elif field and nxt != "(":
                reads.add(name)
        out[(kind, tuple(sorted(reads)), tuple(sorted(writes)))] += 1
    return out


def callees(body: TokenBody, known: set) -> set:
    by_tail: dict[str, list[str]] = {}
    for name in known:
        by_tail.setdefault(name.rsplit(".", 1)[-1].split("$", 1)[0], []).append(name)
    out = set()
    toks = body.tokens
    for i, (k, t) in enumerate(toks):
        if k == "id" and i + 1 < len(toks) and toks[i + 1][1] == "(" and len(by_tail.get(t, ())) == 1:
            out.add(by_tail[t][0])
    return out


def block(toks, start: int) -> list[tuple[str, str]]:
    """The tokens inside the braces opening at ``start``."""
    depth = 0
    for j in range(start, len(toks)):
        if toks[j][1] == "{":
            depth += 1
        elif toks[j][1] == "}":
            depth -= 1
            if depth == 0:
                return list(toks[start + 1:j])
    return list(toks[start + 1:])

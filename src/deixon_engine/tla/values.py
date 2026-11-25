"""Parse TLC's printed values into Python values, so code can be compared with the model.

    1, -2              -> int
    TRUE, FALSE        -> bool
    "a"                -> str
    <<1, 2>>           -> tuple
    {1, 2}             -> frozenset
    [a |-> 1, b |-> 2] -> dict (a record)
    (1 :> x @@ 2 :> y) -> dict (a function)
    a1                 -> str (a model value)

A function whose domain is 1..n prints as a sequence; both are compared as TLC printed
them, so an adapter reports a sequence as a tuple.
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r'\s*(<<|>>|\|->|:>|@@|"(?:[^"\\]|\\.)*"|-?\d+|[A-Za-z_][A-Za-z0-9_]*|[\[\]{}(),])')


class ValueError_(ValueError):
    pass


def _tokens(text: str) -> list[str]:
    out, i = [], 0
    while i < len(text):
        m = _TOKEN.match(text, i)
        if not m:
            if text[i:].strip() == "":
                break
            raise ValueError_(f"cannot read TLC value at {text[i:i + 20]!r}")
        out.append(m.group(1))
        i = m.end()
    return out


def parse_value(text: str):
    toks = _tokens(text)
    try:
        v, i = _value(toks, 0)
    except IndexError:
        raise ValueError_(f"TLC value ends early: {text!r}") from None
    if i != len(toks):
        raise ValueError_(f"trailing text after value: {' '.join(toks[i:])}")
    return v


def _seq(toks, i, close):
    items = []
    if toks[i] == close:
        return items, i + 1
    while True:
        v, i = _value(toks, i)
        items.append(v)
        if toks[i] == ",":
            i += 1
            continue
        if toks[i] == close:
            return items, i + 1
        raise ValueError_(f"expected ',' or {close!r}, got {toks[i]!r}")


def _value(toks, i):
    t = toks[i]
    if t == "<<":
        items, i = _seq(toks, i + 1, ">>")
        return tuple(items), i
    if t == "{":
        items, i = _seq(toks, i + 1, "}")
        return frozenset(items), i
    if t == "[":
        rec, i = {}, i + 1
        if toks[i] == "]":
            return rec, i + 1
        while True:
            key = toks[i]
            if toks[i + 1] != "|->":
                raise ValueError_(f"expected |-> after record field {key!r}")
            v, i = _value(toks, i + 2)
            rec[key] = v
            if toks[i] == ",":
                i += 1
                continue
            if toks[i] == "]":
                return rec, i + 1
            raise ValueError_(f"expected ',' or ']' in record, got {toks[i]!r}")
    if t == "(":
        fn, i = {}, i + 1
        while True:
            k, i = _value(toks, i)
            if toks[i] != ":>":
                raise ValueError_("expected :> in function")
            v, i = _value(toks, i + 1)
            fn[k] = v
            if toks[i] == "@@":
                i += 1
                continue
            if toks[i] == ")":
                return fn, i + 1
            raise ValueError_(f"expected @@ or ')' in function, got {toks[i]!r}")
    if t.startswith('"'):
        return t[1:-1].replace('\\"', '"').replace("\\\\", "\\"), i + 1
    if t in ("TRUE", "FALSE"):
        return t == "TRUE", i + 1
    if re.fullmatch(r"-?\d+", t):
        return int(t), i + 1
    return t, i + 1


def parse_state(text: str) -> dict:
    """A TLC state, ``/\\ x = 1\\n/\\ y = <<1>>``, as {variable: value}."""
    out = {}
    for part in re.split(r"(?:^|\n)\s*/\\\s*", text.strip()):
        if not part.strip():
            continue
        name, _, value = part.partition("=")
        out[name.strip()] = parse_value(value.strip())
    return out

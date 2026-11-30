"""Lean type s-expressions, shared: the extractor renders field types as
s-expressions (``CONST(Nat)``, ``APP(CONST(List) ...)``); the Alloy
skeleton (``skeleton/alloy.py``) and the structural track
(``index/structure.py``) read the same predicates, so the table lives here
(beside ``index.go_types``)."""

from __future__ import annotations

import re

_HEAD = re.compile(r"(?:APP\()*CONST\(([^)]+)\)")

MAPS = {"HashMap", "PersistentHashMap", "DHashMap", "RBMap"}
RELS = MAPS | {"List", "Array", "HashSet", "RBSet", "AssocList", "Subarray",
               "Vector", "PersistentArray"}
INTS = {"Nat", "Int", "UInt8", "UInt16", "UInt32", "UInt64", "USize", "Bool"}
SYNC = {"Task", "Ref", "Mutex", "Condvar"}


def head(t: str) -> str:
    """The head constant of a type s-expression (``List`` of ``List Nat``)."""
    m = _HEAD.match(t or "")
    return m.group(1).rsplit(".", 1)[-1] if m else ""


def mentions(t: str, name: str) -> bool:
    """The type mentions constant ``name`` (an exact ``CONST(name)`` node)."""
    return f"CONST({name})" in (t or "")


def is_self_link(t: str, cls: str) -> bool:
    """A field of the structure's own type, bare or ``Option``-wrapped (a
    nullable parent link). Deliberately narrow (beside Java's exact-type
    rule): a cache or children-list mentioning the type is not a link."""
    t = (t or "").strip()
    return t == f"CONST({cls})" or t == f"APP(CONST(Option) CONST({cls}))"


def is_map(t: str) -> bool:
    return head(t) in MAPS


def is_rel(t: str) -> bool:
    return head(t) in RELS


def is_int(t: str) -> bool:
    return head(t) in INTS


def is_sync(t: str) -> bool:
    return head(t) in SYNC

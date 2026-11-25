"""Go type spellings, shared: the extractor renders field types in Go syntax
(``map[K]V``, ``[]T``, ``[N]T``, ``sync.Mutex``, ``chan T``); the Alloy
skeleton (``skeleton/alloy.py``) and the structural track
(``index/structure.py``) read the same predicates, so the table lives here."""

from __future__ import annotations

import re

INTS = {"int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64", "uintptr",
        "byte", "rune", "Int64", "Uint64", "Int32", "Uint32"}
SYNC = {"Mutex", "RWMutex", "WaitGroup", "Once", "Cond"}
_ARRAY = re.compile(r"^\[\d+\]")


def simple(t: str) -> str:
    """The last type-name segment (``sync.Mutex`` -> ``Mutex``; ``[]byte`` -> ````)."""
    return t.rsplit(".", 1)[-1].split("[", 1)[0]


def is_map(t: str) -> bool:
    return t.startswith("map[") or simple(t) == "Map"


def is_slice(t: str) -> bool:
    return t.startswith("[]") or bool(_ARRAY.match(t))


def is_int(t: str) -> bool:
    return simple(t) in INTS


def is_sync(t: str) -> bool:
    return simple(t) in SYNC


def is_chan(t: str) -> bool:
    return t.startswith("chan ") or t.startswith("<-chan") or t.startswith("chan<-")

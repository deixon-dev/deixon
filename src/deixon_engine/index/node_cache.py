"""A Node tree's raw facts and the inputs built from them.

A thin wrapper over the shared ``index.rawcache`` core, passing Node's constants — entry names,
JS/TS sources (the extractor's ``EXCLUDE_DIRS`` pruned), ``dx-node-*`` key domains, ``DX_NODE_CACHE`` —
beside ``index.java_cache`` and ``index.go_cache``. ``heavy_slot`` is the machine-wide shared slot.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import rawcache
from .node import NODE_SOURCE_SUFFIXES
from .node_extract import EXCLUDE_DIRS, PINS
from .rawcache import Spec, _ENGINE, heavy_slot, heavy_slots

_SPEC = Spec("node-raw.json.gz", "node-inputs.json.gz", "node.lock", tuple(NODE_SOURCE_SUFFIXES),
             "dx-node-raw 1", "dx-node-inputs 1", "DX_NODE_CACHE", "extractor", "python",
             prune=tuple(sorted(EXCLUDE_DIRS)))  # the key covers what extraction reads (test/ + examples/
                                                 # decoys move neither); file-level exclusions (*.test.js, *.d.ts)
                                                 # stay keyed but unread (harmless superset)

RAW, INPUTS = _SPEC.raw_name, _SPEC.inputs_name

__all__ = ["RAW", "INPUTS", "enabled", "raw_key", "inputs_key", "read", "write", "locked", "heavy_slot",
           "heavy_slots", "cached_raw", "cached_inputs", "grammars"]


def enabled() -> bool:
    return rawcache.enabled(_SPEC)


def _dir(root: Path) -> Path:
    return rawcache._dir(root)


def grammars() -> str:
    """The pinned grammar versions, as hashed into the raw key."""
    return ",".join(f"{k}=={v}" for k, v in sorted(PINS.items()))


def _tool() -> Path:
    return Path(__file__).with_name("node_extract.py")


def raw_key(root: Path) -> str:
    return rawcache.raw_key(_SPEC, root, _tool(), sys.executable, grammars())


def inputs_key(rkey: str, root: Path) -> str:
    return rawcache.inputs_key(_SPEC, rkey, root, _ENGINE)


def read(root: Path, name: str, key: str):
    return rawcache.read(_SPEC, root, name, key)


def write(root: Path, name: str, key: str, value_json: str) -> None:
    rawcache.write(_SPEC, root, name, key, value_json)


def locked(root: Path):
    return rawcache.locked(_SPEC, root)


def cached_raw(root: Path, timeout: int = 600) -> dict:
    from .node_extract import extract_tree
    return rawcache.cached_raw_fn(_SPEC, root, tool=_tool(), runtime=sys.executable,
                                  produce=lambda: extract_tree(root), timeout=timeout, extra=grammars())


def cached_inputs(root: Path, **kw):
    kw.setdefault("engine", _ENGINE)
    return rawcache.cached_inputs(_SPEC, root, **kw)

"""A Lean tree's raw facts and the inputs built from them.

A thin wrapper over the shared ``index.rawcache`` core, passing Lean's constants — entry names,
``*.lean`` sources, ``dx-lean-*`` key domains, ``DX_LEAN_CACHE`` — beside ``index.go_cache``.
``heavy_slot`` is the machine-wide shared slot.
"""
from __future__ import annotations

from pathlib import Path

from . import rawcache
from .rawcache import Spec, _ENGINE, heavy_slot, heavy_slots

_SPEC = Spec("lean-raw.json.gz", "lean-inputs.json.gz", "lean.lock", ".lean", "dx-lean-raw 2",
             "dx-lean-inputs 2", "DX_LEAN_CACHE", "reader", "python")

RAW, INPUTS = _SPEC.raw_name, _SPEC.inputs_name

__all__ = ["RAW", "INPUTS", "enabled", "raw_key", "inputs_key", "read", "write", "locked", "heavy_slot",
           "heavy_slots", "cached_raw", "cached_raw_fn", "cached_inputs"]


def enabled() -> bool:
    return rawcache.enabled(_SPEC)


def _dir(root: Path) -> Path:
    return rawcache._dir(root)


def raw_key(root: Path, helper: Path, lean: str, extra: str = "") -> str:
    return rawcache.raw_key(_SPEC, root, helper, lean, extra)


def inputs_key(rkey: str, root: Path) -> str:
    return rawcache.inputs_key(_SPEC, rkey, root, _ENGINE)


def read(root: Path, name: str, key: str):
    return rawcache.read(_SPEC, root, name, key)


def write(root: Path, name: str, key: str, value_json: str) -> None:
    rawcache.write(_SPEC, root, name, key, value_json)


def locked(root: Path):
    return rawcache.locked(_SPEC, root)


def cached_raw(root: Path, **kw):
    return rawcache.cached_raw(_SPEC, root, **kw)


def cached_raw_fn(root: Path, **kw):
    return rawcache.cached_raw_fn(_SPEC, root, **kw)


def cached_inputs(root: Path, **kw):
    kw.setdefault("engine", _ENGINE)
    return rawcache.cached_inputs(_SPEC, root, **kw)

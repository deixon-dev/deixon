"""A Java tree's raw facts and the inputs built from them, kept
in the tree's state folder so the extractor and ``inputs_from_raw`` run once per tree, not once per engine call (a
headless caller is a new process per call; on a large tree a build takes minutes).

A thin wrapper over the shared ``index.rawcache`` core, passing Java's exact constants — entry names,
key domains, ``*.java`` sources, ``DX_JAVA_CACHE`` — so every byte is as before. ``heavy_slot`` is the
machine-wide shared slot.
"""
from __future__ import annotations

from pathlib import Path

from . import rawcache
from .rawcache import Spec, _ENGINE, heavy_slot, heavy_slots

_SPEC = Spec("java-raw.json.gz", "java-inputs.json.gz", "java.lock", ".java", "dx-java-raw 1",
             "dx-java-inputs 1", "DX_JAVA_CACHE", "jar", "java")

RAW, INPUTS = _SPEC.raw_name, _SPEC.inputs_name

__all__ = ["RAW", "INPUTS", "enabled", "raw_key", "inputs_key", "read", "write", "locked", "heavy_slot",
           "heavy_slots", "cached_raw", "cached_inputs"]


def enabled() -> bool:
    return rawcache.enabled(_SPEC)


def _dir(root: Path) -> Path:
    return rawcache._dir(root)


def raw_key(root: Path, jar: Path, java: str) -> str:
    return rawcache.raw_key(_SPEC, root, jar, java)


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


def cached_inputs(root: Path, **kw):
    kw.setdefault("engine", _ENGINE)
    return rawcache.cached_inputs(_SPEC, root, **kw)

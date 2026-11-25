"""Durable spec store: content-fingerprinted snapshots of slice proposals.

A snapshot freezes one ``propose_slices`` output so later runs (a merge gate, a
symptoms hunt, a re-run delta review) can resolve a change against it instead of
re-proposing. Identity is a content fingerprint over the tree's ``*.py`` files,
so the same code always yields the same fingerprint with or without git.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

FORMAT = 1


def tree_fingerprint(root: str | Path) -> str:
    """sha256 over sorted (relpath, bytes) of the tree's ``*.py`` files (a Java tree's ``*.java``; Go's
    ``*.go``; a Node tree's JS/TS sources).

    Hidden directories (``.git``, ``.deixon``, ...) are
    skipped: the fingerprint covers the code under study, not tool state.
    A Node tree's extensions plus ``node_modules/`` skipped the same way.
    """
    root = Path(root)
    h = hashlib.sha256()
    from ..index.go import is_go_tree
    from ..index.java import is_java_tree
    from ..index.node import NODE_SOURCE_SUFFIXES, is_node_tree
    if is_java_tree(root):
        globs, skip = ("*.java",), ()
    elif is_go_tree(root):
        globs, skip = ("*.go",), ()
    elif is_node_tree(root):
        globs = tuple("*" + s for s in NODE_SOURCE_SUFFIXES)
        skip = ("node_modules",)
    else:
        globs, skip = ("*.py",), ()
    files = sorted(p for g in globs for p in root.rglob(g) if p.is_file())
    for p in files:
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") or part in skip for part in rel.split("/")):
            continue
        h.update(rel.encode("utf-8") + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def engine_version() -> str:
    try:
        return metadata.version("deixon-engine")
    except metadata.PackageNotFoundError:
        return "dev"


class SpecStore:
    """File store of snapshot records: ``<fingerprint>.json`` under a directory."""

    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    def save_snapshot(self, root: str | Path, proposals, meta: dict | None = None) -> dict:
        """Freeze ``proposals`` (a ``Proposals`` or its ``to_dict()``) for the tree at ``root``.

        Returns the stored record, which always carries its ``fingerprint``.
        """
        fp = tree_fingerprint(root)
        snapshot = proposals.to_dict() if hasattr(proposals, "to_dict") else proposals
        record = {"format": FORMAT, "fingerprint": fp, "engine_version": engine_version(),
                  "created_utc": datetime.now(timezone.utc).isoformat(), "meta": meta or {},
                  "snapshot": snapshot}
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{fp}.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
        return record

    def load(self, fingerprint: str) -> dict:
        path = self.dir / f"{fingerprint}.json"
        if not path.is_file():
            raise FileNotFoundError(f"no snapshot {fingerprint} in {self.dir}")
        return json.loads(path.read_text())

    def has(self, fingerprint: str) -> bool:
        return (self.dir / f"{fingerprint}.json").is_file()

    def list_fingerprints(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        return sorted(p.name[:-len(".json")] for p in self.dir.glob("*.json"))

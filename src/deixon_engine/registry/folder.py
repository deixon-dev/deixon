"""The folder-backed registry: shared contracts outside any repository.

Layout::

    <registry>/
      REGISTRY.json                  format version, created-at, engine version
      interfaces/<bundle>/<version>/ <Module>.tla + interface.json (immutable once written)
      interfaces/<bundle>/LATEST     the current version's digest (mutable: promotion moves it)
      golden/<store-name>/<n>.json   one file per approval, n increasing; never rewritten
      golden/<store-name>/LATEST
      pins.jsonl                     append-only
      approvals.jsonl                append-only
      decisions/<store-name>/<n>/    copies of the decision state behind approval n

Rules (mechanism here, policy in the callers): a written version is never modified
(publishing the same bytes again is a no-op); append-only files grow by one locked
line-append; every whole-file write goes through write-to-temp + ``os.replace``; all
mutating operations contend on one lockfile (``.lock``) that is never replaced, so two
writers cannot interleave even across processes on one machine. A registry never holds
``cache`` or ``secret`` classes (``check_storable``); the interface and golden writers
call it with the entry's manifest class.

Supported setups: local filesystems with working advisory locks (APFS, ext4,
tmpfs). Opening a registry probes the lock; a filesystem that refuses it (some
NFS/SMB mounts) is refused rather than corrupted. A mount that silently grants
non-excluding locks cannot be detected: do not share a registry over one.
Never hold ``locked()`` across a call into a ``put_*``/``append_*`` method: flock
locks from separate opens conflict even in one process, so that self-deadlocks.
Compound sequences use one locked primitive each (``advance_latest``) or retry on
``VersionImmutable``.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..errors import (
    RegistryFormatRefused,
    RegistryKindRefused,
    RegistryLockRefused,
    VersionImmutable,
)

REGISTRY_FORMAT_VERSION = 1
REGISTRY_FILE = "REGISTRY.json"
LOCK_FILE = ".lock"


def _engine_version() -> str:
    try:
        from .. import __version__
        return str(__version__)
    except Exception:
        return "unknown"


def check_storable(class_: str) -> None:
    """Refuse the state classes a registry must never hold."""
    if class_ in ("cache", "secret"):
        raise RegistryKindRefused(class_)


def canonical_jsonl(record: dict) -> bytes:
    """A jsonl record's canonical bytes: the exact serialization ``append_jsonl`` writes,
    so signatures over it verify."""
    return (json.dumps(record, sort_keys=True) + "\n").encode("utf-8")


def pins_for_client(reg: Registry, client: str) -> dict[str, str]:
    """provider -> latest pinned version for ``client`` (later pins win)."""
    out: dict[str, str] = {}
    for rec in reg.read_jsonl(("pins.jsonl",)):
        if rec.get("client") == client and rec.get("provider") and rec.get("version"):
            out[rec["provider"]] = rec["version"]
    return out


@contextmanager
def locked_file(path: str | Path):
    """Hold an exclusive advisory lock on ``path`` (created, never replaced)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def probe_lock(root: str | Path) -> None:
    """Refuse ``RegistryLockRefused`` when advisory locks do not work under ``root``.

    A lock someone holds proves locking works (non-blocking probe, contention is fine);
    only a hard failure refuses."""
    try:
        with open(Path(root) / LOCK_FILE, "a+b") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                if e.errno in (errno.EACCES, errno.EAGAIN):
                    return  # held by a live writer: locks work
                raise
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError as e:
        raise RegistryLockRefused(f"advisory locks do not work under {root} ({e}): refusing "
                                  "to open a registry there rather than corrupt it")


class Registry:
    """An open registry folder. Use ``create_registry``/``open_registry``."""

    def __init__(self, root: str | Path):
        self._root = Path(root)
        self._lock_path = self._root / LOCK_FILE

    @property
    def root(self) -> Path:
        return self._root

    def _resolve(self, rel: tuple[str, ...] | list[str]) -> Path:
        parts = tuple(rel)
        if not parts or any(not s or s == ".." or "/" in s or "\\" in s for s in parts):
            raise ValueError(f"bad registry relative path {list(rel)!r}")
        return self._root.joinpath(*parts)

    @contextmanager
    def locked(self):
        """Hold this registry's lock. Never nest a ``put_*``/``append_*`` call inside."""
        with locked_file(self._lock_path):
            yield

    def exists(self, rel: tuple[str, ...] | list[str]) -> bool:
        return self._resolve(rel).exists()

    def read_bytes(self, rel: tuple[str, ...] | list[str]) -> bytes:
        return self._resolve(rel).read_bytes()

    def read_json(self, rel: tuple[str, ...] | list[str]):
        return json.loads(self.read_bytes(rel).decode("utf-8"))

    def read_jsonl(self, rel: tuple[str, ...] | list[str]) -> list:
        p = self._resolve(rel)
        if not p.is_file():
            return []
        return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]

    def put_immutable(self, rel: tuple[str, ...] | list[str], data: bytes) -> bool:
        """Write ``data`` once: True when written, False when the same bytes are already
        there, ``VersionImmutable`` when different bytes are."""
        rel = tuple(rel)
        with self.locked():
            p = self._resolve(rel)
            if p.exists():
                if p.read_bytes() == data:
                    return False
                raise VersionImmutable(rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = tempfile.NamedTemporaryFile(dir=str(p.parent), delete=False, prefix=".tmp-")
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                os.replace(tmp.name, p)
            except BaseException:
                try:
                    os.unlink(tmp.name)
                except OSError:
                    pass
                raise
            return True

    def put_mutable(self, rel: tuple[str, ...] | list[str], data: bytes) -> None:
        """Write ``data``, replacing whatever is there (LATEST pointers only)."""
        rel = tuple(rel)
        with self.locked():
            p = self._resolve(rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = tempfile.NamedTemporaryFile(dir=str(p.parent), delete=False, prefix=".tmp-")
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                os.replace(tmp.name, p)
            except BaseException:
                try:
                    os.unlink(tmp.name)
                except OSError:
                    pass
                raise

    def append_jsonl(self, rel: tuple[str, ...] | list[str], record: dict) -> None:
        """Append one JSON line under the registry lock (a single write call)."""
        line = canonical_jsonl(record)
        with self.locked():
            p = self._resolve(tuple(rel))
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "ab") as f:
                f.write(line)

    def advance_latest(self, rel: tuple[str, ...] | list[str], n: int) -> int:
        """Move a LATEST pointer to ``n`` when higher (one locked read-max-write)."""
        with self.locked():
            p = self._resolve(tuple(rel))
            try:
                current = int(p.read_text().strip())
            except (OSError, ValueError):
                current = 0
            if n > current:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(str(n) + "\n")
                return n
            return current

    def next_sequence(self, rel: tuple[str, ...] | list[str]) -> int:
        """One past the highest ``<n>.json`` under ``rel`` (1 when none).

        Unlocked by design: callers retry on ``VersionImmutable`` when two writers agree.
        """
        d = self._resolve(tuple(rel))
        if not d.is_dir():
            return 1
        best = 0
        for p in d.iterdir():
            if p.suffix == ".json" and p.stem.isdigit():
                best = max(best, int(p.stem))
        return best + 1


def create_registry(path: str | Path) -> Registry:
    """Create the registry at ``path`` (idempotent: an existing registry is validated and opened)."""
    root = Path(path)
    root.mkdir(parents=True, exist_ok=True)
    probe_lock(root)
    if (root / REGISTRY_FILE).exists():
        return open_registry(root)
    reg = Registry(root)
    meta = {"format": REGISTRY_FORMAT_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "engine": f"deixon-engine/{_engine_version()}"}
    try:
        reg.put_immutable((REGISTRY_FILE,), (json.dumps(meta, sort_keys=True) + "\n").encode("utf-8"))
    except VersionImmutable:
        return open_registry(root)  # lost the create race; validate and open
    return reg


def open_registry(path: str | Path) -> Registry:
    """Open the registry at ``path``. Refuses a missing, malformed or newer format."""
    root = Path(path)
    meta_path = root / REGISTRY_FILE
    if not meta_path.is_file():
        raise RegistryFormatRefused(f"no registry at {root}: {REGISTRY_FILE} missing")
    try:
        meta = json.loads(meta_path.read_text())
    except ValueError:
        raise RegistryFormatRefused(f"registry at {root}: {REGISTRY_FILE} is not JSON")
    fmt = meta.get("format") if isinstance(meta, dict) else None
    if fmt != REGISTRY_FORMAT_VERSION:
        if isinstance(fmt, int) and fmt > REGISTRY_FORMAT_VERSION:
            raise RegistryFormatRefused(
                f"registry at {root} has format {fmt}, newer than this engine's "
                f"{REGISTRY_FORMAT_VERSION}: upgrade deixon to open it")
        raise RegistryFormatRefused(
            f"registry at {root} has format {fmt!r}, not this engine's "
            f"{REGISTRY_FORMAT_VERSION}")
    probe_lock(root)
    return Registry(root)

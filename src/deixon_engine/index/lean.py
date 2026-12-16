"""Lean code read as text (option D step 1), or from a person-exported facts file (step 2).

``extract``/``lean_inputs`` read ``.lean`` sources through
``index.lean_text`` (pure file reads) and grade the result weak:
proposals only, never confirmation or absence claims (the grade is
mechanized downstream). Nothing here starts ``lean``, ``lake`` or
``elan``; there is no build step and no olean handling.
``_ensure_build`` stays for tests only, which build fixtures knowingly;
a test fails if any product code calls it.

**Option D step 2, the one ingestion choke.** When ``DX_LEAN_EXTRACT``
names a file, ``extract`` loads it and returns it as the raw document iff
it parses, ``dxfacts_raw`` is in ``READ_VERSIONS``, its ``files`` (rel
paths, mapped rel -> dotted) equal ``_modules(root)`` exactly, and every
``source_hashes[rel]`` equals ``lean_hash.source_hash_int`` recomputed over
the tree's current bytes. Anything else raises ``LeanError`` naming the
mismatch: there is never a silent downgrade to text. The file is untrusted
input, not a command: it is read as data and nothing in it is executed, so
the variable stays a file path and never a program. The person runs the
export themselves with their own toolchain; deixon never runs, offers or
scripts it (the static-only ruling, ``2026-12-06-lean-static-only``).

Set or unset, the facts source is part of every cache key (an export's
bytes when set, an explicit absent marker when unset) and the export is
re-verified on *every* call, before either cache is consulted: a text read
that warmed the cache cannot answer once an export is named, and a warm
inputs entry cannot answer from facts the tree has outgrown.

A tree is Lean when it carries a Lake package or toolchain file; bare
``.lean`` files read the same way. The module walk skips dot-folders,
``.lake``, and the manifest's packages dir, so dependencies and build
outputs are never read as project code; the exporter walks identically
(it reads the same manifest), so the two module sets agree by construction.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..facts.contract import Inputs
from ..facts.raw import READ_VERSIONS, inputs_from_raw
from . import lean_cache, lean_text
from .lean_hash import source_hash_int
from .lean_text import _mod_of_rel

TIMEOUT = 1800
_BUILD_TIMEOUT = 600

#: the facts source when no export is named: an explicit key element, never an
#: absence, so the two paths cannot share a cache entry by accident.
TEXT_SOURCE = "text-source"


class LeanError(RuntimeError):
    pass


def is_lean_tree(root: str | Path) -> bool:
    """A tree is Lean when it carries a Lake package or toolchain file."""
    root = Path(root)
    return any((root / n).exists() for n in ("lakefile.lean", "lakefile.toml", "lean-toolchain"))


def _fixture_lock_path(root: Path) -> Path:
    """The cross-process lock file for one fixture root (parallel-safe tests)."""
    import hashlib
    import tempfile
    key = hashlib.sha1(str(Path(root).resolve()).encode()).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"deixon-lean-{key}.lock"


def _ensure_build(root: Path) -> None:
    """``lake build`` in ``root`` (incremental), tests only: fixtures are the tests' own code, built knowingly.

    Nothing in the product path calls this (a test fails if it ever does): building runs the
    package's own code, and product reads never build. Serialized per fixture root: xdist
    workers build and export the same fixtures concurrently, and concurrent ``lake build``
    in one dir fails transiently."""
    from ..registry.folder import locked_file
    lake = shutil.which("lake")
    if lake is None:
        raise LeanError("`lake` is not on PATH (the test fixture cannot be built)")
    with locked_file(_fixture_lock_path(root)):
        try:
            r = subprocess.run([lake, "build"], cwd=root, capture_output=True, text=True,
                               timeout=_BUILD_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise LeanError(f"`lake build` in {root} timed out after {_BUILD_TIMEOUT} s")
    if r.returncode != 0:
        raise LeanError(f"`lake build` in {root} failed: {(r.stderr or r.stdout or '')[-2000:]}")


def _packages_dir(root: Path) -> str:
    """The Lake packages dir, relative: from the manifest, else the default. Never absolute."""
    try:
        pkg = json.loads((root / "lake-manifest.json").read_text(errors="replace")).get("packagesDir", "")
    except (OSError, ValueError):
        pkg = ""
    pkg = (pkg or ".lake/packages").replace("\\", "/").rstrip("/") or ".lake/packages"
    return ".lake/packages" if pkg.startswith("/") or pkg.startswith("../") else pkg


def lean_module_files(root: str | Path) -> list[tuple[str, str]]:
    """Every ``.lean`` module under ``root`` as ``(relative path, dotted module)``, sorted by module.

    Dot-folders, ``.lake`` and the manifest's packages dir are pruned, so dependencies and build
    outputs are never read; the lakefile is excluded too (it imports Lake). Dot-*file* names are
    read (only directory segments prune), exactly as the exporter reads them."""
    root = Path(root)
    pkg = _packages_dir(root)
    out: list[tuple[str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root).as_posix()
        if rel != "." and (rel == pkg or rel.startswith(pkg + "/") or rel.split("/")[0] == ".lake"):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for f in sorted(filenames):
            if not f.endswith(".lean") or f == "lakefile.lean":
                continue
            rel_path = Path(dirpath, f).relative_to(root).as_posix()
            out.append((rel_path, rel_path[:-len(".lean")].replace("/", ".")))
    return sorted(out, key=lambda row: row[1])


def _modules(root: Path) -> list[str]:
    """Every ``.lean`` module under ``root`` (dotted), sorted; the walk is ``lean_module_files``."""
    return [mod for _rel, mod in lean_module_files(root)]


def lean_modules(root: str | Path) -> list[str]:
    """Public module walk: dotted Lean module names under ``root``, sorted."""
    return _modules(Path(root))


def _manifest_extra(root: Path) -> str:
    """Names+bytes of the package manifest files: the module walk reads the manifest (packages
    dir), so a manifest change without a source change still re-extracts."""
    import hashlib
    h = hashlib.sha256()
    for n in ("lakefile.lean", "lakefile.toml", "lake-manifest.json", "lean-toolchain"):
        try:
            data = (root / n).read_bytes()
        except OSError:
            data = b"\0missing"
        h.update(n.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def _export_path() -> Path | None:
    """``DX_LEAN_EXTRACT`` as a file path, or None when unset. A path, never a command."""
    raw = (os.environ.get("DX_LEAN_EXTRACT") or "").strip()
    return Path(raw) if raw else None


def _read_export(path: Path) -> tuple[bytes, dict]:
    """``path``'s bytes and its parsed JSON object; ``LeanError`` when it is unreadable or not JSON."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise LeanError(f"DX_LEAN_EXTRACT names {path}, which cannot be read ({exc}): the export is the "
                        f"only route to elaborated facts, so nothing is read in its place")
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise LeanError(f"DX_LEAN_EXTRACT names {path}, which is not a JSON facts document ({exc}): a "
                        f"facts file is data, never a program, and it is not run")
    if not isinstance(doc, dict):
        raise LeanError(f"DX_LEAN_EXTRACT names {path}, which holds a {type(doc).__name__} and not a "
                        f"dxfacts document")
    return data, doc


def _modules_line(mods: list[str]) -> str:
    return f"{len(mods)} module(s)"


def _check_export(root: Path, mods: list[str], path: Path, doc: dict) -> dict:
    """Verify an export against ``root`` and return it, or raise ``LeanError`` naming the mismatch.

    The checks are condition 1 of the step-2 review, in order: keys == files == the tree's
    module set, no gaps and no extras (a path escape is an extra), and every hash equal to the
    tree's current bytes."""
    version = doc.get("dxfacts_raw")
    if version not in READ_VERSIONS:
        raise LeanError(f"the export at {path} is not a document this engine reads: dxfacts_raw "
                        f"{version!r}, reading {READ_VERSIONS}")
    files = doc.get("files")
    if not isinstance(files, list) or not all(isinstance(f, dict) and isinstance(f.get("path"), str)
                                              for f in files):
        raise LeanError(f"the export at {path} carries no usable files rows (path per source): the "
                        f"module set cannot be checked, so the export cannot be trusted")
    rels = [f["path"] for f in files]
    for rel in rels:
        parts = rel.split("/")
        if rel.startswith("/") or "" in parts or "." in parts or ".." in parts:
            raise LeanError(f"the export at {path} names a source outside the tree: {rel!r} "
                            f"(absolute, empty, or escaping path segments refuse)")
    if len(set(rels)) != len(rels):
        dupes = sorted({r for r in rels if rels.count(r) > 1})[:5]
        raise LeanError(f"the export at {path} lists a source twice: {dupes}")
    hashes = doc.get("source_hashes")
    if not isinstance(hashes, dict) or not hashes:
        raise LeanError(f"the export at {path} carries no source_hashes: without per-source hashes a "
                        f"stale export would be read as fresh, so a hashless export refuses")
    listed, keyed = set(rels), set(hashes)
    if keyed - listed:
        raise LeanError(f"the export at {path} has source_hashes keys with no files row: "
                        f"{sorted(keyed - listed)[:5]}")
    if listed - keyed:
        raise LeanError(f"the export at {path} has files rows with no source_hash (a gap in the "
                        f"hashes): {sorted(listed - keyed)[:5]}")
    dotted = sorted(_mod_of_rel(r) for r in rels)
    have = set(mods)
    if extra := sorted(set(dotted) - have):
        raise LeanError(f"the export at {path} lists modules this tree does not have: {extra[:5]} "
                        f"(the tree reads {_modules_line(mods)})")
    if missing := sorted(have - set(dotted)):
        raise LeanError(f"the export at {path} is missing modules this tree has: {missing[:5]} "
                        f"(the tree reads {_modules_line(mods)})")
    for rel in sorted(rels):
        try:
            data = (root / rel).read_bytes()
        except OSError as exc:
            raise LeanError(f"a source the export names cannot be read: {rel} ({exc})")
        want = "%016x" % source_hash_int(data)
        got = hashes[rel]
        if got != want:
            raise LeanError(f"the export at {path} is stale on {rel}: it records {got!r} and the tree "
                            f"reads {want!r} — export again from the tree under audit")
    return doc


def _facts_source(root: Path, mods: list[str]) -> tuple[dict | None, str]:
    """``(export document or None, cache-key element)`` for ``root``.

    The export is read and verified on every call (no cache short-circuit): a warm raw or inputs
    entry must never answer for a tree the export no longer matches."""
    path = _export_path()
    if path is None:
        return None, TEXT_SOURCE
    data, doc = _read_export(path)
    return _check_export(root, mods, path, doc), "export:" + hashlib.sha256(data).hexdigest()


def extract(root: str | Path) -> dict:
    """The raw facts of ``root``: the person's export when ``DX_LEAN_EXTRACT`` names one (verified
    against the tree on every call), else the text reader (grade ``lean-text``). Cached under a
    key that names the facts source, the sources, the reader and the manifest. Pure file reads;
    failures are not cached."""
    root = Path(root).resolve()
    tool = Path(lean_text.__file__)
    mods = _modules(root)
    if not mods:
        raise LeanError(f"no Lean modules under {root}")
    export, source = _facts_source(root, mods)
    extra = _manifest_extra(root) + "\0" + source

    def produce() -> dict:
        if export is not None:
            return export
        sources = {}
        for mod in mods:
            rel = mod.replace(".", "/") + ".lean"
            try:
                sources[rel] = (root / rel).read_text(errors="replace")
            except OSError as exc:
                raise LeanError(f"module {mod}'s source {rel} is unreadable: {exc}")
        return lean_text.emit_tree(sources)

    return lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable, produce=produce,
                                    timeout=TIMEOUT, extra=extra)


def lean_inputs(root: str | Path) -> Inputs:
    """The inputs of ``root``: from the tree's cache while its raw key, its place and the engine are
    unchanged, else built from ``extract``'s facts and kept.

    The facts source is verified before the cache is consulted, so a warm inputs entry built from
    text can never answer once an export is named (and the reverse)."""
    root = Path(root).resolve()
    tool = Path(lean_text.__file__)
    mods = _modules(root)
    if not mods:
        raise LeanError(f"no Lean modules under {root}")
    _, source = _facts_source(root, mods)
    rkey = lean_cache.raw_key(root, tool, sys.executable, _manifest_extra(root) + "\0" + source)
    return lean_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root),
                                    build=inputs_from_raw)

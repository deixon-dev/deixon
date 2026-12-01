"""Lean code read as text (option D step 1): weak facts, no toolchain.

``extract``/``lean_inputs`` read ``.lean`` sources through
``index.lean_text`` (pure file reads) and grade the result weak:
proposals only, never confirmation or absence claims (the grade is
mechanized downstream). Nothing here starts ``lean``, ``lake`` or
``elan``; there is no build step, no olean handling, and no
``DX_LEAN_EXTRACT`` override (the variable is unread, hence inert).
``_ensure_build`` stays for tests only, which build fixtures knowingly;
a test fails if any product code calls it.

A tree is Lean when it carries a Lake package or toolchain file; bare
``.lean`` files read the same way. The module walk skips dot-folders,
``.lake``, and the manifest's packages dir, so dependencies and build
outputs are never read as project code.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ..facts.contract import Inputs
from ..facts.raw import inputs_from_raw
from . import lean_cache, lean_text

TIMEOUT = 1800
_BUILD_TIMEOUT = 600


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


def _modules(root: Path) -> list[str]:
    """Every ``.lean`` module under ``root`` (dotted): dot-folders, ``.lake`` and the manifest's
    packages dir pruned, so dependencies and build outputs are never read; minus the lakefile
    (it imports Lake)."""
    pkg = _packages_dir(root)
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root).as_posix()
        if rel != "." and (rel == pkg or rel.startswith(pkg + "/") or rel.split("/")[0] == ".lake"):
            dirnames[:] = []
            continue
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for f in sorted(filenames):
            if not f.endswith(".lean") or f == "lakefile.lean":
                continue
            out.append(Path(dirpath, f).relative_to(root).as_posix()[:-len(".lean")].replace("/", "."))
    return sorted(out)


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


def extract(root: str | Path) -> dict:
    """The raw facts of ``root`` read as text (grade ``lean-text``): from the tree's cache while
    its sources, the reader and the toolchain-free runtime are unchanged, else read fresh
    (``index.lean_cache``). Pure file reads; failures are not cached."""
    root = Path(root).resolve()
    tool = Path(lean_text.__file__)
    mods = _modules(root)
    if not mods:
        raise LeanError(f"no Lean modules under {root}")

    def produce() -> dict:
        sources = {}
        for mod in mods:
            rel = mod.replace(".", "/") + ".lean"
            try:
                sources[rel] = (root / rel).read_text(errors="replace")
            except OSError as exc:
                raise LeanError(f"module {mod}'s source {rel} is unreadable: {exc}")
        return lean_text.emit_tree(sources)

    return lean_cache.cached_raw_fn(root, tool=tool, runtime=sys.executable, produce=produce,
                                    timeout=TIMEOUT, extra=_manifest_extra(root))


def lean_inputs(root: str | Path) -> Inputs:
    """The inputs of ``root`` read as text: from the tree's cache while its raw facts, its place
    and the engine are unchanged, else built from the text facts and kept."""
    root = Path(root).resolve()
    tool = Path(lean_text.__file__)
    rkey = lean_cache.raw_key(root, tool, sys.executable, _manifest_extra(root))
    return lean_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root),
                                    build=inputs_from_raw)

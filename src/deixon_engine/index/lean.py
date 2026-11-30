"""Lean code: build the tree and run the extractor over its oleans.

The extractor is a dependency-free metaprogram (``tools/lean-extract/Main.lean``,
run with ``lean --run``: no build step, elaborated on each cold run). It imports
the tree's modules through ``importModules``, so the tree must build first;
``extract`` runs ``lake build`` (incremental, and the normal Lake side effect:
build artifacts under the tree's ``.lake/``, unlike the Go helper which never
writes into the tree under study). ``LEAN_PATH`` covers the tree's olean
output plus the toolchain library, and ``--target-lib`` scopes emitted
declarations to the tree's own modules (dependencies analyzed, never emitted).
``DX_LEAN_EXTRACT`` points at another extractor: a ``.lean`` script (run the
same way) or a compiled binary.

The toolchain is required for Lean trees only (soft probe, never global):
without ``lean``/``lake`` a Lean tree refuses with ``LeanError``, while other
trees are unaffected. A tree is Lean when it carries a Lake package or
toolchain file; bare ``.lean`` files without a package are not readable in v0
(no oleans to import).
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .. import prereqs
from ..facts.contract import Inputs
from ..facts.raw import inputs_from_raw
from . import lean_cache

# package-relative, so installed wheels resolve it (a repo-root path silently
# broke every installed user while source checkouts kept working)
SRC = Path(__file__).resolve().parent.parent / "tools" / "lean-extract" / "Main.lean"
TIMEOUT = 1800
_BUILD_TIMEOUT = 600


class LeanError(RuntimeError):
    pass


def is_lean_tree(root: str | Path) -> bool:
    """A tree is Lean when it carries a Lake package or toolchain file."""
    root = Path(root)
    return any((root / n).exists() for n in ("lakefile.lean", "lakefile.toml", "lean-toolchain"))


def _missing(src: Path) -> str:
    return f"the Lean extractor source is missing: {src} (the wheel ships tools/lean-extract/)"


def helper(override: str | Path | None = None) -> Path:
    """The extractor: ``DX_LEAN_EXTRACT`` (or ``override``) when set, else the shipped source."""
    if override is not None:
        return Path(override)
    env = os.environ.get("DX_LEAN_EXTRACT")
    if env:
        return Path(env)
    if not SRC.exists():
        raise LeanError(_missing(SRC))
    return SRC


@functools.lru_cache(maxsize=None)
def _toolchain() -> str:
    """A Lean toolchain of at least ``MIN_LEAN``; ``LeanError`` when none is usable (soft probe).

    Cached per process: the toolchain is static for a run, and re-probing on every
    ``extract`` call multiplies elan spawns (one stalled past 30 s under full-suite load)."""
    binary = shutil.which("lean")
    if binary is None:
        raise LeanError("`lean` is not on PATH (an elan toolchain is required to read Lean trees)")
    try:
        r = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LeanError(f"probing `lean` failed: {exc}")
    m = re.search(r"version (\d+)\.(\d+)\.", (r.stdout or "") + (r.stderr or ""))
    rel = (int(m.group(1)), int(m.group(2))) if m else None
    want = prereqs.MIN_LEAN
    if rel is None or rel < want:
        raise LeanError(f"Lean {want[0]}.{want[1]} or later is required to read Lean trees; {binary} reports "
                        f"{(r.stdout or r.stderr).strip() or 'nothing parseable'}")
    return binary


@functools.lru_cache(maxsize=None)
def _lean_lib(binary: str) -> str:
    """The toolchain's library dir, cached per process alongside ``_toolchain`` (same reason)."""
    try:
        r = subprocess.run([binary, "--print-prefix"], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LeanError(f"`lean --print-prefix` failed: {exc}")
    prefix = (r.stdout or "").strip().splitlines()
    if not prefix:
        raise LeanError("`lean --print-prefix` printed nothing")
    return str(Path(prefix[0]) / "lib" / "lean")


def _ensure_build(root: Path) -> None:
    """``lake build`` in ``root`` (incremental): the extractor imports oleans, so they must exist."""
    lake = shutil.which("lake")
    if lake is None:
        raise LeanError("`lake` is not on PATH (building the tree is required to read it)")
    try:
        r = subprocess.run([lake, "build"], cwd=root, capture_output=True, text=True,
                           timeout=_BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise LeanError(f"`lake build` in {root} timed out after {_BUILD_TIMEOUT} s")
    if r.returncode != 0:
        raise LeanError(f"`lake build` in {root} failed: {(r.stderr or r.stdout or '')[-2000:]}")


def _modules(root: Path) -> list[str]:
    """Every ``.lean`` module under ``root`` (dotted), minus the lakefile (it imports Lake)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for f in sorted(filenames):
            if not f.endswith(".lean") or f == "lakefile.lean":
                continue
            rel = Path(dirpath, f).relative_to(root).as_posix()
            out.append(rel[:-len(".lean")].replace("/", "."))
    return sorted(out)


def _manifest_extra(root: Path) -> str:
    """Names+bytes of the package manifest files: dependency pins live outside the source walk,
    so they join the cache key here (a pin change without a source change still re-extracts)."""
    import hashlib
    h = hashlib.sha256()
    for n in ("lakefile.lean", "lakefile.toml", "lake-manifest.json", "lean-toolchain"):
        try:
            data = (root / n).read_bytes()
        except OSError:
            data = b"\0missing"
        h.update(n.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def extract(root: str | Path, helper_bin: Path | None = None, timeout: int = TIMEOUT) -> dict:
    """The raw facts of ``root`` (``dxfacts_raw`` 1 + ``lean_trust``): from the tree's cache while its
    sources, the extractor and the toolchain are unchanged, else from a fresh ``lake build`` and run
    (``index.lean_cache``)."""
    root = Path(root).resolve()
    tool = helper(helper_bin)
    if not tool.exists():
        raise LeanError(_missing(tool))
    binary = _toolchain()
    lib = _lean_lib(binary)
    _ensure_build(root)
    mods = _modules(root)
    if not mods:
        raise LeanError(f"no Lean modules under {root}")
    build_lib = str(root / ".lake" / "build" / "lib" / "lean")
    if tool.suffix == ".lean":
        argv = [binary, "--run", str(tool), str(root), "--target-lib", build_lib, *mods]
    else:
        argv = [str(tool), str(root), "--target-lib", build_lib, *mods]
    lean_path = os.pathsep.join([build_lib, lib])

    def produce() -> dict:
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=root,
                               env={**os.environ, "LEAN_PATH": lean_path})
        except subprocess.TimeoutExpired:
            raise LeanError(f"the Lean extractor timed out after {timeout} s")
        if r.returncode != 0:
            raise LeanError(f"the Lean extractor failed ({r.returncode}): {(r.stderr or '')[-2000:]}")
        try:
            return json.loads(r.stdout)
        except ValueError:
            raise LeanError(f"the Lean extractor printed no JSON: {(r.stdout or '')[-500:]}")

    return lean_cache.cached_raw_fn(root, tool=tool, runtime=binary, produce=produce, timeout=timeout,
                                     extra=_manifest_extra(root))


def lean_inputs(root: str | Path, helper_bin: Path | None = None) -> Inputs:
    """The inputs of ``root``: from the tree's cache while its raw facts, its place and the engine are
    unchanged, else built from the raw facts and kept."""
    root = Path(root).resolve()
    tool = helper(helper_bin)
    if not tool.exists():
        raise LeanError(_missing(tool))
    binary = _toolchain()
    rkey = lean_cache.raw_key(root, tool, binary, _manifest_extra(root))
    return lean_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root, tool),
                                    build=inputs_from_raw)

"""Lean code: read a tree the user built, never build it.

The extractor is a dependency-free metaprogram (``tools/lean-extract/Main.lean``,
run with ``lean --run``: no build step, elaborated on each cold run). It imports
the tree's modules through ``importModules``, which runs none of the target's
code (probed: neither ``@[init]`` nor ``initialize`` executes on import), and
reads its sources as text. ``LEAN_PATH`` covers the tree's olean output plus
the toolchain library, and ``--target-lib`` scopes emitted declarations to
the tree's own modules (dependencies analyzed, never emitted).
``DX_LEAN_EXTRACT`` points at another extractor: a ``.lean`` script (run the
same way) or a compiled binary.

``lake build`` runs the package's own code (the lakefile, ``run_cmd``), so the
engine never runs it: ``extract`` refuses an unbuilt or stale tree and names
``lake build`` as the user's own step. Freshness is content-exact (each source
re-hashes, ``index.lean_hash``, to its trace's recorded hash) plus ordering
(each olean postdates its project imports' oleans and the manifests);
dependency and toolchain sources are outside that check. ``_ensure_build``
stays for tests only, which build fixtures knowingly.

The toolchain is required for Lean trees only (soft probe, never global):
without ``lean`` a Lean tree refuses with ``LeanError``, while other trees are
unaffected (``lake`` is never needed: nothing here builds). A tree is Lean when
it carries a Lake package or toolchain file; bare ``.lean`` files without a
package are not readable in v0 (no oleans to import).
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


def _probe_version(binary: str) -> tuple[int, int] | None:
    """(major, minor) from ``lean --version``, else None (unparseable output is not a version)."""
    try:
        r = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LeanError(f"probing `lean` failed: {exc}")
    m = re.search(r"version (\d+)\.(\d+)\.", (r.stdout or "") + (r.stderr or ""))
    if m:
        return (int(m.group(1)), int(m.group(2)))
    return None


@functools.lru_cache(maxsize=None)
def _toolchain() -> str:
    """A Lean toolchain of at least ``MIN_LEAN``; ``LeanError`` when none is usable (soft probe).

    Cached per process: the toolchain is static for a run, and re-probing on every
    ``extract`` call multiplies elan spawns (one stalled past 30 s under full-suite load)."""
    binary = shutil.which("lean")
    if binary is None:
        raise LeanError("`lean` is not on PATH (an elan toolchain is required to read Lean trees)")
    rel = _probe_version(binary)
    want = prereqs.MIN_LEAN
    if rel is None or rel < want:
        raise LeanError(f"Lean {want[0]}.{want[1]} or later is required to read Lean trees; {binary} reports "
                        f"nothing parseable")
    return binary


@functools.lru_cache(maxsize=None)
def _our_version() -> tuple[int, int]:
    """This engine's Lean version (one cached probe per process, beside ``_toolchain``)."""
    rel = _probe_version(_toolchain())
    assert rel is not None  # _toolchain refuses the unparseable case first
    return rel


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
    """``lake build`` in ``root`` (incremental), tests only: fixtures are the tests' own code, built knowingly.

    Nothing in the product path calls this: building runs the package's own code, so ``extract``
    refuses an unbuilt tree instead (Fact A)."""
    lake = shutil.which("lake")
    if lake is None:
        raise LeanError("`lake` is not on PATH (the test fixture cannot be built)")
    try:
        r = subprocess.run([lake, "build"], cwd=root, capture_output=True, text=True,
                           timeout=_BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise LeanError(f"`lake build` in {root} timed out after {_BUILD_TIMEOUT} s")
    if r.returncode != 0:
        raise LeanError(f"`lake build` in {root} failed: {(r.stderr or r.stdout or '')[-2000:]}")


def _declared_version(root: Path) -> tuple[int, int] | None:
    """(major, minor) from the tree's ``lean-toolchain`` file, else None (missing or unparseable
    is not judged: only a declared version can be out of range)."""
    try:
        text = (root / "lean-toolchain").read_text(errors="replace")
    except OSError:
        return None
    m = re.search(r"(\d+)\.(\d+)\.\d+", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _refuse_unless_compatible(root: Path) -> None:
    """Refuse a tree whose declared toolchain this engine cannot read (L4: a clean refusal naming
    the floor, not the extractor's cryptic failure on foreign oleans)."""
    decl = _declared_version(root)
    if decl is None:
        return
    want = prereqs.MIN_LEAN
    if decl < want:
        raise LeanError(f"{root} declares Lean {decl[0]}.{decl[1]}, below the {want[0]}.{want[1]} floor this "
                        f"engine reads: rebuild the tree under Lean {want[0]}.{want[1]} or later first")
    ours = _our_version()
    if decl > ours:
        raise LeanError(f"{root} declares Lean {decl[0]}.{decl[1]}, newer than this engine's "
                        f"{ours[0]}.{ours[1]}: oleans from the future are unreadable")


#: manifest files every olean is checked against (a build flag or pin change without a rebuild
#: is stale too)
_MANIFEST_INPUTS = ("lakefile.lean", "lakefile.toml", "lake-manifest.json", "lean-toolchain")


def _refuse_unless_built(root: Path, mods: list[str], build_lib: str) -> None:
    """Refuse a tree with no build to read: every module's olean must exist. Runs before the
    extractor, so an unbuilt tree refuses without running anything."""
    for mod in mods:
        ole = Path(build_lib) / (mod.replace(".", "/") + ".olean")
        if not ole.is_file():
            raise LeanError(f"{root} is not built: no olean for module {mod} (expected at {ole}). Run "
                            f"`lake build` in {root} first: deixon reads built trees and never builds them, "
                            f"so it never runs a project's own code")


def _trace_hashes(trace: Path) -> dict[str, str] | None:
    """{normalized abspath: recorded hash} from a module trace, else None (missing or unparseable).

    Unknown schemas degrade the same way: pairs found but meaning something else either mismatch
    (loud refusal) or match at random (2^-64). There is no silent pass."""
    try:
        doc = json.loads(trace.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None
    out: dict[str, str] = {}

    def walk(x) -> None:
        if (isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)
                and isinstance(x[1], str) and len(x[1]) == 16):
            try:
                int(x[1], 16)
            except ValueError:
                return
            out[os.path.normcase(x[0]).replace("\\", "/")] = x[1]
        elif isinstance(x, list):
            for y in x:
                walk(y)

    if isinstance(doc, dict):
        walk(doc.get("inputs", []))
    return out


def _refuse_unless_fresh(root: Path, mods: list[str], build_lib: str, imports: dict) -> None:
    """Refuse a stale tree, content-exact: every module's source must hash (``index.lean_hash``)
    to its trace's recorded hash, and every project import edge must hash to its trace's
    ``importAllArts`` entry (a dependency rebuilt without its importer is stale only when its
    artifacts actually changed, so comment-only partial rebuilds pass). Every olean must also
    postdate the manifests. Runs after the extractor, which reports the imports; reading oleans
    to get there runs none of the tree's code.

    Dependency and toolchain sources are outside this check: only the tree's own modules judge
    it (transitives follow by induction: every edge has its importer checked). Anything
    unverifiable — an unreadable source, trace or olean, a missing recorded hash, edge or
    import record — refuses (safe direction). Manifests compare by mtime (Lake records no
    content hash for them): a manifest touched without changes can refuse until a real rebuild
    rewrites the oleans — loud, rare, and escapable with ``rm -rf .lake`` plus a rebuild."""
    from . import lean_hash

    modset = set(mods)
    manifests = [root / n for n in _MANIFEST_INPUTS if (root / n).is_file()]
    omtime: dict[str, float] = {}
    traces: dict[str, dict[str, str]] = {}
    for mod in mods:
        stem = mod.replace(".", "/")
        src, ole = root / (stem + ".lean"), Path(build_lib) / (stem + ".olean")
        try:
            data = src.read_bytes()
        except OSError:
            raise LeanError(f"module {mod}'s source {src} is unreadable; rebuild the tree and re-run")
        recorded = _trace_hashes(Path(build_lib) / (stem + ".trace"))
        if recorded is None:
            raise LeanError(f"cannot verify {mod} is up to date (its build trace is missing or "
                            f"unreadable); run `lake build` in {root} and re-run")
        key = os.path.normcase(os.path.realpath(src)).replace("\\", "/")
        if recorded.get(key) != lean_hash.file_hash(data):
            raise LeanError(f"{root} changed since it was built: {stem + '.lean'} no longer matches "
                            f"{mod}'s build. Run `lake build` in {root} and re-run (deixon reads built "
                            f"trees, it never builds them)")
        rel = stem + ".lean"
        if rel not in imports:
            raise LeanError(f"cannot verify {mod} is up to date (the extractor recorded no imports for it); "
                            f"rebuild the tree with `lake build` in {root} and re-run")
        traces[mod] = recorded
        omtime[mod] = ole.stat().st_mtime
    for mod in mods:
        rel = mod.replace(".", "/") + ".lean"
        for i in imports[rel]:
            if i not in modset:
                continue
            want = traces[mod].get(f"{i}:importAllArts")
            if want is None:
                raise LeanError(f"cannot verify {mod}'s import of {i} is up to date (no recorded edge); "
                                f"run `lake build` in {root} and re-run")
            try:
                ob = (Path(build_lib) / (i.replace(".", "/") + ".olean")).read_bytes()
            except OSError:
                raise LeanError(f"cannot verify {mod}'s import of {i} is up to date (its olean is "
                                f"unreadable); run `lake build` in {root} and re-run")
            if lean_hash.import_hash(ob) != want:
                dep = i.replace(".", "/") + ".lean"
                raise LeanError(f"{root} changed since it was built: {dep} (imported by {mod}) changed "
                                f"without rebuilding {mod}. Run `lake build` in {root} and re-run (deixon "
                                f"reads built trees, it never builds them)")
    for mf in manifests:
        mm = mf.stat().st_mtime
        for mod in mods:
            if mm > omtime[mod]:
                raise LeanError(f"{root} changed since it was built: {mf.name} is newer than {mod}'s "
                                f"olean. Run `lake build` in {root} and re-run (deixon reads built trees, "
                                f"it never builds them)")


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
    sources, the extractor and the toolchain are unchanged, else from a fresh run over the user's
    own build (``index.lean_cache``). Refuses an unbuilt, stale or foreign-toolchain tree with the
    user's own recovering step; failures (here, not cached) never run the tree's code."""
    root = Path(root).resolve()
    tool = helper(helper_bin)
    if not tool.exists():
        raise LeanError(_missing(tool))
    binary = _toolchain()
    lib = _lean_lib(binary)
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
        _refuse_unless_compatible(root)
        _refuse_unless_built(root, mods, build_lib)
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, cwd=root,
                               env={**os.environ, "LEAN_PATH": lean_path})
        except subprocess.TimeoutExpired:
            raise LeanError(f"the Lean extractor timed out after {timeout} s")
        if r.returncode != 0:
            raise LeanError(f"the Lean extractor failed ({r.returncode}): {(r.stderr or '')[-2000:]}")
        try:
            doc = json.loads(r.stdout)
        except ValueError:
            raise LeanError(f"the Lean extractor printed no JSON: {(r.stdout or '')[-500:]}")
        _refuse_unless_fresh(root, mods, build_lib, doc.get("imports", {}))
        return doc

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

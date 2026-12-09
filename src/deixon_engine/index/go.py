"""Go code: build the extractor (Go source in
``tools/go-extract/``, shipped in the wheel and compiled by the local toolchain on
first use) and turn its raw facts into the inputs ``propose_slices`` takes.

    inputs = go_inputs(root)

The toolchain is required for Go trees only (soft probe, never global): without ``go`` a Go tree
refuses with ``GoError``, while Python and Java trees are unaffected. ``DX_GO_EXTRACT`` points at
another helper binary (a mutant's, in the mutation runs).
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from ..facts.contract import Inputs
from ..facts.raw import inputs_from_raw
from ..rundir import child_env
from . import go_cache

# package-relative, so installed wheels resolve it (a repo-root path silently
# broke every installed user while source checkouts kept working)
SRC = Path(__file__).resolve().parent.parent / "tools" / "go-extract"
TIMEOUT = 1800


class GoError(RuntimeError):
    pass


def is_go_tree(root: str | Path) -> bool:
    """A tree is Go when it has a Go module or workspace file, or when Go sources are present, not
    outnumbered by Java or Node sources, and strictly more numerous than Python ones. A tree with
    ``package.json`` is never Go by sources, as it is never Java (the stray-file guard). The count comparison
    (one walk via ``srccount``) replaces the old single-file Python veto, under which one stray ``.py``
    disqualified a whole Go tree; ties with Python still fall through to Python, the default."""
    from .srccount import source_counts

    root = Path(root)
    if any((root / n).exists() for n in ("go.mod", "go.work")):
        return True
    if (root / "package.json").is_file():
        return False
    counts = source_counts(root)
    return (
        counts["go"] > 0
        and counts["go"] >= counts["java"]
        and counts["go"] >= counts["node"]
        and counts["go"] > counts["py"]
    )


def _missing(src: Path) -> str:
    return f"the Go extractor source is missing: {src} (the wheel ships tools/go-extract/)"


def helper(override: str | Path | None = None) -> Path:
    """The extractor binary: ``DX_GO_EXTRACT`` (or ``override``) when set, else the source's build.

    The build lands in the user tool cache, named by the sources' hash, so a changed extractor
    rebuilds and every other call reuses the bytes. The build alone may use the module proxy;
    the helper's own loads always run offline."""
    if override is not None:
        return Path(override)
    env = os.environ.get("DX_GO_EXTRACT")
    if env:
        return Path(env)
    if not (SRC / "go.mod").exists():
        raise GoError(_missing(SRC))
    h = hashlib.sha256()
    for p in sorted(SRC.iterdir()):
        if p.suffix in (".go", ".mod", ".sum") and p.is_file():
            h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    d = Path(os.environ.get("DX_TOOLS_DIR") or Path.home() / ".cache" / "deixon" / "tools")
    target = d / f"dx-go-extract-{h.hexdigest()[:12]}"
    if target.exists():
        return target
    binary = _toolchain()
    d.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=d) as tmp:
        out = Path(tmp) / "dx-go-extract"
        # the helper build is the one load allowed the proxy (pinned by go.sum); it never
        # writes into the tree under study, only the tool cache. ``go`` reads ``GOTMPDIR``
        # before ``TMPDIR``, which is why the run env carries it (§2.2): the toolchain's own
        # work directory is the run's, and an overshoot reads as the engine's ``engine_writer``
        # ``DiskQuota`` rather than as a silent overrun
        try:
            r = subprocess.run([binary, "build", "-o", str(out), "."], cwd=SRC, capture_output=True,
                               text=True, timeout=600, env=child_env())
        except subprocess.TimeoutExpired:
            raise GoError("building the Go extractor timed out after 600 s")
        if r.returncode != 0:
            raise GoError(f"building the Go extractor failed: {(r.stderr or '')[-2000:]}")
        os.replace(out, target)
    return target


def _toolchain() -> str:
    """A Go toolchain of at least ``MIN_GO``; ``GoError`` when none is usable (soft probe)."""
    from .. import prereqs           # function-level: keeps prereqs out of the guard's closure
    from ..checker.process import BackendUnavailable, go, go_release, run
    try:
        binary = go()
    except BackendUnavailable as exc:
        raise GoError(str(exc))
    res = run([binary, "version"], timeout=30)
    rel = go_release(res.stderr + res.stdout)
    if rel is None or rel < prereqs.MIN_GO:
        want = f"{prereqs.MIN_GO[0]}.{prereqs.MIN_GO[1]}"
        raise GoError(f"Go {want} or later is required to read Go trees; {binary} reports "
                      f"{(res.stdout or res.stderr).strip() or 'nothing parseable'}")
    return binary


def extract(root: str | Path, helper_bin: Path | None = None, timeout: int = TIMEOUT) -> dict:
    """The raw facts of ``root`` (``dxfacts_raw`` 2): from the tree's cache while its sources, the helper and the
    toolchain are unchanged, else from the extractor (``index.go_cache``)."""
    root = Path(root).resolve()
    tool = helper(helper_bin)
    if not tool.exists():
        raise GoError(f"the Go extractor is not built: {tool} is missing")
    binary = _toolchain()
    return go_cache.cached_raw(root, tool=tool, runtime=binary, argv=[str(tool), str(root)], timeout=timeout,
                               err=GoError, missing_msg=f"the Go extractor is not built: {tool} is missing",
                               failed_msg="the Go extractor failed")


def go_inputs(root: str | Path, helper_bin: Path | None = None) -> Inputs:
    """The inputs of ``root``: from the tree's cache while its raw facts, its place and the engine are unchanged,
    else built from the raw facts and kept."""
    root = Path(root).resolve()
    tool = helper(helper_bin)
    if not tool.exists():
        raise GoError(f"the Go extractor is not built: {tool} is missing")
    binary = _toolchain()
    rkey = go_cache.raw_key(root, tool, binary)
    return go_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root, tool),
                                  build=inputs_from_raw)

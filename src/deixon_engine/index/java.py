"""Java code: run the extractor (``deixon_engine/tools/dx-java-extract.jar``,
built from ``extractors/java/``) on a tree and turn its raw facts into the inputs ``propose_slices`` takes.

    inputs = java_inputs(root)
    propose_slices(inputs.index, facts=inputs.facts, patterns=lambda ix: inputs.patterns,
                   census_risk=inputs.census_risk)

The JVM is launched through ``checker.process.run`` (every JVM launch goes there: the resolved JDK, a hard
timeout, a private temp dir).

Memory: the extractor runs with an explicit heap
(``-Xmx${DX_JAVA_HEAP_MB:-4096}m``), and ``extract``/``java_inputs`` hold a machine-wide heavy slot inside the
tree lock, so at most 2 heavy Java calls run at once across all processes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import memguard
from ..facts.contract import Inputs
from ..facts.raw import inputs_from_raw
from . import java_cache

# ``DX_JAVA_EXTRACT_JAR`` points at another build (a mutant's, in the mutation runs); else the package's own, beside
# the checkers' jars, so an installed engine reads Java too
JAR = Path(os.environ.get("DX_JAVA_EXTRACT_JAR") or Path(__file__).resolve().parents[1] / "tools" / "dx-java-extract.jar")
TIMEOUT = 1800


class JavaError(RuntimeError):
    pass


def is_java_tree(root: str | Path) -> bool:
    """A tree is Java when it has a Maven or Gradle build file, or when Java sources are present and no
    other language outnumbers them. A tree with ``package.json`` is never Java by sources: stray ``.java``
    files (a Node project may ship one as a test fixture) must not hijack a Node tree; the count comparison
    extends that guard to manifest-less scoped roots, where one stray ``.java`` used to claim the whole
    tree. Ties go Java by dispatch precedence (``index.tree``)."""
    from .srccount import source_counts

    root = Path(root)
    if any((root / n).exists() for n in ("pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle")):
        return True
    if (root / "package.json").is_file():
        return False
    counts = source_counts(root)
    return (
        counts["java"] > 0
        and counts["java"] >= counts["go"]
        and counts["java"] >= counts["node"]
        and counts["java"] >= counts["py"]
    )


def heap_mb() -> int:
    """The extractor JVM's heap in MB: ``DX_JAVA_HEAP_MB``, default 4096. ``0`` passes no ``-Xmx``; garbage falls back."""
    try:
        v = int((os.environ.get("DX_JAVA_HEAP_MB") or "4096").strip())
    except (ValueError, AttributeError):
        return 4096
    return 4096 if v < 0 else v


def _missing(jar: Path) -> str:
    return f"the Java extractor is not built: {jar} is missing (mvn -f extractors/java/pom.xml package)"


def _argv(root: Path, jar: Path, binary: str) -> list[str]:
    heap = heap_mb()
    return [binary] + ([f"-Xmx{heap}m"] if heap > 0 else []) + ["-jar", str(jar), str(root)]


def _estimate_files(root: Path) -> int:
    """Cheap pre-flight count of the ``.java`` files the extractor would read: hidden directories pruned,
    no reads (mirrors ``rawcache._sources`` for the Java spec)."""
    n = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        n += sum(1 for f in files if f.endswith(".java"))
    return n


def extract(root: str | Path, jar: Path = JAR, timeout: int = TIMEOUT) -> dict:
    """The raw facts of ``root`` (``dxfacts_raw`` 2): from the tree's cache while its sources, the jar and the JDK are
    unchanged, else from the extractor (``index.java_cache``, over the shared ``index.rawcache`` driver)."""
    from ..checker.process import java
    root = Path(root).resolve()
    if not jar.exists():
        raise JavaError(_missing(jar))
    budget = memguard.file_budget()
    if budget is not None:
        n = _estimate_files(root)
        if n > budget:
            raise memguard.TreeTooLarge(n, budget, memguard.limit_mb())
    binary = java()
    return java_cache.cached_raw(root, tool=jar, runtime=binary, argv=_argv(root, jar, binary), timeout=timeout,
                                 err=JavaError, missing_msg=_missing(jar), failed_msg="the Java extractor failed")


def java_inputs(root: str | Path, jar: Path = JAR) -> Inputs:
    """The inputs of ``root``: from the tree's cache while its raw facts, its place and the engine are unchanged, else
    built from the raw facts and kept."""
    from ..checker.process import java
    root = Path(root).resolve()
    if not jar.exists():
        raise JavaError(_missing(jar))
    binary = java()
    rkey = java_cache.raw_key(root, jar, binary)
    return java_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root, jar),
                                    build=inputs_from_raw)


def _raw(root: Path, jar: Path, timeout: int, binary: str, key: str) -> dict:
    """The raw facts under a given key: the argv seam the heap test pins (``test_java_heavy``), kept beside the
    shared driver, which computes the key itself."""
    from ..checker.process import run
    raw = java_cache.read(root, java_cache.RAW, key)
    if raw is not None:
        return raw
    r = run(_argv(root, jar, binary), timeout=timeout)
    if r.exit_code != 0:
        raise JavaError(f"the Java extractor failed ({r.exit_code}): {(r.stderr or '')[-2000:]}")
    raw = json.loads(r.stdout)
    java_cache.write(root, java_cache.RAW, key, r.stdout.strip())
    return raw

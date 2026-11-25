"""Node.js tree detection, the extractor entry point, its cache and ``node_inputs``."""

from __future__ import annotations

import os
from pathlib import Path

NODE_SOURCE_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")

# Detection prunes only dependency/cache dirs: tests and build output still count as Node code for
# classification (the extractor's own exclusion list in node_extract.py narrows to shipped code).
_PRUNE = ("node_modules", "__pycache__")


def _walk_files(root: Path):
    """Files under ``root``, pruning dependency, cache and hidden directories (perf only: no verdict
    in this module depends on a pruned file -- ``*.py`` anywhere kept would only strengthen Python)."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _PRUNE and not d.startswith("."))
        for f in sorted(filenames):
            yield Path(dirpath) / f


# Directories whose Python is incidental to a packaged Node tree -- tests, fixtures, vendored
# code, examples, docs, benchmarks. A Node project can ship hundreds of web-platform-test ``.py`` files under
# ``test/wpt/``; counted, they sent the whole tree through the Python pipeline, which found no function.
PY_INCIDENTAL_DIRS = frozenset({"test", "tests", "__tests__", "spec", "specs", "fixture", "fixtures", "vendor",
                                "third_party", "third-party", "example", "examples", "doc", "docs", "benchmark",
                                "benchmarks", "bench", "wpt"})


def _has_program_py(root: Path) -> bool:
    """A ``.py`` file outside every incidental directory (``PY_INCIDENTAL_DIRS``)."""
    return any(p.suffix == ".py" and not PY_INCIDENTAL_DIRS & set(p.relative_to(root).parts[:-1])
               for p in _walk_files(root))


def is_node_tree(root: str | Path) -> bool:
    """A tree is Node when root ``package.json`` exists, or JS/TS sources do -- either way only when
    the tree holds no program ``*.py`` (unlike ``go.mod``, ``package.json`` is routinely incidental, so a
    Python tree with one stays Python; a Node+Python monorepo classifies as Python in v0). With a root
    ``package.json``, Python only under test, fixture, vendor, example, doc or benchmark directories does not
    count; without one, a strict Node majority still wins -- only ties and Python majorities fall
    through to Python, so one stray ``.py`` can no longer veto a Node tree (as for Java)."""
    from .srccount import source_counts

    root = Path(root)
    packaged = (root / "package.json").is_file()
    if packaged:
        if _has_program_py(root):
            return False
        return True
    counts = source_counts(root)
    return (
        counts["node"] > 0
        and counts["node"] >= counts["java"]
        and counts["node"] >= counts["go"]
        and counts["node"] > counts["py"]
    )


class NodeError(ValueError):
    pass


TIMEOUT = 600


def extract(root: str | Path, timeout: int = TIMEOUT) -> dict:
    """The raw facts of ``root`` (``dxfacts_raw`` 2): from the tree's cache while its sources, the
    extractor, the interpreter and the grammar pins are unchanged, else extracted in-process
    (``index.node_cache``)."""
    from . import node_cache
    try:
        return node_cache.cached_raw(Path(root).resolve(), timeout)
    except ImportError as exc:
        raise NodeError(f"the Node extractor needs pinned tree-sitter grammars: {exc}") from exc


def node_inputs(root: str | Path) -> "Inputs":
    """The inputs of ``root``: from the tree's cache while its raw facts, its place and the engine are unchanged,
    else built from the raw facts and kept."""
    from ..facts.raw import inputs_from_raw
    from . import node_cache
    root = Path(root).resolve()
    rkey = node_cache.raw_key(root)
    return node_cache.cached_inputs(root, rkey=rkey, raw_fn=lambda: extract(root),
                                    build=inputs_from_raw)

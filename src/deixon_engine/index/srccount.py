"""Source counts for language dispatch.

Every detector used to decide on first sight: any ``.java`` claimed a tree
for Java, any ``.py`` vetoed Go and Node. On scoped subdirectory roots --
which carry no manifest -- one stray file then hijacked the verdict (a
one-off android ``.java`` hid 167 ``.ts`` files; one example ``.py`` hid
1457 ``.go`` files). The detectors now compare counts instead: each claims
a manifest-less tree only when its sources are not outnumbered.

One pruned walk feeds all detectors. Hidden directories, ``node_modules``
and ``__pycache__`` never vote: dependency checkouts, virtualenvs and tool
state must not decide a tree's language.
"""

from __future__ import annotations

import os
from pathlib import Path

JAVA_SUFFIXES = (".java",)
GO_SUFFIXES = (".go",)
# Mirrors index.node.NODE_SOURCE_SUFFIXES (kept local: node.py imports this
# module, so importing it back would cycle).
NODE_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
PY_SUFFIXES = (".py",)

_PRUNE = ("node_modules", "__pycache__")


def source_counts(root: str | Path) -> dict[str, int]:
    """Counts of ``{'java', 'go', 'node', 'py'}`` sources under ``root``."""
    counts = {"java": 0, "go": 0, "node": 0, "py": 0}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _PRUNE and not d.startswith("."))
        for f in filenames:
            suffix = Path(f).suffix
            if suffix in JAVA_SUFFIXES:
                counts["java"] += 1
            elif suffix in GO_SUFFIXES:
                counts["go"] += 1
            elif suffix in NODE_SUFFIXES:
                counts["node"] += 1
            elif suffix in PY_SUFFIXES:
                counts["py"] += 1
    return counts

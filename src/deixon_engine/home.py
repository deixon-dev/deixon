"""The one root the engine writes outside a tree: ``~/.cache/deixon`` and the subtrees of it.

Before this module the product had four roots for one product: ``tools/fetch.cache_dir`` did not even
honour ``XDG_CACHE_HOME`` while ``process._registry_dir``, ``process._build_launcher`` and
``checker/alloy._build_dir`` each recomputed it, so a person who moved their cache moved three of the
four. They all read :func:`deixon_home` now, and every cross-process path the engine owns has one home:

    <home>/tmp/       the run pool (§2.5): one directory per live run, and ``kept/`` for evidence
    <home>/runs/      the live-run index and the admission's ledger, one file per live run
    <home>/locks/     heavy slots, Lean fixture locks, pool slots, admit/prune/reap locks
    <home>/tools/     fetched solver jars (``DX_TOOLS_DIR`` overrides this, as it always did)
    <home>/checkers/  the checker registry (``DEIXON_CHECKER_REGISTRY`` overrides this)
    <home>/deixon_engine/  the compiled Java helpers, keyed by the sources' hash

``DX_HOME`` (else ``DEIXON_HOME``) moves the whole root; ``DEIXON_RUN_POOL`` moves only the pool —
never ``locks/``, because a lock directory that moves with an override would silently re-split the
machine-wide heavy slots (§2.6). ``DX_*`` are the person's knobs, ``DEIXON_*`` the hermeticity
overrides that exist for tests.
"""

from __future__ import annotations

import os
from pathlib import Path


def deixon_home() -> Path:
    """The one root: ``$DX_HOME``, else ``$DEIXON_HOME``, else ``$XDG_CACHE_HOME/deixon``, else
    ``~/.cache/deixon``."""
    for var in ("DX_HOME", "DEIXON_HOME"):
        value = (os.environ.get(var) or "").strip()
        if value:
            return Path(value).expanduser()
    xdg = (os.environ.get("XDG_CACHE_HOME") or "").strip()
    if xdg:
        return Path(xdg).expanduser() / "deixon"
    return Path.home() / ".cache" / "deixon"


def pool_root() -> Path:
    """The run pool: ``<home>/tmp``, or ``$DEIXON_RUN_POOL`` (the one subtree an override may move)."""
    value = (os.environ.get("DEIXON_RUN_POOL") or "").strip()
    return Path(value).expanduser() if value else deixon_home() / "tmp"


def locks_root() -> Path:
    """Machine-wide coordination: ``<home>/locks``. Moved by ``DX_HOME`` alone, never by the pool."""
    return deixon_home() / "locks"


def runs_root() -> Path:
    """The live-run index: ``<home>/runs``, one ``<pid>-<run>.json`` per live run."""
    return deixon_home() / "runs"

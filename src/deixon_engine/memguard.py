"""A memory ceiling per engine process.

Several engine processes of 8+ GB each can exhaust a 16 GB host. macOS enforces neither ``RLIMIT_AS``
nor ``RLIMIT_RSS``, so this is a watchdog thread: it reads the process's peak RSS and, above
``DX_MEM_LIMIT_MB`` (default 4,096; ``0`` disables), writes one line of JSON refusal and exits the process
with code 2 instead of growing. Started by ``mcp/cli.py`` ``main`` (with the CLI's original stdout) and by
``mcp/server.py`` ``main`` (stderr only: the server's stdout carries the MCP protocol). Long loops also call
:func:`check` on the main thread, which raises :class:`MemoryLimitExceeded` past the same ceiling.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

ENV_VAR = "DX_MEM_LIMIT_MB"
DEFAULT_LIMIT_MB = 4096
INTERVAL_S = 0.5


def limit_mb() -> int:
    """The ceiling in MB: ``DX_MEM_LIMIT_MB``, default 4,096. ``0`` disables; garbage falls back."""
    try:
        v = int((os.environ.get(ENV_VAR) or str(DEFAULT_LIMIT_MB)).strip())
    except (ValueError, AttributeError):
        return DEFAULT_LIMIT_MB
    return DEFAULT_LIMIT_MB if v < 0 else v


def peak_rss_mb() -> float:
    """The process's peak RSS in MB, from ``ru_maxrss``: bytes on macOS, kilobytes elsewhere."""
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


def over_limit(limit: int | None = None, peak: float | None = None) -> bool:
    """True when ``peak`` MB is above the ``limit`` MB ceiling (defaults: the env limit, the current peak).
    A disabled (``0``) limit is never over."""
    lim = limit_mb() if limit is None else limit
    if lim <= 0:
        return False
    return (peak_rss_mb() if peak is None else peak) > lim


class MemoryLimitExceeded(BaseException):
    """The main thread found the process above its ceiling (the watchdog
    thread alone cannot be relied on: a process can grow to tens of GB without it firing). A BaseException, so no broad ``except Exception``
    in the analysis can swallow it the way ``_fire``'s ``os._exit`` cannot be swallowed. Callers that can
    still report (``mcp/cli.py``) catch it and answer :func:`refusal` with exit 2."""

    def __init__(self, peak: float, limit: int):
        self.peak = peak
        self.limit = limit
        super().__init__(f"engine memory {peak:.0f} MB is above the {ENV_VAR} ceiling of {limit} MB")


def refusal(peak: float, limit: int, kind: str = "MemoryLimit", reason: str | None = None) -> dict:
    """The JSON refusal body for ``peak`` MB over the ``limit`` MB ceiling (both refusal paths share it).
    A pre-flight refusal passes its own ``kind`` and ``reason`` (the process is fine; the tree is not)."""
    if reason is None:
        reason = (f"engine memory {peak:.0f} MB is above the {ENV_VAR} ceiling of {limit} MB; "
                  "refusing instead of growing")
    return {"refused": kind, "reason": reason}


# whole-tree breadth on a 5,300-file tree ground for over an hour before refusing at 4 GB; a 2,587-file tree
# (~2 MB/file) refused propose at 4 GB while passing at 8 GB. The
# watchdog fires within 0.5 s of crossing, so growth is back-loaded and no ``check()`` sprinkle can
# fail fast: the index layers pre-flight on this file budget instead. Provisional:
# 500 indexed files per GB of ceiling, i.e. 2,000 at the default 4 GB.
FILE_BUDGET_PER_GB = 500


def file_budget() -> int | None:
    """The pre-flight file budget at the current ceiling, or None when the ceiling is disabled (``0``:
    whoever disabled it accepted the cost)."""
    limit = limit_mb()
    if limit <= 0:
        return None
    return max(1, limit * FILE_BUDGET_PER_GB // 1024)


class TreeTooLarge(MemoryLimitExceeded):
    """The tree holds more indexable files than the ceiling's pre-flight budget: refusing in under a
    second instead of grinding into ``MemoryLimit``. A ``MemoryLimitExceeded``, so the CLI answers it
    through the same path (and the server treats it the same way); ``kind``/``reason`` say what it is."""

    kind = "TreeTooLarge"

    def __init__(self, n_files: int, budget: int, limit: int):
        self.n_files = n_files
        self.budget = budget
        self.reason = (f"the tree holds ~{n_files} indexable files, above the {budget}-file pre-flight "
                        f"budget at the {ENV_VAR} ceiling of {limit} MB: it would grind, then refuse. "
                        "Scope to a module root (a package directory), or raise the ceiling.")
        super().__init__(0.0, limit)


def check() -> None:
    """Refuse from the calling (main) thread when above the ceiling. Long loops call this periodically so
    the process stops with a refusal even when the watchdog thread never runs. Never raises otherwise."""
    limit = limit_mb()
    if limit <= 0:
        return
    peak = peak_rss_mb()
    if peak > limit:
        raise MemoryLimitExceeded(peak, limit)


def _refusal_line(peak: float, limit: int) -> bytes:
    return (json.dumps(refusal(peak, limit)) + "\n").encode()


def _fire(out_fd: int | None, err_fd: int, peak: float, limit: int) -> None:
    line = _refusal_line(peak, limit)
    if out_fd is not None:
        try:
            os.write(out_fd, line)
        except OSError:
            pass
    try:
        os.write(err_fd, line)
    except OSError:
        pass
    os._exit(2)


def start(out=None, interval: float = INTERVAL_S) -> threading.Thread | None:
    """Start the watchdog thread (daemon, ``deixon-memguard``), or None when disabled. ``out`` is the stream
    the JSON refusal is also written to (the CLI's original stdout); the server passes none. Never raises."""
    try:
        limit = limit_mb()
        if limit <= 0:
            return None
        out_fd = os.dup(out.fileno()) if out is not None and hasattr(out, "fileno") else None
    except (OSError, ValueError):
        out_fd = None
    except Exception:
        return None
    try:
        err_fd = sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):
        return None

    def watch() -> None:
        while True:
            time.sleep(interval)
            try:
                peak = peak_rss_mb()
            except Exception:
                continue
            if peak > limit:
                _fire(out_fd, err_fd, peak, limit)

    try:
        t = threading.Thread(target=watch, name="deixon-memguard", daemon=True)
        t.start()
        return t
    except Exception:
        return None

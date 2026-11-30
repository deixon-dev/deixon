"""Prerequisite checks: Java and Python are checked, never installed.

The installer and the MCP server's start-up both call ``check_prerequisites``; any
problem stops the install, and a server that finds one exposes no checking tools.
"""

from __future__ import annotations

import sys

from .checker.process import BackendUnavailable, java, java_major, run

MIN_JAVA = 17
MIN_PYTHON = (3, 12)          # the supported floor
MIN_GO = (1, 22)              # the loopvar baseline; soft — required for Go trees only, never globally
MIN_LEAN = (4, 36)            # the tested floor; soft — required for Lean trees only, never globally

__all__ = ["MIN_JAVA", "MIN_PYTHON", "MIN_GO", "MIN_LEAN", "check_prerequisites", "java_major"]


def check_prerequisites(*, python_version: tuple[int, int] | None = None) -> list[str]:
    problems: list[str] = []
    py = python_version or sys.version_info[:2]
    if tuple(py) < MIN_PYTHON:
        problems.append(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or later is required; this is {py[0]}.{py[1]}")
    try:
        res = run([java(), "-version"], timeout=30)
        major = java_major(res.stderr + res.stdout)
        if major is None:
            problems.append("could not read the Java version from 'java -version'")
        elif major < MIN_JAVA:
            problems.append(f"Java {MIN_JAVA} or later is required; found Java {major}")
    except BackendUnavailable as exc:
        problems.append(f"Java {MIN_JAVA} or later is required: {exc}")
    return problems

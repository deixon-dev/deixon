"""The toolchain/platform skip markers are gated, not faked.

``needs_java`` and the non-POSIX stdio skip are ``skipif`` markers whose conditions are the
real prerequisite — Java on PATH, and ``FIONREAD``/POSIX for an unread pipe's occupancy. A
marker that hard-codes the skip (``skipif(True, …)``) reads green while the guarded tests
never run; this file pins the shipped gating so such a fake pass fails here instead.

The markers are read from the test modules that own them, loaded by path (``tests/`` has no
package), so the coverage tracks the shipped reason string and condition, not a re-derivation
that could drift from the real marker.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(f"_skip_rationale_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _assert_skipif(marker, *, reason_marker: str, gate_now: bool):
    """The marker is a ``skipif`` gated on the named prerequisite, and its condition is exactly the
    prerequisite's current absence (not a hard-coded True/False)."""
    assert marker.name == "skipif", f"expected a skipif marker, got {marker.name!r}"
    assert len(marker.args) == 1 and isinstance(marker.args[0], bool), (
        f"the skip condition must be the prerequisite's plain presence check, got {marker.args!r}")
    assert marker.args[0] is gate_now, (
        f"the skip is not gated on {reason_marker!r}: condition is {marker.args[0]}, "
        f"the prerequisite is {'absent' if gate_now else 'present'}")
    assert reason_marker in marker.kwargs.get("reason", ""), (
        f"the skip reason does not name {reason_marker!r}: {marker.kwargs.get('reason')!r}")


def test_needs_java_is_gated_on_java_on_path():
    for module in ("test_answers_frozen", "test_code_mode_hatches", "test_capability_pins"):
        mod = _load(module, HERE / f"{module}.py")
        _assert_skipif(mod.needs_java, reason_marker="Java",
                       gate_now=shutil.which("java") is None)


def test_non_posix_stdio_skip_is_gated_on_fionread():
    mod = _load("test_mcp_stdio_exit", HERE / "test_mcp_stdio_exit.py")
    # ``fcntl``/``termios`` import on POSIX and are set to None off POSIX; the skip must follow that.
    _assert_skipif(mod.needs_unread_pipe, reason_marker="POSIX",
                   gate_now=mod.fcntl is None)

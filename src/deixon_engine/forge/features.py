"""A new feature's home in an existing system (FX-a).

Requirements mode runs in the run root for a new system. For a new feature in existing
code (the ``feature`` goal from ``begin_run``), the feature's files live apart from code
mode's slice specs, under ``.deixon/features/<name>/``. This module resolves that home
and refuses anything that escapes it.
"""

from __future__ import annotations

from pathlib import Path

from ..errors import Refusal
from ..layout import STATE, state_dir

FEATURES = "features"


def home(root: str | Path, name: str) -> Path:
    """The feature's directory. Refuses an empty name, an absolute path, and anything
    that resolves outside ``features/`` (``..`` or separators that climb out)."""
    if not name or not name.strip():
        raise Refusal("a feature needs a non-empty name for its folder")
    p = Path(name)
    if p.is_absolute() or ".." in p.parts:
        raise Refusal(f"feature {name!r} escapes {STATE}/features/")
    base = state_dir(Path(root)) / FEATURES
    try:
        resolved = (base / p).resolve()
        resolved.relative_to(base.resolve())
    except (OSError, ValueError):
        raise Refusal(f"feature {name!r} escapes {STATE}/features/") from None
    return resolved


def check_inside(root: str | Path, name: str, *paths: str | Path) -> Path:
    """The feature's home, refusing when any given file is not inside it."""
    resolved = home(root, name)
    for raw in paths:
        try:
            Path(raw).resolve().relative_to(resolved)
        except (OSError, ValueError):
            raise Refusal(f"feature {name}'s file {raw} is outside {STATE}/features/{name}/") from None
    return resolved

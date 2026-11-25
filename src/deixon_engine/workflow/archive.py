"""Archive specs-R after the golden approval (S5's last step).

``archive_specs_r`` moves the specs-R model files (module, cfg, Alloy model when one is
recorded, beside-module points file when one exists) under
``.deixon/archive/<date>-<entry>/``, preserving their root-relative paths, and
consumes the active and approval records. The requirements document stays: intent
lives there. Refused without a matching golden approval, or when specs-R changed
since it (approve again).
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from ..errors import Refusal
from .active import (clear_active, clear_approved, content_sha, load_active, load_approved,
                     state_path)

ENTRIES = ("E0", "E1", "E2", "E3")


class ArchiveRefused(Refusal):
    """Archiving was refused: a bad entry, no approval, or changed specs-R."""


def archive_specs_r(root: str | Path, entry: str) -> dict:
    root = Path(root)
    if entry not in ENTRIES:
        raise ArchiveRefused(f"unknown entry {entry!r}: one of {', '.join(ENTRIES)}")
    active = load_active(root)
    if active is None:
        raise ArchiveRefused("no active specs-R: nothing to archive")
    approved = load_approved(root)
    if approved is None:
        raise ArchiveRefused("no golden approval recorded: approve the golden copy first")
    if approved.get("module") != active["module"] or approved.get("cfg") != active.get("cfg"):
        raise ArchiveRefused("the approval is for other specs-R: approve again")
    if approved.get("module_sha") != content_sha(active["module"]):
        raise ArchiveRefused("specs-R changed since the approval: approve again")
    if active.get("alloy") and approved.get("alloy_sha") != content_sha(active["alloy"]):
        raise ArchiveRefused("specs-R changed since the approval: approve again")
    day = time.strftime("%Y-%m-%d", time.localtime(approved.get("at", time.time())))
    dest = state_path(root, "archive", f"{day}-{entry}")
    files = [active["module"], active["cfg"]]
    if active.get("alloy"):
        files.append(active["alloy"])
    points = str(Path(active["module"]).with_suffix("")) + ".points.json"
    if Path(points).is_file():
        files.append(points)
    moved = []
    for f in files:
        src = Path(f)
        if not src.is_file():
            raise ArchiveRefused(f"specs-R file is gone: {f}")
        try:
            rel = src.resolve().relative_to(root.resolve())
        except ValueError:
            rel = Path(src.name)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(target))
        moved.append({"from": str(src), "to": str(target)})
    clear_active(root)
    clear_approved(root)
    return {"dir": str(dest), "moved": moved}

"""The active specs-R (S2 to S5): which requirements specs the drift check compares
the code against.

Written when a hand-off package is exported (S2): from then on specs-R is the reference
for drift. Cleared when specs-R is archived after carry-over (S5). The check-in hook
runs the drift check only while one is active, and skips quietly otherwise.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ..layout import state_path

PARTS = ("workflow", "active.json")


def path(root: str | Path) -> Path:
    return state_path(root, *PARTS)


def record_active(root: str | Path, *, module: str, cfg: str, requirements: str,
                  alloy: str | None = None) -> dict:
    """Mark this specs-R active. Paths are stored absolute: the hook runs later, elsewhere."""
    rec = {"module": str(Path(module).resolve()), "cfg": str(Path(cfg).resolve()),
           "requirements": str(Path(requirements).resolve()), "at": time.time()}
    if alloy is not None:
        rec["alloy"] = str(Path(alloy).resolve())
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return rec


def load_active(root: str | Path) -> dict | None:
    """The active specs-R, or None when there is none (or it cannot be read: skipping drift
    quietly beats refusing a push over a corrupt marker)."""
    try:
        rec = json.loads(path(root).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or not rec.get("module") or not rec.get("cfg"):
        return None
    return rec


def active_state(root: str | Path) -> str:
    """"absent", "active" or "corrupt": corrupt when the marker is there but `load_active`
    cannot read a specs-R from it. The done-gate refuses a corrupt marker; the check-in hook
    keeps calling `load_active` and skips quietly, as do the other `load_active` callers."""
    p = path(root)
    if not p.exists() and not p.is_symlink():
        return "absent"
    return "active" if load_active(root) is not None else "corrupt"


def clear_active(root: str | Path) -> bool:
    """Forget the active specs-R (S5 archives it). True when one was recorded."""
    try:
        path(root).unlink()
    except OSError:
        return False
    return True


def content_sha(path: str | Path) -> str:
    """The identity of a specs file for waiver/approval freshness: whitespace-collapsed
    bytes, so formatting never voids a decision but any content edit (tags included) does."""
    import hashlib
    import re
    return hashlib.sha256(re.sub(r"\s+", " ", Path(path).read_text()).strip().encode()).hexdigest()


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text().splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def waivers_path(root: str | Path) -> Path:
    return state_path(root, "workflow", "waivers.jsonl")


def read_waivers(root: str | Path) -> list[dict]:
    """Every recorded waiver, oldest first."""
    return _read_jsonl(waivers_path(root))


def append_waiver(root: str | Path, rec: dict) -> dict:
    p = waivers_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
    return rec


def approved_path(root: str | Path) -> Path:
    return state_path(root, "workflow", "approved.json")


def load_approved(root: str | Path) -> dict | None:
    try:
        rec = json.loads(approved_path(root).read_text())
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and rec.get("module") else None


def write_approved(root: str | Path, rec: dict) -> dict:
    p = approved_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return rec


def clear_approved(root: str | Path) -> bool:
    try:
        approved_path(root).unlink()
    except OSError:
        return False
    return True

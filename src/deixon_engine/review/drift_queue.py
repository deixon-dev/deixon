"""The drift queue: skeleton drift a headless run found, awaiting an agent.

A headless session (the post-commit hook, headless CI) has no agent to graduate a drifted
slice, so its follow-up is mechanical only: collect the tripwire's drifted entries from the
review and record them. ``pending`` lists what still awaits graduation; a slice with a
screening record (chosen, skipped, screened, lazy-checked) is resolved and drops out, so
re-drift after graduation surfaces in the review's skeleton entries, not here. Nothing here
judges: recording and reading are pure bookkeeping.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ..layout import state_path

FILE = ("slices", "drift.jsonl")


def collect(review: dict) -> list[dict]:
    """The tripwire's drifted entries in a review result: ``id`` + ``track`` each, sorted by id."""
    out = []
    for e in (review.get("touched_proposals") or {}).get("proposals") or ():
        if isinstance(e, dict) and (e.get("skeleton") or {}).get("shape") == "drifted" and e.get("id"):
            out.append({"id": e["id"], "track": e.get("track", "?")})
    return sorted(out, key=lambda d: d["id"])


def _queued_ids(root: Path) -> set[str]:
    f = state_path(root, *FILE)
    ids = set()
    for line in f.read_text(errors="replace").splitlines() if f.exists() else ():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("id"):
            ids.add(rec["id"])
    return ids


def _resolved_ids(root: Path) -> set[str]:
    """Ids with a screening record: the queue's graduation signal (choices or a lazy check)."""
    ids = set()
    for name in ("choices.jsonl", "lazy.jsonl"):
        f = state_path(root, "slices", name)
        for line in f.read_text(errors="replace").splitlines() if f.exists() else ():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if name == "lazy.jsonl":
                if rec.get("id"):
                    ids.add(rec["id"])
            else:
                for k in ("screen", "skipped", "chosen"):
                    for s in rec.get(k) or ():
                        if isinstance(s, dict) and s.get("id"):
                            ids.add(s["id"])
                        elif isinstance(s, str):
                            ids.add(s)
    return ids


def record(root: str | Path, items: list[dict], ref: str | None = None) -> dict:
    """Queue drifted slices awaiting graduation; ids already queued are skipped, never duplicated.

    Returns ``{"file", "queued", "skipped"}`` (id lists). Mechanical: no judgement, no refusal.
    """
    root = Path(root)
    seen = _queued_ids(root)
    queued = [d for d in items if d.get("id") and d["id"] not in seen]
    skipped = sorted({d["id"] for d in items if d.get("id") and d["id"] in seen})
    if queued:
        f = state_path(root, *FILE)
        f.parent.mkdir(parents=True, exist_ok=True)
        now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with f.open("a") as fh:
            for d in queued:
                fh.write(json.dumps({"id": d["id"], "track": d.get("track", "?"),
                                     "ref": ref, "time": now}, sort_keys=True) + "\n")
    return {"file": str(state_path(root, *FILE)),
            "queued": [d["id"] for d in queued], "skipped": skipped}


def pending(root: str | Path) -> list[dict]:
    """Queued drift still awaiting graduation (newest record per id; resolved ids drop out)."""
    root = Path(root)
    f = state_path(root, *FILE)
    by_id: dict[str, dict] = {}
    for line in f.read_text(errors="replace").splitlines() if f.exists() else ():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("id"):
            by_id[rec["id"]] = {"id": rec["id"], "track": rec.get("track", "?"),
                                "ref": rec.get("ref"), "time": rec.get("time")}
    resolved = _resolved_ids(root)
    return sorted((r for i, r in by_id.items() if i not in resolved), key=lambda d: d["id"])

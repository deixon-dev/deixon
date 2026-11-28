"""Symptoms hunt: survey a tree, freeze a baseline snapshot, report slices.

The offered initial run: no diff, no intent needed. Builds the index, runs
``propose_slices``, saves the snapshot to the store (recording the git commit
when available), and reports counts plus the top slices. Reached through the
``hunt_symptoms`` MCP tool: a hunt offers findings, it never blocks.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from ..index.python import build_index
from .slices import propose_slices, scored_of, track_name
from .store import SpecStore


def git_commit(root: str | Path) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                           text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def hunt(root: str | Path, store: SpecStore, *, top: int = 10, patterns="default",
         history: bool = True) -> dict:
    """Survey ``root``, freeze the snapshot, and report. ``patterns=None``/``history=False``
    shrink the run for tests; the CLI surveys fully."""
    root = Path(root)
    index = build_index(root)
    proposals = propose_slices(index, root=root,
                               **({"patterns": None} if patterns is None else {}),
                               **({"history_root": None} if not history else {}))
    record = store.save_snapshot(root, proposals,
                                 meta={"kind": "hunt-baseline", "git_commit": git_commit(root)})
    snap = record["snapshot"]
    by_track: dict[str, int] = {}
    by_disposition: dict[str, int] = {}
    for p in scored_of(snap) + snap.get("pattern_proposals", []):
        t = track_name(p.get("track"))
        by_track[t] = by_track.get(t, 0) + 1
        d = p.get("disposition") or "unassigned"
        by_disposition[d] = by_disposition.get(d, 0) + 1
    shown = [{"id": p["id"], "rank": p.get("rank"), "score": round(p.get("score", 0.0), 3),
              "track": track_name(p.get("track")), "disposition": p.get("disposition", ""),
              "why": p.get("why", ""), "functions": p.get("functions", [])[:5],
              "actions": [a.get("action", a) if isinstance(a, dict) else a
                          for a in (p.get("actions") or [])]}
             for p in scored_of(snap)[:top]]
    return {"fingerprint": record["fingerprint"], "engine_version": record["engine_version"],
            "git_commit": record["meta"].get("git_commit"), "total": snap.get("total", len(shown)),
            "by_track": by_track, "by_disposition": by_disposition, "top": shown}

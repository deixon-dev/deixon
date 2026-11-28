"""Standing merge-gate BLOCKs, and the person's override.

``gate_change`` records every verdict here. A BLOCK stands until a later PASS over the
same diff clears it, or the person overrides it (``override_block``: elicitation only,
mirroring ``waivers.record_waiver``). ``workflow_done`` refuses while a BLOCK stands:
re-run the gate on the current diff, or get the person's yes.

Append-only JSON lines in ``blocks.jsonl``: verdict records and override records.
``standing`` replays them: a BLOCK per diff sha, cleared by a same-sha PASS or by any
later override.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ..errors import Refusal
from ..layout import state_path


class BlockRefused(Refusal):
    """A block record was refused: an override needs the person's yes."""


def _read(root: str | Path) -> list[dict]:
    try:
        text = state_path(root, "blocks.jsonl").read_text()
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _append(root: str | Path, record: dict) -> dict:
    path = state_path(root, "blocks.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def record(root: str | Path, diff_sha: str, verdict: str, reasons: list[str],
           baseline: str) -> dict:
    """Record a gate verdict over ``diff_sha``. A PASS clears a standing BLOCK on the
    same diff; anything else appends. Returns the record plus the standing BLOCKs."""
    rec = _append(root, {"record": "verdict", "diff_sha": diff_sha, "verdict": verdict,
                         "reasons": list(reasons), "baseline": baseline, "at": time.time()})
    return {**rec, "standing": standing(root)}


def standing(root: str | Path) -> list[dict]:
    """The BLOCKs no PASS or override has cleared: one per diff sha, oldest first."""
    held: dict[str, dict] = {}
    for rec in _read(root):
        if rec.get("record") == "override":
            held.clear()
        elif rec.get("record") == "verdict" and rec.get("verdict") == "BLOCK":
            held.setdefault(rec.get("diff_sha", ""), rec)
        elif rec.get("record") == "verdict" and rec.get("verdict") == "PASS":
            held.pop(rec.get("diff_sha", ""), None)
    return [held[k] for k in sorted(held)]


def has_verdicts(root: str | Path) -> bool:
    """Whether the gate ran here at all (any verdict on record)."""
    return any(r.get("record") == "verdict" for r in _read(root))


def gate_waived(root: str | Path) -> bool:
    """Whether the person waived the E2 gate requirement (an override that cleared
    nothing because no verdict existed yet)."""
    return any(r.get("record") == "override" and r.get("waived_gate") for r in _read(root))


def override(root: str | Path, reason: str, decided_by: dict) -> dict:
    """Record the person's override of every standing BLOCK — or, with none standing
    on an E2 run the gate never ran on, a waiver of the gate requirement.
    ``decided_by`` must be the person's elicitation accept record; anything else is
    refused, never recorded."""
    if not isinstance(decided_by, dict) or decided_by.get("action") != "accept":
        raise BlockRefused("an override needs the person's yes (an elicitation record with "
                           "action=accept); an agent cannot override alone")
    if not str(reason).strip():
        raise BlockRefused("an override needs a reason: why the BLOCKs stand down")
    cleared = standing(root)
    if not cleared:
        from ..refine.begin import read_entry
        entry = read_entry(root) or {}
        if entry.get("entry") == "E2" and not has_verdicts(root) and not gate_waived(root):
            return _append(root, {"record": "override", "reason": str(reason).strip(),
                                  "decided_by": decided_by, "cleared": [], "waived_gate": True,
                                  "at": time.time()})
        raise BlockRefused("no BLOCK stands here: nothing to override")
    return _append(root, {"record": "override", "reason": str(reason).strip(),
                          "decided_by": decided_by,
                          "cleared": [c.get("diff_sha", "") for c in cleared],
                          "at": time.time()})

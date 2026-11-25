"""Refutation memory: a proposal settled earlier carries its evidence into the next run.

It annotates only: no rank, order, screen, bar or verdict changes.

**What counts as settled.** A ``falsified`` screen verdict recorded by ``choose_slices`` in ``choices.jsonl``.
This is the verdict after any second read (a second read that disagrees turns it back into a survivor). The
latest record for a proposal wins, so a later ``survivor`` verdict unsettles it. Withdrawn findings and refuted
confirmations are not keyed by proposal, so they are not sources yet.

**Bound to the code.** Each proposal carries ``code_hash``: the SHA-256 over the sorted names and source digests
of its functions, its writers and its container callers. A name the index lacks counts as ``absent``.
``choose_slices`` stores each screened proposal's hash in the record (``code_hashes``). An annotation is:

- ``settled``, ``code_hash_matches: true``: the same code was read and falsified before; the reason is shown;
- ``settled``, ``lapsed: true``: falsified before, but the code under it has changed since. Read it as new;
- ``settled``, ``code_hash_matches: null``: falsified in a record written before code hashes existed, so whether
  the code changed is unknown.

Nothing is written by this module. The ledger is a view over ``choices.jsonl`` (one home per fact).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def code_hash(index, p) -> str:
    """The proposal's code identity: names and source digests of everything it involves."""
    names = set(getattr(p, "functions", None) or [])
    for ws in (getattr(p, "writers", None) or {}).values():
        names.update(ws or [])
    names.update((getattr(p, "container_callers", None) or {}).keys())
    for cs in (getattr(p, "container_callers", None) or {}).values():
        names.update(cs or [])
    syms = getattr(index, "symbols", {}) or {}
    pairs = sorted((n, (syms[n].digest if n in syms and syms[n].digest else "absent")) for n in names)
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:16]


def screen_history(root: str | Path) -> dict[str, dict]:
    """The latest screen verdict per proposal id across ``choices.jsonl``: {verdict, reason, at, code_hash}."""
    from .slices import slices_dir
    p = slices_dir(root) / "choices.jsonl"
    out: dict[str, dict] = {}
    if not p.is_file():
        return out
    for line in p.read_text().splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        hashes = rec.get("code_hashes") or {}
        for s in rec.get("screen") or []:
            if not isinstance(s, dict) or "id" not in s:
                continue
            out[s["id"]] = {"verdict": s.get("verdict"), "reason": s.get("reason", ""), "at": rec.get("time"),
                            "code_hash": hashes.get(s["id"])}
    return out


def annotate(root: str | Path | None, index, proposals) -> dict:
    """Set ``code_hash`` on every proposal, and ``settled`` on those an earlier screen falsified. Returns counts."""
    hist = screen_history(root) if root is not None else {}
    counts = {"settled": 0, "lapsed": 0, "unbound": 0}
    for p in proposals:
        p.code_hash = code_hash(index, p)
        h = hist.get(p.id)
        if not h or h["verdict"] != "falsified":
            continue
        ann = {"kind": "screen-falsified", "reason": h["reason"], "at": h["at"],
               "by": "an earlier screen (the agent's reading, recorded by choose_slices)"}
        if h["code_hash"] is None:
            ann["code_hash_matches"] = None
            counts["unbound"] += 1
        elif h["code_hash"] == p.code_hash:
            ann["code_hash_matches"] = True
            counts["settled"] += 1
        else:
            ann.update({"code_hash_matches": False, "lapsed": True, "was_code_hash": h["code_hash"]})
            counts["lapsed"] += 1
        p.settled = ann
    return counts


def note(counts: dict) -> str | None:
    """One line for the proposals' ``sources`` (None when nothing was settled)."""
    if not any(counts.values()):
        return None
    return (f"{counts['settled']} proposal(s) an earlier screen falsified on unchanged code, {counts['lapsed']} "
            f"whose code changed since (read as new), {counts['unbound']} falsified before code hashes were "
            f"recorded (change unknown); annotation only: no rank or bar changes")

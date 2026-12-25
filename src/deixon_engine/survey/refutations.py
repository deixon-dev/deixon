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

The owed feed (``owed_due``) is the same kind of view, one home wider: owed below-screen skips from earlier
runs plus lapsed settlements, oldest first, five per track per run, the page turning once per run that recorded
a choice. ``propose_slices`` surfaces it
at the run's start; ``next_sweep_modules`` lists it beside its modules.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from ..errors import StateTreeRefused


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


# ------------------------------------------------------------------ the owed feed


def choices_records(root: str | Path) -> list[dict]:
    """The parsed ``choices.jsonl`` records in write order; a malformed line is skipped like ``screen_history``."""
    from .slices import slices_dir
    p = slices_dir(root) / "choices.jsonl"
    if not p.is_file():
        return []
    out = []
    for line in p.read_text().splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _record_epoch(rec: dict) -> float:
    """The record's ``time`` as epoch seconds; missing or unparseable reads as 0.0 (oldest debt first)."""
    try:
        moment = dt.datetime.strptime(str(rec.get("time") or ""), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return 0.0
    return moment.timestamp()


def run_started_at(root: str | Path) -> float | None:
    """The current run's start (``entry.json``'s ``at``), or None when no entry was recorded.

    The run boundary the owed feed reads: debt older than this is from an earlier run. A malformed entry
    record is refused by ``read_entry`` itself, never read as no entry; an entry whose clock is unreadable
    is refused here for the same reason.
    """
    from ..refine.begin import read_entry
    entry = read_entry(root)
    if entry is None:
        return None
    at = entry.get("at")
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        raise StateTreeRefused("entry.json's at is not a clock reading (a number); repair or remove it")
    return float(at)


def _proposal_tracks(root: str | Path, proposals) -> dict[str, str]:
    """Proposal id -> track: the live proposals first, then the saved ``proposals.json``.

    A save that cannot be read means no track information, not no debt, so it is skipped."""
    from .slices import slices_dir, track_name
    tracks = {}
    for p in proposals or []:
        if isinstance(p, dict) and p.get("id") and p.get("track"):
            tracks[p["id"]] = track_name(p["track"])
    try:
        saved = slices_dir(root) / "proposals.json"
        body = json.loads(saved.read_text()) if saved.is_file() else {}
    except ValueError:
        body = {}
    if isinstance(body, dict):
        for key in ("scored_proposals", "pattern_proposals", "sequential_proposals",
                    "structural_proposals", "proposals", "init_proposals"):
            for p in body.get(key) or []:
                if isinstance(p, dict) and p.get("id") and p["id"] not in tracks:
                    tracks[p["id"]] = track_name(p.get("track"))
    return tracks


def saved_lapsed(root: str | Path, index) -> list[dict]:
    """The lapse source for callers without live proposals (``next_sweep_modules``), rebuilt from the saved
    ``proposals.json`` and a fresh index: each falsified proposal whose current code identity differs from the
    recorded one, as ``{id, settled: {lapsed: True, reason}}``. Unbound settlements (falsified before code
    hashes existed) are not lapsed, matching ``annotate``."""
    from types import SimpleNamespace

    from .slices import slices_dir
    hist = screen_history(root)
    falsified = {i: h for i, h in hist.items() if h["verdict"] == "falsified" and h["code_hash"]}
    if not falsified:
        return []
    try:
        saved = slices_dir(root) / "proposals.json"
        body = json.loads(saved.read_text()) if saved.is_file() else {}
    except ValueError:
        return []
    if not isinstance(body, dict):
        return []
    out, seen = [], set()
    for key in ("scored_proposals", "pattern_proposals", "sequential_proposals",
                "structural_proposals", "proposals", "init_proposals"):
        for p in body.get(key) or []:
            if not isinstance(p, dict) or p.get("id") not in falsified or p["id"] in seen:
                continue
            seen.add(p["id"])
            shape = SimpleNamespace(functions=p.get("functions"), writers=p.get("writers"),
                                    container_callers=p.get("container_callers"))
            if code_hash(index, shape) != falsified[p["id"]]["code_hash"]:
                out.append({"id": p["id"], "settled": {"lapsed": True,
                                                      "reason": falsified[p["id"]]["reason"]}})
    return out


def _run_key(idx: int, rec: dict):
    """The run a choice record belongs to: its ``run_at`` (the run's ``entry.json`` start, stamped by
    ``choose_slices``), or the record itself when it carries none (written before the stamp, or outside a run)."""
    at = rec.get("run_at")
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        return ("run", float(at))
    return ("record", idx)


def _runs_since(records: list[dict], first: int, run_start: float | None) -> int:
    """How many earlier runs recorded a choice from record ``first`` on: the rotation's clock.

    Records of the current run (``run_at`` equal to ``run_start``, or for an unstamped record a time at or after
    it) do not count, so every call inside one run shows the same page; the next run counts this one."""
    keys = set()
    for idx in range(max(first, 0), len(records)):
        rec = records[idx]
        key = _run_key(idx, rec)
        if run_start is not None:
            current = key[1] >= run_start if key[0] == "run" else _record_epoch(rec) >= run_start
            if current:
                continue
        keys.add(key)
    return len(keys)


def owed_due(root: str | Path, proposals=(), *, run_start: float | None = None) -> list[dict]:
    """The owed feed: owed skips plus lapsed settlements, oldest first, five per track per run, rotating.

    An owed skip is a ``skipped`` entry with ``below_screen: true`` whose record predates the run (``entry.json``'s
    ``at``, or ``run_start`` when given; without either, every owed skip is due) and which no later record chose
    or screened. Below-budget and explicit skips were examined, so they are not debt, and one clears an earlier
    below-screen debt for the same id. A debt first owed in an earlier run stays due when this run re-owes it
    below the screen again. A lapsed settlement is a
    proposal the ``proposals`` annotations mark ``settled.lapsed``; ``proposals`` are the current annotated
    proposal dicts (the live ranking at propose time, ``saved_lapsed`` at sweep time).

    Each track surfaces its oldest-owed first, at most the floor quota (5) per run; the page advances one per
    earlier run that recorded a choice since the track's oldest due item (runs are told apart by the ``run_at``
    stamp ``choose_slices`` writes), so runs rotate through the debt instead of surfacing the same five forever,
    however many choose calls a run makes. Every call inside one run shows the same page; a run that records
    no choice does not turn it. Membership is latest-word-wins (a choice or a screen verdict clears the
    debt); age is first-word-wins (a debt re-owed every run still ages from its first owing, so the page keeps
    turning). Returns ``[{id, track, why, since, at, reasons}]``: ``why`` names the applicable halves
    (``owed-skip``, ``lapsed-settlement``), ``since`` orders oldest first, ``reasons`` carries each half's
    recorded reason. An id found in neither the proposals nor the save reads track ``unknown``.
    Reads ``choices.jsonl``, ``entry.json`` and ``proposals.json``; writes nothing.
    """
    from .slices import FLOOR_QUOTA
    records = choices_records(root)
    if run_start is None:
        run_start = run_started_at(root)
    owed: dict[str, dict] = {}            # id -> latest word is an owed skip: its first owing plus its latest
    for idx, rec in enumerate(records):
        at, since = rec.get("time"), _record_epoch(rec)
        for c in rec.get("chosen") or []:
            if isinstance(c, dict) and c.get("id"):
                owed.pop(c["id"], None)
        for s in rec.get("screen") or []:
            if isinstance(s, dict) and s.get("id"):
                owed.pop(s["id"], None)
        for k in rec.get("skipped") or []:
            if isinstance(k, dict) and k.get("id") and not k.get("below_screen"):
                owed.pop(k["id"], None)       # an explicit or below-budget skip was examined: not debt
            elif isinstance(k, dict) and k.get("id"):
                prev = owed.get(k["id"])
                first = (prev["first_idx"], prev["first_since"], prev["first_at"]) if prev else (idx, since, at)
                owed[k["id"]] = {"first_idx": first[0], "first_since": first[1], "first_at": first[2],
                                 "since": since, "reason": k.get("reason", "")}
    if run_start is not None:             # debt first owed in an earlier run, even when this run re-owed it
        owed = {i: o for i, o in owed.items() if o["first_since"] < run_start}
    falsified: dict[str, dict] = {}       # id -> latest screen verdict is falsified, with its first falsifying
    for idx, rec in enumerate(records):
        at, since = rec.get("time"), _record_epoch(rec)
        for s in rec.get("screen") or []:
            if not isinstance(s, dict) or not s.get("id"):
                continue
            if s.get("verdict") == "falsified":
                prev = falsified.get(s["id"])
                first = (prev["first_idx"], prev["first_since"], prev["first_at"]) if prev else (idx, since, at)
                falsified[s["id"]] = {"first_idx": first[0], "first_since": first[1], "first_at": first[2]}
            else:
                falsified.pop(s["id"], None)
    lapsed: dict[str, str] = {}
    for p in proposals or []:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str):
            continue
        settled = p.get("settled") or {}
        if isinstance(settled, dict) and settled.get("lapsed"):
            lapsed[p["id"]] = settled.get("reason", "")
    due: dict[str, dict] = {}
    for i, o in owed.items():
        due[i] = {"idx": o["first_idx"], "since": o["first_since"], "at": o["first_at"],
                  "why": ["owed-skip"], "reasons": {"owed-skip": o["reason"]}}
    for i, reason in sorted(lapsed.items()):
        f = falsified.get(i)
        fidx, fsince, fat = ((f["first_idx"], f["first_since"], f["first_at"]) if f
                             else (len(records), 0.0, None))
        d = due.get(i)
        if d is None:
            due[i] = {"idx": fidx, "since": fsince, "at": fat,
                      "why": ["lapsed-settlement"], "reasons": {"lapsed-settlement": reason}}
        else:
            if (fsince, fidx) < (d["since"], d["idx"]):
                d["idx"], d["since"], d["at"] = fidx, fsince, fat
            d["why"].append("lapsed-settlement")
            d["reasons"]["lapsed-settlement"] = reason
    for d in due.values():
        d["why"].sort()
    tracks = _proposal_tracks(root, proposals)
    groups: dict[str, list[tuple[str, dict]]] = {}
    for i, d in due.items():
        groups.setdefault(tracks.get(i, "unknown"), []).append((i, d))
    out = []
    for track in sorted(groups):
        items = sorted(groups[track], key=lambda kv: (kv[1]["since"], kv[0]))
        pages = (len(items) + FLOOR_QUOTA - 1) // FLOOR_QUOTA
        first = min(d["idx"] for _, d in items)
        page = (_runs_since(records, first, run_start) - 1) % pages
        for i, d in items[page * FLOOR_QUOTA:(page + 1) * FLOOR_QUOTA]:
            out.append({"id": i, "track": track, "why": d["why"], "since": d["since"],
                        "at": d["at"], "reasons": d["reasons"]})
    return out

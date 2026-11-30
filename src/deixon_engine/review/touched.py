"""The slice proposals a change touches, in every track.

A proposal ranked below the screen is unscreened, not ruled out; a change to its code is when looking at it is
cheapest. ``touched_proposals`` proposes slices on the head tree (Python through the index, Java and Go through
their extractors; no history; the scored, pattern and sequential tracks) and returns every proposal whose functions,
writers,
container callers or init readers include a symbol the change touched (the review's ``touched_symbols``, by
digest). Each entry says how the change touches it ("writes its state" when a touched function writes the slice's
state, else "in its functions") and the proposal's status in the head tree's ``choices.jsonl`` (the newest record
wins; a lazy check in ``lazy.jsonl`` overrides it). The list is ordered unscreened first, then "writes its state", then track rank and id; the global ranking is
not changed. It flags, never judges: the lazy check is what looks.

Given the base tree's proposals, a head proposal none of whose state
items any base proposal covers (in any track) is flagged too, as "new with this change", with no ``touched_by``. A
change that only adds an execution context reaching unchanged code (a new pool calling an old method) touches none of
the proposal's functions, yet made the race.
"""
from __future__ import annotations

import json
from pathlib import Path
from ..layout import state_path

WRITES, CALLS = "writes its state", "in its functions"
NEW = "new with this change: no proposal before it covers its state"
NAMED = "named"                                                            # lazy_check(proposal=) outside the flags


def _statuses(root: Path, lazy: bool = True) -> dict[str, str]:
    """Proposal id -> its status in ``.deixon/slices/choices.jsonl``, the newest record winning; with ``lazy``,
    a lazy check's verdict (``lazy.jsonl``) overrides it. A headless run's drift queue (``drift.jsonl``) applies
    first, so any screening record overrides ``drift-queued``."""
    out: dict[str, str] = {}
    dq = state_path(root, "slices", "drift.jsonl")
    for line in (dq.read_text(errors="replace").splitlines() if dq.exists() else []):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("id"):
            out[rec["id"]] = "drift-queued"
    f = state_path(root, "slices", "choices.jsonl")
    for line in (f.read_text(errors="replace").splitlines() if f.exists() else []):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        seen: dict[str, str] = {}
        for s in rec.get("screen") or ():
            seen[s["id"]] = f"screened: {s.get('verdict', '?')}"
        for s in rec.get("skipped") or ():
            seen[s["id"]] = f"skipped: {s.get('reason', '')}"
        for s in rec.get("chosen") or ():
            seen[s["id"]] = "chosen"
        out.update(seen)
    if not lazy:
        return out
    lazy = state_path(root, "slices", "lazy.jsonl")         # a lazily checked slice, the newest record winning
    for line in (lazy.read_text(errors="replace").splitlines() if lazy.exists() else []):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("id"):
            out[rec["id"]] = f"lazy-checked: {rec.get('class', '?')}"
    return out


def base_proposals(root: str | Path, index) -> list[dict] | None:
    """The base tree's proposals, for ``touched_proposals``; None when they cannot be made (the review goes on,
    with no proposal flagged new)."""
    try:
        return _proposals(Path(root), index)
    except Exception:
        return None


def head_proposals(root: str | Path, index) -> list[dict]:
    """Every track's proposals for a tree, as ``touched_proposals`` reads them (the review caches these)."""
    return _proposals(Path(root), index)


def _proposals(root: Path, index) -> list[dict]:
    from ..survey.slices import propose_slices, scored_of, sequential_of
    lang = getattr(index, "language", "python")
    if lang == "java":
        from ..index.java import java_inputs as _inputs
    elif lang == "go":      # Go proposes from the extractor, as Java does
        from ..index.go import go_inputs as _inputs
    elif lang == "node":    # Node proposes from the extractor, as Java/Go do
        from ..index.node import node_inputs as _inputs
    elif lang == "lean":    # Lean proposes from the extractor, as the rest do
        from ..index.lean import lean_inputs as _inputs
    else:
        _inputs = None
    if _inputs is not None:
        inp = _inputs(root)
        res = propose_slices(inp.index, facts=inp.facts, patterns=lambda ix: inp.patterns,
                             census_risk=inp.census_risk, root=str(root), history_root=None, limit=None)
    else:
        res = propose_slices(index, root=str(root), history_root=None, limit=None)
    d = res.to_dict()
    return scored_of(d) + d.get("pattern_proposals", []) + sequential_of(d) + d.get("structural_proposals", [])


def touched_proposals(head_root: str | Path, head_index, touched, proposals: list[dict] | None = None,
                      base_proposals: list[dict] | None = None) -> dict:
    """``{"proposals": [...], "note": str}``: the head tree's proposals the touched symbols reach (module docstring).
    ``proposals`` is a list to use instead of proposing on the head tree (the parent's, cached).
    ``base_proposals``: the base tree's, so the proposals new with the change are flagged too."""
    head_root = Path(head_root)
    tset = set(touched)
    if not tset:
        return {"proposals": [], "note": "the change touches no symbol"}
    try:
        props = proposals if proposals is not None else _proposals(head_root, head_index)
    except Exception as e:                     # the review goes on without the flags, and says why
        return {"proposals": [], "note": f"proposals unavailable on the head tree: {type(e).__name__}: {e}"}
    status = _statuses(head_root)
    seen = None if base_proposals is None else {x for p in base_proposals for x in p.get("state") or ()}
    base_hash = None if base_proposals is None else {p["id"]: p.get("code_hash") for p in base_proposals}
    out = []
    for p in props:
        writers = {w for ws in (p.get("writers") or {}).values() for w in ws}
        callers = {c for cs in (p.get("container_callers") or {}).values() for c in cs}
        readers = {r for rs in (p.get("readers") or {}).values() for r in rs}
        hit = sorted(tset & (set(p.get("functions") or ()) | writers | callers | readers))
        new = not hit and seen is not None and bool(p.get("state")) and not set(p["state"]) & seen
        if not hit and not new:
            continue
        how = (WRITES if tset & writers else CALLS) if hit else NEW
        out.append(_entry(p, hit, how, status, origin(p, how, base_hash)))
    out.sort(key=lambda x: (x["status"] != "unscreened", _ORDER[x["how"]], x["track_rank"], x["id"]))
    n_new = sum(1 for x in out if x["how"] == NEW)
    vanished = []
    if base_proposals is not None:
        # a base structural proposal whose class the change touches but head no
        # longer proposes at all (breaking the joint write removed the evidence). Class-level,
        # so regroups do not false-fire; structural only (temporal regroups routinely).
        head_struct = {(p.get("structure") or {}).get("class") for p in props
                       if p.get("track") == "structural"}
        touched_classes = {t.rsplit(".", 1)[0] for t in tset} | set(tset)
        for p in base_proposals:
            if p.get("track") != "structural":
                continue
            cls = (p.get("structure") or {}).get("class")
            if cls and cls not in head_struct and any(c == cls or c.startswith(cls + ".")
                                                      for c in touched_classes):
                vanished.append({"class": cls, "base_track_rank": p.get("track_rank"),
                                 "base_score": p.get("score"), "id": p.get("id")})
    return {"proposals": out,
            "vanished": sorted(vanished, key=lambda v: (v["base_track_rank"] or 0, v["class"])),
            "note": f"{len(out) - n_new} of {len(props)} proposal(s) on the head tree involve a touched symbol"
                    + (f"; {n_new} new with this change" if n_new else "")
                    + (f"; {len(vanished)} vanished with this change" if vanished else "")
                    + ("" if seen is not None else " (base proposals not compared: new ones are not flagged)")}


_ORDER = {WRITES: 0, NEW: 1, CALLS: 2, NAMED: 3}


def origin(p: dict, how: str, base_hash: dict | None) -> str | None:
    """Whose risk a touched proposal is.

    - ``introduced``: new with this change;
    - ``touched``: the base has it, but the change edits its code (its ``code_hash`` differs), or the base has
      no proposal with this id (the change regrouped it);
    - ``pre-existing``: the base has it with the same code (the change reaches it only through readers).

    None when the base's proposals are unknown."""
    if how == NEW:
        return "introduced"
    if base_hash is None:
        return None
    if p["id"] in base_hash and base_hash[p["id"]] and base_hash[p["id"]] == p.get("code_hash"):
        return "pre-existing"
    return "touched"


def _entry(p: dict, hit: list, how: str, status: dict, origin: str | None = None) -> dict:
    from ..survey.slices import track_name
    e = {"id": p["id"], "track": track_name(p.get("track")), "rank": p["rank"],
         "track_rank": p.get("track_rank", p["rank"]), "state": p.get("state", []),
         "functions": p.get("functions", []), "meta_patterns": p.get("meta_patterns", []),
         "properties": p.get("properties", []), "touched_by": hit, "how": how,
         "status": status.get(p["id"], "unscreened")}
    if origin is not None:
        e["origin"] = origin
    return e


def named_proposal(head_root: str | Path, head_index, proposal: str) -> dict | None:
    """A head proposal by id, as a flag entry with ``how`` "named", for ``lazy_check(proposal=)`` when no flag
    holds it."""
    p = next((x for x in _proposals(Path(head_root), head_index) if x["id"] == proposal), None)
    return None if p is None else _entry(p, [], NAMED, _statuses(Path(head_root)))

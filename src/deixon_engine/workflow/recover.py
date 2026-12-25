"""E0 requirement recovery (S1) and stub disposition (the E0 approve gate).

Confirmed code-mode properties become numbered requirement stubs for the person
to accept (worded in their words) or drop (with a reason). Recovery persists
``.deixon/workflow/recovered.json``: stub ids are stable across runs (new
findings take the next number), dispositions survive re-recovery, and stubs
whose finding was withdrawn go stale. The E0 approve gate (``carry.carry_gate``)
refuses while any stub is undisposed, refuses an accepted stub whose
confirming spec:cfg pair is not among the approved golden pairs, and refuses
while any finding in force has no covering ``check_report_draft`` pass
(``review/prose.drafts_unsubmitted``).
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..errors import Refusal

CONFIRMED = ("bug", "deterministic defect")


class StubRefused(Refusal):
    """A stub disposition was refused: unknown or stale stub, a corrupt record, no person's yes."""


def _stub_key(row: dict) -> str:
    ident = [str(row.get(k) or "") for k in ("title", "subject", "property", "status", "catalogue")]
    return hashlib.sha1("|".join(ident).encode()).hexdigest()[:16]


def _file_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def _finding_rows(root: Path) -> tuple[list[tuple], int]:
    """Live finding rows with their positions, plus the non-withdrawal count.

    Each live row is (state, file_index, legacy, row): file_index counts
    non-withdrawal rows within the file (FindingLog numbering, which
    withdrawals reference); legacy equals it now that one file holds them.
    """
    from ..layout import STATE
    live, count = [], 0
    rows = _file_rows(root / STATE / "findings.jsonl")
    withdrawn = {r["withdraws"] for r in rows
                 if r.get("record") == "withdrawal" and isinstance(r.get("withdraws"), int)}
    idx = -1
    for r in rows:
        if r.get("record") == "withdrawal":
            continue
        idx += 1
        count += 1
        if idx in withdrawn:
            continue
        live.append((STATE, idx, idx, r))
    return live, count


def recovered_path(root: str | Path) -> Path:
    from ..layout import state_path
    return state_path(Path(root), "workflow", "recovered.json")


def load_recovered(root: str | Path) -> dict:
    """The persisted stub record, or an empty one when recovery never ran."""
    p = recovered_path(root)
    if not p.is_file():
        return {"stubs": {}}
    try:
        rec = json.loads(p.read_text())
    except (OSError, ValueError) as exc:
        raise StubRefused(f"the recovered record {p} is corrupt ({exc}); repair it, or delete it "
                          f"and run recover_requirements again (stubs return undisposed)") from None
    if not isinstance(rec, dict) or not isinstance(rec.get("stubs"), dict):
        raise StubRefused(f"the recovered record {p} is corrupt (no stubs map); repair it, or delete "
                          f"it and run recover_requirements again (stubs return undisposed)")
    return rec


def _write_record(root: Path, rec: dict) -> None:
    p = recovered_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")


def _max_r(rec: dict) -> int:
    out = 0
    for st in rec["stubs"].values():
        rid = str(st.get("id") or "")
        if rid.startswith("R") and rid[1:].isdigit():
            out = max(out, int(rid[1:]))
    return out


def _draft_sentence(f: dict) -> str:
    from ..catalogue import by_id
    try:
        summary = by_id(str(f.get("catalogue", ""))).summary
    except Exception:            # noqa: BLE001 - unknown catalogue id: fall back to the title
        summary = ""
    return f"{f.get('subject', 'the system')}: {summary}" if summary \
        else str(f.get("title", "a confirmed property holds"))


def _public(stub: dict) -> dict:
    out = {k: stub[k] for k in ("id", "sentence", "refs", "source", "status") if k in stub}
    for k in ("wording", "reason", "decided_by", "at"):
        if stub.get(k) is not None:
            out[k] = stub[k]
    return out


def recover_requirements(root: str | Path) -> dict:
    """Draft numbered requirement stubs from the confirmed findings log, persisting the
    record (stable ids, surviving dispositions, stale flags) under workflow/recovered.json."""
    root = Path(root)
    live, count = _finding_rows(root)
    rec = load_recovered(root)
    by_key = rec["stubs"]
    seen: set[str] = set()
    next_n = _max_r(rec) + 1
    for state, fidx, legacy, r in live:
        if r.get("status") not in CONFIRMED:
            continue
        key = _stub_key(r)
        seen.add(key)
        source = {"finding": legacy, "state": state, "file_index": fidx, "key": key,
                  "status": r.get("status"), "property": r.get("property")}
        refs = [r["subject"]] if r.get("subject") else []
        if key in by_key:
            by_key[key].update(sentence=_draft_sentence(r), refs=refs, source=source, stale=False)
        else:
            by_key[key] = {"id": f"R{next_n}", "sentence": _draft_sentence(r), "refs": refs,
                           "source": source, "status": "undisposed", "stale": False}
            next_n += 1
    for key, st in by_key.items():
        if key not in seen:
            st["stale"] = True
    _write_record(root, rec)
    stubs = sorted([_public(s) for s in by_key.values() if not s.get("stale")],
                   key=lambda s: int(s["id"][1:]))
    return {"stubs": stubs, "recovered": len(stubs), "skipped": count - len(stubs)}


def stub_info(root: str | Path, stub: str) -> dict:
    """The recovered stub this disposition would decide (key, id, sentence, status). Refuses
    an unknown stub, and a stale one (its finding was withdrawn: nothing to dispose)."""
    rec = load_recovered(root)
    want = str(stub).strip().upper()
    for key, st in rec["stubs"].items():
        if st.get("id") == want:
            if st.get("stale"):
                raise StubRefused(f"stub {want} went stale (its finding was withdrawn); nothing to dispose")
            return {"key": key, **st}
    known = sorted(s["id"] for s in rec["stubs"].values() if not s.get("stale"))
    raise StubRefused(f"unknown stub {stub!r}: dispose one of "
                      f"{known or 'none (run recover_requirements first)'}")


def _decided(decided_by: dict) -> None:
    if not isinstance(decided_by, dict) or decided_by.get("action") != "accept":
        raise StubRefused("a disposition needs the person's yes (an elicitation record with "
                          "action=accept); an agent cannot dispose alone")


def accept_recovered(root: str | Path, stub: str, wording: str, decided_by: dict) -> dict:
    """Record the person's acceptance of one stub, worded in their words. Re-disposing
    (accept after drop or back) is allowed: the latest person's yes stands."""
    _decided(decided_by)
    info = stub_info(root, stub)
    if not str(wording).strip():
        raise StubRefused("accepting a stub needs its wording: the requirement in the person's words")
    root = Path(root)
    rec = load_recovered(root)
    st = rec["stubs"][info["key"]]
    st.update(status="accepted", wording=str(wording).strip(), decided_by=decided_by, at=time.time())
    st.pop("reason", None)
    _write_record(root, rec)
    return _public(st)


def drop_recovered(root: str | Path, stub: str, reason: str, decided_by: dict) -> dict:
    """Record the person's drop of one stub with its reason. A dropped stub needs no
    guarding property; re-disposing later is allowed."""
    _decided(decided_by)
    info = stub_info(root, stub)
    if not str(reason).strip():
        raise StubRefused("dropping a stub needs a reason: why this requirement stays out")
    root = Path(root)
    rec = load_recovered(root)
    st = rec["stubs"][info["key"]]
    st.update(status="dropped", reason=str(reason).strip(), decided_by=decided_by, at=time.time())
    st.pop("wording", None)
    _write_record(root, rec)
    return _public(st)


def stub_proof(root: str | Path, stub: dict) -> tuple[tuple[str, str] | None, str]:
    """The confirming spec:cfg basenames proving this stub, or (None, why not).

    The stub's source names its finding row; the row names its static
    confirmation; the confirmation names its spec:cfg. A row that moved or
    differs fails the key check: the append-only log changed underneath.
    """
    from ..layout import STATE
    root = Path(root)
    src = stub["source"]
    if src.get("state") != STATE:
        return None, f"stub source names an unknown state folder {src.get('state')!r}"
    rows = [r for r in _file_rows(root / src["state"] / "findings.jsonl")
            if r.get("record") != "withdrawal"]
    if not isinstance(src.get("file_index"), int) or src["file_index"] >= len(rows):
        return None, "the finding log changed under this stub (its row is gone)"
    row = rows[src["file_index"]]
    if _stub_key(row) != src.get("key"):
        return None, "the finding log changed under this stub (its row differs)"
    cid = row.get("confirmation") or row.get("confirmation_id")
    if cid:
        confs = _file_rows(root / src["state"] / "confirmations.jsonl")
        conf = next((c for c in reversed(confs) if c.get("id") == cid), None)
        if conf is None:
            return None, f"confirmation {cid} is not recorded"
        if not conf.get("spec") or not conf.get("cfg"):
            return None, (f"confirmation {cid} predates spec linkage: re-confirm its spec:cfg "
                          f"statically, supersede the finding, and dispose the new stub — or drop this one")
        return (Path(str(conf["spec"])).name, Path(str(conf["cfg"])).name), ""
    if row.get("reproduction") or row.get("reproduction_id"):
        return None, ("the finding is linked to a reproduction, not a static confirmation "
                      "(pre-static scope): re-confirm statically and supersede, or drop")
    return None, "the finding cites neither a confirmation nor a reproduction"

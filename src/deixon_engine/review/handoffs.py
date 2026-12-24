"""Handed-off interface re-checks: out-of-clone clients awaiting re-check, tracked.

When a review finds a changed or deleted interface, the re-checks it cannot run itself
(clients outside this clone) are handed off as open items: ``record`` files them in
``slices/handoffs.jsonl`` (the post-commit hook files each review's), ``pending`` lists
the ones still open, and a re-check outcome carried back into this tree
(``record_recheck``) resolves one out. The outcome cannot yet be filed by an agent:
no tool, hook or CLI calls ``record_recheck``, so an item an agent hands off stays in
``pending`` until that entry point exists. WARN + bookkeeping only: nothing here refuses,
and a lagging pin never blocks the review — it escalates to a ``stale_pins`` WARN line
in the review result instead.

A pin is stale when it is not the provider's current version (``is_stale``: digest
compare — versions are content digests, unordered). The current version follows the
head interface, not only the tree record: it is the digest of the head interface text
(the digest ``publish_interface`` would record), so an interface edited without a
republish is current at its edited text. Such a row is marked an unpublished interface
edit (``unpublished`` + ``published_version`` on the handoff row; the WARN line says
so), and a pin equal to the stale record version warns. The handoff id carries the head
digest too, so a second unpublished edit after a resolution opens a new item instead
of reading as already resolved. A deleted interface stales every pin. In-clone clients are never stale-flagged: their re-check runs for
real, so a WARN would double-report it.

Unrelated to the concurrency handoffs in ``security/facts.py`` and the S2 hand-off
package in ``workflow/handoff.py``: those move bodies between executors and agents,
this tracks re-checks owed across clones.

``pending``'s return shape is the F14 resume block's input contract and stays stable:
a list sorted by id of ``{"id", "provider", "client", "pin", "new_version", "ref",
"time"}`` (``new_version`` None when the interface was deleted).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ..layout import state_path

FILE = ("slices", "handoffs.jsonl")
RECHECKS = ("slices", "client_rechecks.jsonl")


def handoff_id(provider: str, client: str, pin: str, new_version: str | None) -> str:
    """The open item's id: provider + client + pin + new-interface digest (``deleted``
    when the interface was deleted and no new digest exists)."""
    return f"{provider}|{client}|{pin}|{new_version or 'deleted'}"


def is_stale(pin: str, current_version: str | None) -> bool:
    """Whether ``pin`` is superseded: anything but the provider's current version
    (digest compare), and everything when the interface was deleted (None)."""
    return current_version is None or pin != current_version


def is_unpublished(current_version: str | None, published_version: str | None) -> bool:
    """Whether the head interface text differs from the tree record's version: edited
    without a republish. Unknown on either side (deleted, no record) is not an edit."""
    return current_version is not None and published_version is not None \
        and current_version != published_version


def handoff_rows(provider: str, current_version: str | None, clients: dict[str, str],
                 published_version: str | None = None) -> list[dict]:
    """One open item per out-of-clone client: id, provider, client, pin, new_version.

    ``current_version`` is the head interface text's digest; ``published_version`` the
    tree record's. When they differ (an unpublished interface edit) each row also carries
    ``unpublished: True`` and ``published_version``; the id and ``new_version`` follow
    the head text either way.

    ``clients`` maps client -> pinned version, already filtered to out-of-clone
    (the review filters by clone membership; this module never sees the index).
    Sorted by client, so the review's rows read deterministically."""
    edit = is_unpublished(current_version, published_version)
    rows = []
    for client, pin in sorted(clients.items()):
        row = {"id": handoff_id(provider, client, pin, current_version), "provider": provider,
               "client": client, "pin": pin, "new_version": current_version}
        if edit:
            row["unpublished"] = True
            row["published_version"] = published_version
        rows.append(row)
    return rows


def stale_lines(provider: str, current_version: str | None, clients: dict[str, str],
                published_version: str | None = None) -> list[str]:
    """The review's ``stale_pins`` WARN lines for the lagging clients among ``clients``.

    ``current_version`` is the head interface text's digest; when it differs from
    ``published_version`` (the tree record's) the line names the unpublished interface
    edit, and a pin equal to the published version still warns.

    Each keeps the `` (pins `` infix the out-of-clone lines use, so the report side's
    client parser keeps working if it ever pairs these lines."""
    edit = is_unpublished(current_version, published_version)
    out = []
    for client, pin in sorted(clients.items()):
        if not is_stale(pin, current_version):
            continue
        if current_version is None:
            out.append(f"{client} (pins {pin}) pins {provider}'s deleted interface; "
                       f"re-check what replaces it")
        elif edit:
            out.append(f"{client} (pins {pin}) pins a {provider} interface with an unpublished "
                       f"interface edit (head text {current_version}, published {published_version}); "
                       f"re-check against the head interface")
        else:
            out.append(f"{client} (pins {pin}) pins a superseded {provider} interface "
                       f"(now {current_version}); re-check against the new interface")
    return out


def collect(review: dict) -> list[dict]:
    """The review's handed-off re-checks: id + provider/client/pin/new_version each, sorted by id."""
    out = []
    for e in review.get("handoffs") or ():
        if isinstance(e, dict) and e.get("id"):
            out.append({"id": e["id"], "provider": e.get("provider"), "client": e.get("client"),
                        "pin": e.get("pin"), "new_version": e.get("new_version")})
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
    """Ids with a carried-back re-check outcome: the queue's graduation signal."""
    f = state_path(root, *RECHECKS)
    ids = set()
    for line in f.read_text(errors="replace").splitlines() if f.exists() else ():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("handoff"):
            ids.add(rec["handoff"])
    return ids


def record(root: str | Path, items: list[dict], ref: str | None = None) -> dict:
    """Queue handed-off re-checks awaiting their outcome; ids already queued are skipped, never duplicated.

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
                fh.write(json.dumps({"id": d["id"], "provider": d.get("provider"),
                                     "client": d.get("client"), "pin": d.get("pin"),
                                     "new_version": d.get("new_version"),
                                     "ref": ref, "time": now}, sort_keys=True) + "\n")
    return {"file": str(state_path(root, *FILE)),
            "queued": [d["id"] for d in queued], "skipped": skipped}


def record_recheck(root: str | Path, handoff: str, outcome: dict,
                   *, client: str | None = None, provider: str | None = None,
                   version: str | None = None) -> dict:
    """File a carried-back re-check outcome for ``handoff``: the other clone re-checked
    and sent its outcome here, so the open item resolves out of ``pending``.

    ``outcome`` is the carried-back summary (opaque here); ``client``/``provider``/
    ``version`` name who re-checked what. Appends always — resolution is set
    membership, so a second outcome for one handoff changes nothing. Never refuses.

    No entry point calls this yet (no tool, hook or CLI): the outcome cannot yet be
    filed by an agent. Only a direct Python call files one.
    """
    root = Path(root)
    f = state_path(root, *RECHECKS)
    f.parent.mkdir(parents=True, exist_ok=True)
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with f.open("a") as fh:
        fh.write(json.dumps({"handoff": handoff, "outcome": outcome, "client": client,
                             "provider": provider, "version": version,
                             "time": now}, sort_keys=True) + "\n")
    return {"file": str(f), "handoff": handoff}


def pending(root: str | Path) -> list[dict]:
    """Handed-off re-checks still awaiting their outcome (newest record per id; resolved ids drop out).

    Return shape (stable for the F14 resume block): a list sorted by id of ``{"id",
    "provider", "client", "pin", "new_version", "ref", "time"}``. ``new_version`` is
    None when the interface was deleted: the re-check then confirms the deletion's
    fallout, not a new digest.
    """
    root = Path(root)
    f = state_path(root, *FILE)
    by_id: dict[str, dict] = {}
    for line in f.read_text(errors="replace").splitlines() if f.exists() else ():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("id"):
            by_id[rec["id"]] = {"id": rec["id"], "provider": rec.get("provider"),
                                "client": rec.get("client"), "pin": rec.get("pin"),
                                "new_version": rec.get("new_version"),
                                "ref": rec.get("ref"), "time": rec.get("time")}
    resolved = _resolved_ids(root)
    return sorted((r for i, r in by_id.items() if i not in resolved), key=lambda d: d["id"])

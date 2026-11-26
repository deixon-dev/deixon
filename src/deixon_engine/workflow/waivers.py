"""Person-only waivers of @req carry-over .

A waiver excuses one specs-R obligation from the golden copy. It is recorded only
with the person's yes (an elicitation accept record); an agent's say-so is refused.
Waivers are fresh while specs-R's text stands: an S1 regeneration voids them, since
the waived words may have changed.
"""

from __future__ import annotations

import time
from pathlib import Path

from ..errors import Refusal
from .active import append_waiver, content_sha, load_active


class WaiverRefused(Refusal):
    """A waiver was refused: no person's yes, no active specs-R, or an unknown property."""


def waivable(root: str | Path, property: str) -> dict:
    """The @req obligation this waiver would excuse (name, req ids, module). Refuses
    with no active specs-R or an unknown property, before anyone is bothered."""
    from .carry import specs_r_obligations
    active = load_active(root)
    if active is None:
        raise WaiverRefused("no active specs-R: nothing to waive against")
    obligations = specs_r_obligations(active["module"], active["cfg"], active.get("alloy"))
    name = str(property).split(".")[-1]
    if name not in obligations:
        raise WaiverRefused(f"unknown @req property {property!r}: waive one of "
                            f"{sorted(obligations) or 'none (specs-R lists no @req obligations)'}")
    return {"name": name, **obligations[name]}


def record_waiver(root: str | Path, property: str, reason: str, decided_by: dict) -> dict:
    """Record the person's waiver of one @req obligation. ``decided_by`` must be the
    person's elicitation accept record; anything else is refused, never recorded."""
    if not isinstance(decided_by, dict) or decided_by.get("action") != "accept":
        raise WaiverRefused("a waiver needs the person's yes (an elicitation record with "
                            "action=accept); an agent cannot waive alone")
    info = waivable(root, property)
    name = info["name"]
    active = load_active(root)
    alloy = active.get("alloy")
    if not str(reason).strip():
        raise WaiverRefused("a waiver needs a reason: why this property stays out")
    return append_waiver(root, {"property": name, "reason": str(reason).strip(),
                                "decided_by": decided_by,
                                "module_sha": content_sha(active["module"]),
                                "alloy_sha": content_sha(alloy) if alloy else None,
                                "at": time.time()})


def record_recheck_waiver(root: str | Path, provider: str, version: str, decided_by: dict,
                          reason: str | None = None, client: str | None = None) -> dict:
    """Record the person's waiver of this tree's re-check against ``provider@version``
   : promotion may proceed for this version despite a failing or unknown
    re-check here. Same discipline as ``record_waiver``: ``decided_by`` must be the
    person's elicitation accept record, and the waiver is scoped to one version."""
    if not isinstance(decided_by, dict) or decided_by.get("action") != "accept":
        raise WaiverRefused("a re-check waiver needs the person's yes (an elicitation record with "
                            "action=accept); an agent cannot waive alone")
    return append_waiver(root, {"subject": "recheck", "provider": str(provider), "version": str(version),
                                "client": client, "reason": (reason or "").strip() or None,
                                "decided_by": decided_by, "at": time.time()})


def waiver_covers(record: dict, name: str, lang: str | None, want_sha: str | None) -> bool:
    """Whether a waiver record excuses this obligation at these specs-R bytes: it names the
    property and its sha for the obligation's language matches. Both carry_status and the
    open-questions check read through here, so the gate and the listing never disagree."""
    if str(record.get("property", "")).split(".")[-1] != name:
        return False
    have = record.get("alloy_sha") if lang == "alloy" else record.get("module_sha")
    return have is not None and want_sha is not None and have == want_sha

"""The prose gate: a submitted report draft, checked.

The person never reads Alloy or TLA+, so every report owes plain domain words — and a
quoted verdict must match the record. ``check_draft`` verifies a draft the agent
submits: no solver syntax leaks (``FORBIDDEN``), every declared exact phrase
(``must_contain``) is present, and every quoted finding (``quotes``) names a finding in
force whose recorded status matches the quote, with a cited confirmation id whose
recorded verdict a verdict quote must match. A pass is recorded in ``drafts.jsonl``
(an audit trail: no blessing consumes it yet).
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from ..layout import state_path

#: (pattern, what it is): solver syntax that must never reach the person.
FORBIDDEN = (
    (r"\$[A-Za-z0-9_]", "an Alloy atom ($0-style)"),
    (r"\|->", "a TLA+ maplet (|->)"),
    (r"\bReject\(", 'a solver verdict ("Reject(")'),
)


def check_draft(root: str | Path, kind: str, text: str,
                must_contain: list[str] | None = None,
                quotes: list[dict] | None = None) -> dict:
    """Check a report draft of ``kind``. ``must_contain`` lists the exact phrases the
    skill owes (verified present); ``quotes`` lists {"finding", "status"} pairs, each
    verified against a finding in force, with an optional "confirmation" id whose recorded
    verdict a "verdict" quote must match (a verdict needs its confirmation cited). A pass
    is recorded."""
    from ..repro import FindingLog
    reasons = []
    for pattern, what in FORBIDDEN:
        if re.search(pattern, text):
            reasons.append(f"the draft pastes {what}: say what a user would see instead")
    for phrase in must_contain or []:
        if phrase and phrase not in text:
            reasons.append(f"the draft must say {phrase!r} in those words")
    if quotes:
        log = FindingLog(root)
        findings = log.findings()
        by_index = {f["index"]: f for f in findings}
        by_title = {}
        for f in findings:
            by_title.setdefault(f.get("title", ""), f)
        for q in quotes:
            want = q.get("finding")
            hit = None
            if isinstance(want, int) and want in by_index:
                hit = by_index[want]
            elif isinstance(want, str) and want in by_title:
                hit = by_title[want]
            if hit is None:
                reasons.append(f"quote names no finding in force: {want!r}")
            elif str(q.get("status", "")).strip() != str(hit.get("status", "")).strip():
                reasons.append(f"quote misstates finding {want!r}: recorded "
                               f"{hit.get('status')!r}, quoted {q.get('status')!r}")
            cid = q.get("confirmation")
            if cid is None:
                if "verdict" in q:
                    reasons.append("quote gives a verdict with no confirmation id: cite the confirmation")
            else:
                conf = log.confirmation(cid)
                if conf is None:
                    reasons.append(f"quote names no confirmation in force: {cid!r}")
                elif "verdict" in q and str(q["verdict"]).strip() != str(conf.get("verdict", "")).strip():
                    reasons.append(f"quote misstates confirmation {cid!r}: recorded "
                                   f"{conf.get('verdict')!r}, quoted {q['verdict']!r}")
    passed = not reasons
    if passed:
        path = state_path(root, "drafts.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(json.dumps({"record": "pass", "kind": kind,
                                "phrases": len(must_contain or []),
                                "quotes": len(quotes or []), "at": time.time()},
                               sort_keys=True) + "\n")
    return {"pass": passed, "reasons": reasons}

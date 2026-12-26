"""The prose gate: a submitted report draft, checked.

The person never reads Alloy or TLA+, so every report owes plain domain words — and a
quoted verdict must match the record. ``check_draft`` verifies a draft the agent
submits: no solver syntax leaks (``FORBIDDEN``), every declared exact phrase
(``must_contain``) is present, and every quoted finding (``quotes``) names a finding in
force whose recorded status matches the quote, with a cited confirmation id whose
recorded verdict a verdict quote must match. A ``first-look`` draft owes the coverage
block last, byte for byte against live coverage (``require_coverage_block``). A pass is
recorded in ``drafts.jsonl`` with the finding ids its quotes cover (``covers``); the E0
approve gate refuses while a finding in force has no covering pass
(``drafts_unsubmitted``).
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from ..errors import Refusal
from ..layout import state_path

#: (pattern, what it is): solver syntax that must never reach the person.
FORBIDDEN = (
    (r"\$[A-Za-z0-9_]", "an Alloy atom ($0-style)"),
    (r"\|->", "a TLA+ maplet (|->)"),
    (r"\bReject\(", 'a solver verdict ("Reject(")'),
)

#: The draft kind carrying the whole-tree report: only it owes the coverage block.
FIRST_LOOK_KIND = "first-look"


class CoverageRefused(Refusal):
    """A ``first-look`` draft's trailing coverage block is missing or edited."""


def require_coverage_block(root: str | Path, text: str) -> None:
    """Raise unless the draft ends with the live coverage block: the marker line plus the
    canonical rendering of ``coverage(root)`` with no service, pasted unedited. A stale paste
    (coverage moved since) fails the same way an edited number does: re-paste ``report_block``."""
    from ..mcp.server import coverage_report
    from ..survey.coverage import COVERAGE_MARKER
    live = coverage_report(root)["report_block"]
    if COVERAGE_MARKER not in text:
        raise CoverageRefused(
            f"the draft owes the coverage block last ({COVERAGE_MARKER!r} plus the coverage "
            f"reply, unedited): paste the coverage reply's report_block (called with no service) "
            f"at the end and submit again")
    if text.rstrip("\n")[-len(live):] != live:
        raise CoverageRefused(
            "the trailing coverage block does not byte-match the live coverage reply: paste "
            "the coverage reply's report_block last, unedited (a block from an earlier call "
            "fails once coverage moves)")


def check_draft(root: str | Path, kind: str, text: str,
                must_contain: list[str] | None = None,
                quotes: list[dict] | None = None) -> dict:
    """Check a report draft of ``kind``. ``must_contain`` lists the exact phrases the
    skill owes (verified present); ``quotes`` lists {"finding", "status"} pairs, each
    verified against a finding in force, with an optional "confirmation" id whose recorded
    verdict a "verdict" quote must match (a verdict needs its confirmation cited). A
    ``first-look`` draft owes the coverage block last, byte for byte. A pass is recorded,
    with the finding ids its quotes cover."""
    from ..repro import FindingLog
    reasons = []
    for pattern, what in FORBIDDEN:
        if re.search(pattern, text):
            reasons.append(f"the draft pastes {what}: say what a user would see instead")
    for phrase in must_contain or []:
        if phrase and phrase not in text:
            reasons.append(f"the draft must say {phrase!r} in those words")
    if kind == FIRST_LOOK_KIND:
        try:
            require_coverage_block(root, text)
        except CoverageRefused as exc:
            reasons.append(str(exc))
    covers = set()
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
            else:
                covers.add(hit["index"])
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
                                "quotes": len(quotes or []), "covers": sorted(covers),
                                "at": time.time()},
                               sort_keys=True) + "\n")
    return {"pass": passed, "reasons": reasons}


def drafts_unsubmitted(root: str | Path) -> list[dict]:
    """Findings in force with no covering ``check_draft`` pass: each ``{"index", "title",
    "status"}``, in index order. A pass covers the finding ids its quotes resolved to, of
    any kind; a pass from before ``covers`` existed covers nothing (fail closed: re-submit).
    Withdrawn findings are not in force and never listed."""
    from ..repro import FindingLog
    covered = set()
    path = state_path(root, "drafts.jsonl")
    if path.is_file():
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise Refusal(f"drafts.jsonl line {n} is not JSON ({exc}): a record that cannot be "
                              f"read is refused, never dropped") from exc
            if rec.get("record") == "pass":
                covered.update(rec.get("covers") or [])
    return [{"index": f["index"], "title": f.get("title", ""), "status": f.get("status", "")}
            for f in FindingLog(root).findings() if f["index"] not in covered]

"""Caller-owned review judgments: contracts without moves.

Two narrow judgments the agent needs beside screening — comparing two
independent formalize readings requirement by requirement, triaging one
recorded finding against its attached evidence — each as a fixed prompt
version, a JSON output schema, and validation versioned as one (the judge
plan's versioning rule: a change that could flip a verdict MUST bump the
contract; new contracts start unknown to the calibration table and answer
flagged until measurement rows land).

Code-side only: these define, build and check the calls. No caller is migrated.
Finding triage judges finding records only: it never re-screens proposal text
(that would collide with the parked screening wiring).
"""

from __future__ import annotations

import re
import secrets

from ..judge import JudgeCall, JudgeRefused
from .slices import UNGROUNDED

#: hedge patterns: the shared set, plus the spaced spelling the shared
#: `single-?threaded` misses (same hedge, no evasion; the shared set itself is
#: a follow-up — widening it would rebump the screening contracts).
_HEDGE = UNGROUNDED + (re.compile(r"\bsingle\s+threaded\b", re.I),)

#: Comparing two formalize readings (brief + shape + validation, versioned as one).
COMPARISON_CONTRACT = "reading-comparison-v1"
#: Triaging one recorded finding (same versioning rule).
TRIAGE_CONTRACT = "finding-triage-v1"

#: comparison answers: per-requirement agree flags with reasons, plus an overall
#: verdict consistent with them.
COMPARISON_SCHEMA = {"type": "object", "required": ["nonce", "per_requirement", "overall"],
                     "properties": {"nonce": {"type": "string"},
                                    "per_requirement": {"type": "array"},
                                    "overall": {"type": "string", "enum": ["agree", "diverge"]}}}

#: triage answers: a disposition with cited evidence.
TRIAGE_SCHEMA = {"type": "object", "required": ["nonce", "disposition", "reason", "evidence_cites"],
                 "properties": {"nonce": {"type": "string"},
                                "disposition": {"type": "string",
                                                "enum": ["bug", "dud", "needs-evidence"]},
                                "reason": {"type": "string", "minLength": 1},
                                "evidence_cites": {"type": "array"}}}

#: the shared comparison rules, quoted into the brief below. Changing this text
#: MUST bump the comparison contract version (brief text versions with the contract).
_COMPARISON_RULES = (
    "For each requirement: agree when both readings allow and forbid the same situations for it; "
    "diverge with the differing situation quoted from each reading.\n"
    "Reason: what differs or matches — a requirement id with the situation each reading describes. "
    "Never hedge: \"library code\", \"single-threaded\", \"probably\", \"likely\", \"presumably\", "
    "\"assumed/assuming\" in a reason refuses the answer.\n"
    "Overall agree only when every requirement agrees; one divergence diverges the whole comparison."
)

#: the shared triage rules, quoted into the brief below. Changing this text
#: MUST bump the triage contract version (brief text versions with the contract).
_TRIAGE_RULES = (
    "Disposition bug when the attached evidence shows a real defect; dud when it rules one out; "
    "needs-evidence when neither follows from what is attached.\n"
    "Reason: what the evidence shows — cite it (an evidence ref, file, function, or line) for every "
    "claim. Never hedge: \"library code\", \"single-threaded\", \"probably\", \"likely\", \"presumably\", "
    "\"assumed/assuming\" in a reason refuses the answer.\n"
    "Judge the finding record and its evidence only: never re-screen proposal text."
)

#: finding fields a triage brief may carry (the record as FindingLog stores it:
#: evidence pointers are `reproduction` / `confirmation`, plus the `evidence`
#: level and `kind` the triage needs).
_TRIAGE_FIELDS = ("index", "title", "status", "subject", "property", "catalogue",
                  "reproduction", "confirmation", "evidence", "kind", "profile")


def _render_requirements(requirements: dict) -> str:
    return "\n".join(f"{rid}: {text}" for rid, text in requirements.items())


def _render_finding(finding: dict) -> str:
    lines = []
    for k in _TRIAGE_FIELDS:
        if finding.get(k) in (None, ""):
            continue
        lines.append(f"{k}: {finding[k]}")
    return "\n".join(lines)


def _render_evidence(evidence: dict) -> str:
    return "\n".join(f"--- {ref} ---\n{text}" for ref, text in evidence.items())


def comparison_brief(requirements: dict, reading_a: str, reading_b: str) -> dict:
    """The fixed comparison prompt: the requirements plus two independent readings.

    Returns ``{"brief", "nonce", "version"}``. The readings answer different brief
    nonces (each ``-- @reading <nonce>`` line identifies its own); this nonce names
    the comparison itself.
    """
    nonce = secrets.token_hex(6)
    brief = ("You are comparing two independent formalize readings of the same requirements: judge "
             "requirement by requirement whether they agree.\n\n" + _COMPARISON_RULES +
             "\n\nAnswer with JSON only:\n"
             f'{{"nonce": "{nonce}", "per_requirement": [{{"id": "R1", "agree": true|false, '
             '"reason": "..."}}], "overall": "agree|diverge"}}\n\n'
             f"Requirements:\n{_render_requirements(requirements)}\n\n"
             f"Reading A:\n{reading_a}\n\nReading B:\n{reading_b}\n")
    return {"brief": brief, "nonce": nonce, "version": COMPARISON_CONTRACT}


def triage_brief(finding: dict, evidence: dict) -> dict:
    """The fixed triage prompt: one finding record plus its attached evidence.

    Returns ``{"brief", "nonce", "version"}``. Finding records only: there is no
    proposal input by construction (see the module docstring).
    """
    nonce = secrets.token_hex(6)
    brief = ("You are triaging one recorded finding against its attached evidence: decide whether "
             "it is a bug, a dud, or needs more evidence.\n\n" + _TRIAGE_RULES +
             "\n\nAnswer with JSON only:\n"
             f'{{"nonce": "{nonce}", "disposition": "bug|dud|needs-evidence", "reason": "...", '
             '"evidence_cites": ["ref", ...]}}\n\n'
             f"Finding:\n{_render_finding(finding)}\n\nEvidence:\n{_render_evidence(evidence)}\n")
    return {"brief": brief, "nonce": nonce, "version": TRIAGE_CONTRACT}


def _hedge_error(reason: str, what: str) -> str | None:
    """Why a reason fails (hedges instead of citing evidence), or None."""
    for pat in _HEDGE:
        hit = pat.search(reason)
        if hit:
            return f"{what}: {hit.group(0)!r} is an unchecked assumption, not examined evidence: " \
                   f"say what was checked (a function, file, or line) or drop the claim"
    return None


def _reason_error(reason, what: str) -> str | None:
    """Why a reason fails (empty or hedged), or None."""
    if not isinstance(reason, str) or not reason.strip():
        return f"the {what} reason must be non-empty text"
    return _hedge_error(reason, f"the {what} reason")


def validate_comparison_output(output, nonce: str, requirement_ids) -> dict:
    """Validate a ``reading-comparison-v1`` answer, returning the cleaned record.

    ``requirement_ids`` are the ids the answer's entries must cover exactly once.
    """
    if requirement_ids is None or isinstance(requirement_ids, str):
        raise JudgeRefused("the comparison needs requirement ids to check coverage against; "
                           f"got {requirement_ids!r}")
    if not isinstance(output, dict):
        raise JudgeRefused(f"the comparison answer must be a mapping, got {output!r}")
    if output.get("nonce") != nonce:
        raise JudgeRefused(f"the comparison answer echoes nonce {output.get('nonce')!r}, want {nonce!r}")
    entries = output.get("per_requirement")
    if not isinstance(entries, list):
        raise JudgeRefused(f"the comparison per_requirement must be a list, got {entries!r}")
    cleaned = []
    for e in entries:
        if not isinstance(e, dict) or e.get("id") not in requirement_ids:
            raise JudgeRefused(f"the comparison entry ids must name requirements {sorted(requirement_ids)}; "
                               f"got {e!r}")
        if not isinstance(e.get("agree"), bool):
            raise JudgeRefused(f"the comparison entry for {e.get('id')!r} needs agree true|false; "
                               f"got {e.get('agree')!r}")
        err = _reason_error(e.get("reason"), f"comparison entry for {e.get('id')!r}")
        if err is not None:
            raise JudgeRefused(err)
        cleaned.append({"id": e["id"], "agree": e["agree"], "reason": e["reason"].strip()})
    ids = [e["id"] for e in cleaned]
    if len(set(ids)) != len(ids):
        raise JudgeRefused(f"the comparison judges each requirement once; got duplicate ids {sorted(ids)}")
    overall = output.get("overall")
    if overall not in ("agree", "diverge"):
        raise JudgeRefused(f"the comparison overall is 'agree' or 'diverge'; got {overall!r}")
    missing = sorted(set(requirement_ids) - set(ids))
    if overall == "agree" and missing:
        raise JudgeRefused(f"the comparison overall is 'agree' but {missing} were never judged: agree needs "
                           f"every requirement ({sorted(requirement_ids)})")
    if (overall == "agree") != all(e["agree"] for e in cleaned):
        raise JudgeRefused("the comparison overall must match its entries: 'agree' only when every "
                           f"requirement agrees; got {overall!r} for "
                           f"{[(e['id'], e['agree']) for e in cleaned]}")
    return {"per_requirement": cleaned, "overall": overall}


def validate_triage_output(output, nonce: str, evidence) -> dict:
    """Validate a ``finding-triage-v1`` answer, returning the cleaned record.

    ``evidence`` are the attached evidence refs every cite must name.
    """
    if evidence is None or isinstance(evidence, str):
        raise JudgeRefused(f"the triage needs attached evidence refs to check cites against; got {evidence!r}")
    if not isinstance(output, dict):
        raise JudgeRefused(f"the triage answer must be a mapping, got {output!r}")
    if output.get("nonce") != nonce:
        raise JudgeRefused(f"the triage answer echoes nonce {output.get('nonce')!r}, want {nonce!r}")
    disposition = output.get("disposition")
    if disposition not in ("bug", "dud", "needs-evidence"):
        raise JudgeRefused(f"the triage disposition is 'bug', 'dud' or 'needs-evidence'; "
                           f"got {disposition!r}")
    err = _reason_error(output.get("reason"), "triage")
    if err is not None:
        raise JudgeRefused(err)
    cites = output.get("evidence_cites")
    if not isinstance(cites, list) or any(not isinstance(c, str) for c in cites):
        raise JudgeRefused(f"the triage evidence_cites must be a list of evidence refs; got {cites!r}")
    if disposition in ("bug", "dud") and not cites:
        raise JudgeRefused(f"a '{disposition}' triage must cite attached evidence; got none "
                           f"(attached: {sorted(evidence)})")
    stray = sorted(set(cites) - set(evidence))
    if stray:
        raise JudgeRefused(f"the triage cites name evidence not attached: {stray}; attached: {sorted(evidence)}")
    return {"disposition": disposition, "reason": output["reason"].strip(), "evidence_cites": list(cites)}


def comparison_agrees(a: dict, b: dict) -> bool:
    """Whether two comparison answers agree: the nonce, the overall, and the per-id flags.

    Reasons are prose and may differ, but empty reasons never agree with anything.
    """
    if a.get("nonce") != b.get("nonce") or a.get("overall") != b.get("overall"):
        return False
    ma, mb = {}, {}
    for o, m in ((a, ma), (b, mb)):
        if not isinstance(o.get("per_requirement"), list):
            return False
        for e in o["per_requirement"]:
            if not isinstance(e, dict) or not str(e.get("reason", "")).strip():
                return False
            m[e.get("id")] = e.get("agree")
    return ma == mb


def triage_agrees(a: dict, b: dict) -> bool:
    """Whether two triage answers agree: the nonce, the disposition, and the cite set.

    Reasons may differ. Cite order does not matter.
    """
    if a.get("nonce") != b.get("nonce") or a.get("disposition") != b.get("disposition"):
        return False
    for o in (a, b):
        if not str(o.get("reason", "")).strip():
            return False
    ca, cb = a.get("evidence_cites"), b.get("evidence_cites")
    return isinstance(ca, list) and isinstance(cb, list) and set(ca) == set(cb)


def comparison_call(call_id: str, brief: dict, requirements: dict, reading_a: str, reading_b: str, *,
                    timeout_s: float = 120.0) -> JudgeCall:
    """A single-run ``reading-comparison-v1`` call (the harness may set agree/max_runs for consensus)."""
    return JudgeCall(call_id=call_id, prompt_version=COMPARISON_CONTRACT, prompt=brief["brief"],
                     schema=COMPARISON_SCHEMA,
                     input={"requirements": dict(requirements), "reading_a": reading_a,
                            "reading_b": reading_b},
                     timeout_s=timeout_s, compare=comparison_agrees)


def triage_call(call_id: str, brief: dict, finding: dict, evidence: dict, *,
                timeout_s: float = 120.0) -> JudgeCall:
    """A single-run ``finding-triage-v1`` call."""
    return JudgeCall(call_id=call_id, prompt_version=TRIAGE_CONTRACT, prompt=brief["brief"],
                     schema=TRIAGE_SCHEMA,
                     input={"finding": {k: finding.get(k) for k in _TRIAGE_FIELDS
                                        if finding.get(k) not in (None, "")},
                            "evidence": dict(evidence)},
                     timeout_s=timeout_s, compare=triage_agrees)

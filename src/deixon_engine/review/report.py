"""The review-report gate (item 5): the agent's plain-words sentences, checked.

``review_diff`` asks for one sentence per broken or restored property, in the person's
domain words, citing its scenario — and until now nothing checked that it exists. A
review report is the record the gate checks::

    {"review": {"base": ..., "head": ..., "service": ..., "profile": ...},
     "entries": [{"spec": ..., "property": ..., "effect": "breaks"|"restores",
                  "sentence": ..., "scenario": ...}]}

``check_review_report`` re-runs the review from the roots (hermetic: the agent's copy of
the output is never trusted) and ``check_report`` verifies, per entry: the property broke
or restored there; the scenario quotes the implication's counterexample scenario exactly;
a present claim is quoted in the sentence, and a missing one is said to be missing. An
empty scenario quotes empty (Alloy breaks carry no scenario until item 6 closes that
hole); the gate cannot demand what the review does not produce.
"""

from __future__ import annotations

from pathlib import Path


def _key(e: dict) -> tuple:
    return (e.get("spec"), e.get("property"), e.get("effect"))


def check_report(review_output: dict, report: dict) -> dict:
    """Check a review report against a review's implications. Pure: no trees touched."""
    reasons = []
    want = {_key(e): e for e in review_output.get("implications", [])}
    got = {}
    for e in report.get("entries", []):
        k = _key(e)
        if k in got:
            reasons.append(f"{k}: reported twice")
        got[k] = e
    for k in sorted(want, key=str):
        if k not in got:
            reasons.append(f"{k}: broken or restored with no sentence")
    for k in sorted(got, key=str):
        if k not in want:
            reasons.append(f"{k}: sentence for a property the review neither breaks nor restores")
    for k in sorted(set(want) & set(got), key=str):
        impl, entry = want[k], got[k]
        scenario = ((impl.get("counterexample") or {}).get("scenario") or "")
        if entry.get("scenario") != scenario:
            if scenario:
                reasons.append(f"{k}: scenario does not quote the implication's {scenario!r}")
            else:
                reasons.append(f"{k}: the implication carries no scenario; cite empty, never invent one")
        sentence = entry.get("sentence") or ""
        if not sentence.strip():
            reasons.append(f"{k}: empty sentence")
            continue
        if impl.get("claim_missing"):
            if "claim" not in sentence.lower():
                reasons.append(f"{k}: no claim was written; say so")
        elif (impl.get("claim") or "") not in sentence:
            reasons.append(f"{k}: sentence does not quote the claim")
    return {"pass": not reasons, "reasons": reasons}


def report_template(review_output: dict) -> dict:
    """The entry skeleton for a review: one entry per implication, sentences blank."""
    return {"entries": [{"spec": e.get("spec"), "property": e.get("property"),
                        "effect": e.get("effect"), "sentence": "",
                        "scenario": ((e.get("counterexample") or {}).get("scenario") or "")}
                       for e in review_output.get("implications", [])]}


def check_review_report(base_root: str | Path, head_root: str | Path, service: str,
                        report: dict, profile: str | None = None) -> dict:
    """The gate: re-run the review from the roots and check the report against it."""
    from .diff import review
    out = review(base_root, head_root, service=service, profile=profile)
    checked = check_report(out, report)
    checked["reviewed"] = {"breaks": out.get("breaks", []), "restores": out.get("restores", [])}
    return checked

"""Requirement <-> property provenance (slice d): the one block per change.

Every intent item maps to its falsifiable property binding and verdict, or is labelled
``unformalizable`` with the person's recorded yes (and contributes no property). Every finding — a
touched or affected slice, a broken or restored property — maps to the intent item that requests it,
or is labelled ``unrequested change``: never silently dropped, never guessed into an item it was not
requested by. The recorded gaps, questions and answers from the refinement loop (piece a) ride along
with their origins.

There is no separate report file: ``review_diff`` and ``gate_change`` carry this block in their output
(``provenance``), and ``review_diff``'s origins summary counts the ``unrequested change`` label the way
it counts the other finding origins. Slice (c)'s three-way side-effect line consumes that label; the
label and the map are what this module owns.
"""

from __future__ import annotations

from ..refine.analysis import origin_of
from ..refine.questions import QuestionLog
from ..survey.intent import item_verdict, person_accepted

#: The finding origin label (slice d) that slice (c) consumes: a finding no intent item requests.
UNREQUESTED_CHANGE = "unrequested change"


def requirement_property_map(items: list[dict]) -> dict[str, dict]:
    """Every intent item -> its property binding and verdict, or the unformalizable label.

    An item's verdict comes from its falsifiable property binding, never its own ``status`` string
    (``survey.intent.item_verdict``). An unformalizable item is shown with whether the person's
    recorded yes backs it, and contributes no property."""
    out: dict[str, dict] = {}
    for it in items:
        v = item_verdict(it)
        entry = {
            "id": it.get("id"),
            "status": it.get("status"),
            "property": it.get("property"),
            "verdict": v["verdict"],
            "checked": v["checked"],
            "reason": v["reason"],
            "unformalizable": it.get("status") == "unformalizable",
        }
        if entry["unformalizable"]:
            entry["person_accepted"] = person_accepted(it)
        out[it["id"]] = entry
    return out


def map_proposal(proposal: dict, items: list[dict],
                 grounds: dict[str, dict] | None = None) -> list[str]:
    """The intent items that request a touched/affected slice (a proposal finding).

    An item requests a slice when its structural grounding names that slice (the gate's
    ``ground_items`` result, or the stored ``grounding.slices``), or when one of the item's asserted
    catalogue properties is one the slice also carries. An empty list means no item requests it, and
    the finding is labelled ``unrequested change``."""
    pid = proposal.get("id")
    mapped: list[str] = []
    for it in items:
        if grounds is not None:
            by = (grounds.get(it["id"]) or {}).get("grounded_by", {}).get("slices", {})
            if pid in by:
                mapped.append(it["id"])
                continue
        if pid in ((it.get("grounding") or {}).get("slices") or []):
            mapped.append(it["id"])
            continue
        if pid and set(it.get("properties") or []) & set(proposal.get("properties") or []):
            mapped.append(it["id"])
            continue
    return sorted(set(mapped))


def map_implication(implication: dict, items: list[dict]) -> list[str]:
    """The intent items bound to a broken or restored property by their falsifiable binding.

    An implication names the property that broke or was restored; an item requests that property when
    its ``property.id`` names exactly it. An empty list means the finding is ``unrequested change``."""
    pid = implication.get("property")
    return sorted({it["id"] for it in items
                   if isinstance(it.get("property"), dict) and it["property"].get("id") == pid})


def _proposal_finding(proposal: dict, items: list[dict], grounds: dict[str, dict] | None) -> dict:
    mapped = map_proposal(proposal, items, grounds)
    entry = {"id": proposal.get("id"), "how": proposal.get("how"), "intent_items": mapped}
    if not mapped:
        entry["origin"] = UNREQUESTED_CHANGE
    return entry


def _implication_finding(implication: dict, items: list[dict]) -> dict:
    mapped = map_implication(implication, items)
    entry = {"spec": implication.get("spec"), "property": implication.get("property"),
             "effect": implication.get("effect"), "intent_items": mapped}
    if not mapped:
        entry["origin"] = UNREQUESTED_CHANGE
    return entry


def questions_provenance(root) -> dict[str, dict]:
    """The recorded gaps/questions/answers from piece (a), each with its origin.

    Read from the append-only ``questions.jsonl`` through ``QuestionLog``: existing logs read
    unchanged, and each question's origin is derived from its kind (``refine.analysis.origin_of``)."""
    out: dict[str, dict] = {}
    for qid, q in sorted(QuestionLog(root).questions().items()):
        out[qid] = {
            "id": qid,
            "kind": q.kind,
            "origin": origin_of(q.kind),
            "text": q.text,
            "requirement_ids": q.requirement_ids,
            "status": q.status,
            "answer": q.answer,
            "answered_via": q.answered_via,
            "elicitation": bool(q.elicitation),
        }
    return out


def provenance(items: list[dict], *, proposals: list[dict] | tuple = (),
               implications: list[dict] | tuple = (),
               grounds: dict[str, dict] | None = None,
               root: str | None = None) -> dict:
    """The one block per change (slice d): the requirement <-> property map, every finding mapped to
    an intent item or labelled ``unrequested change``, and the recorded questions with their origins."""
    return {
        "requirement_property_map": requirement_property_map(items),
        "findings": {
            "proposals": [_proposal_finding(p, items, grounds) for p in proposals],
            "implications": [_implication_finding(i, items) for i in implications],
        },
        "questions": questions_provenance(root) if root is not None else {},
    }

"""Intent records: prose-first feature/bug intent with asserted properties.

An intent item asserts catalogue properties the change must uphold; ``ground_items``
checks each asserted property against the affected slices' ``meta_patterns`` and
the matched bundles' properties. An item with at least one supported property is
groundable; anything else proceeds ONLY with an explicit per-item acceptance
record, else it stays blocked. Items asserting no properties cannot ground.
"""

from __future__ import annotations

from datetime import date

from ..catalogue import load as load_catalogue

KINDS = ("feature", "bugfix")
STATUSES = ("grounded", "accepted-ungrounded", "blocked")


def validate_intent(record: dict, known_ids: set[str] | None = None) -> list[str]:
    """Schema + consistency errors for an intent record; [] means valid.

    Statuses are checked structurally (grounded needs grounding refs, accepted
    needs an acceptance record, blocked needs a reason); whether a "grounded"
    claim holds is ``status_error`` with the item's ``ground_items`` result.
    """
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["intent record must be a mapping"]
    known = known_ids if known_ids is not None else {p.id for p in load_catalogue()}
    if record.get("kind") not in KINDS:
        errors.append(f"'kind' must be one of {KINDS}, got {record.get('kind')!r}")
    if not isinstance(record.get("prose"), str) or not record["prose"].strip():
        errors.append("'prose' must be a non-empty string (feature description or bug ref + text)")
    items = record.get("items")
    if not isinstance(items, list) or not items:
        return errors + ["'items' must be a non-empty list"]
    seen: set[str] = set()
    for i, it in enumerate(items):
        where = f"item #{i}"
        if not isinstance(it, dict):
            errors.append(f"{where}: expected mapping")
            continue
        iid = it.get("id")
        if not isinstance(iid, str) or not iid.strip():
            errors.append(f"{where}: 'id' must be a non-empty string")
            continue
        where = f"item '{iid}'"
        if iid in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(iid)
        if not isinstance(it.get("text"), str) or not it["text"].strip():
            errors.append(f"{where}: 'text' must be a non-empty string")
        for pid in it.get("properties") or []:
            if pid not in known:
                errors.append(f"{where}: unknown catalogue id '{pid}'")
        status = it.get("status")
        if status not in STATUSES:
            errors.append(f"{where}: 'status' must be one of {STATUSES}, got {status!r}")
            continue
        if status == "grounded":
            g = it.get("grounding") or {}
            if not g.get("slices") and not g.get("bundles"):
                errors.append(f"{where}: grounded items need grounding.slices and/or grounding.bundles")
        elif status == "accepted-ungrounded":
            a = it.get("acceptance") or {}
            if not a.get("by"):
                errors.append(f"{where}: accepted items need acceptance.by")
            try:
                date.fromisoformat(str(a.get("date")))
            except ValueError:
                errors.append(f"{where}: acceptance.date {a.get('date')!r} is not an ISO date")
        else:
            if not it.get("reason"):
                errors.append(f"{where}: blocked items need a reason")
    return errors


def ground_items(items: list[dict], slice_patterns: dict[str, list[str]],
                 bundle_properties: dict[str, list[str]]) -> dict[str, dict]:
    """Ground each item's asserted properties against slice and bundle vocabularies.

    ``slice_patterns``: slice id -> its meta-pattern ids; ``bundle_properties``:
    bundle id -> its property ids. Returns item id -> {supported, unsupported,
    grounded_by: {slices, bundles}}. An item with no asserted properties is
    ungroundable (both lists empty).
    """
    out = {}
    for it in items:
        supported: list[str] = []
        by_slices: dict[str, list[str]] = {}
        by_bundles: dict[str, list[str]] = {}
        for pid in it.get("properties") or []:
            sl = sorted(s for s, pats in slice_patterns.items() if pid in pats)
            bu = sorted(b for b, props in bundle_properties.items() if pid in props)
            if sl or bu:
                supported.append(pid)
                for s in sl:
                    by_slices.setdefault(s, []).append(pid)
                for b in bu:
                    by_bundles.setdefault(b, []).append(pid)
        asserted = list(it.get("properties") or [])
        out[it["id"]] = {"supported": supported,
                         "unsupported": [p for p in asserted if p not in supported],
                         "grounded_by": {"slices": by_slices, "bundles": by_bundles}}
    return out


def person_accepted(item: dict) -> bool:
    """Whether an accepted-ungrounded item carries the
    person's accepting elicitation record (``acceptance.decided_by``, written by ``accept_intent_item``)."""
    rec = (item.get("acceptance") or {}).get("decided_by")
    return isinstance(rec, dict) and rec.get("action") == "accept" and bool(rec.get("request_id"))


def status_error(item: dict, ground: dict) -> str | None:
    """Does a "grounded" status hold against the item's ``ground_items`` result? And does an "accepted-ungrounded"
    status carry the person's yes?"""
    if item.get("status") == "grounded" and not ground.get("supported"):
        return f"item '{item.get('id')}': grounded but no asserted property is supported"
    if item.get("status") == "accepted-ungrounded" and not person_accepted(item):
        by = (item.get("acceptance") or {}).get("by")
        return (f"item '{item.get('id')}': accepted-ungrounded by {by!r} with no record of the person's yes: "
                "accept_intent_item asks them")
    return None

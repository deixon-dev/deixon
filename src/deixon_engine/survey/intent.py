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
STATUSES = ("grounded", "accepted-ungrounded", "blocked", "unformalizable")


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
        if "requirements" in it and not (isinstance(it.get("requirements"), str)
                                         and it["requirements"].strip()):
            errors.append(f"{where}: 'requirements' must be a non-empty string (the refined delta document)")
        if "property" in it:
            if (err := _property_binding_error(it.get("property"))):
                errors.append(f"{where}: {err}")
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
        elif status == "unformalizable":
            if not it.get("reason"):
                errors.append(f"{where}: unformalizable items need a reason (what no checker can falsify)")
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


def _property_binding_error(prop) -> str | None:
    """The falsifiable property binding's schema error, or None when it is well-formed. An item with no
    binding is unrefined, not invalid: the gate reports it, never silently assumes it."""
    if not isinstance(prop, dict):
        return "'property' must be a mapping (the falsifiable binding)"
    if not isinstance(prop.get("id"), str) or not prop["id"].strip():
        return "'property.id' must be a non-empty string (the falsifiable property)"
    if prop.get("kind") not in ("bugfix", "feature"):
        return f"'property.kind' must be 'bugfix' or 'feature', got {prop.get('kind')!r}"
    for key in ("base", "head"):
        if key in prop and not isinstance(prop[key], dict):
            return f"'property.{key}' must be a mapping when present"
    return None


def _witness_ok(witness) -> bool:
    """A feature witness must be a run/falsifiable assert or a trace exercising the new step: a mapping
    whose ``trace`` is a non-empty list of states. A bare note string, ``True``, an empty trace, or any
    other truthy value is not a witness and reads BLOCK, never PASS."""
    return isinstance(witness, dict) and isinstance(witness.get("trace"), list) and bool(witness["trace"])


def item_verdict(item: dict) -> dict:
    """PASS/BLOCK for one intent item, from its falsifiable property binding — never from the item's own
    ``status`` string. A bug-fix item passes only when its property is violated at base and clean at head; a
    feature item only when clean at head with a witness (a vacuous hold is not a witness). An item with no
    binding reads BLOCK ``unrefined``; a binding with no verdict reads BLOCK ``unverified``; an
    unformalizable item is declared not-checked and contributes no property. Never PASS without a verdict."""
    if item.get("status") == "unformalizable":
        return {"verdict": "not-checked", "checked": False,
                "reason": "unformalizable: declared, contributes no property"}
    prop = item.get("property")
    if not isinstance(prop, dict) or not prop.get("id"):
        return {"verdict": "BLOCK", "checked": False,
                "reason": "unrefined: no falsifiable property binding"}
    kind = prop.get("kind")
    base = prop["base"] if isinstance(prop.get("base"), dict) else {}
    head = prop["head"] if isinstance(prop.get("head"), dict) else {}
    if kind == "bugfix":
        fails_at_base = base.get("fails")
        holds_at_head = head.get("holds")
        if fails_at_base is None or holds_at_head is None:
            return {"verdict": "BLOCK", "checked": False,
                    "reason": "unverified: its property has no base/head verdict"}
        if fails_at_base is True and holds_at_head is True:
            return {"verdict": "PASS", "checked": True,
                    "reason": f"violated at base and clean at head ({prop.get('id')})"}
        return {"verdict": "BLOCK", "checked": True,
                "reason": f"not violated-at-base and clean-at-head (base fails={fails_at_base}, "
                         f"head holds={holds_at_head})"}
    if kind == "feature":
        holds_at_head = head.get("holds")
        if holds_at_head is None:
            return {"verdict": "BLOCK", "checked": False,
                    "reason": "unverified: its property has no verdict at head"}
        has_witness = _witness_ok(head.get("witness"))
        if holds_at_head is True and has_witness:
            return {"verdict": "PASS", "checked": True,
                    "reason": f"clean at head with a witness ({prop.get('id')})"}
        if holds_at_head is True and not has_witness:
            return {"verdict": "BLOCK", "checked": True,
                    "reason": "holds at head but has no witness: a run/falsifiable assert or a trace, "
                             "not a vacuous hold or a bare note"}
        return {"verdict": "BLOCK", "checked": True,
                "reason": f"not clean at head (head holds={holds_at_head})"}
    return {"verdict": "BLOCK", "checked": False,
            "reason": f"its property names no known kind (bugfix|feature), got {kind!r}"}


def person_accepted(item: dict) -> bool:
    """Whether an accepted-ungrounded item carries the
    person's accepting elicitation record (``acceptance.decided_by``, written by ``accept_intent_item``)."""
    rec = (item.get("acceptance") or {}).get("decided_by")
    return isinstance(rec, dict) and rec.get("action") == "accept" and bool(rec.get("request_id"))


def status_error(item: dict, ground: dict) -> str | None:
    """Does a "grounded" status hold against the item's ``ground_items`` result? And does an "accepted-ungrounded"
    or "unformalizable" status carry the person's yes?"""
    if item.get("status") == "grounded" and not ground.get("supported"):
        return f"item '{item.get('id')}': grounded but no asserted property is supported"
    if item.get("status") == "accepted-ungrounded" and not person_accepted(item):
        by = (item.get("acceptance") or {}).get("by")
        return (f"item '{item.get('id')}': accepted-ungrounded by {by!r} with no record of the person's yes: "
                "accept_intent_item asks them")
    if item.get("status") == "unformalizable" and not person_accepted(item):
        return (f"item '{item.get('id')}': unformalizable with no record of the person's yes: "
                "accept_intent_item asks them")
    return None

"""Golden guard: ranking + renderer (structural tier).

Turns a canonical before/after diff (``guard/canonical.py``) plus re-verified property
verdicts into a severity-ranked, human-readable change report:

- BLOCKING: a golden property held before and fails now. (Curated
  properties only; the mechanical corpus has none.)
- WARN: a slice is new in the after-state, or an existing slice gained a
  writer. New shared-state surface deserves eyes before depth exists.
- FYI: modelled behaviour drifted (readers/writers changed shape) or a
  slice vanished. One collapsed line each; never blocks.

English first, implementation pinpoint second (the dotted state and the
function names, exactly as the code names them). Silent when empty.
"""

from .canonical import canonical_diff, canonical_proposals, function_bodies  # noqa: F401

TIERS = ("blocking", "warn", "fyi")
FYI_COLLAPSE_AFTER = 5


def _writers_by_state(props: list[dict]) -> dict:
    out: dict[tuple, set] = {}
    for p in props:
        k = tuple(sorted(p.get("state") or ()))
        s = out.setdefault(k, set())
        for ws in (p.get("writers") or {}).values():
            s |= set(ws)
    return out


def rank_items(cd: dict, before_props: list[dict], after_props: list[dict],
               prop_results: list[dict] | None = None) -> list[dict]:
    """Severity-ranked report items for one before/after pair."""
    items: list[dict] = []
    for r in prop_results or ():
        if r["parent"] and not r["fix"]:
            items.append({"tier": "blocking", "state": [r["state"]],
                          "change": "property",
                          "detail": f"golden property {r['kind']} held before this change and fails now"})
    wb = _writers_by_state(before_props)
    wa = _writers_by_state(after_props)
    for k in cd.get("new_keys", []):
        items.append({"tier": "warn", "state": list(k), "change": "new-slice",
                      "detail": "new slice in the after-state; no golden yet, "
                                "review before it earns depth"})
    details = cd.get("changed_details") or {}
    for k in cd.get("changed_keys", []):
        key = tuple(k)
        added = sorted(wa.get(key, set()) - wb.get(key, set()))
        if added:
            items.append({"tier": "warn", "state": list(k), "change": "new-writer",
                          "detail": f"new writer {', '.join(added)} writes this state"})
        else:
            items.append({"tier": "fyi", "state": list(k), "change": "drift",
                          "detail": details.get("|".join(k))
                          or "modelled behaviour drifted (writers/readers changed shape)"})
    for k in cd.get("vanished_keys", []):
        items.append({"tier": "fyi", "state": list(k), "change": "vanished-slice",
                      "detail": "slice present before, absent now"})
    order = {t: i for i, t in enumerate(TIERS)}
    return sorted(items, key=lambda i: (order[i["tier"]], i["state"]))


def render(subject: str, items: list[dict]) -> str:
    """English + implementation pinpoint, one line per item (FYI collapsed)."""
    if not items:
        return f"{subject}: no temporal or structural change in modelled slices."
    lines = [subject]
    shown_fyi = 0
    fyi = [i for i in items if i["tier"] == "fyi"]
    for i in items:
        state = ", ".join(i["state"])
        if i["tier"] == "fyi":
            shown_fyi += 1
            if shown_fyi > FYI_COLLAPSE_AFTER:
                continue
            lines.append(f"  FYI      {state} — {i['detail']}")
        elif i["tier"] == "warn":
            lines.append(f"  WARN     {state} — {i['detail']}")
        else:
            lines.append(f"  BLOCKING {state} — {i['detail']}")
    if len(fyi) > FYI_COLLAPSE_AFTER:
        lines.append(f"  FYI      … and {len(fyi) - FYI_COLLAPSE_AFTER} further drifted slice(s), collapsed")
    return "\n".join(lines)


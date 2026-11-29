"""Skeleton baselines for the proposals a change touches, regenerated on demand.

Generation is deterministic within a run and proposal ids are content-stable, so instead of
storing baselines the review regenerates every flagged proposal's skeleton on both trees and
diffs: shape drift the proposal code_hash cannot see (deployment, locks, scaffold inputs), in
spec terms. Only flagged proposals cost anything: untouched, pre-existing proposals regenerate
identically by construction. Entries appear only when there is something to say; silence means
identical. Structural proposals are skipped: Alloy baselines follow the TLA tripwire.
"""

from __future__ import annotations

import difflib
import re

#: unified-diff lines kept per proposal; the tripwire names drift, it does not print specs.
DIFF_CAP = 120


def _module_name(pid: str) -> str:
    """A stable TLA module name derived from the proposal id (same both sides by construction)."""
    return "Slice_" + re.sub(r"\W", "_", pid)


def _skeleton(index, proposal: dict, model) -> str:
    """One proposal's skeleton text. Bundle-independent on purpose (``bundle=()`` scopes to the
    chosen modules): the same derivation both sides, so diffs reflect code drift only. No
    temporal answers (byte-identical without them when none apply); the deployment model rides
    along so deployment-driven shape drift shows."""
    from ..skeleton.tla import generate
    sk = generate(index, (), model, functions=list(proposal.get("functions") or ()),
                  state=list(proposal.get("state") or ()), module=_module_name(proposal["id"]))
    return sk.text


def _diff(base_text: str, head_text: str) -> list[str]:
    lines = list(difflib.unified_diff(base_text.splitlines(), head_text.splitlines(), lineterm=""))
    if len(lines) > DIFF_CAP:
        lines = lines[:DIFF_CAP] + [f"... ({len(lines) - DIFF_CAP} more lines)"]
    return lines


def attach_skeletons(entries: list[dict], head_props: list[dict], base_props: list[dict] | None,
                     base, head, base_model, head_model) -> None:
    """Attach ``skeleton`` comparisons to touched-proposal entries, in place.

    ``shape`` is "drifted" (with a capped unified diff), "identical" (code moved, shape stable:
    digest-only drift), or "new" (no base proposal with this id). Entries stay untouched when the
    origin is pre-existing and the shape is identical, and everything is skipped when the base
    proposals are unknown. A skeleton that cannot be generated is reported, never fatal.
    """
    if base_props is None:
        return                          # touched_proposals already says the base was not compared
    base_by_id = {p["id"]: p for p in base_props}
    head_by_id = {p["id"]: p for p in head_props}
    for e in entries:
        p = head_by_id.get(e["id"])
        if p is None or p.get("track") == "structural":
            continue
        try:
            htext = _skeleton(head, p, head_model)
        except Exception as exc:
            e["skeleton"] = {"shape": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}
            continue
        b = base_by_id.get(e["id"])
        if b is None:
            e["skeleton"] = {"shape": "new"}
            continue
        try:
            btext = _skeleton(base, b, base_model)
        except Exception as exc:
            e["skeleton"] = {"shape": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}
            continue
        if btext == htext:
            if e.get("origin") != "pre-existing":
                e["skeleton"] = {"shape": "identical"}
            continue
        e["skeleton"] = {"shape": "drifted", "diff": _diff(btext, htext)}

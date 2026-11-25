"""Unbound code through code mode (S3e).

``drift_check`` passes the binding check's unbound code here. Slice proposals are restricted
to the ones touching it (as ``lazy_check`` restricts to touched proposals),
within the scan policy's budget. Each proposal yields a model-level finding
draft (the agent reports it after checking); every unbound function gets an
``unbound-behaviour`` question draft. Drafts join the drift report; nothing is
recorded, so re-running is idempotent. Confirmed bugs stay agent-led: the
agent models the slice, confirms, and reports through ``report_finding``.
"""

from __future__ import annotations

from pathlib import Path

from .questions import UNBOUND_CHOICES


def _is_dunder(dotted: str) -> bool:
    """Class machinery (``__init__`` and kin) rides with its class: it is unbound
    for the binding check's listing but never S3e behaviour of its own."""
    name = dotted.rsplit(".", 1)[-1]
    return name.startswith("__") and name.endswith("__")


def _subject(root: Path, proposal: dict) -> str:
    """The finding's subject: the first touched function that writes the
    proposal's state (the mutation the finding is about), else the first
    touched function. Readers alone never headline a finding."""
    from .binding import language_of
    from .drift import queries_for
    touched = proposal.get("touched_by") or proposal.get("functions") or []
    refs = proposal.get("state") or []
    if touched and refs:
        try:
            q, _ = queries_for(root, language_of(root))
            for fn in touched:
                if any(q.writes(fn, r) for r in refs):
                    return fn
        except Exception:            # noqa: BLE001 - fall through to first touched
            pass
    return touched[0] if touched else "?"


def s3e_check(root: str | Path, binding: dict, *, budget: int | None = None) -> dict | None:
    """The S3e section for a drift report, or None when no unbound code exists."""
    from ..index.tree import tree_index
    from ..review.touched import touched_proposals
    from ..survey.policy import load_policy
    from .binding import _Code

    root = Path(root)
    code = _Code(root)
    unbound = [u["function"] for u in binding.get("unbound_code", [])
               if u.get("function") and code.is_function(u["function"])
               and not _is_dunder(u["function"])]
    if not unbound:
        return None
    cap = budget if budget is not None else load_policy(root).depth_slices
    head_i = tree_index(root)
    flags = touched_proposals(root, head_i, sorted(set(unbound)))
    picked = [p for p in flags.get("proposals", [])][:max(cap, 0)]
    findings, questions = [], []
    for p in picked:
        patterns = p.get("meta_patterns") or []
        props = p.get("properties") or []
        if not patterns or not props:
            continue
        fn = _subject(root, p)
        findings.append({
            "title": f"S3e: {fn} may violate {props[0]}",
            "status": "model-level finding",
            "subject": fn,
            "property": props[0],
            "catalogue": patterns[0],
            "proposal": p["id"],
            "evidence": "model-level",
        })
    for fn in sorted(set(unbound)):
        questions.append({
            "kind": "unbound-behaviour",
            "question": f"{fn} is implemented but no requirement covers it. "
                        f"Specify it or accept it as outside the requirements?",
            "choices": list(UNBOUND_CHOICES),
            "requirement_ids": [],
            "about": fn,
        })
    return {"proposals": [{"id": p["id"], "track": p.get("track"),
                           "functions": p.get("functions", []),
                           "touched_by": p.get("touched_by", [])}
                          for p in picked],
            "findings": findings,
            "questions": questions,
            "budget": {"cap": cap, "proposals": len(picked),
                       "unbound_functions": len(set(unbound))}}

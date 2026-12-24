"""The S4 done-gate : blocking drifts, unanswered drift questions, removed
requirements.

``workflow_done`` re-runs the drift check on the active specs-R (so a fix clears its
drift on re-run), disposes splittable candidates a split already recorded harmless
(matched by action, kind and points: a changed candidate re-blocks), lists the open
and answered drift-kind questions, and appends the person's requirement-removed reasons.
Done holds only when every list that blocks is empty. Asking itself stays the agent's
job through ``ask_user`` with the fixed kinds (``workflow/questions.py``).

Answers never dispose: only a fix (the re-run), a holds split, or a confirmed requirement removal
clears a candidate. A reworded ask therefore misleads the person but cannot move
the gate — unlike the from-requirements input questions, where the answer drives the model and the text must bind.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..errors import Refusal
from ..layout import state_path
from .questions import DRIFT_KINDS


class WorkflowRefused(Refusal):
    """The done-gate was refused: no active specs-R, or a missing input."""


def _harmless(root: Path) -> list[dict]:
    p = state_path(root, "workflow", "splits.jsonl")
    if not p.is_file():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("verdict") == "holds":
            out.append(rec)
    return out


def _disposed(candidate: dict, harmless: list[dict]) -> dict | None:
    """The harmless record disposing this candidate, if any: same action, kind and
    split points. Anything else about the candidate may have changed; the points
    decide, since they are what the split checked."""
    for rec in harmless:
        c = rec.get("candidate") or {}
        if (rec.get("action") == candidate.get("action")
                and c.get("kind") == candidate.get("kind")
                and c.get("points") == candidate.get("points")):
            return rec
    return None


def workflow_done(root: str | Path, service: str | None = None,
                  profile: str | None = None) -> dict:
    """The S4 done-gate over the active specs-R. Refuses with no active specs-R (E0's
    property confirmation is a different gate) — except an E3 run, which ends here: its
    reviews already refused above while unreported, so nothing owed is done."""
    from ..refine.begin import stateless
    from ..refine.ledger import check as removals
    from ..refine.questions import QuestionLog
    from ..refine.requirements import load_requirements
    from .active import active_state, load_active
    from .active import path as active_path
    from .drift import drift_check
    root = Path(root)
    if stateless(root) is not None:
        raise WorkflowRefused("this root is bypassed for one-shot use (note_stateless): a bypassed "
                              "run can never complete; begin a real run with begin_run")
    from .blocks import gate_waived, has_verdicts, standing
    held = standing(root)
    if held:
        shas = ", ".join("diff " + h.get("diff_sha", "")[:12] for h in held)
        raise WorkflowRefused(f"a merge-gate BLOCK stands here ({shas}): re-run gate_change on the "
                              "current diff, or override with the person's yes (override_block)")
    from ..refine.begin import read_entry
    if (read_entry(root) or {}).get("entry") == "E2" and not has_verdicts(root) \
            and not gate_waived(root):
        raise WorkflowRefused("this E2 run never gated its diff: run gate_change on it, or override "
                              "with the person's yes (override_block)")
    from ..review.report import unpassed
    naked = unpassed(root)
    if naked:
        ids = ", ".join("review " + r.get("id", "")[:12] for r in naked)
        raise WorkflowRefused(f"a review has no passing report here ({ids}): submit the plain-words "
                              "report to check_review_report first")
    if active_state(root) == "corrupt":
        raise WorkflowRefused(f"the active specs-R marker is corrupt: {active_path(root)} is not a "
                              "readable record with module and cfg; repair or remove it, then "
                              "complete again")
    active = load_active(root)
    if active is None:
        if (read_entry(root) or {}).get("entry") == "E3":
            return {"blocking": [], "uncertain": [], "recorded": [], "disposed_harmless": [],
                    "unanswered": [], "resolved": [], "removed": [], "done": True}
        raise WorkflowRefused("no active specs-R: hand off (S2) before completing (S4)")
    req_path = Path(active["requirements"])
    if not req_path.is_file():
        raise WorkflowRefused(f"the active requirements are gone: {req_path}")
    drift = drift_check(root, active["module"], active["cfg"], service, profile)
    harmless = _harmless(root)
    blocking, uncertain, recorded, disposed = [], [], [], []
    for c in drift["candidates"]:
        if _disposed(c, harmless) is not None:
            disposed.append(c)
        elif c.get("uncertain"):
            uncertain.append(c)
        elif c.get("blocking"):
            blocking.append(c)
        else:
            recorded.append(c)
    log = QuestionLog(root)
    unanswered = [{"id": q.id, "kind": q.kind, "question": q.text,
                   "requirement_ids": q.requirement_ids}
                  for q in log.open() if q.kind in DRIFT_KINDS]
    resolved = [{"id": q.id, "kind": q.kind, "answer": q.answer, "answered_by": q.answered_via}
                for q in log.questions().values()
                if q.status == "answered" and q.kind in DRIFT_KINDS]
    removed = removals(root, active["requirements"], load_requirements(req_path))
    done = not blocking and not uncertain and not unanswered and not removed
    return {"blocking": blocking, "uncertain": uncertain, "recorded": recorded,
            "disposed_harmless": [{"action": c["action"], "kind": c["kind"]} for c in disposed],
            "unanswered": unanswered, "resolved": resolved, "removed": removed, "done": done}

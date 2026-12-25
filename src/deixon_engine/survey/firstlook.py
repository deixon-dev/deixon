"""First-look step state: where the run stands in the first-look's ordered steps 1-4.

Skills-policy rollout item 6 (F1b): the first-look's call order (policy Q4) lives here and in
``next``, not only in the skill. Step 0 is the standing static-only rule — verified per report
by ``check_report_draft``, with no completion event — so the store tracks the four ordered tool
steps and the status tool shows step 0 as standing. Each ordering tool records its step when it
runs; ``first_look_status`` reports reached and owed plus the next call.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..layout import state_path

#: The ordered tool steps: number, name, the tool that records it, the call that follows it.
STEPS = (
    (1, "deployment", "propose_deployment_model",
     "answer its questions (blanket-first, else per-question), confirm the model, "
     "then call census_report (step 2)"),
    (2, "census", "census_report", "call propose_slices (step 3)"),
    (3, "depth", "choose_slices", "model each chosen slice, then call coverage (step 4)"),
    (4, "coverage", "coverage",
     "include the map last in the report, unedited, then call first_look_report"),
)

#: The call that opens each step, for the status tool's next step.
OPENS = {1: "propose_deployment_model", 2: "census_report", 3: "propose_slices", 4: "coverage"}


def _path(root: str | Path) -> Path:
    return state_path(root, "firstlook.json")


def _reached(root: str | Path) -> list[int]:
    try:
        data = json.loads(_path(root).read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    return sorted({s for s in data.get("reached", []) if s in (1, 2, 3, 4)})


def record(root: str | Path, step: int) -> None:
    """Record ordered step ``step`` as reached (idempotent; order kept)."""
    reached = _reached(root)
    if step not in reached:
        reached = sorted(reached + [step])
    p = _path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"reached": reached}, indent=1, sort_keys=True) + "\n")


def status(root: str | Path) -> dict:
    """Reached and owed ordered steps, with step 0 standing and the next call."""
    reached = _reached(root)
    owed = [s for s in (1, 2, 3, 4) if s not in reached]
    return {"standing": [0], "reached": reached, "owed": owed,
            "next": f"call {OPENS[owed[0]]} (step {owed[0]})" if owed
            else "all four ordered steps reached; write the report (first_look_report)"}


def reached_next(root: str | Path, step: int) -> str:
    """Record step ``step`` as reached and return its following call for ``next``."""
    record(root, step)
    return dict((n, nxt) for n, _, _, nxt in STEPS)[step]

"""The S4 resolution questions : fixed kinds, fixed choices, ids fixed by text.

Each builder returns the exact ``ask_user`` call the agent relays unchanged (kind,
question, choices, requirement ids), plus the details and scenario to attach. Like the
requirements-mode questions, the id is ``question_id(kind, text)``, so re-asking returns the open question
instead of forking it. Every answer is recorded with who answered (the question log's
via/elicitation), and dropping a requirement needs the person's second yes.
"""

from __future__ import annotations

DRIFT_CHOICES = ["Fix the code", "The requirement is wrong",
                 "The code is stricter, and that is intended"]
NOT_IMPLEMENTED_CHOICES = ["Implement it", "Drop the requirement"]
UNBOUND_CHOICES = ["Specify it (add a requirement)", "Accept it as outside the requirements"]

DRIFT_KINDS = ("drift", "not-implemented", "unbound-behaviour")


def _loc(location: dict | None) -> str:
    if not location:
        return "location unknown"
    if "spec" in location:
        at = location["spec"]
        return f"{at}:{location['line']}" if location.get("line") else at
    at = f"{location.get('file')}:{location.get('line')}"
    return f"{at} ({location['function']})" if location.get("function") else at


def drift_question(candidate: dict, scenario: str | None = None,
                   outline: str | None = None) -> dict:
    """The exact ask for an S3 drift candidate (blocking or uncertain)."""
    reqs = ", ".join(candidate.get("req", []))
    question = (f"Drift in {candidate['action']} ({candidate['kind']}, {reqs}): "
                f"how should this be resolved?")
    details = [candidate.get("reason", ""), f"Where: {_loc(candidate.get('location'))}."]
    for a in candidate.get("assumptions", []):
        details.append(f"Assumes: {a}.")
    if candidate.get("uncertain"):
        details.append("This candidate is uncertain: the check could not decide it.")
    if outline:
        details.append(f"Test outline (NOT EXECUTED):\n{outline}")
    return {"kind": "drift", "question": question, "choices": list(DRIFT_CHOICES),
            "requirement_ids": list(candidate.get("req", [])),
            "details": "\n".join(details),
            "scenario": [scenario] if scenario else None}


def not_implemented_question(action: str, req: list[str], spec: str, line: int | None) -> dict:
    """The exact ask for an unbound action: implement it, or drop the requirement
    (which needs the person's second yes)."""
    reqs = ", ".join(req)
    at = f"{spec}:{line}" if line is not None else spec
    return {"kind": "not-implemented",
            "question": f"{action} ({reqs}) has no binding: implement it, or drop "
                        f"the requirement?",
            "choices": list(NOT_IMPLEMENTED_CHOICES), "requirement_ids": list(req),
            "details": f"The binding says nowhere that the code implements {action} "
                       f"(specified at {at}). Dropping the requirement needs a second "
                       f"yes, the person's.",
            "scenario": None}


def unbound_question(function: str, file: str, line: int, summary: str | None = None) -> dict:
    """The exact ask for code no requirement covers: specify it, or accept it outside."""
    details = [f"{function} at {file}:{line} is implemented but bound to no requirement."]
    if summary:
        details.append(summary)
    return {"kind": "unbound-behaviour",
            "question": f"{function} ({file}:{line}) is outside every requirement: "
                        f"specify it, or accept it as outside?",
            "choices": list(UNBOUND_CHOICES), "requirement_ids": [],
            "details": "\n".join(details), "scenario": None}

"""The bug-fix path (E2): a property drafted from the report must fail on
the golden specs-I before the fix (statically confirmed) and hold after. The
composition behind the ``property_fails_on_golden`` tool; the server injects
the module check and the static confirmation it already serves.
"""

from __future__ import annotations

from typing import Callable


def property_fails(*, check: Callable[[], dict], confirm: Callable[[], dict]) -> dict:
    """Run the bug-fix gate: ``check`` runs the property on the golden specs-I,
    ``confirm`` statically confirms the counterexample against the code. Returns
    ``fails`` with the counterexample and the confirmation, or ``holds``."""
    verdict = check()
    if verdict.get("refused"):
        return {"fails": None, "refused": verdict["refused"],
                "reason": verdict.get("reason", "")}
    if verdict.get("outcome") != "violated":
        return {"fails": False, "outcome": verdict.get("outcome")}
    conf = confirm()
    if conf.get("refused"):
        return {"fails": True, "counterexample": verdict.get("trace"),
                "confirmed": None, "refused": conf["refused"],
                "reason": conf.get("reason", "")}
    inner = conf.get("confirmation") or {}
    return {"fails": True, "counterexample": verdict.get("trace"),
            "confirmed": inner.get("verdict"), "confirmation": conf}

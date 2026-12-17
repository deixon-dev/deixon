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


def feature_property(*, check: Callable[[], dict],
                     witness: Callable[[], dict] | None = None) -> dict:
    """The feature half of the intent-property gate (piece b): the property must hold at head AND
    carry a witness — a run/falsifiable assert instance or a trace exercising the new step — not
    merely hold. ``check`` runs the property at head; ``witness`` supplies the witness (None when the
    checker cannot produce one, in which case the binding reads BLOCK ``no witness``, never PASS).
    The witness is emitted in the shape ``_witness_ok`` accepts — a mapping with a non-empty ``trace``
    list — never the bare list, which the producer's own gate reads as BLOCK."""
    verdict = check()
    if verdict.get("refused"):
        return {"holds": None, "witness": None, "refused": verdict["refused"],
                "reason": verdict.get("reason", "")}
    holds = verdict.get("outcome") == "clean"
    w = witness() if witness is not None else {}
    if isinstance(w, dict) and w.get("refused"):
        return {"holds": holds, "witness": None, "refused": w["refused"],
                "reason": w.get("reason", "")}
    trace = w.get("trace") if isinstance(w, dict) else None
    return {"holds": holds, "witness": {"trace": trace} if isinstance(trace, list) else None}

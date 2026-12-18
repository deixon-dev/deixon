"""Reported impact: one structured block, five sections, one honest not-established form.

The impact block is the part of a finding/report/bundle that says why the finding matters and
how reachable it is, without inventing a rate, a business priority, or a severity.  The five
sections, in the order the renderer prints them, are:

    consequence      the precise, falsifiable end-state ("the counter is lost", "an exception
                     is raised"), never "may cause issues"
    triggers         the threads/config/timing/scale the end-state needs, each with a
                     plausibility ordinal from a closed set (never a rate)
    reachability     the entry points and the sharing/deployment assumptions the trigger
                     depends on
    counter_case     why this might not matter (caught, retried, self-heals, a narrow window)
    not_established  what is explicitly not established: business intent, frequency,
                     maintainer priority, and the reason any section above is empty

A finding that cannot honestly state a consequence carries the **not-established form** instead:
``{"not_established": "<explicit reason>"}``.  That is the honest alternative to fabricating, not
a way to skip the block: the validator requires the phrase "not established" in the reason.

The validator refuses the two ways the block can lie — a vague consequence ("may cause issues"
and its close relatives), and a full form that leaves a section empty without naming what is not
established — and it keeps the plausibility ordinal a closed set so a rate ("1%") is refused
rather than serialised as if the trace justified it.
"""

from __future__ import annotations

from typing import Any, Mapping

#: the five sections of a full impact block, in renderer order
IMPACT_KEYS = ("consequence", "triggers", "reachability", "counter_case", "not_established")

#: trigger plausibility is an ordinal, never a rate — the closed set is the enforcement
PLAUSIBILITY = ("deterministic", "likely", "plausible", "unlikely", "rare", "unknown")

#: the three things every full impact block must name as not established
NOT_ESTABLISHED_ALWAYS = ("business intent", "frequency", "maintainer priority")

#: a consequence matching one of these names no falsifiable end-state and is refused
VAGUE_CONSEQUENCE = (
    "may cause issues", "might cause issues", "could cause issues",
    "may cause problems", "might cause problems", "could cause problems",
    "may lead to issues", "might lead to issues", "could lead to issues",
    "possible issues", "potential issues",
    "may be affected", "could be affected", "might be affected",
    "unexpected behavior", "unexpected behaviour",
    "undefined behavior", "undefined behaviour",
    "may have issues", "could have issues", "might have issues",
)

#: the marker that must appear in ``not_established`` when a section is left empty
_EMPTY_MARKERS = {
    "triggers": ("trigger",),
    "reachability": ("reachability", "entry point"),
    "counter_case": ("counter-case", "countercase", "why this might not matter"),
}


def not_established_default() -> dict:
    """The honest default: the whole block is not established, with the reason named."""
    return {"not_established": "impact not established"}


def not_established_topics(*extra: str) -> list[str]:
    """The three canonical topics named plainly as unverified, plus any extra reasons."""
    return [f"{topic}: not established" for topic in NOT_ESTABLISHED_ALWAYS] + list(extra)


def impact(*, consequence: str, triggers: list[dict] | None = None,
           reachability: str = "", counter_case: str = "",
           not_established: list[str] | None = None) -> dict:
    """Build one full impact block.  ``consequence`` is the one section with no empty form."""
    return {
        "consequence": consequence,
        "triggers": list(triggers or []),
        "reachability": reachability,
        "counter_case": counter_case,
        "not_established": list(not_established or []),
    }


def is_not_established(imp: Mapping[str, Any] | None) -> bool:
    """Whether the block is the whole-block not-established form rather than the five sections."""
    return isinstance(imp, Mapping) and isinstance(imp.get("not_established"), str)


def _is_vague(text: str) -> bool:
    norm = " ".join(str(text).strip().lower().split())
    return any(phrase in norm for phrase in VAGUE_CONSEQUENCE)


def validate(imp: Mapping[str, Any] | None) -> list[str]:
    """One validator for the impact block, returning refusal causes (the caller names the field).

    The not-established form (``not_established`` a string) must carry exactly that one key and
    say "not established" explicitly.  The full form must carry all five sections: consequence is
    non-empty and non-vague, triggers carry a condition and a closed-ordinal plausibility, and a
    section left empty is refused unless ``not_established`` names what it leaves unestablished —
    which must in every case name business intent, frequency and maintainer priority.
    """
    out: list[str] = []
    if imp is None:
        return ["impact record absent"]
    if not isinstance(imp, dict):
        return ["impact is not a record"]

    if isinstance(imp.get("not_established"), str):
        reason = imp["not_established"]
        extra = sorted(set(imp) - {"not_established"})
        if extra:
            out.append(f"the not-established form carries only 'not_established'; extra keys: {extra}")
        if not reason.strip():
            out.append("a not-established impact names the reason")
        elif "not established" not in reason.strip().lower():
            out.append("a not-established impact says 'not established' explicitly")
        return out

    extra = sorted(set(imp) - set(IMPACT_KEYS))
    if extra:
        out.append(f"keys outside the impact record: {extra}")
    missing = [k for k in IMPACT_KEYS if k not in imp]
    for k in missing:
        out.append(f"required section absent: {k}")
    if out:
        return out

    consequence = imp["consequence"]
    if not isinstance(consequence, str) or not consequence.strip():
        out.append("consequence is a precise falsifiable end-state (not empty)")
    elif _is_vague(consequence):
        out.append(f"consequence is vague: name the falsifiable end-state, not {consequence!r}")

    triggers = imp["triggers"]
    if not isinstance(triggers, list):
        out.append("triggers is a list of {condition, plausibility} records")
    else:
        for i, trigger in enumerate(triggers):
            if not isinstance(trigger, dict) or set(trigger) != {"condition", "plausibility"}:
                out.append(f"triggers[{i}] carries exactly condition and plausibility")
                continue
            if not isinstance(trigger["condition"], str) or not trigger["condition"].strip():
                out.append(f"triggers[{i}].condition is a non-empty string")
            if trigger["plausibility"] not in PLAUSIBILITY:
                out.append(f"triggers[{i}].plausibility is an ordinal from {PLAUSIBILITY}, never a rate")

    for key in ("reachability", "counter_case"):
        if not isinstance(imp[key], str):
            out.append(f"{key} is a string")

    ne = imp["not_established"]
    if not isinstance(ne, list) or not all(isinstance(x, str) and x.strip() for x in ne):
        out.append("not_established is a list of non-empty strings")
    else:
        lowered = [x.lower() for x in ne]
        for topic in NOT_ESTABLISHED_ALWAYS:
            if not any(topic in x for x in lowered):
                out.append(f"not_established names {topic!r}")
        for key, markers in _EMPTY_MARKERS.items():
            value = imp[key]
            empty = (not value) if isinstance(value, (list, str)) else False
            if empty and not any(m in x for m in markers for x in lowered):
                out.append(f"{key} is empty; name what is not established for it")
    return out

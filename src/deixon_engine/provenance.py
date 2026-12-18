"""Provenance & disclosure: one record, four levels, one honest default.

deixon is static-only (owner ruling): it reads code and models and never
executes the user's code, so every deixon provenance record carries
``runtime_executed: false`` and a result can never claim a runtime
reproduction.  The four levels are a disclosure axis, from strongest to
weakest:

    statically-confirmed   each step checked against the code, nothing run
    model-level            a counterexample in the model only
    uncertain              read/recorded, no confirmation
    external-unverified    an observation from another tool or a runtime run

``external-unverified`` is the only level whose claim did not come from
deixon's own check.  The validator refuses the two ways that boundary can
be crossed: a record labelled ``external-unverified`` that carries deixon
confirmation, and a deixon level that carries an external source.  The
renderer keeps an external observation in its own labelled paragraph and
never counts it as deixon confirmation.
"""

from __future__ import annotations

from typing import Any, Mapping

LEVELS = ("statically-confirmed", "model-level", "uncertain", "external-unverified")

#: the default level a finding basis reaches, weakest first.  ``proposed`` is a
#: model proposal deixon has not confirmed; ``read`` is a recorded reading.
_BASIS_LEVEL = {"read": "uncertain", "proposed": "model-level", "confirmed": "statically-confirmed"}

TOOL = "deixon"
LIMIT_FIELDS = ("assumptions", "unchecked", "not_run")
EVIDENCE_FIELDS = ("level", "tool", "engine", "source", "runtime_executed", "limits")


def engine_identity() -> dict:
    """The running engine's identity: version, and a digest when the caller can compute one."""
    from . import __version__
    return {"version": __version__, "digest": None}


def default_level(basis: str) -> str:
    return _BASIS_LEVEL.get(basis, "uncertain")


def default_source(level: str) -> str:
    if level == "external-unverified":
        return "external observation"
    return f"deixon {level}"


def evidence(*, level: str | None = None, basis: str | None = None, tool: str = TOOL,
             engine: Mapping[str, Any] | None = None, source: str | None = None,
             runtime_executed: bool = False,
             limits: Mapping[str, list[str]] | None = None) -> dict:
    """Build one provenance record.

    ``level`` defaults from ``basis`` so a caller that states only its basis
    gets the honest level; ``external-unverified`` is never a default and must
    be chosen, with its origin in ``source``.  ``runtime_executed`` is false by
    construction and is kept as a field so a record serialised elsewhere can
    still say so.
    """
    lvl = level or default_level(basis or "read")
    return {
        "level": lvl,
        "tool": tool,
        "engine": dict(engine or engine_identity()),
        "source": source or default_source(lvl),
        "runtime_executed": bool(runtime_executed),
        "limits": {k: list((limits or {}).get(k, [])) for k in LIMIT_FIELDS},
    }


def validate(ev: Mapping[str, Any] | None, *, basis: str | None = None) -> list[str]:
    """One validator for the record, returning refusal causes (the caller names the field).

    The two invariants a caller cannot weaken are the static-only rule and the
    external-non-upgrade rule: ``runtime_executed`` must be false, and a level
    and a basis that contradict each other across the deixon/external boundary
    are refused rather than merged.
    """
    out: list[str] = []
    if ev is None:
        return ["evidence record absent"]
    if not isinstance(ev, dict):
        return ["evidence is not a record"]
    extra = sorted(set(ev) - set(EVIDENCE_FIELDS))
    if extra:
        out.append(f"keys outside the evidence record: {extra}")
    missing = [f for f in EVIDENCE_FIELDS if f not in ev]
    for f in missing:
        out.append(f"required field absent: {f}")
    if out:
        return out

    if ev["level"] not in LEVELS:
        out.append(f"level not one of {LEVELS}: {ev['level']!r}")
    if not isinstance(ev["tool"], str) or not ev["tool"].strip():
        out.append("tool is a non-empty name")
    elif ev["tool"] != TOOL:
        out.append(f"tool is {ev['tool']!r}; deixon records its own provenance")
    engine = ev["engine"]
    if not isinstance(engine, dict) or not str(engine.get("version") or "").strip():
        out.append("engine carries version, and digest when available")
    elif "digest" in engine and engine["digest"] is not None and not isinstance(engine["digest"], str):
        out.append("engine.digest is a string when present")
    if ev["runtime_executed"] is not False:
        out.append("runtime_executed must be false: deixon is static-only and never runs the code")
    src = ev["source"]
    if not isinstance(src, str) or not src.strip():
        out.append("source names the origin of the claim")
    else:
        external = src.strip().lower().startswith("external")
        if ev["level"] == "external-unverified" and not external:
            out.append("an external-unverified record names an external origin (source starting 'external')")
        elif ev["level"] != "external-unverified" and external:
            out.append(f"a deixon {ev['level']!r} record cannot carry an external source")
    limits = ev["limits"]
    if not isinstance(limits, dict) or set(limits) != set(LIMIT_FIELDS):
        out.append(f"limits carries exactly {LIMIT_FIELDS}")
    else:
        for k in LIMIT_FIELDS:
            if not isinstance(limits.get(k), list) or not all(isinstance(x, str) for x in limits[k]):
                out.append(f"limits.{k} is a list of strings")
    if basis is not None:
        if basis == "confirmed" and ev["level"] not in ("statically-confirmed", "model-level"):
            out.append(f"a confirmed finding cannot be labelled {ev['level']!r}")
        elif basis != "confirmed" and ev["level"] == "statically-confirmed":
            out.append(f"a {basis} finding cannot be labelled statically-confirmed")
    return out

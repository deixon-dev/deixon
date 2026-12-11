"""The controls, as cfg variants of the slice's own spec, run through the product's checker.

A control is not a second model: it is the same spec under a variant of its constants, so the only thing
that changes between the model and its control is the fact the control is about. ``synchronised``
serialises the assignment before the publication, ``sync-transport`` makes the write complete inline,
``patched`` adds the upstream fix's readiness wait, ``temporal-only`` removes the remote actor. Each has an
expected outcome; a variant whose outcome equals the main model's is not a control and fails G4.

Two controls are answered from the main run rather than from a variant: ``causal`` (the violation itself)
and ``non-vacuous`` (the violating trace must pass through both actors' actions, and the model must have
more than one reachable state — a property violated because a guard was dropped, or with a dead action,
would not be evidence).

The variants are written beside the spec as ``<Spec>_<control>.cfg`` with the ``@control`` marker the
linter reads, and they are left there: a reviewer re-runs them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..errors import LintRejected, Refusal, SpecError
from .profile import PROFILE_PEER_KEX_RACE, Profile

_CONST = re.compile(r"^(CONSTANTS?)\s+([A-Za-z_]\w*)\s*=\s*(.+?)\s*$")
_INVARIANT = re.compile(r"^INVARIANT\s+([A-Za-z_]\w*)\s*$")
#: the constants each control overrides, by control id
OVERRIDES: dict[str, dict[str, str]] = {
    "synchronised": {"Listener": '"serialized"'},
    "sync-transport": {"Transport": '"sync"'},
    "patched": {"Readiness": '"checked"'},
    "temporal-only": {"Peer": '"local"'},
}


@dataclass(frozen=True)
class ControlRun:
    id: str
    expected: str
    outcome: str                 # clean | violated | refused | error
    violated: str | None
    ok: bool
    cfg: str | None
    detail: str


def variant_text(cfg_text: str, overrides: dict[str, str], property: str | None = None) -> str:
    """The cfg with ``overrides`` applied to its ``CONSTANT`` lines (added when absent), and the declared
    invariant renamed when ``property`` is given."""
    lines = cfg_text.splitlines()
    seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        m = _CONST.match(line.strip())
        if m and m.group(2) in overrides:
            out.append(f"CONSTANT {m.group(2)} = {overrides[m.group(2)]}")
            seen.add(m.group(2))
            continue
        if property:
            inv = _INVARIANT.match(line.strip())
            if inv and inv.group(1) != "TypeOK":
                out.append(f"INVARIANT {property}")
                continue
        out.append(line)
    for name, value in overrides.items():
        if name not in seen:
            out.append(f"CONSTANT {name} = {value}")
    return "\n".join(out) + "\n"


def write_variants(spec: str | Path, cfg: str | Path, profile: Profile = PROFILE_PEER_KEX_RACE) -> dict[str, Path]:
    """Write each variant cfg beside the spec; return control id -> path."""
    spec, cfg = Path(spec), Path(cfg)
    text = cfg.read_text()
    out: dict[str, Path] = {}
    for control in profile.controls:
        overrides = OVERRIDES.get(control.id)
        if overrides is None:
            continue
        p = spec.with_name(f"{spec.stem}_{control.id}.cfg")
        body = variant_text(text, overrides, property=control.property_name)
        p.write_text(f"\\* @control {control.why}\n{body}")
        out[control.id] = p
    return out


def _run_one(spec: Path, cfg: Path, *, timeout: float) -> tuple[str, str | None, str]:
    from ..gates import check_tla
    try:
        v, _run = check_tla(spec, cfg, profile="none", neighbours={}, timeout=timeout, falsify=False)
    except LintRejected as exc:
        return "refused", None, f"lint rejected: {exc}"
    except (SpecError, Refusal) as exc:
        return "error", None, str(exc)
    outcome = "violated" if v.violated else "clean"
    return outcome, v.violated, v.detail or ""


def run(spec: str | Path, cfg: str | Path, profile: Profile = PROFILE_PEER_KEX_RACE, *,
        timeout: float = 300) -> list[ControlRun]:
    """Run the profile's control set against ``spec``/``cfg``. Raises ``SpecError`` when the main spec
    cannot be checked at all (a control set over no check is not a control set)."""
    spec, cfg = Path(spec), Path(cfg)
    paths = write_variants(spec, cfg, profile)      # first: a property only a control cfg declares is not an orphan
    main_outcome, main_violated, main_detail = _run_one(spec, cfg, timeout=timeout)
    if main_outcome not in ("violated", "clean"):
        raise SpecError(f"the main spec {spec.name} could not be checked: {main_detail}")
    runs: list[ControlRun] = []
    for control in profile.controls:
        if control.id == "causal":
            runs.append(ControlRun("causal", control.expect, main_outcome, main_violated,
                                   main_outcome == control.expect, str(cfg),
                                   f"the main model: {main_detail or main_outcome}"))
            continue
        if control.id == "non-vacuous":
            ok, detail = _non_vacuous(spec, cfg, profile, timeout=timeout)
            runs.append(ControlRun("non-vacuous", control.expect, "violated" if ok else "clean", None, ok,
                                   None, detail))
            continue
        p = paths.get(control.id)
        if p is None:
            runs.append(ControlRun(control.id, control.expect, "error", None, False, None,
                                   "no variant declared for this control"))
            continue
        outcome, violated, detail = _run_one(spec, p, timeout=timeout)
        runs.append(ControlRun(control.id, control.expect, outcome, violated, outcome == control.expect,
                               str(p), detail))
    return runs


def _non_vacuous(spec: Path, cfg: Path, profile: Profile, *, timeout: float) -> tuple[bool, str]:
    """Both actors' actions appear in the violating trace, and the run explores more than the initial state."""
    from ..gates import check_tla
    v, run = check_tla(spec, cfg, profile="none", neighbours={}, timeout=timeout, falsify=False)
    if not v.violated:
        return False, "the main model does not violate the property: there is nothing to be non-vacuous about"
    taken = {s.action for s in run.trace}
    missing = [a for a in profile.actions if a not in taken]
    if missing:
        return False, f"the violating trace never takes {', '.join(missing)}: the violation does not use the actors"
    if (run.distinct_states or 0) < 2:
        return False, "the model has one reachable state: the property is violated by a dead model"
    return True, (f"{run.distinct_states} states; the trace takes {', '.join(profile.actions)} "
                  f"before the violation ({run.trace[-1].action if run.trace else ''})")

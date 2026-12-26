"""A verdict always says how strong it is (GOVERNANCE.md Rule 4).

Every field that qualifies a verdict is a required keyword argument, so a verdict without
its bounds, deployment profile or neighbour representations cannot be constructed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Mapping

NEIGHBOUR_KINDS = ("published", "assumed", "unconstrained")

#: a published neighbour may name the registry reference the check used.
_NEIGHBOUR_REF = re.compile(r"^(published \(reg:[^()]*\)|published|assumed|unconstrained)$")


def valid_neighbour_kind(kind) -> bool:
    return isinstance(kind, str) and _NEIGHBOUR_REF.match(kind) is not None


@dataclass(frozen=True, kw_only=True)
class Verdict:
    tool: str                          # "tlc" | "alloy"
    outcome: str                       # clean | violated | deadlock | error | timeout
    subject: str                       # module or model name
    bounds: Mapping[str, str]          # every constant/scope the result rests on
    profile: str                       # deployment profile, or "none" when the model has none
    neighbours: Mapping[str, str]      # neighbour module -> published | assumed | unconstrained
    violated: str | None = None
    detail: str = ""
    distinct_states: int | None = None
    artefacts: tuple[str, ...] = field(default_factory=tuple)  # e.g. "bound artefact: ..."
    falsified: Mapping[str, str] = field(default_factory=dict)   # obligation -> mutant that broke it
    unrefuted: tuple[str, ...] = field(default_factory=tuple)    # obligations no mutant broke (principle 2)
    grade: str | None = None    # clean Apalache holds only: "inductive" | "bounded hold"; None elsewhere
    # a TLA+ verdict's placeholder census (survey.coverage.placeholder_census: count, of, actions, agent_actions,
    # generated), attached by gates.check_tla on every exit; None on an Alloy verdict
    placeholders: Mapping | None = None

    def __post_init__(self):
        for name, kind in self.neighbours.items():
            if not valid_neighbour_kind(kind):
                raise ValueError(f"neighbour {name!r}: kind must be one of {NEIGHBOUR_KINDS}, "
                                 f"optionally 'published (reg:<kind>/<name>@<version>)', got {kind!r}")
        if not self.profile:
            raise ValueError("profile must name the deployment profile, or 'none' when the model has none")

    def strength(self) -> str:
        """One line a person can read: what holds, and within what."""
        b = ", ".join(f"{k}={v}" for k, v in sorted(self.bounds.items())) or "no bounds declared"
        n = ", ".join(f"{k}: {v}" for k, v in sorted(self.neighbours.items())) or "no neighbours"
        u = f" | NOT shown able to fail: {', '.join(self.unrefuted)}" if self.unrefuted else ""
        g = f" | grade: {self.grade}" if self.grade else ""
        return f"bounded: {b} | profile: {self.profile} | neighbours: {n}{g}{u}"

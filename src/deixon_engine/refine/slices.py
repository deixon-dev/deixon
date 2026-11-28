"""Monitor design-slice creation on greenfield runs.

The requirements parser already assigns ``## Feature <name>`` sections to
slices and ``extract_feature`` runs the per-feature loop on files unchanged.
What was missing is the monitor: when requirement complexity necessitates
multiple slices, is the design actually being sliced, are the slices
meaningful, and is every functional requirement covered by one?

This module answers statically (no checker runs). The agent proposes the
slices (judgement); the monitor records and enforces the bar (mechanism),
mirroring ``choose_slices`` on the from-code door.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .requirements import read_requirements

#: Functional requirements above this with fewer than two slices advise
#: slicing. Six requirements fit in one spec comfortably, so the bar
#: sits just above demonstrated single-spec practice.
SINGLE_SPEC_LIMIT = 6

_REQ_TAG = re.compile(r"@req\s+([A-Z0-9][A-Z0-9\-]*(?:\s+[A-Z0-9][A-Z0-9\-]*)*)")


@dataclass
class SliceMonitor:
    name: str
    reqs: list[str] = field(default_factory=list)
    thin: bool = False
    tagged: list[str] = field(default_factory=list)
    untagged: list[str] = field(default_factory=list)


@dataclass
class SliceReport:
    slices: list[SliceMonitor] = field(default_factory=list)
    unsliced: list[str] = field(default_factory=list)
    n_functional: int = 0
    slicing_advised: bool = False
    reasons: list[str] = field(default_factory=list)

    def asdict(self) -> dict:
        return asdict(self)


def tagged_reqs(model_text: str) -> set[str]:
    """Requirement ids cited by ``@req`` tags in one model text."""
    out = set()
    for m in _REQ_TAG.finditer(model_text):
        out.update(m.group(1).split())
    return out


def monitor(requirements_text: str, models: dict[str, str] | None = None) -> SliceReport:
    """The design-slice monitor: slices, gaps, and the complexity signal.

    ``models`` maps a label to a model text (TLA+ or Alloy); per-slice
    ``tagged``/``untagged`` then say which of the slice's requirements the
    models cite. Without models the report covers slicing shape only.
    """
    reqs = read_requirements(requirements_text)
    report = SliceReport()
    report.n_functional = sum(1 for r in reqs.items.values() if not r.system_wide)
    report.unsliced = reqs.unsliced()
    tagged: set[str] = set()
    for text in (models or {}).values():
        tagged |= tagged_reqs(text)
    for name in reqs.features():
        rids = [rid for rid, r in reqs.items.items() if r.feature == name and not r.system_wide]
        sl = SliceMonitor(name=name, reqs=rids, thin=len(rids) < 2)
        sl.tagged = sorted(set(rids) & tagged)
        sl.untagged = sorted(set(rids) - tagged) if models else []
        report.slices.append(sl)
    report.slicing_advised = report.n_functional > SINGLE_SPEC_LIMIT and len(report.slices) < 2
    if report.slices and report.unsliced:
        report.reasons.append(
            f"{', '.join(sorted(report.unsliced))}: in no feature slice "
            f"(slicing started: {', '.join(s.name for s in report.slices)}; finish it)")
    if report.slicing_advised:
        report.reasons.append(
            f"{report.n_functional} functional requirements in "
            f"{len(report.slices)} slice(s): complexity warrants slicing "
            f"(bar: more than {SINGLE_SPEC_LIMIT} in one spec)")
    for sl in report.slices:
        if sl.thin:
            report.reasons.append(f"slice {sl.name}: thin ({len(sl.reqs)} requirement(s))")
    return report


def monitor_files(requirements_path: str | Path, model_paths: list[str | Path] | None = None) -> SliceReport:
    """``monitor`` over files: the requirements document plus model texts."""
    models = {}
    for p in model_paths or []:
        p = Path(p)
        models[p.name] = p.read_text(errors="replace")
    return monitor(Path(requirements_path).read_text(errors="replace"), models or None)

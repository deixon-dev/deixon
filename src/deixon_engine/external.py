"""External-finding verification (T7): one external claim, one deixon check, two provenances never merged.

An external finding is a claim that reached the person from another tool or a runtime run — a
Codex-style observation, a pasted trace, an issue reference. It is *never* deixon evidence: its
provenance record is ``external-unverified`` by construction, and no code in this module can upgrade
that record. The only thing that can raise the *outcome* to ``confirmed`` is a separate, real deixon
static check (``deixon_check``), whose own evidence record is built with ``provenance.evidence`` and
validated here — so an external observation stays ``external-unverified`` in every outcome; deixon's
separate check can confirm the *finding* to ``confirmed`` while the external provenance remains
``external-unverified``.

The three outcomes, weakest first:

    uncertain      deixon could not confirm or refute (no spec/model, unmappable, or a check that
                   found no counterexample — a "refuted" verdict is still deixon-uncertain, because a
                   clean model is not a runtime refutation)
    model-level    deixon's model produced a counterexample consistent with the claim, not statically
                   confirmed against the code
    confirmed      deixon independently statically confirmed the claim (``statically-confirmed``)

The two blocks T5 and T6 added are reused here, not re-invented: ``reproducer.ReproducerOutline``
renders the schedule a static confirmation recorded (or ``entry: none`` when none is derivable), and
``impact`` carries the not-established form unless a consequence is honestly derivable — which, from
free-form external text, it is not, so it stays not-established rather than fabricating one.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping

from . import impact as I
from . import provenance as P
from . import reproducer as RP
from .errors import Refusal

OUTCOMES = ("confirmed", "model-level", "uncertain")

#: the deixon evidence levels a check may claim; ``refuted`` is a verdict, never a level
DEIXON_LEVELS = ("statically-confirmed", "model-level", "uncertain")


class ExternalRefused(Refusal):
    """An external finding that cannot be verified: missing target, empty claim, or a check that cannot map."""


@dataclass
class ExternalFinding:
    """One external claim and where it points. ``source`` names the origin; ``text`` is the claim.

    ``spec``/``cfg`` (TLA+) or ``model`` (Alloy) name the one thing to map the claim to; ``bundle``
    names the code bundle a TLA+ confirmation would bind against. The finding is never deixon's: its
    ``external_evidence`` is always ``external-unverified``.
    """

    text: str
    source: str = "external observation"
    trace: str | None = None
    issue: str | None = None
    root: str | None = None
    revision: str | None = None
    spec: str | None = None
    cfg: str | None = None
    model: str | None = None
    bundle: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def external_evidence(self) -> dict:
        """The provenance record of the external claim: always ``external-unverified``, origin named."""
        origin = str(self.source or "").strip() or "external observation"
        if not origin.lower().startswith("external"):
            origin = f"external observation: {origin}"
        return P.evidence(level="external-unverified", source=origin, limits={
            "assumptions": ["the claim is the external reporter's, not deixon's"],
            "unchecked": ["the external finding was not independently produced by deixon"],
            "not_run": ["deixon did not run the code to reproduce the external observation"],
        })


def validate_finding(finding: ExternalFinding) -> list[str]:
    """One gate for the external finding shape: a target, a claim, and a check target that is not self-contradictory."""
    out: list[str] = []
    if not isinstance(finding, ExternalFinding):
        return ["an external finding is a record (text plus origin)"]
    if not str(finding.text or "").strip():
        out.append("an external finding carries the claim text; nothing to map")
    if not str(finding.root or "").strip():
        out.append("the target root is required")
    elif not Path(str(finding.root)).is_dir():
        out.append(f"the target root is not a directory: {finding.root}")
    if bool(finding.spec) != bool(finding.cfg):
        out.append("a TLA+ check needs spec and cfg together")
    if finding.spec and finding.model:
        out.append("name one check target: spec+cfg (TLA+) or model (Alloy), not both")
    return out


def _outcome(level: str) -> str:
    if level == "statically-confirmed":
        return "confirmed"
    if level == "model-level":
        return "model-level"
    return "uncertain"


def _deixon_evidence(result: Mapping[str, Any]) -> tuple[dict, str]:
    """The deixon check's own evidence record, through the one validator: the external boundary is not widened here."""
    ev = result.get("evidence")
    causes = P.validate(ev)
    if causes:
        raise ExternalRefused("deixon check evidence refused: " + "; ".join(causes))
    level = ev["level"]
    if level not in DEIXON_LEVELS:
        raise ExternalRefused(f"deixon check evidence is {level!r}; expected one of {DEIXON_LEVELS}")
    return dict(ev), _outcome(level)


def _provenance_note(verdict: str, outcome: str) -> str:
    if outcome == "confirmed":
        return ("deixon independently confirmed the claim statically; the external observation itself stays "
                "external-unverified and is reported beside, never as, deixon's evidence")
    if outcome == "model-level":
        return ("deixon's model produced a counterexample consistent with the claim (model-level, not statically "
                "confirmed against the code); the external observation stays external-unverified")
    if verdict == "refuted":
        return ("deixon's check found no counterexample for the claim; it is not confirmed, and the external "
                "observation stays external-unverified")
    return ("deixon could not confirm or refute the claim; the external observation stays external-unverified")


@dataclass
class Verification:
    """One verification: the external claim, deixon's separate check, and the three outcomes.

    ``external`` is the external-unverified record; ``deixon`` is deixon's own evidence (``None`` when no
    check ran). The two are never merged: the renderer prints them as two labelled paragraphs.
    """

    outcome: str
    external: dict
    deixon: dict | None
    note: str
    claim: str = ""
    verdict: str | None = None
    reproducer: dict | None = None
    impact: dict = field(default_factory=I.not_established_default)
    assumptions: list[str] = field(default_factory=list)
    limits: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def render(self) -> str:
        return render_verification(self)


def verify(finding: ExternalFinding, *, deixon_check=None) -> Verification:
    """Verify one external finding against a deixon check, never merging the two provenances.

    ``deixon_check`` is an optional callable returning a deixon check record —
    ``{"evidence": <provenance record>, "verdict": str, "confirmation": dict|None, "reasons": [...]}``.
    Its ``evidence`` must be a valid deixon record (``provenance.validate``); a record the validator
    refuses is refused here, never silently read. Without a check the outcome is ``uncertain`` and the
    only evidence is the external-unverified claim — the claim can never become ``statically-confirmed``
    on its own.
    """
    causes = validate_finding(finding)
    if causes:
        raise ExternalRefused("; ".join(causes))
    external = finding.external_evidence()
    if deixon_check is None:
        return Verification(
            outcome="uncertain", external=external, deixon=None, claim=str(finding.text).strip(),
            note=("no spec or model was given to map the external claim to a deixon check; pass spec+cfg "
                  "(TLA+) or model (Alloy) to attempt static confirmation"),
            impact=I.not_established_default())
    result = deixon_check()
    if not isinstance(result, Mapping):
        raise ExternalRefused("a deixon check returns a record (evidence, verdict, confirmation, reasons)")
    deixon, outcome = _deixon_evidence(result)
    verdict = str(result.get("verdict") or "")
    confirmation = result.get("confirmation")
    outline = None
    if isinstance(confirmation, dict):
        outline = RP.build(confirmation).to_dict()
    deixon_limits = (deixon or {}).get("limits") or {}
    assumptions = [str(a) for a in (deixon_limits.get("assumptions") or []) if a]
    limits = [str(a) for a in (deixon_limits.get("unchecked") or []) if a] + \
             [str(a) for a in (deixon_limits.get("not_run") or []) if a]
    return Verification(
        outcome=outcome, external=external, deixon=deixon, claim=str(finding.text).strip(),
        note=str(result.get("note") or _provenance_note(verdict, outcome)), verdict=verdict,
        reproducer=outline, assumptions=assumptions, limits=limits,
        impact=I.not_established_default())


def render_verification(v: Verification | Mapping[str, Any]) -> str:
    """The paste-ready report section: the external claim first, then deixon's evidence, never blended."""
    d = v.to_dict() if isinstance(v, Verification) else dict(v or {})
    external = d.get("external") or {}
    deixon = d.get("deixon")
    lines = ["External-finding verification"]
    lines.append(f"  outcome: {d.get('outcome', 'uncertain')}")
    if d.get("verdict"):
        lines.append(f"  deixon verdict: {d['verdict']}")
    if d.get("claim"):
        lines.append(f"  external claim: {d['claim']}")
    lines.append(f"  external provenance: level {external.get('level', 'external-unverified')} "
                 f"— source {external.get('source', '')}")
    lines.append("  external observation is NOT deixon's: it stays external-unverified and is never counted "
                 "as deixon confirmation")
    if deixon:
        lines.append(f"  deixon provenance: level {deixon.get('level', 'uncertain')}")
    else:
        lines.append("  deixon provenance: none (no static check ran)")
    lines.append(f"  provenance note: {d.get('note', '')}")
    for key in ("assumptions", "limits"):
        items = d.get(key) or []
        if items:
            lines.append(f"  {key}:")
            lines.extend(f"    - {x}" for x in items)
    if d.get("reproducer"):
        lines.append("")
        lines.append(RP.render_outline(d["reproducer"]).rstrip())
    lines.append("")
    lines.append("Reported impact")
    imp = d.get("impact") or I.not_established_default()
    if I.is_not_established(imp):
        lines.append(f"  not established: {imp['not_established']}")
    else:
        lines.append(f"  consequence: {imp['consequence']}")
    return "\n".join(lines) + "\n"

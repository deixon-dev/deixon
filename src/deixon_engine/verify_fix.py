"""Verify-fix lifecycle (T8): one original finding, one fixed tree, one verdict.

deixon is static-only: a verify-fix re-check reads the fixed tree and re-runs the
static confirmation/check; it never executes the user's code. The four verdicts:

    fixed-confirmed   the re-check no longer shows the original counterexample
                      (the check returned a clean/refuted result)
    still-present     the re-check still shows the defect (confirmed, or a model
                      counterexample)
    model-changed     the spec text changed since the original trace was bound, so
                      the old trace is not re-run against the new model
    uncertain         anything else: no check, a changed cfg, or an inconclusive
                      check

Every verdict carries deixon evidence (a provenance record), the exact command and
limits, and a provenance note. An external observation stays external-unverified in
every outcome: it is carried beside, never as, deixon's evidence.

The literal resolution rule is enforced as a computed field, never a caller's wish:
``resolution == "verified"`` exactly when the fix is merged AND the re-check ran on
main AND the verdict is ``fixed-confirmed``; anything else is ``"open"``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping

from . import impact as I
from . import provenance as P
from . import reproducer as RP
from .errors import Refusal

OUTCOMES = ("fixed-confirmed", "still-present", "model-changed", "uncertain")

#: the deixon evidence levels a re-check may claim; ``refuted`` is a verdict, never a level
DEIXON_LEVELS = ("statically-confirmed", "model-level", "uncertain")


class VerifyFixRefused(Refusal):
    """A verify-fix request that cannot be run: a missing tree or target, a half-pair, or an unmappable check."""


@dataclass
class FixRequest:
    """One verify-fix request: the fixed tree, the check target, and the fix state the person reports.

    ``spec``/``cfg`` (TLA+) or ``model`` (Alloy) name the thing to re-check; ``bundle`` names the
    code bundle a TLA+ confirmation binds against. ``original`` is the original confirmation/trace
    record (the schedule the finding was bound to); ``original_spec_text``/``original_cfg_text`` are
    the original spec/cfg bytes, used to detect a shape change. ``merged`` and ``on_main`` are the
    person's own statements — deixon cannot verify a merge, it only re-checks the tree it is given.
    """

    root: str
    spec: str | None = None
    cfg: str | None = None
    model: str | None = None
    bundle: str | None = None
    original: Mapping[str, Any] | None = None
    original_spec_text: str | None = None
    original_cfg_text: str | None = None
    filing: str | None = None
    merged: bool = False
    on_main: bool = False
    revision: str | None = None
    source: str | None = None
    command: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def external_evidence(self) -> dict | None:
        """The original claim's provenance, when it came from elsewhere: always external-unverified."""
        if not str(self.source or "").strip():
            return None
        origin = str(self.source).strip()
        if not origin.lower().startswith("external"):
            origin = f"external observation: {origin}"
        return P.evidence(level="external-unverified", source=origin, limits={
            "assumptions": ["the original claim is the external reporter's, not deixon's"],
            "unchecked": ["the external observation was not independently produced by deixon"],
            "not_run": ["deixon did not run the code to reproduce the external observation"],
        })


def validate_request(request: FixRequest) -> list[str]:
    """One gate for the request shape: a tree, a check target, and a target that is not self-contradictory."""
    out: list[str] = []
    if not isinstance(request, FixRequest):
        return ["a verify-fix request is a record (root, check target, fix state)"]
    if not str(request.root or "").strip():
        out.append("the fixed tree root is required")
    elif not Path(str(request.root)).is_dir():
        out.append(f"the fixed tree is not a directory: {request.root}")
    if bool(request.spec) != bool(request.cfg):
        out.append("a TLA+ re-check needs spec and cfg together")
    if request.spec and request.model:
        out.append("name one check target: spec+cfg (TLA+) or model (Alloy), not both")
    if not request.spec and not request.model:
        out.append("one check target is required: spec+cfg (TLA+) or model (Alloy)")
    return out


def _current_text(root: str, name: str | None) -> str | None:
    if not name:
        return None
    path = Path(name) if Path(name).is_absolute() else Path(root) / name
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _target_is_file(root: str, name: str | None, kind: str) -> str | None:
    if not name:
        return None
    path = Path(name) if Path(name).is_absolute() else Path(root) / name
    return None if path.is_file() else f"the {kind} is not a file: {name}"


def _derived_command(request: FixRequest) -> str:
    if request.spec and request.cfg:
        if request.bundle:
            return (f"confirm_counterexample(root={request.root!r}, bundle={request.bundle!r}, "
                    f"module={request.spec!r}, cfg={request.cfg!r})")
        return f"check_tla(module={request.spec!r}, cfg={request.cfg!r}, profile='none', neighbours={{}})"
    if request.model:
        return f"check_alloy(model={request.model!r}, profile='none', neighbours={{}}, mode='code')"
    return "no check target"


def _outcome(level: str, verdict: str) -> str:
    if level in ("statically-confirmed", "model-level"):
        return "still-present"
    if verdict == "refuted":
        return "fixed-confirmed"
    return "uncertain"


def _deixon_evidence(result: Mapping[str, Any]) -> tuple[dict, str]:
    """The re-check's own evidence record, through the one validator: the external boundary is not widened here."""
    ev = result.get("evidence")
    causes = P.validate(ev)
    if causes:
        raise VerifyFixRefused("deixon check evidence refused: " + "; ".join(causes))
    level = ev["level"]
    if level not in DEIXON_LEVELS:
        raise VerifyFixRefused(f"deixon check evidence is {level!r}; expected one of {DEIXON_LEVELS}")
    return dict(ev), level


def _provenance_note(verdict: str, check_verdict: str) -> str:
    if verdict == "fixed-confirmed":
        return ("the re-check found no counterexample on the fixed tree; fixed-confirmed means the original "
                "trace no longer reproduces, not that the fix is proven correct")
    if verdict == "still-present":
        return "the re-check still shows the original defect on the fixed tree"
    if verdict == "model-changed":
        return "the spec text changed since the original trace was bound; the old trace was not re-run against the new model"
    if check_verdict == "refuted":
        return "the re-check found no counterexample, but the fix state is not established (see resolution)"
    return "the re-check could not confirm or refute the fix"


def _finish(request: FixRequest, verdict: str, evidence: dict | None, note: str,
            command: str, external: dict | None, reproducer: dict | None = None) -> "FixVerification":
    """The terminal result: resolution is computed from the literal rule, never supplied."""
    resolution = "verified" if (request.merged and request.on_main and verdict == "fixed-confirmed") else "open"
    assumptions: list[str] = []
    limits: list[str] = []
    if evidence:
        deixon_limits = evidence.get("limits") or {}
        assumptions = [str(a) for a in (deixon_limits.get("assumptions") or []) if a]
        limits = ([str(a) for a in (deixon_limits.get("unchecked") or []) if a]
                  + [str(a) for a in (deixon_limits.get("not_run") or []) if a])
    limits.append("deixon is static-only: the fixed tree was read, never executed")
    return FixVerification(verdict=verdict, resolution=resolution, evidence=evidence, external=external,
                           note=note, command=command, assumptions=assumptions, limits=limits,
                           reproducer=reproducer, impact=I.not_established_default())


def _filing_label(request: FixRequest) -> str:
    filing = str(request.filing or "").strip()
    if filing:
        return filing
    original = request.original or {}
    if original.get("id"):
        return str(original["id"])
    if request.spec:
        return Path(request.spec).stem
    if request.model:
        return Path(request.model).stem
    return "verify-fix"


@dataclass
class FixVerification:
    """One verify-fix result: the verdict, the computed resolution, and deixon's evidence (never blended with external)."""

    verdict: str
    resolution: str
    evidence: dict | None
    external: dict | None
    note: str
    command: str
    assumptions: list[str] = field(default_factory=list)
    limits: list[str] = field(default_factory=list)
    reproducer: dict | None = None
    impact: dict = field(default_factory=I.not_established_default)
    recorded: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def render(self) -> str:
        return render_fix(self)


def verify(request: FixRequest, *, check=None, log: "FixLog | None" = None) -> FixVerification:
    """Verify a fix against the fixed tree, never running the user's code.

    ``check`` is an optional callable returning a deixon check record —
    ``{"evidence": <provenance record>, "verdict": str, "confirmation": dict|None, "reasons": [...]}``.
    Its ``evidence`` must be a valid deixon record (``provenance.validate``); a record the validator
    refuses is refused here, never silently read. ``log`` is the tracker log the result is appended to
    (a local record only — nothing is posted or filed).
    """
    causes = validate_request(request)
    if causes:
        raise VerifyFixRefused("; ".join(causes))
    for name, kind in ((request.spec, "TLA+ spec"), (request.cfg, "TLA+ cfg"), (request.model, "Alloy model")):
        missing = _target_is_file(request.root, name, kind)
        if missing:
            raise VerifyFixRefused(missing)

    external = request.external_evidence()
    command = request.command or _derived_command(request)

    # a changed spec is model-changed; a changed cfg is uncertain — neither re-runs the old trace
    if request.spec and request.original_spec_text is not None:
        current = _current_text(request.root, request.spec)
        if current is not None and current != request.original_spec_text:
            return _record(request, _finish(request, "model-changed", None,
                                            _provenance_note("model-changed", ""), command, external), log)
    if request.cfg and request.original_cfg_text is not None:
        current = _current_text(request.root, request.cfg)
        if current is not None and current != request.original_cfg_text:
            return _record(request, _finish(request, "uncertain", None,
                                            "the cfg changed since the original run; the old bounds no longer "
                                            "describe this re-check", command, external), log)

    if check is None:
        return _record(request, _finish(request, "uncertain", None,
                                        "no static check ran: pass spec+cfg (TLA+) or model (Alloy) to re-check",
                                        command, external), log)

    result = check()
    if not isinstance(result, Mapping):
        raise VerifyFixRefused("a deixon check returns a record (evidence, verdict, confirmation, reasons)")
    evidence, level = _deixon_evidence(result)
    check_verdict = str(result.get("verdict") or "")
    verdict = _outcome(level, check_verdict)
    outline = None
    confirmation = result.get("confirmation")
    if isinstance(confirmation, dict):
        outline = RP.build(confirmation).to_dict()
    note = str(result.get("note") or _provenance_note(verdict, check_verdict))
    return _record(request, _finish(request, verdict, evidence, note, command, external, outline), log)


def _record(request: FixRequest, result: FixVerification, log: "FixLog | None") -> FixVerification:
    if log is None:
        return result
    original = request.original or {}
    record = {
        "filing": _filing_label(request),
        "verdict": result.verdict,
        "resolution": result.resolution,
        "merged": bool(request.merged),
        "on_main": bool(request.on_main),
        "revision": request.revision,
        "command": result.command,
        "note": result.note,
        "evidence_level": (result.evidence or {}).get("level"),
        "spec": request.spec,
        "cfg": request.cfg,
        "model": request.model,
        "original_id": original.get("id"),
    }
    result.recorded = log.append(record)
    return result


# --- the renderer ------------------------------------------------------------------------------------------


def render_fix(v: FixVerification | Mapping[str, Any]) -> str:
    """The paste-ready report section: the verdict and resolution first, then deixon's evidence, never blended."""
    d = v.to_dict() if isinstance(v, FixVerification) else dict(v or {})
    evidence = d.get("evidence")
    external = d.get("external") or {}
    lines = ["Verify-fix result"]
    lines.append(f"  verdict: {d.get('verdict', 'uncertain')}")
    lines.append(f"  resolution: {d.get('resolution', 'open')}  "
                 "(verified = fix merged AND re-checked on main AND fixed-confirmed)")
    lines.append(f"  command: {d.get('command', '')}")
    if external:
        lines.append(f"  external provenance: level {external.get('level', 'external-unverified')} "
                     f"— source {external.get('source', '')}")
        lines.append("  the external observation stays external-unverified and is never counted as deixon's")
    if evidence:
        lines.append(f"  deixon provenance: level {evidence.get('level', 'uncertain')}")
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


# --- the tracker log ---------------------------------------------------------------------------------------


class FixLog:
    """``.deixon/verify-fix.jsonl`` under the repository root: the append-only verify-fix tracker record.

    One line per re-check, keyed by ``filing`` (the issue/filing reference, or a derived label). A line
    that is not JSON is refused, never dropped. Nothing here posts or files: the record is local only.
    """

    def __init__(self, root: str | Path) -> None:
        from .layout import state_dir
        self.dir = state_dir(root)
        self.path = self.dir / "verify-fix.jsonl"

    def append(self, record: Mapping[str, Any]) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        line = dict(record)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, sort_keys=True) + "\n")
        return line

    def lines(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise VerifyFixRefused(f"verify-fix.jsonl line {n} is not JSON ({exc}): a record that "
                                       "cannot be read is refused, never dropped") from exc
        return out

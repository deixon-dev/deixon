"""One call over a security slice: answer the obligations, run the controls, record, admit.

This is the tool's body. It does not invent a second path to a verdict: the obligations come from the
tree's facts, the controls run through the product's checker on the slice's own spec, and the
confirmation is the one ``confirm_counterexample`` recorded in the tree's log. What this module adds is
the record (the manifest), the six gates, and the refusal: no six, no category.

The confirmation is looked up, never re-derived: a manifest names a confirmation id, and the gate re-reads
it from the tree's log, so an id that was never confirmed cannot be pasted in.

The statement — the one sentence a category claim may print — is *not* written here. This module used to append
it once every gate but the wording gate had passed, and G6 then read it: the gate checked a record the run it
was grading had itself just produced, so its wording half was satisfied by construction and its pass counted
nothing a second party had supplied. The run now appends evidence only; the statement is appended by the
manifest's owner, and G6 refuses a statement the run (or anybody else) appended in the owner's place. Nothing in
deixon writes one, so a slice's statement is a hand-written record, exactly as its reviewer's reading is, and
G6's refusal for a missing statement says so. The claim a caller is handed is the one ``gates.admit`` composes
from the profile — the sentence and its limits together — so the wording cannot drift from the profile's.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import controls as _controls
from . import facts as _facts
from .gates import Admission, admit
from .manifest import Manifest, ManifestError, path_for, sha256_file
from .profile import PROFILE_PEER_KEX_RACE, Profile, get


def _confirmations(root: Path) -> list[dict]:
    """The tree's recorded static confirmations, oldest first (``FindingLog``'s append-only file)."""
    from ..layout import state_dir
    p = state_dir(Path(root)) / "confirmations.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def _is_the_location(item: str, want: str) -> bool:
    """Whether ``item`` names exactly the location ``want``: the tail of one location, never a substring.

    The comparison used to be ``want in item``, and both halves of a location are digits or name characters
    that extend each other: a sink at ``AbstractSession.java:77`` matched a record at ``AbstractSession.java:771``
    (another line) and a sink at ``Session.java:771`` matched one at ``AbstractSession.java:771`` (another file).
    A confirmation is looked up for one line of one file, so the record's location must *end* at that location,
    and only a path separator may sit in front of it: a longer file name's own characters, or a longer line
    number's digits, are not a boundary.
    """
    if item == want:
        return True
    if not item.endswith(want) or len(item) <= len(want):
        return False
    return item[-len(want) - 1] in "/\\"


def _sink_location(conf: dict, sink: dict) -> str | None:
    """The confirmation's location at the manifest's sink line, if it has one."""
    want = f"{sink.get('file')}:{sink.get('line')}"
    locs = conf.get("locations") or {}
    flat: list[str] = []
    for k, v in locs.items():
        if isinstance(v, str):
            flat.append(v)
        elif isinstance(v, dict) and "file" in v and "line" in v:
            flat.append(f"{v['file']}:{v['line']}")
        elif isinstance(v, dict):
            flat += [str(x) for x in v.values()]
        elif isinstance(v, (list, tuple)):
            flat += [str(x) for x in v]
    for item in flat:
        if _is_the_location(item, want):
            return want
    return None


def confirmation_for(root: str | Path, module: str, sink: dict) -> dict | None:
    """The newest recorded confirmation of ``module`` whose fault site is ``sink``, as a manifest record."""
    for conf in reversed(_confirmations(Path(root))):
        if conf.get("subject") not in (module, Path(module).stem):
            continue
        at = _sink_location(conf, sink)
        if at is None:
            continue
        return {"id": conf.get("id"), "verdict": conf.get("verdict"), "at": at,
                "confirm_kind": conf.get("kind"), "evidence": conf.get("evidence"),
                "abort": conf.get("abort") or _abort_from(conf)}
    return None


def _abort_from(conf: dict) -> str:
    """What the record itself says about the ending: a step's observed outcome, or an assumption naming it."""
    for a in conf.get("assumptions") or []:
        if "abort" in str(a).lower() or "exception" in str(a).lower():
            return str(a)
    for r in conf.get("reasons") or []:
        if "abort" in str(r).lower() or "exception" in str(r).lower():
            return str(r)
    return ""


def run(root: str | Path, name: str, *, spec: str | Path, cfg: str | Path, actor: str = "agent",
        profile: Profile = PROFILE_PEER_KEX_RACE, timeout: float = 300,
        confirmation_id: str | None = None) -> dict:
    """Answer, run, record and admit one slice. Returns the admission as the tool should show it."""
    root = Path(root)
    m = Manifest.load(root, name)
    m.validate_pins()
    pinned = (m.data.get("model") or {}).get("spec_sha256")
    actual = sha256_file(spec)
    if pinned != actual:
        raise ManifestError(f"the spec {Path(spec).name} is not the one the manifest pinned "
                            f"({actual[:12]} now, {str(pinned)[:12]} pinned): re-create the manifest or restore the "
                            f"spec, so the verdict stays about the model that was reviewed")
    sink = m.data.get("sink") or {}
    actors = m.data.get("actors") or {}

    obligations = _facts.read(root, actors, sink_line=sink.get("line"), profile=profile)
    for o in obligations:
        m.record("obligation", actor, id=o.id, passed=o.passed, evidence=o.evidence, missing=o.missing)

    runs = _controls.run(spec, cfg, profile, timeout=timeout)
    for r in runs:
        m.record("control", actor, id=r.id, outcome=r.outcome, expected=r.expected, ok=r.ok,
                 violated=r.violated, cfg=r.cfg, detail=r.detail, constant=r.constant, unread=r.unread)

    conf = None
    if confirmation_id:
        from ..repro import FindingLog
        rec = FindingLog(root).confirmation(confirmation_id)
        if rec is not None:
            at = _sink_location(rec, sink)
            conf = {"id": rec.get("id"), "verdict": rec.get("verdict"), "at": at,
                    "confirm_kind": rec.get("kind"), "evidence": rec.get("evidence"),
                    "abort": _abort_from(rec)}
    else:
        conf = confirmation_for(root, (m.data.get("model") or {}).get("module") or Path(spec).stem, sink)
    if conf is not None:
        abort = next((o.evidence for o in obligations if o.id == profile.abort.id and o.passed), None)
        m.record("confirmation", actor, **{**conf, "abort": conf.get("abort") or abort or ""})

    m.save()
    return _as_dict(admit(m, profile, root=root, confirmation=conf), m)


def _as_dict(a: Admission, m: Manifest) -> dict:
    return {
        "verdict": a.verdict,
        "passed": a.passed,
        "of": len(a.gates),
        "failed": list(a.failed),
        "gates": [{"id": g.id, "name": g.name, "passed": g.passed, "reason": g.reason} for g in a.gates],
        # The sentence with its limits, never the sentence alone: an admission's claim is a pair
        # (``gates.ClaimWithLimits``), and this renders both halves so a caller reading one field cannot print
        # the category claim without the narrowness the owner's rule requires beside it.
        "claim": None if a.claim is None else str(a.claim),
        "statement": a.statement,
        "manifest": str(path_for(m.root, m.name)),
        "next_step": ("Six of six. The sentence above is the only category claim allowed, with every limit beside it."
                 if a.verdict == "security" else
                 "Temporal-only: report the temporal defect, the confirmation id and the failing gates. Do not "
                 "name a CWE, a severity or an exploit."),
    }

def for_module(root: str | Path, spec: str | Path, cfg: str | Path) -> dict | None:
    """The admission block for a spec, when a security manifest names it; ``None`` otherwise.

    This is how the product's own path reaches the gates: ``confirm_counterexample`` calls it after the
    confirmation is on record, so a slice's security verdict arrives with the temporal one, not instead of
    it. A manifest beside a spec the manifest did not pin is refused, never re-pinned silently.
    """
    from ..layout import state_dir
    root = Path(root)
    d = state_dir(root) / "security"
    if not d.is_dir():
        return None
    stem = Path(spec).stem
    for p in sorted(d.glob("*.json")):
        try:
            data = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if (data.get("model") or {}).get("module") != stem:
            continue
        return run(root, p.stem, spec=spec, cfg=cfg, actor="confirm_counterexample")
    return None

"""One call over a security slice: answer the obligations, run the controls, record, admit.

This is the tool's body. It does not invent a second path to a verdict: the obligations come from the
tree's facts, the controls run through the product's checker on the slice's own spec, and the
confirmation is the one ``confirm_counterexample`` recorded in the tree's log. What this module adds is
the record (the manifest), the six gates, and the refusal: no six, no category.

The confirmation is looked up, never re-derived: a manifest names a confirmation id, and the gate re-reads
it from the tree's log, so an id that was never confirmed cannot be pasted in.

The statement — the one sentence a category claim may print — is written here, and only here: once every gate
but the wording gate has passed and the manifest's owner is somebody other than the implementer. Written at 6/6
instead it would be written only after G6 had passed, and G6 needs a statement: the gate a slice needs would be
one the slice's own evidence can never produce. G6 still decides the category, on the sentence, the limits and
the owner.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import controls as _controls
from . import facts as _facts
from .gates import Admission, admit, owner_problem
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
        if want in item:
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


def _sentence(m: Manifest, profile: Profile) -> str:
    """The profile's one allowed sentence, with this manifest's tree pin and fault site filled in."""
    tree, sink = m.data.get("tree") or {}, m.data.get("sink") or {}
    return profile.sentence(tree=tree.get("repo") or "repository", sha=tree.get("sha") or "",
                            sink=f"{sink.get('file')}:{sink.get('line')}")


def _states_the_claim(m: Manifest, a: Admission) -> bool:
    """Whether this run appends the claim's statement.

    The statement is the sentence a category claim is allowed to print, and G6 is the gate that checks it. Written
    only when the verdict is already ``security`` it would be written only after G6 had passed — and ``security``
    needs G6, which needs a statement: a fixed point at five of six, where the gate a slice needs is the one the
    slice's own evidence can never produce. So it is written here, before the six are read, on a condition that
    does not mention G6 at all: every gate but G6 has passed, and the manifest's owner is somebody other than the
    implementer. G6 then reads what was written, exactly as it reads a statement a person appended: the sentence,
    the limits, the owner.

    What that is not. It is not G6 grading its own output, because the wording is the profile's and the gate's
    verdict still decides the category: a statement that is not that sentence, or that drops a limit, or an owner
    who is the implementer, leaves the slice temporal-only with no claim. It is not the run relaxing the gate
    either: the evidence gates (the facts, the controls, the confirmation, the reviewer's fixed reading) all have
    to hold first, and a run whose evidence is short of that writes nothing at all. What the owner supplies by
    being named is the authority to make the claim, and that is checked before a word is written.
    """
    if m.of("statement") or a.verdict == "security":
        return False
    if owner_problem(m):
        return False
    return all(g.passed for g in a.gates if g.id != "G6")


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
                 violated=r.violated, cfg=r.cfg, detail=r.detail)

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
    admission = admit(m, profile, root=root, confirmation=conf)
    if _states_the_claim(m, admission):
        m.record("statement", actor, text=_sentence(m, profile), limits=list(profile.limits))
        m.save()
        admission = admit(m, profile, root=root, confirmation=conf)
    return _as_dict(admission, m)


def _as_dict(a: Admission, m: Manifest) -> dict:
    return {
        "verdict": a.verdict,
        "passed": a.passed,
        "of": len(a.gates),
        "failed": list(a.failed),
        "gates": [{"id": g.id, "name": g.name, "passed": g.passed, "reason": g.reason} for g in a.gates],
        "claim": a.claim,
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

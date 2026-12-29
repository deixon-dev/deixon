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
from ..errors import Refusal


def _named(root: Path, p: Path) -> str:
    """A path as a refusal names it: relative to the tree, so the message reads the same anywhere
    and never quotes a machine path."""
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return p.name


def _confirmations(root: Path) -> list[dict]:
    """The tree's recorded static confirmations, oldest first (``FindingLog``'s append-only file).

    A line that is not JSON is refused, naming the file and the line: dropping it would make the
    newest confirmation vanish from the record, and the gate that reads it would read an older one
    or none. ``repro.FindingLog._read`` reads the same file and refuses the same line, so the two
    readers of one log agree."""
    from ..layout import state_dir
    p = state_dir(Path(root)) / "confirmations.jsonl"
    if not p.exists():
        return []
    out = []
    for n, line in enumerate(p.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise Refusal(f"{_named(Path(root), p)} line {n} is not JSON ({exc}): a confirmation that "
                          "cannot be read is refused, never dropped") from exc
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


def _manifest_conf(rec: dict, sink: dict) -> dict | None:
    """A confirmation record as a manifest names it, when its fault site is the manifest's sink; else None."""
    at = _sink_location(rec, sink)
    if at is None:
        return None
    return {"id": rec.get("id"), "verdict": rec.get("verdict"), "at": at,
            "confirm_kind": rec.get("kind"), "evidence": rec.get("evidence"),
            "abort": rec.get("abort") or _abort_from(rec)}


def confirmation_for(root: str | Path, module: str, sink: dict) -> dict | None:
    """The newest recorded confirmation of ``module`` whose fault site is ``sink``, as a manifest record."""
    for conf in reversed(_confirmations(Path(root))):
        if conf.get("subject") not in (module, Path(module).stem):
            continue
        got = _manifest_conf(conf, sink)
        if got is not None:
            return got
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
        confirmation_id: str | None = None, confirmation: dict | None = None) -> dict:
    """Answer, run, record and admit one slice. Returns the admission as the tool should show it.

    ``confirmation`` is the call's own confirmation record, handed in rather than looked up: a caller that
    reads the admission *before* it writes the record (``mcp/server._with_admission``) still admits against
    it, and a refusal leaves no confirmation in the tree's log. When it is given the log is not consulted.
    """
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
    if confirmation is not None:
        conf = _manifest_conf(confirmation, sink)
    elif confirmation_id:
        from ..repro import FindingLog
        rec = FindingLog(root).confirmation(confirmation_id)
        if rec is not None:
            conf = _manifest_conf(rec, sink)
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

def for_module(root: str | Path, spec: str | Path, cfg: str | Path,
               confirmation: dict | None = None) -> dict | None:
    """The admission block for a spec, when a security manifest names it; ``None`` otherwise.

    This is how the product's own path reaches the gates: ``confirm_counterexample`` calls it with the
    confirmation that call produced, reads the block, and records the confirmation afterwards, so a slice's
    security verdict arrives with the temporal one — and a refusal left no confirmation behind. A manifest
    beside a spec the manifest did not pin is refused, never re-pinned silently.

    A manifest that is not JSON is refused by name. It is refused for **every** spec this tree is asked
    about, not just the one it may pin: the module it pins is in the bytes nothing can read, so the one spec
    it does pin cannot be told from the others, and skipping it would report that slice as having no
    security admission when in fact its admission is unreadable -- the fail-open this class is about.
    Every manifest is read before any of them is matched, so which spec is asked about, and which
    manifest sorts first, cannot decide whether the malformed one is seen.
    ``mcp/server.py:_with_admission`` re-raises that refusal for the tool's floor to answer, and records no
    confirmation: a manifest that cannot be read refuses every **Java** spec's admission in the tree -- the
    one it pins and an unrelated one alike -- so it costs the temporal verdict for every Java spec there.
    Only the Java arm of ``confirm_counterexample`` calls ``_with_admission``; the Python, Go, Node and Lean
    arms call ``refuse_non_java`` instead, which refuses a spec a manifest names (``SecurityProfileJavaOnly``)
    and answers as before for every other spec. ``generate_skeleton`` never reads a manifest at all."""
    root = Path(root)
    for p, data in _manifests(root):
        if (data.get("model") or {}).get("module") != Path(spec).stem:
            continue
        return run(root, p.stem, spec=spec, cfg=cfg, actor="confirm_counterexample",
                   confirmation=confirmation)
    return None


class SecurityProfileJavaOnly(Refusal):
    """A security manifest names a spec confirmed on a non-Java arm: every security profile is Java-only.

    The outcome is the class name, ``SecurityProfileJavaOnly``, answered as the ``refused`` field by the
    tool's funnel. The profiles' obligations are read from Java facts only (``security/facts.py``), so no
    admission can be computed on another language's tree; answering the confirmation without the block would
    read as "this slice has no security admission", which is the silent fail-open this refusal closes."""


def refuse_non_java(root: str | Path, spec: str | Path, lang: str) -> None:
    """Refuse a non-Java confirmation of a spec a security manifest names; return ``None`` otherwise.

    Called by the Python, Go, Node and Lean arms of ``confirm_counterexample`` after the arm's own confirm
    and before the confirmation is recorded, so a refusal leaves no confirmation behind. With no manifest
    naming the spec this does nothing, and the arm answers exactly as it did. A manifest that cannot be
    read is refused as ``for_module`` refuses it. The match keys on the module pin, never on the profile
    field, so the reason names the manifest, the spec and the arm always, and the profile only when the
    manifest carries one."""
    root = Path(root)
    stem = Path(spec).stem
    for p, data in _manifests(root):
        if (data.get("model") or {}).get("module") != stem:
            continue
        name = data.get("profile") or None
        under = f" under the security profile {name!r}" if name else ""
        raise SecurityProfileJavaOnly(
            f"{_named(root, p)} names the spec {stem}{under}, and this tree "
            f"was confirmed on the {lang} arm: security profiles are Java-only (their obligations are read "
            f"from Java facts), so no admission can be computed here and none is reported as absent. "
            f"There is no bypass flag; a spec no security manifest names confirms on the {lang} arm as before.")


def _manifests(root: Path) -> list[tuple[Path, dict]]:
    """Every security manifest under ``root``, read before any is matched; an unreadable one is refused."""
    from ..layout import state_dir
    d = state_dir(root) / "security"
    if not d.is_dir():
        return []
    manifests: list[tuple[Path, dict]] = []
    for p in sorted(d.glob("*.json")):
        if not p.is_file():
            continue                      # a folder named *.json is not a manifest, and pins nothing
        try:
            data = json.loads(p.read_text())
        except OSError as exc:
            raise Refusal(f"{_named(root, p)} cannot be read ({exc.strerror or type(exc).__name__}): a "
                          "security manifest that cannot be read is refused, never skipped -- it may "
                          "pin this module") from exc
        except json.JSONDecodeError as exc:
            raise Refusal(f"{_named(root, p)} is not JSON ({exc}): a security manifest that cannot be "
                          "read is refused, never skipped -- it may pin this module") from exc
        manifests.append((p, data))
    return manifests

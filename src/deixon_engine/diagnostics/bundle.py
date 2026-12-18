"""Issue bundles: collect context locally, review it, approve it.

Layout under ``<root>/.deixon/issues/<id>/`` (``layout.state_dir``):

- ``manifest.json`` — id, engine version/digest, failing tool, sanitized
  args, error text, file hashes, repro record, approvals, filing record.
- ``raw/`` — copied context, unredacted, local-only. Never zipped.
- ``redacted/`` — the shippable tree (``redact.py``). Only this ships.
- ``map.json``, ``leak.json``, ``review.json`` — the rename map, the
  last scan, the person's decision.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import shutil
from pathlib import Path

from .. import __version__
from .. import impact as I
from .. import provenance as P
from .. import reproducer as RP
from ..layout import state_dir
from . import IssueRefused

SECRET_KEYS = ("token", "key", "secret", "password", "auth")


def _utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def engine_digest() -> str:
    """Short digest of the running engine's own bytes (version + sources)."""
    from .. import __file__ as pkg_init
    h = hashlib.sha256(__version__.encode())
    for p in sorted(Path(pkg_init).resolve().parent.rglob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def _next_id(issues: Path) -> str:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    cand = f"issue-{stamp}"
    n = 0
    while (issues / cand).exists():
        n += 1
        cand = f"issue-{stamp}-{n}"
    return cand


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sanitize_args(args: dict) -> dict:
    """Drop credential-shaped values; the bundle must not hoard secrets."""
    return {k: ("<redacted-secret>" if any(s in k.lower() for s in SECRET_KEYS) else v)
            for k, v in args.items()}


def collect_bundle(root: str | Path, tool: str, error: str, spec_paths: list[str] | None = None,
                   extra_files: list[str] | None = None, args: dict | None = None,
                   note: str = "", evidence: dict | None = None,
                   impact: dict | None = None,
                   reproducer_outline: dict | None = None) -> dict:
    """Copy context into a new local bundle. Nothing leaves the machine.

    ``evidence`` is the bundle's provenance record (default ``uncertain``: the report is
    collected, not yet confirmed).  An external observation is never a default and must be
    passed with ``level: external-unverified`` and its origin in ``source``.  ``impact`` is the
    bundle's reported-impact record (default the not-established form: a consequence is never
    fabricated).

    ``reproducer_outline`` (T5) is the human-runnable recipe a finding carries; it is stored
    in the manifest and ships redacted. An outline whose ``not_run`` is not true, or whose
    ``entry: none`` has no reason, is refused here, and the rendered block always carries the
    ``NOT_RUN`` marker.
    """
    if not Path(root).is_dir():
        raise IssueRefused(f"not a directory: {root}")
    outline = dict(reproducer_outline) if reproducer_outline is not None else None
    if outline is not None:
        causes = RP.validate(outline)
        if causes:
            raise IssueRefused("reproducer outline refused: " + "; ".join(causes))
    issues = state_dir(root) / "issues"
    issues.mkdir(parents=True, exist_ok=True)
    bundle = issues / _next_id(issues)
    raw = bundle / "raw"
    raw.mkdir(parents=True)
    files = []
    for src in list(spec_paths or []) + list(extra_files or []):
        p = Path(src)
        if not p.is_file():
            raise IssueRefused(f"bundle input is not a file: {src}")
        dest = raw / p.name
        i = 0
        while dest.exists():
            i += 1
            dest = raw / f"{p.stem}-{i}{p.suffix}"
        shutil.copy(p, dest)
        files.append({"name": dest.name, "sha256": _sha256_file(dest)})
    (raw / "error.txt").write_text(error)
    engine = {"version": __version__, "digest": engine_digest()}
    manifest = {"id": bundle.name, "created": _utcnow(), "tool": tool,
                "args": sanitize_args(args or {}), "note": note,
                "engine": engine, "evidence": dict(evidence) if evidence is not None
                else P.evidence(basis="read", engine=engine),
                "impact": dict(impact) if impact is not None else I.not_established_default(),
                "reproducer_outline": outline,
                "files": files, "repro": None, "approvals": [], "filed": None}
    (bundle / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return {"bundle": str(bundle), "id": bundle.name, "files": [f["name"] for f in files]}


def validate_bundle_evidence(manifest: dict, *, basis: str | None = None) -> list[str]:
    """The bundle's provenance record through the one validator; the filing gate refuses on any cause.

    An ``external-unverified`` bundle carries an external claim and must not be filed as if deixon
    had confirmed it — the renderer labels it, and the gate refuses a record that crosses the
    boundary.
    """
    return P.validate(manifest.get("evidence"), basis=basis)


def validate_bundle_impact(manifest: dict) -> list[str]:
    """The bundle's reported-impact record through the one validator.

    A vague consequence ("may cause issues") is refused here rather than filed, and the
    not-established form is the honest alternative to a fabricated end-state.
    """
    return I.validate(manifest.get("impact"))


def load_manifest(bundle: str | Path) -> dict:
    bundle = Path(bundle)
    mf = bundle / "manifest.json"
    if not mf.is_file():
        raise IssueRefused(f"not an issue bundle (no manifest.json): {bundle}")
    return json.loads(mf.read_text())


def save_manifest(bundle: str | Path, manifest: dict) -> None:
    Path(bundle, "manifest.json").write_text(json.dumps(manifest, indent=2))


def bundle_digest(bundle: str | Path) -> str:
    """Digest of everything the person approved: redacted tree + map + scan + repro record."""
    bundle = Path(bundle)
    h = hashlib.sha256()
    red = bundle / "redacted"
    if red.is_dir():
        for p in sorted(red.rglob("*")):
            if p.is_file():
                h.update(str(p.relative_to(red)).encode() + b"\0" + p.read_bytes() + b"\0")
    manifest = load_manifest(bundle)
    for name in ("map.json", "leak.json"):
        f = bundle / name
        h.update(name.encode() + b"\0" + (f.read_bytes() if f.is_file() else b"") + b"\0")
    h.update(json.dumps(manifest.get("repro"), sort_keys=True).encode())
    return h.hexdigest()[:16]


def review_sheet(bundle: str | Path) -> dict:
    """What the person sees before approving: files, map, scan, repro, approvals."""
    bundle = Path(bundle)
    manifest = load_manifest(bundle)
    red = bundle / "redacted"
    sheet: dict = {"bundle": str(bundle), "id": manifest["id"], "tool": manifest["tool"],
                   "engine": manifest["engine"], "note": manifest.get("note", ""),
                   "raw_files": [f["name"] for f in manifest.get("files", [])],
                   "redacted_files": sorted(str(p.relative_to(red)) for p in red.rglob("*")
                                            if p.is_file()) if red.is_dir() else [],
                   "repro": manifest.get("repro"), "approvals": manifest.get("approvals", []),
                   "reproducer_outline": manifest.get("reproducer_outline")}
    for name in ("map.json", "leak.json"):
        f = bundle / name
        sheet[name.removesuffix(".json")] = json.loads(f.read_text()) if f.is_file() else None
    return sheet


def record_review(bundle: str | Path, decision: str) -> dict:
    """Record the person's approve/reject over the current digest. The caller passes the
    person's own words (as with golden_review): the tool cannot tell who chose."""
    if decision not in ("approve", "reject"):
        raise IssueRefused(f"decision must be 'approve' or 'reject', got {decision!r}")
    bundle = Path(bundle)
    manifest = load_manifest(bundle)
    if decision == "approve" and not (bundle / "redacted").is_dir():
        raise IssueRefused("nothing to approve: run redact_issue_bundle first (raw/ never ships)")
    record = {"decision": decision, "at": _utcnow(), "digest": bundle_digest(bundle)}
    manifest["approvals"].append(record)
    (bundle / "review.json").write_text(json.dumps(record, indent=2))
    save_manifest(bundle, manifest)
    return record

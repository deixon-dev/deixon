"""Filing: zip the shippable tree, open the issue, attach the context.

The zip holds the redacted tree plus a shipped manifest (the rename map
applied to every string field) — never ``raw/``. The zipped bytes are
scanned for original tokens before anything is filed. Filing goes through
the person's own ``gh`` CLI (a secret gist carrying the zip
base64-encoded — gists take text only — linked from the issue); without
``gh`` or auth the tool returns paste-ready text instead of failing.
Every gate refusal says what would satisfy it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

from . import IssueRefused
from .bundle import bundle_digest, load_manifest, save_manifest, validate_bundle_evidence, validate_bundle_impact
from .. import impact as I
from .. import provenance as P
from .. import reproducer as RP
from .redact import _apply_to_text, leak_scan

# Where the tool files issues about itself; the MCP tool file_issue takes it as its default repo.
DEFAULT_REPO = "deixon-dev/deixon"


def gh_available() -> bool:
    return shutil.which("gh") is not None


def _run(argv: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def gh_authed() -> bool:
    if not gh_available():
        return False
    try:
        return _run(["gh", "auth", "status"], 30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _ship_manifest(bundle: Path, mapping: dict) -> dict:
    manifest = load_manifest(bundle)
    red = bundle / "redacted"
    shipped = dict(manifest)
    shipped["files"] = sorted(str(p.relative_to(red)) for p in red.rglob("*") if p.is_file())
    shipped.pop("filed", None)
    text = _apply_to_text(json.dumps(shipped, sort_keys=True), mapping)
    return json.loads(text)


def build_zip(bundle: str | Path) -> dict:
    """Zip redacted/ + shipped manifest + map/scan/review; scan the bytes; refuse on leak."""
    bundle = Path(bundle)
    mf = bundle / "map.json"
    if not mf.is_file():
        raise IssueRefused("no map.json: run redact_issue_bundle before building the zip")
    mapping = json.loads(mf.read_text())["map"]
    red = bundle / "redacted"
    if not red.is_dir():
        raise IssueRefused("no redacted/ tree: run redact_issue_bundle before building the zip")
    zp = bundle / "issue.zip"
    if zp.exists():
        zp.unlink()
    leak = json.loads((bundle / "leak.json").read_text()) if (bundle / "leak.json").is_file() else {}
    scrubbed_leak = {"clean": leak.get("clean", False),
                     "allowlisted": leak.get("allowlisted", []),
                     "leak_count": len(leak.get("leaks", [])),
                     "unknown_count": len(leak.get("unknowns", []))}
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(_ship_manifest(bundle, mapping), indent=2))
        zf.writestr("leak.json", json.dumps(scrubbed_leak, indent=2))
        # map.json stays local: it pairs neutral names back to project tokens.
        if (bundle / "review.json").is_file():
            zf.write(bundle / "review.json", "review.json")
        for p in sorted(red.rglob("*")):
            if p.is_file():
                zf.write(p, str(Path("redacted") / p.relative_to(red)))
    with zipfile.ZipFile(zp) as zf:
        for info in zf.infolist():
            blob = zf.read(info.filename).decode("utf-8", errors="replace")
            for tok in mapping:
                if tok in blob or tok in info.filename:
                    raise IssueRefused(f"original token {tok!r} survives in the zip ({info.filename})")
    h = hashlib.sha256()
    h.update(zp.read_bytes())
    return {"zip": str(zp), "sha256": h.hexdigest(), "bytes": zp.stat().st_size}


def _disclosure_lines(manifest: dict) -> list[str]:
    """The fixed Provenance & Disclosure block for an issue body, always first and always present.

    An external observation stays in its own labelled paragraph and is never presented as a
    deixon-confirmed result.
    """
    ev = manifest.get("evidence") or P.evidence(basis="read")
    engine = ev.get("engine") or {}
    version = engine.get("version") or manifest.get("engine", {}).get("version") or "unknown"
    digest = engine.get("digest") or manifest.get("engine", {}).get("digest")
    tool = f"deixon {version}" + (f" ({digest})" if digest else "")
    level = ev.get("level", "uncertain")
    lines = ["Provenance & Disclosure",
             f"- reporter: {tool} — automated static analysis; not a maintainer, not a runtime user",
             "- static-only: deixon read the code/model and did not run it",
             "- runtime_executed: false",
             f"- evidence level: {level}",
             f"- source: {ev.get('source', '')}"]
    if level == "external-unverified":
        lines.append("- this observation is from another tool or a runtime run and is NOT verified by "
                     "deixon; it is kept separate from any deixon evidence")
    for key in ("assumptions", "unchecked", "not_run"):
        for item in (ev.get("limits") or {}).get(key, []):
            lines.append(f"- {key}: {item}")
    return lines


def _impact_lines(manifest: dict, mapping: dict | None = None) -> list[str]:
    """The Reported impact block for an issue body, after the repro summary.

    The not-established form prints the explicit reason; a full form prints the five sections.
    Impact text is finding-specific, so it is run through the rename map when one is supplied.
    """
    apply = (lambda s: _apply_to_text(s, mapping)) if mapping else (lambda s: s)
    imp = manifest.get("impact") or I.not_established_default()
    lines = ["Reported impact"]
    if I.is_not_established(imp):
        lines.append(f"- not established: {apply(imp['not_established'])}")
        return lines
    lines.append(f"- consequence: {apply(imp['consequence'])}")
    for trigger in imp.get("triggers", []):
        lines.append(f"- trigger: {apply(trigger['condition'])} [{trigger['plausibility']}]")
    # P3: the reachability slot is never silently omitted — a determinable
    # reachability is printed, and an undetermined one says so explicitly.
    reachability = str(imp.get("reachability", "")).strip()
    if reachability:
        lines.append(f"- reachability: {apply(reachability)}")
    else:
        lines.append("- reachability: not checked")
    if str(imp.get("counter_case", "")).strip():
        lines.append(f"- counter-case: {apply(imp['counter_case'])}")
    lines.append("- not established: " + "; ".join(apply(x) for x in imp.get("not_established", [])))
    return lines


def render_body(bundle: str | Path, gist_url: str | None, body_extra: str = "") -> str:
    manifest = load_manifest(bundle)
    mapping = _mapping_of(Path(bundle))
    note = _apply_to_text(manifest.get("note", ""), mapping)
    repro = manifest.get("repro") or {}
    lines = _disclosure_lines(manifest)
    lines += ["", f"Tool: `{manifest['tool']}`",
              f"Engine: {manifest['engine']['version']} ({manifest['engine']['digest']})",
              f"Repro: {repro.get('entry', 'unrecorded')}"
              + (f" (redacted matches raw: {repro.get('match')})" if repro.get("entry") not in (None, "none")
                 else (f" — no isolated repro: {repro.get('reason', '')}" if repro else "")),
              "Redaction: leak scan clean, person-approved."]
    lines += ["", *(_impact_lines(manifest, mapping))]
    if manifest.get("reproducer_outline"):
        lines += ["", _apply_to_text(RP.render_outline(manifest["reproducer_outline"]), mapping).rstrip()]
    if note:
        lines += ["", note]
    if body_extra:
        lines += ["", body_extra]
    if gist_url:
        lines += ["", f"Context zip (base64 in gist, decode with `base64 -d`): {gist_url}"]
    return "\n".join(lines)


def filing_preview(bundle: str | Path, repo: str, title: str, body_extra: str = "") -> dict:
    bundle = Path(bundle)
    manifest = load_manifest(bundle)
    zf = build_zip(bundle)
    return {"bundle": str(bundle), "repo": repo, "title": title,
            "body": render_body(bundle, "<gist-url>", body_extra),
            "zip": zf, "approvals": manifest.get("approvals", []),
            "gh_available": gh_available(), "gh_authed": gh_authed()}


def filing_gates(bundle: str | Path, repo: str, title: str, body_extra: str = "") -> bool:
    """Run every filing gate: raises IssueRefused on any failure. Returns whether filing would
    upload (gh present and authed) rather than return paste-ready text. The tool pre-checks with
    this so the person is never asked about an unfilable bundle; file_issue re-runs it at commit
    time, so a bundle changed mid-elicitation refuses instead of uploading."""
    if not title.strip():
        raise IssueRefused("title is blank: say what the issue is")
    bundle = Path(bundle)
    manifest = load_manifest(bundle)
    causes = validate_bundle_evidence(manifest)
    if causes:
        raise IssueRefused("provenance record refused: " + "; ".join(causes))
    causes = validate_bundle_impact(manifest)
    if causes:
        raise IssueRefused("impact record refused: " + "; ".join(causes))
    approvals = manifest.get("approvals", [])
    if not approvals or approvals[-1].get("decision") != "approve":
        raise IssueRefused("not approved: the person's latest review decision must be approve")
    if approvals[-1]["digest"] != bundle_digest(bundle):
        raise IssueRefused("bundle changed since approval: re-run review_issue_bundle")
    scan = leak_scan(bundle)
    if not scan["clean"]:
        raise IssueRefused(f"scan is not clean (leaks={len(scan['leaks'])} unknowns={len(scan['unknowns'])} "
                           f"uncovered={len(scan['uncovered'])}): re-redact first")
    mapping = _mapping_of(bundle)
    file_tokens = json.loads((bundle / "map.json").read_text()).get("file_tokens", list(mapping))
    repro = manifest.get("repro") or {}
    freetext = [title, body_extra, repro.get("reason", ""),
                (repro.get("raw") or {}).get("detail", ""),
                (repro.get("redacted") or {}).get("detail", "")]
    for tok in file_tokens:
        if tok in mapping and any(tok in t for t in freetext):
            raise IssueRefused(f"project token {tok!r} in the title/body/repro text: "
                               "reword without project names")
    if not repro:
        raise IssueRefused("nothing verified: run verify_issue_repro (or record entry 'none' "
                           "with the reason no isolated repro exists)")
    if repro.get("entry") not in (None, "none") and repro.get("match") is not True:
        raise IssueRefused("redacted repro does not match the raw one: fix the redaction or record why none exists")
    return gh_available() and gh_authed()


def file_issue(bundle: str | Path, repo: str, title: str, body_extra: str = "",
               decision: str | None = None, filed_decided_by: dict | None = None) -> dict:
    """Gate, zip, gist, issue. Without gh/auth returns paste-ready text (filed False).
    Uploading needs ``filed_decided_by``: the person's accepting record (``file_issue``
    asks them), or ``{"via": "driver"}`` for a verified driver envelope."""
    if decision is None:
        return filing_preview(bundle, repo, title, body_extra)
    if decision != "file":
        raise IssueRefused(f"decision must be 'file', got {decision!r}")
    upload = filing_gates(bundle, repo, title, body_extra)
    bundle = Path(bundle)
    manifest = load_manifest(bundle)
    mapping = _mapping_of(bundle)
    zf = build_zip(bundle)
    if not upload:
        return {"filed": False,
                "reason": "gh CLI unavailable" if not gh_available() else "gh not authenticated",
                "paste_ready": {"title": title, "body": render_body(bundle, None, body_extra),
                                "zip": zf["zip"], "sha256": zf["sha256"]}}
    if not (isinstance(filed_decided_by, dict)
            and ((filed_decided_by.get("action") == "accept" and filed_decided_by.get("request_id"))
                 or filed_decided_by.get("via") == "driver")):
        raise IssueRefused("filing uploads to GitHub: refusing without the person's yes "
                           "(file_issue asks them by elicitation)")
    b64 = bundle / "issue.zip.b64"
    b64.write_text(base64.b64encode(Path(zf["zip"]).read_bytes()).decode() + "\n")
    ship_manifest = bundle / "manifest-shipped.json"
    ship_manifest.write_text(json.dumps(_ship_manifest(bundle, _mapping_of(bundle)), indent=2))
    gist = _run(["gh", "gist", "create", str(b64), str(ship_manifest), "-d",
                 f"deixon issue context {manifest['id']}"], 120)
    if gist.returncode != 0:
        return {"filed": False, "error": f"gist upload failed: {gist.stderr.strip()[:300]}"}
    gist_url = gist.stdout.strip().splitlines()[-1] if gist.stdout.strip() else ""
    body_file = bundle / "issue-body.md"
    body_file.write_text(render_body(bundle, gist_url, body_extra))
    issue = _run(["gh", "issue", "create", "--repo", repo, "--title", title,
                  "--body-file", str(body_file)], 120)
    if issue.returncode != 0:
        return {"filed": False, "error": f"issue create failed: {issue.stderr.strip()[:300]}",
                "gist_url": gist_url}
    record = {"issue_url": issue.stdout.strip().splitlines()[-1], "gist_url": gist_url,
              "repo": repo, "zip_sha256": zf["sha256"]}
    manifest["filed"] = record
    save_manifest(bundle, manifest)
    return {"filed": True, **record}


def _mapping_of(bundle: Path) -> dict:
    return json.loads((bundle / "map.json").read_text())["map"]

"""Who decided: the driver key's identity when one is configured, else
git user.email labelled unverified. Approvals in a registry always name who decided;
file-backend approvals keep today's form. Signatures are optional: with the driver
private key the approval line is signed, and ``verify_approvals`` checks it.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ..errors import Refusal
from ..registry.folder import Registry, canonical_jsonl
from .envelope import DriverRefused, load_pubkey
from .keys import sign_bytes, verify_bytes


def _git_email(root: str | Path) -> str | None:
    """Effective user.email when ``root`` is inside a git work tree, else None."""
    try:
        inside = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True, timeout=10)
        if inside.stdout.strip() != "true":
            return None
        out = subprocess.run(["git", "-C", str(root), "config", "user.email"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


def resolve_decided_by(root: str | Path, signer: dict | None = None) -> dict | None:
    """``signer``'s key when signing, else the configured driver key (unsigned claim),
    else git user.email (unverified), else None (the caller refuses)."""
    if signer is not None:
        return {"source": "driver-key", "key_id": signer["key_id"], "signed": True}
    try:
        key = load_pubkey(root)
    except DriverRefused:
        key = None
    if key is not None:
        kid, _, src = key
        return {"source": "driver-key", "key_id": kid, "via": src, "signed": False}
    email = _git_email(root)
    if email:
        return {"source": "git", "email": email, "verified": False}
    return None


def sign_line(private_hex: str, record: dict) -> str:
    """The signature over a jsonl record's canonical bytes (without any signature field)."""
    record = {k: v for k, v in record.items() if k != "signature"}
    return sign_bytes(private_hex, canonical_jsonl(record))


def verify_approvals(reg: Registry, store: str, keys: dict[str, str]) -> list[dict]:
    """Each ``approvals.jsonl`` line for ``store``: verified | tampered | unsigned |
    unknown-key. ``keys`` maps key ids to public hex (trust roots are deployment config:
    on one machine, the approving tree's driver.pub)."""
    out = []
    for rec in reg.read_jsonl(("approvals.jsonl",)):
        if rec.get("store") != store:
            continue
        decided = rec.get("decided_by") or {}
        sig = rec.get("signature")
        if not sig:
            out.append({"n": rec.get("n"), "status": "unsigned"})
            continue
        pub = keys.get(decided.get("key_id") or "")
        if pub is None:
            out.append({"n": rec.get("n"), "status": "unknown-key"})
            continue
        payload = {k: v for k, v in rec.items() if k != "signature"}
        out.append({"n": rec.get("n"),
                    "status": "verified" if verify_bytes(pub, canonical_jsonl(payload), sig) else "tampered"})
    return out


def load_signing_key() -> dict:
    """The driver signing key: ``DEIXON_DRIVER_KEY`` names a driver.key JSON file."""
    import os
    path = (os.environ.get("DEIXON_DRIVER_KEY") or "").strip()
    if not path:
        raise Refusal("signing needs DEIXON_DRIVER_KEY naming a driver.key JSON file")
    try:
        data = json.loads(Path(path).read_text())
        kid, priv = data["key_id"], data["private_key"]
    except (OSError, ValueError, KeyError):
        raise Refusal(f"DEIXON_DRIVER_KEY file {path} is not driver.key JSON")
    if not kid or len(priv) != 64:
        raise Refusal(f"DEIXON_DRIVER_KEY file {path} must hold a key id and 64 hex chars")
    return {"key_id": kid, "private_key": priv}

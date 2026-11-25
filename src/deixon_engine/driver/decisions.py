"""Driver decisions: apply the envelope's, refuse relayed forgeries.

Rule, uniform across golden baselines, issue approvals, and filings: once
the verified envelope covers a decision kind, the agent's relayed decision
for it is refused — the driver decides in the envelope, and ``decision``
takes the value ``"driver"`` to apply it. With no envelope coverage the
relayed human path works exactly as before.
"""

from __future__ import annotations

from pathlib import Path

from ..layout import STATE
from . import DriverRefused
from .backing import golden_backed, pinned
from .envelope import load_envelope


def _payload(root: str | Path) -> dict:
    env = load_envelope(root)
    return env["payload"] if env else {}


def _root_of(bundle: Path) -> Path:
    for cand in [bundle, *bundle.parents]:
        if (cand / STATE / "issues" / bundle.name).exists():
            return cand
    return bundle.parent


def resolve_golden(root: str | Path, presented: list[tuple[str, str, str]],
                   decision: str | None) -> str | None:
    """Map a golden_review decision through the envelope. Returns the
    decision to record with (accept/revise/reject/None)."""
    accepted = (_payload(root).get("golden") or {}).get("accept", [])
    covered = {(e["spec"], e["cfg"], e.get("lang", "tla")) for e in accepted}
    if decision == "driver":
        missing = [f"{s}:{c}" for s, c, lang in presented if (s, c, lang) not in covered]
        if missing:
            raise DriverRefused(f"driver envelope does not accept: {', '.join(missing)}")
        if not presented:
            raise DriverRefused("driver envelope cannot accept an empty review")
        return "accept"
    if decision == "accept" and (covered or pinned() is not None):
        raise DriverRefused("golden decisions come from the driver envelope in this run: "
                            "re-run with decision='driver' (or no envelope)")
    return decision


def resolve_issue_approve(bundle: str | Path, decision: str | None) -> str | None:
    """Map a review_issue_bundle decision through the envelope."""
    bundle = Path(bundle)
    root = _root_of(bundle)
    covered = (_payload(root).get("issues") or {}).get(bundle.name)
    if decision == "driver":
        if covered != "approve":
            raise DriverRefused(f"driver envelope does not approve bundle {bundle.name}")
        return "approve"
    if decision == "approve" and (covered or pinned() is not None):
        raise DriverRefused(f"bundle {bundle.name} is decided by the driver envelope: "
                            "re-run with decision='driver'")
    return decision


def resolve_filing(bundle: str | Path, repo: str, title: str, body_extra: str,
                   decision: str | None) -> tuple[str, str, str, str | None]:
    """Map a file_issue call through the envelope. Returns
    (repo, title, body_extra, decision) with envelope values winning."""
    bundle = Path(bundle)
    root = _root_of(bundle)
    entry = (_payload(root).get("filing") or {}).get(bundle.name)
    if decision == "driver":
        if not entry:
            raise DriverRefused(f"driver envelope carries no filing for bundle {bundle.name}")
        if pinned() is not None and (_payload(root).get("issues") or {}).get(bundle.name) != "approve":
            # the bundle's own approval record is a workspace file; pinned mode takes only the envelope's
            raise DriverRefused(f"driver envelope does not approve bundle {bundle.name}")
        return (entry.get("repo") or repo, entry["title"], entry.get("body_extra", ""), "file")
    if decision == "file" and (entry or pinned() is not None):
        raise DriverRefused(f"bundle {bundle.name} is filed by the driver envelope: "
                            "re-run with decision='driver'")
    return repo, title, body_extra, decision


def require_golden_backed(root: str | Path, store: str | Path) -> None:
    """Pinned driver mode: every property the golden store holds must be one a signed envelope accepted.
    The store is a workspace file, so a property written into it by hand is refused here. (A property removed
    from it by hand is not detected: the store keeps no signed list of what it must hold.)"""
    if pinned() is None:
        return
    import json
    p = Path(store)
    data = json.loads(p.read_text()) if p.is_file() else {}
    bad = [f"{e.get('spec')}:{e.get('cfg')}" for e in data.get("properties", [])
           if not golden_backed(root, e.get("spec"), e.get("cfg"), e.get("lang", "tla"))]
    if bad:
        raise DriverRefused(f"golden store holds properties no signed driver envelope accepted: {', '.join(bad)}")

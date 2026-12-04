"""Detect optional integrations and record the person's choices.

Detection runs on every session start (a later manual install lights up
next time); offers happen once per integration (``offered`` is never
re-asked). Choices live in ``<root>/.deixon/integrations.yaml``.

``egm`` is the Elephant-Goldfish Model plugin, offered when its files or skills are seen; its choice carries
``options`` (``upstream``: start requirements from its design docs; ``downstream``: write deixon's constraints
for its reviewers). ``fresh-readers`` (after EGM's Goldfish) is never detected: the requirements skill asks it
once, and when it is on the done-gates hold until fresh readings of the current document ran.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

from ..errors import Refusal
from ..layout import state_dir
from . import PETRA_TOOL_PREFIX
from .sdd import find_sdd_sources

KNOWN = ("sdd", "petra", "egm", "fresh-readers")
OPTIONS = {"egm": ("upstream", "downstream")}


def sha_text(text: str) -> str:
    """Short content hash for drift records (sha256, first 16 hex)."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def record_path(root: str | Path) -> Path:
    return state_dir(Path(root)) / "integrations.yaml"


def load_record(root: str | Path) -> dict:
    p = record_path(root)
    if not p.exists():
        return {"offered": [], "choices": {}, "options": {}, "egm_sources": {}, "sdd_sources": {}}
    try:
        data = yaml.safe_load(p.read_text()) or {}
    except yaml.YAMLError as exc:
        raise Refusal(f"cannot parse {p}: {exc}")
    return {"offered": list(data.get("offered") or []), "choices": dict(data.get("choices") or {}),
            "options": dict(data.get("options") or {}), "egm_sources": dict(data.get("egm_sources") or {}),
            "sdd_sources": dict(data.get("sdd_sources") or {})}


def _save(root: str | Path, rec: dict) -> None:
    p = record_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(rec, sort_keys=True))


def detect(root: str | Path, peer_tools: list[str] | None = None) -> dict:
    """What is available, what is already chosen, and what is owed an offer.

    ``peer_tools`` are the calling agent's visible MCP tool names; a
    ``petra_*`` tool means Petra's solvers are loaded. The engine cannot
    see the peer list itself, so the agent passes it.
    """
    root = Path(root)
    rec = load_record(root)
    found = []
    sdd = find_sdd_sources(root)
    if sdd:
        kinds = sorted({s.kind for s in sdd})
        found.append({"name": "sdd", "detail": f"{', '.join(kinds)} specs in the repo"})
    peers = [t.casefold() for t in (peer_tools or [])]
    if any(t == "petra" or t.startswith(PETRA_TOOL_PREFIX) for t in peers):
        found.append({"name": "petra", "detail": "petra tools in the agent's tool list"})
    from .egm import drift, find_egm
    egm = find_egm(root, peer_tools)
    if egm.present:
        found.append({"name": "egm", "detail": "Elephant-Goldfish Model: " + "; ".join(
            egm.markers + (["egm skills in the agent's list"] if egm.peer else [])),
            "ask": "two questions: start the requirements from its design docs (upstream)? write deixon's "
                   "checked constraints for its reviewers (downstream)?"})
    names = [f["name"] for f in found]
    out = {"found": found, "choices": {n: rec["choices"].get(n) for n in names},
           "offers": [n for n in names if n not in rec["offered"]]}
    if rec["options"]:
        out["options"] = rec["options"]
    if rec["egm_sources"]:
        out["egm_drift"] = drift(root, rec["egm_sources"])
    if rec["sdd_sources"]:
        out["sdd_drift"] = drift(root, rec["sdd_sources"])
    return out


def set_choice(root: str | Path, name: str, enabled: bool, options: dict | None = None) -> dict:
    """Record the person's choice (and that the offer was made), with its options (``egm``: upstream, downstream).
    Refused for an unknown integration or option."""
    if name not in KNOWN:
        raise Refusal(f"unknown integration {name!r}; known: {', '.join(KNOWN)}")
    allowed = OPTIONS.get(name, ())
    bad = sorted(set(options or {}) - set(allowed))
    if bad:
        raise Refusal(f"unknown option(s) {', '.join(bad)} for {name}; known: {', '.join(allowed) or 'none'}")
    rec = load_record(root)
    if name not in rec["offered"]:
        rec["offered"].append(name)
    rec["choices"][name] = bool(enabled)
    if allowed:
        rec["options"][name] = {o: bool(enabled) and bool((options or {}).get(o)) for o in allowed}
    _save(root, rec)
    return rec


def note_egm_sources(root: str | Path, hashes: dict[str, str]) -> None:
    """The EGM docs a requirements run read, by hash: ``detect`` reports any that changed since (drift)."""
    rec = load_record(root)
    rec["egm_sources"].update(hashes)
    _save(root, rec)


def note_sdd_sources(root: str | Path, hashes: dict[str, str]) -> None:
    """The SDD files an explicit read returned, by hash: ``detect`` reports drift since (same shape)."""
    rec = load_record(root)
    rec["sdd_sources"].update(hashes)
    _save(root, rec)

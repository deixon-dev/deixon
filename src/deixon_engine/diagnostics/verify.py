"""Repro fidelity: the redacted bundle must fail exactly like the raw one.

``verify_repro`` runs an isolated entry on the raw and the redacted spec
with the same isolated context (no profile, no neighbours, no index) and
compares outcome signatures. A mismatch refuses filing: the redaction
changed what the issue is. ``entry="none"`` records that no isolated
repro exists (with the reason); the person approves knowing that.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..errors import Refusal
from . import IssueRefused
from .bundle import load_manifest, save_manifest

ENTRIES = ("check_tla", "check_alloy", "lint_tla", "lint_alloy", "none")

_TREE_TAGS = re.compile(r"@(?:code|at)\b")


def _normalize(text: str, bundle: Path, mapping: dict | None = None) -> str:
    if mapping:
        from .redact import _apply_to_text
        text = _apply_to_text(text, mapping)
    return text.replace(str(bundle), "<BUNDLE>").replace(str(bundle / "raw"), "<RAW>")


def _signature(entry: str, spec: str, cfg: str | None, bundle: Path, timeout: float,
               mapping: dict | None = None) -> dict:
    from .. import gates
    try:
        if entry == "check_tla":
            verdict, _ = gates.check_tla(spec, cfg, profile="none", neighbours={},
                                         timeout=timeout, falsify=False)
            return {"outcome": verdict.outcome,
                    "detail": _normalize(verdict.detail or "", bundle, mapping)[:300]}
        if entry == "check_alloy":
            verdict, _ = gates.check_alloy(spec, profile="none", neighbours={},
                                           timeout=timeout, falsify=False)
            return {"outcome": verdict.outcome,
                    "detail": _normalize(verdict.detail or "", bundle, mapping)[:300]}
        if entry == "lint_tla":
            from ..tla.text import load_module
            from ..tla.cfg import load_cfg
            from ..lints import tla as tla_lints
            findings = tla_lints.lint_static(load_module(spec), load_cfg(cfg))
            return {"outcome": "lint-clean" if not findings else "lint-rejected",
                    "detail": ",".join(sorted(f.code for f in findings))}
        if entry == "lint_alloy":
            from ..alloy.text import load_model
            from ..lints import alloy as alloy_lints
            findings = alloy_lints.lint_static(load_model(spec), mode="requirements")
            return {"outcome": "lint-clean" if not findings else "lint-rejected",
                    "detail": ",".join(sorted(f.code for f in findings))}
    except Refusal as exc:
        return {"outcome": type(exc).__name__,
                "detail": _normalize(str(exc), bundle, mapping)[:300]}
    except Exception as exc:  # an engine crash is itself comparable evidence
        return {"outcome": f"crashed:{type(exc).__name__}",
                "detail": _normalize(str(exc), bundle, mapping)[:300]}
    raise IssueRefused(f"unknown repro entry {entry!r}; want one of {ENTRIES}")


def _under(bundle: Path, label: str, p: str) -> None:
    """Refuse a repro file outside the bundle (the repro lives in raw/)."""
    try:
        Path(p).resolve().relative_to(bundle.resolve())
    except (OSError, ValueError):
        raise IssueRefused(f"{label} is outside the bundle: {p!r} (the repro goes in raw/)")


def _refuse_tree_tags(label: str, p: str) -> None:
    """Refuse a repro spec pointing at the user's tree: a repro is a fresh
    minimal spec, never the user's slice with its tags still on."""
    try:
        text = Path(p).read_text(errors="replace")
    except OSError:
        return                        # not-a-file was already refused above
    hits = sorted(set(_TREE_TAGS.findall(text)))
    if hits:
        raise IssueRefused(f"{label} carries {', '.join(hits)}: a repro never points at the "
                           "user's tree — strip the tags (or minimize a fresh spec)")


def verify_repro(bundle: str | Path, entry: str, raw_spec: str = "", redacted_spec: str = "",
                 raw_cfg: str = "", redacted_cfg: str = "", reason: str = "",
                 timeout: float = 120) -> dict:
    """Run both sides, store the signatures and whether they match."""
    bundle = Path(bundle)
    manifest = load_manifest(bundle)
    if entry == "none":
        if not reason.strip():
            raise IssueRefused("entry 'none' needs the reason no isolated repro exists")
        manifest["repro"] = {"entry": "none", "reason": reason, "match": None}
        save_manifest(bundle, manifest)
        return manifest["repro"]
    if entry not in ENTRIES:
        raise IssueRefused(f"unknown repro entry {entry!r}; want one of {ENTRIES}")
    for label, p in (("raw_spec", raw_spec), ("redacted_spec", redacted_spec)):
        if not p or not Path(p).is_file():
            raise IssueRefused(f"{label} is not a file: {p!r}")
        _under(bundle, label, p)
    if entry in ("check_tla", "lint_tla"):
        for label, p in (("raw_cfg", raw_cfg), ("redacted_cfg", redacted_cfg)):
            if not p or not Path(p).is_file():
                raise IssueRefused(f"{label} is not a file: {p!r}")
            _under(bundle, label, p)
    _refuse_tree_tags("raw_spec", raw_spec)
    _refuse_tree_tags("redacted_spec", redacted_spec)
    mf = bundle / "map.json"
    mapping = json.loads(mf.read_text())["map"] if mf.is_file() else None
    raw = _signature(entry, raw_spec, raw_cfg or None, bundle, timeout, mapping)
    red = _signature(entry, redacted_spec, redacted_cfg or None, bundle, timeout)
    manifest["repro"] = {"entry": entry, "raw_spec": raw_spec, "redacted_spec": redacted_spec,
                         "raw": raw, "redacted": red, "match": raw == red}
    save_manifest(bundle, manifest)
    return manifest["repro"]

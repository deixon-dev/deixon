"""The lazy check: a slice a change touched, specified and confirmed
on the change's base and head trees.

The MCP tools ``lazy_check`` (the skeleton and property templates for the touched slices, within a budget) and
``confirm_on_both`` (one spec confirmed on both trees) are thin wrappers over the existing tools; this module holds
what they share: which touched proposals to take, the class of a base/head pair, and the record in
``<head>/.deixon/slices/lazy.jsonl`` that L1's status reads.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from ..layout import state_path

CLASSES = ("introduced", "fixed", "existing", "neither", "open")
_SURE = ("confirmed", "refuted")


def pick(flags: list[dict], budget: int, proposal: str | None = None) -> list[dict]:
    """The touched proposals to check: the named one, else the first ``budget`` unscreened ones (L1's order)."""
    if proposal:
        return [f for f in flags if f["id"] == proposal][:1]
    return [f for f in flags if f["status"] == "unscreened"][:max(0, budget)]


def classify(head: str | None, base: str | None) -> str:
    """A base/head pair of verdicts (module docstring): confirmed only at head is **introduced**, only at base
    **fixed**, at both **existing**, at neither **neither**; a side that is not confirmed or refuted (uncertain,
    mismatch, refused) makes it **open**."""
    if head not in _SURE or base not in _SURE:
        return "open"
    if head == "confirmed":
        return "existing" if base == "confirmed" else "introduced"
    return "fixed" if base == "confirmed" else "neither"


def record(head_root: str | Path, entry: dict) -> Path:
    d = state_path(head_root, "slices")
    d.mkdir(parents=True, exist_ok=True)
    f = d / "lazy.jsonl"
    with f.open("a") as fh:
        fh.write(json.dumps({**entry, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, sort_keys=True) + "\n")
    return f

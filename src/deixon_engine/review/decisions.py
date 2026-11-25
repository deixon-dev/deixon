"""A change's edits to
person-decided state.

A review of base -> head reads the head's code but the base's decisions (``layout.decisions_from``). Answers, the
scan policy, screen records (not lazy-check verdicts: evidence), accepted scenarios, answered questions, stored deployment answers and
the driver's files are what a person decided, and a change must not decide them for itself. This module flattens
each tree's ``layout.DECISION_STATE`` into subjects and lists every subject the head changes. The review reports
the list as ``decision_changes``; each one applies once a person accepts it, and until then the review used the
base's.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from ..layout import state_path

NOTE = ("the review used the base's decisions (answers, policy, screen records, scenarios, questions, deployment "
        "answers, driver files); the head changes these and they apply once a person accepts them")


def _flat(prefix: str, value, out: dict) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flat(f"{prefix}.{k}", v, out)
    else:
        out[prefix] = value


def _jsonl(p: Path) -> list[dict]:
    out = []
    for line in (p.read_text(errors="replace").splitlines() if p.is_file() else []):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _yaml(p: Path):
    try:
        return yaml.safe_load(p.read_text(errors="replace")) if p.is_file() else None
    except yaml.YAMLError:
        return {"<unreadable>": hashlib.sha256(p.read_bytes()).hexdigest()[:16]}


def read_decisions(root: str | Path) -> dict[str, tuple[str, object]]:
    """subject -> (file, value): every person-decided fact under ``root``'s state folder."""
    root = Path(root)
    out: dict[str, tuple[str, object]] = {}

    def put(file: str, flat: dict) -> None:
        for k, v in flat.items():
            out[k] = (file, v)

    for name in ("answers.yaml", "policy.yaml"):
        data = _yaml(state_path(root, name))
        if data:
            f: dict = {}
            _flat(name, data, f)
            put(name, f)
    aj = state_path(root, "answers.json")
    try:
        data = json.loads(aj.read_text()) if aj.is_file() else {}
    except ValueError:
        data = {"<unreadable>": hashlib.sha256(aj.read_bytes()).hexdigest()[:16]}
    for subj, rec in ((data.get("questions") or {}) if isinstance(data, dict) else {}).items():
        if isinstance(rec, dict):
            out[f"answer:{subj}"] = ("answers.json", rec.get("answer"))
    for owner, rec in ((data.get("sharing") or {}) if isinstance(data, dict) else {}).items():
        if isinstance(rec, dict):
            out[f"sharing:{owner}"] = ("answers.json", rec.get("shared"))
    for rec in _jsonl(state_path(root, "scenarios.jsonl")):
        if rec.get("digest"):
            out[f"scenario:{rec.get('id', '?')}:{rec['digest']}"] = ("scenarios.jsonl", "accepted")
    for rec in _jsonl(state_path(root, "questions.jsonl")):
        if rec.get("event") == "answered" and rec.get("id"):
            out[f"question:{rec['id']}"] = ("questions.jsonl", rec.get("answer"))
    from .touched import _statuses
    for pid, status in _statuses(root, lazy=False).items():     # screen verdicts only: lazy checks are evidence
        out[f"proposal:{pid}"] = ("slices/choices.jsonl", status)
    dd = state_path(root, "deployment")
    for mp in sorted(dd.rglob("*.json")) if dd.is_dir() else []:
        try:
            raw = json.loads(mp.read_text())
        except ValueError:
            continue
        rel = mp.relative_to(dd).as_posix()
        for dim, v in (raw.get("values") or {}).items():
            if isinstance(v, dict) and v.get("status") == "answered":
                out[f"deployment:{rel}:{dim}"] = (f"deployment/{rel}", v.get("value"))
        if raw.get("confirmation"):
            out[f"deployment:{rel}:confirmed"] = (f"deployment/{rel}", (raw["confirmation"] or {}).get("shown"))
    for name in ("driver.json", "driver.pub"):
        p = state_path(root, name)
        if p.is_file():
            out[name] = (name, hashlib.sha256(p.read_bytes()).hexdigest()[:16])
    return out


def decision_changes(base_root: str | Path, head_root: str | Path) -> dict:
    """``{"changes": [{file, subject, base, head}], "note"}``: every person-decided subject the head adds, removes or
    changes. Read outside any ``decisions_from`` window: each tree's own state."""
    b, h = read_decisions(base_root), read_decisions(head_root)
    changes = []
    for subj in sorted(set(b) | set(h)):
        bv, hv = b.get(subj, (None, None)), h.get(subj, (None, None))
        if bv[1] != hv[1] or (subj in b) != (subj in h):
            changes.append({"file": hv[0] or bv[0], "subject": subj,
                            "base": bv[1] if subj in b else None, "head": hv[1] if subj in h else None})
    return {"changes": changes, "note": NOTE if changes else "the change edits no person-decided state"}

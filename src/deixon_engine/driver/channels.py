"""Bot-team provenance: how many stored decisions arrived by each channel during a run.

A bot-team run's decisions are meant to come from the signed driver envelope; one that came by elicitation or the
answers file instead is a person (or a writer of those files) deciding. ``decision_channels`` counts the stored
decisions by the channel they record (``via``), so the framework loop and the done-gate can show the mix. It reads
the stores that carry a channel and a time: ``questions.jsonl`` answers, ``scenarios.jsonl`` acceptances,
``answers.json`` answers and sharing, and the deployment models' answers and confirmations. Read-only; never raises.

Golden acceptances and issue filings are not counted: they are stored in the golden store and the issue tracker,
not under the root, with no time of their own.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..layout import state_path

CHANNELS = ("elicitation", "driver-envelope", "answers-file")


def _jsonl(p: Path) -> list[dict]:
    try:
        lines = p.read_text().splitlines() if p.is_file() else []
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _at(rec: dict, prov: dict | None) -> float | None:
    for v in (rec.get("at"), (prov or {}).get("at")):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def run_start(root: str | Path) -> float | None:
    """When the current run began (``entry.json`` ``at``), or None: no run recorded, or an unreadable entry."""
    try:
        from ..refine.begin import read_entry
        at = (read_entry(root) or {}).get("at")
    except Exception:
        return None
    return float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None


def decision_channels(root: str | Path, since: float | None = None) -> dict:
    """``{"since", "by_channel": {via: n}, "by_store": {store: {via: n}}, "total"}``: stored decisions recorded at
    or after ``since`` (default: the run start; every decision when no run is recorded), by channel. A decision
    with no time is counted only when ``since`` is None. Never raises."""
    if since is None:
        since = run_start(root)
    by_store: dict[str, dict[str, int]] = {}

    def count(store: str, via, at: float | None) -> None:
        if since is not None and (at is None or at < since):
            return
        via = str(via or "elicitation")
        row = by_store.setdefault(store, {})
        row[via] = row.get(via, 0) + 1

    try:
        root = Path(root)
        for e in _jsonl(state_path(root, "questions.jsonl")):
            if e.get("event") == "answered":
                count("questions.jsonl", e.get("via"), _at(e, e.get("elicitation")))
        for rec in _jsonl(state_path(root, "scenarios.jsonl")):
            if rec.get("digest"):
                count("scenarios.jsonl", rec.get("via"), _at(rec, None))
        ap = state_path(root, "answers.json")
        try:
            data = json.loads(ap.read_text()) if ap.is_file() else {}
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            for key in ("questions", "sharing"):
                for rec in (data.get(key) or {}).values() if isinstance(data.get(key), dict) else []:
                    if isinstance(rec, dict):
                        prov = rec.get("elicitation") if isinstance(rec.get("elicitation"), dict) else {}
                        count("answers.json", prov.get("via"), _at(rec, prov))
        dd = state_path(root, "deployment")
        for mp in sorted(dd.rglob("*.json")) if dd.is_dir() else []:
            try:
                raw = json.loads(mp.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            for v in (raw.get("values") or {}).values():
                if isinstance(v, dict) and v.get("status") == "answered" and isinstance(v.get("elicitation"), dict):
                    count("deployment", v["elicitation"].get("via"), _at({}, v["elicitation"]))
            conf = raw.get("confirmation")
            if isinstance(conf, dict):
                count("deployment", conf.get("via"), _at(conf, None))
    except Exception as exc:                     # info only: never break a gate or the framework loop
        return {"since": since, "by_channel": {}, "by_store": by_store, "total": 0, "error": str(exc)}
    by_channel: dict[str, int] = {}
    for row in by_store.values():
        for via, n in row.items():
            by_channel[via] = by_channel.get(via, 0) + n
    return {"since": since, "by_channel": dict(sorted(by_channel.items())),
            "by_store": {k: dict(sorted(v.items())) for k, v in sorted(by_store.items())},
            "total": sum(by_channel.values())}

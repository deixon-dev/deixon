"""Pinned driver mode: stored decisions count only when a signed envelope backs them.

The envelope protects the tool path, but the records the tools write are files in a workspace the dev
bot can write (``scenarios.jsonl``, ``questions.jsonl``, ``answers.json``, the deployment models,
``policy.yaml``). Without a re-check, a dev bot closes ``refine_done`` by appending a line.

**Pinned mode** is on when ``DEIXON_DRIVER_PUBKEY`` is set in the server's environment (the
orchestrator-hosted setup; a key at ``.deixon/driver.pub`` stays tamper-evidence only). In it:

- every envelope that verifies is archived at ``.deixon/driver-envelopes/<digest>.json``. Each
  archived copy is checked again by its own signature whenever it is used, so the archive needs no
  protection beyond that: a dev bot can delete entries (its records then stop counting) but cannot
  add one;
- a stored decision counts only when its provenance names an archived envelope that verifies under
  the pinned key **and** that envelope's payload says the same thing. Elicitation and answers-file
  records do not count: a pinned bot team has no person, and either kind can be written by hand;
- ``answers.yaml`` is not read, since the dev bot can write it;
- nothing elicits: the questions go to the driver through ``open_questions``.

Records that do not count are left in place, ignored by every gate, and listed by ``audit``
(``driver_envelope_info`` reports them).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..layout import state_dir, state_path
from .keys import verify_bytes

ENV = "DEIXON_DRIVER_PUBKEY"


def pinned() -> tuple[str, str] | None:
    """(key_id, public_hex) when the key is pinned in the server's environment, else None."""
    from .envelope import load_pubkey
    if not (os.environ.get(ENV) or "").strip():
        return None
    kid, pub, _ = load_pubkey(".")          # env wins, so the root is never read here
    return kid, pub


def payload_digest(payload: dict) -> str:
    from .envelope import canonical
    return hashlib.sha256(canonical(payload)).hexdigest()


def archive_dir(root: str | Path) -> Path:
    return state_path(root, "driver-envelopes")


def archive(root: str | Path, env: dict) -> None:
    """Keep a verified envelope (``{"payload", "signature", "key_id"}``) by its payload digest. Not during a review's
    read of the base's decisions: that would write into the base tree."""
    from ..layout import decisions_redirected
    if decisions_redirected(root):
        return
    d = archive_dir(root)
    p = d / f"{payload_digest(env['payload'])}.json"
    if p.is_file():
        return
    d.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({k: env[k] for k in ("payload", "signature", "key_id")}, sort_keys=True))


def archived_payload(root: str | Path, digest: str | None) -> dict | None:
    """The archived payload with this digest, when its copy verifies under the pinned key; else None."""
    from .envelope import canonical
    key = pinned()
    if key is None or not digest or not all(c in "0123456789abcdef" for c in digest):
        return None
    p = archive_dir(root) / f"{digest}.json"
    try:
        env = json.loads(p.read_text())
        payload, sig, kid = env["payload"], env["signature"], env["key_id"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if kid != key[0] or not isinstance(payload, dict) or payload_digest(payload) != digest:
        return None
    return payload if verify_bytes(key[1], canonical(payload), sig) else None


def backing(root: str | Path, prov: dict | None) -> dict | None:
    """The payload backing a record's provenance, or None (not a driver record, wrong key, no verified copy)."""
    key = pinned()
    if key is None or not isinstance(prov, dict) or prov.get("via") != "driver-envelope":
        return None
    if prov.get("key_id") != key[0]:
        return None
    return archived_payload(root, prov.get("envelope"))


# ---- what each kind of record must match in its backing payload -------------------------------------------------

def scenario_backed(root, rec: dict) -> bool:
    p = backing(root, rec)
    return p is not None and rec.get("digest") in ((p.get("scenarios") or {}).get("accepted") or [])


def question_backed(root, qid: str, answer, choices: list[str], prov: dict | None) -> bool:
    p = backing(root, prov)
    if p is None or qid not in (p.get("free") or {}):
        return False
    typed = p["free"][qid]
    if typed == answer:
        return True
    from ..mcp.server import match_choice
    return bool(choices) and match_choice(typed, choices) == answer


def subject_backed(root, subject: str, answer, prov: dict | None) -> bool:
    p = backing(root, prov)
    if p is None:
        return False
    from ..deploy.answers import file_subjects, validate
    from ..errors import Refusal
    try:
        given = file_subjects(p.get("answers") or {})
        return subject in given and validate(subject, given[subject]) == answer
    except (Refusal, ValueError, TypeError, KeyError):
        return False


def sharing_backed(root, owner: str, shared, prov: dict | None) -> bool:
    p = backing(root, prov)
    if p is None:
        return False
    from ..deploy.answers import yes_no_unknown
    v = ((p.get("answers") or {}).get("sharing") or {}).get(owner)
    return v is not None and yes_no_unknown(v) is not None and yes_no_unknown(v) == shared


def dimension_backed(root, dimension: str, value: str, prov: dict | None) -> bool:
    p = backing(root, prov)
    if p is None:
        return False
    dims = (((p.get("answers") or {}).get("deployment") or {}).get("dimensions") or {})
    return dimension in dims and str(dims[dimension]).strip() == str(value).strip()


def confirm_backed(root, confirmation: dict | None) -> bool:
    p = backing(root, confirmation)
    return p is not None and (((p.get("answers") or {}).get("deployment") or {}).get("confirm") is True)


def evidence_backed(root, items: dict) -> bool:
    p = backing(root, (items or {}).get("decided_by"))
    if p is None:
        return False
    want = {k: v for k, v in ((p.get("answers") or {}).get("evidence") or {}).items() if k != "decided_by"}
    if not want:
        return False
    want.setdefault("modes", ["static"])
    have = {k: v for k, v in items.items() if k != "decided_by"}
    want = {k: v for k, v in want.items() if v not in (None, [], "")}
    return have == want


def judge_backed(root, items: dict) -> bool:
    p = backing(root, (items or {}).get("decided_by"))
    if p is None:
        return False
    want = {k: v for k, v in ((p.get("answers") or {}).get("judge") or {}).items() if k != "decided_by"}
    if not want:
        return False
    from ..deploy.answers import yes_no
    if "enabled" in want:
        want["enabled"] = yes_no(want["enabled"])
    want.setdefault("backends", ["api", "command", "hand-back"])   # the headless default, as written
    want = {k: v for k, v in want.items() if v not in (None, [], "")}
    have = {k: v for k, v in items.items() if k != "decided_by"}
    return have == want


def golden_backed(root, spec: str, cfg: str, lang: str) -> bool:
    """Whether any archived envelope accepts this golden property (the store records no provenance)."""
    for f in sorted(archive_dir(root).glob("*.json")) if archive_dir(root).is_dir() else []:
        p = archived_payload(root, f.stem)
        if p and any((e.get("spec"), e.get("cfg"), e.get("lang", "tla")) == (spec, cfg, lang)
                     for e in (p.get("golden") or {}).get("accept", [])):
            return True
    return False


# ---- the audit ---------------------------------------------------------------------------------------------------

def audit(root: str | Path) -> list[dict]:
    """Every stored decision under ``root`` that pinned mode ignores, as {store, what, why}. [] when not pinned."""
    if pinned() is None:
        return []
    from ..layout import state_path
    out: list[dict] = []

    def why(prov):
        via = (prov or {}).get("via") or "elicitation"
        return ("not a driver record" if via != "driver-envelope"
                else "no verified envelope under the pinned key says this")

    sp = state_path(root, "scenarios.jsonl")
    if sp.is_file():
        for line in sp.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                if not scenario_backed(root, rec):
                    out.append({"store": "scenarios.jsonl", "what": rec.get("id") or rec.get("digest"),
                                "why": why(rec)})
    qp = state_path(root, "questions.jsonl")
    if qp.is_file():
        choices: dict[str, list] = {}
        for line in qp.read_text().splitlines():
            if not line.strip():
                continue
            e = json.loads(line)
            if e.get("event") == "asked":
                choices[e["question"]["id"]] = e["question"].get("choices") or []
            elif e.get("event") == "answered" and not question_backed(
                    root, e["id"], e.get("answer"), choices.get(e["id"], []), e.get("elicitation")):
                out.append({"store": "questions.jsonl", "what": e["id"], "why": why(e.get("elicitation"))})
    ap = state_path(root, "answers.json")
    if ap.is_file():
        try:
            data = json.loads(ap.read_text())
        except ValueError:
            data = {}
        for subj, rec in ((data.get("questions") or {}) if isinstance(data, dict) else {}).items():
            if isinstance(rec, dict) and not subject_backed(root, subj, rec.get("answer"), rec.get("elicitation")):
                out.append({"store": "answers.json", "what": subj, "why": why(rec.get("elicitation"))})
        for owner, rec in ((data.get("sharing") or {}) if isinstance(data, dict) else {}).items():
            if isinstance(rec, dict) and not sharing_backed(root, owner, rec.get("shared"), rec.get("elicitation")):
                out.append({"store": "answers.json", "what": f"sharing:{owner}", "why": why(rec.get("elicitation"))})
    dd = state_path(root, "deployment")
    for mp in sorted(dd.rglob("*.json")) if dd.is_dir() else []:
        try:
            raw = json.loads(mp.read_text())
        except ValueError:
            continue
        rel = str(mp.relative_to(dd))
        for dim, v in (raw.get("values") or {}).items():
            if isinstance(v, dict) and v.get("status") == "answered" and not dimension_backed(
                    root, dim, v.get("value"), v.get("elicitation")):
                out.append({"store": f"deployment/{rel}", "what": dim, "why": why(v.get("elicitation"))})
        if raw.get("confirmation") and not confirm_backed(root, raw["confirmation"]):
            out.append({"store": f"deployment/{rel}", "what": "confirmation", "why": why(raw["confirmation"])})
    pp = state_path(root, "policy.yaml")
    if pp.is_file():
        import yaml
        data = yaml.safe_load(pp.read_text()) or {}
        ev = data.get("evidence") or {}
        if ev.get("decided_by") and not evidence_backed(root, ev):
            out.append({"store": "policy.yaml", "what": "evidence", "why": why(ev.get("decided_by"))})
        jd = data.get("judge") or {}
        if jd.get("decided_by") and not judge_backed(root, jd):
            out.append({"store": "policy.yaml", "what": "judge", "why": why(jd.get("decided_by"))})
    from ..deploy.answers import answers_path
    if answers_path(root).is_file():
        out.append({"store": "answers.yaml", "what": "the whole file",
                    "why": "pinned driver mode reads answers only from the envelope"})
    return out

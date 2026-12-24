"""Signed driver envelopes (``driver.json``) and their union with the answers file.

Envelope shape (all sections optional except ``driver``)::

    {"payload": {"driver": {"id": "requirements-bot", "round": 3},
                 "answers": {<answers.yaml sections>},
                 "free": {"<question-id>": "<text>"},
                 "scenarios": {"accepted": ["<digest>", ...]},
                 "golden": {"accept": [{"spec":, "cfg":, "lang"?}]},
                 "issues": {"<bundle-id>": "approve"},
                 "filing": {"<bundle-id>": {"title":, "repo"?, "body_extra"?}}},
     "signature": "<hex>", "key_id": "<id>"}

Signed bytes are the canonical JSON of ``payload``. The public key comes
from ``DEIXON_DRIVER_PUBKEY`` (``hex`` or ``key_id:hex``) or
``.deixon/driver.pub``; env wins. A present-but-bad envelope refuses
everything that would consult it — never silently ignored.

Rounds: ``payload.driver.round`` (an integer >= 1, signed with the rest) numbers the driver's rounds. Each
round first read is recorded as ``{round, digest, driver}`` in ``driver-rounds.jsonl``; from then on an envelope
with an older round, the same round over a different payload, no round, or another driver id is refused (a
replay, or a second payload claiming one round). The same round with the same payload is a re-read and passes:
one run reads ``driver.json`` many times. Before any round is recorded an envelope without one is accepted.

Union rule: envelope answers and answers.yaml answers merge; the same
subject answered differently in both refuses (neither source silently
wins); deployment answers must name one profile.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from ..deploy.answers import _DEPLOY_KEYS, file_subjects
from ..layout import STATE, state_dir, state_path
from . import DriverRefused
from .keys import verify_bytes

SECTIONS = frozenset({"deployment", "evidence", "sharing", "usage", "start_method",
                      "process_target", "process_lock", "loop", "options", "progress",
                      "failure", "scope", "judge", "decided_by"})


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def envelope_path(root: str | Path) -> Path:
    return state_path(root, "driver.json")              # through state_path, so a review reads the base's


def pubkey_path(root: str | Path) -> Path:
    return state_path(root, "driver.pub")


def load_pubkey(root: str | Path) -> tuple[str, str, str] | None:
    """(key_id, public_hex, source). Env wins; None when unconfigured."""
    env = (os.environ.get("DEIXON_DRIVER_PUBKEY") or "").strip()
    if env:
        kid, _, hexpart = env.partition(":")
        if not hexpart:
            kid, hexpart = "env", kid
        if len(hexpart) != 64:
            raise DriverRefused("DEIXON_DRIVER_PUBKEY must be 64 hex chars (key_id:hex ok)")
        return kid, hexpart, "env"
    p = pubkey_path(root)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text())
        kid, hexpart = data["key_id"], data["public_key"]
    except (ValueError, KeyError):
        raise DriverRefused(f"{p} must be {{\"key_id\", \"public_key\"}} JSON")
    if not kid or len(hexpart) != 64:
        raise DriverRefused(f"{p} must hold a key id and 64 hex chars")
    return kid, hexpart, "file"


def validate_payload(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise DriverRefused("envelope payload must be an object")
    top = {"driver", "answers", "free", "scenarios", "golden", "issues", "filing"}
    unknown = set(payload) - top
    if unknown:
        raise DriverRefused(f"envelope has unknown sections: {sorted(unknown)}")
    driver = payload.get("driver")
    if not isinstance(driver, dict) or not driver.get("id"):
        raise DriverRefused("envelope needs payload.driver.id naming the driver")
    rnd = driver.get("round")
    if "round" in driver and (not isinstance(rnd, int) or isinstance(rnd, bool) or rnd < 1):
        raise DriverRefused(f"envelope payload.driver.round must be an integer >= 1, got {rnd!r}")
    answers = payload.get("answers", {})
    if not isinstance(answers, dict) or set(answers) - SECTIONS:
        raise DriverRefused(f"envelope answers holds unknown sections: "
                            f"{sorted(set(answers) - SECTIONS)}")
    for sec in ("deployment", "evidence", "sharing", "usage", "start_method", "process_target",
                "process_lock", "loop", "options", "progress", "failure", "scope", "judge"):
        if sec in answers and not isinstance(answers[sec], dict):
            raise DriverRefused(f"envelope answers.{sec} must be a mapping")
    dep = answers.get("deployment") or {}
    if set(dep) - _DEPLOY_KEYS:
        raise DriverRefused(f"envelope answers.deployment holds unknown keys: "
                            f"{sorted(set(dep) - _DEPLOY_KEYS)}")
    if "dimensions" in dep and not isinstance(dep["dimensions"], dict):
        raise DriverRefused("envelope answers deployment.dimensions must be a mapping")
    free = payload.get("free", {})
    if not isinstance(free, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                             for k, v in free.items()):
        raise DriverRefused("envelope free must map question ids to text")
    sc = payload.get("scenarios", {})
    acc = sc.get("accepted", []) if isinstance(sc, dict) else None
    if not isinstance(sc, dict) or not isinstance(acc, list) or not all(isinstance(d, str) for d in acc):
        raise DriverRefused("envelope scenarios.accepted must be a list of digests")
    gold = payload.get("golden", {})
    acc = gold.get("accept", []) if isinstance(gold, dict) else None
    if not isinstance(gold, dict) or acc is None or not all(
            isinstance(e, dict) and e.get("spec") and e.get("cfg") for e in acc):
        raise DriverRefused("envelope golden.accept must list {spec, cfg} entries")
    issues = payload.get("issues", {})
    if not isinstance(issues, dict) or any(v != "approve" for v in issues.values()):
        raise DriverRefused("envelope issues maps bundle ids to 'approve'")
    filing = payload.get("filing", {})
    if not isinstance(filing, dict) or not all(
            isinstance(e, dict) and (e.get("title") or "").strip() for e in filing.values()):
        raise DriverRefused("envelope filing maps bundle ids to entries with a title")
    return payload


def load_envelope(root: str | Path) -> dict | None:
    """The verified payload, or None when no envelope file exists."""
    p = envelope_path(root)
    if not p.is_file():
        return None
    try:
        env = json.loads(p.read_text())
        payload, sig, kid = env["payload"], env["signature"], env["key_id"]
    except (ValueError, KeyError):
        raise DriverRefused(f"{p} must be {{\"payload\", \"signature\", \"key_id\"}} JSON")
    key = load_pubkey(root)
    if key is None:
        raise DriverRefused("a driver envelope is present but no public key is configured "
                            f"(DEIXON_DRIVER_PUBKEY or {STATE}/driver.pub)")
    want_kid, pub, _ = key
    if kid != want_kid:
        raise DriverRefused(f"envelope key {kid!r} does not match configured key {want_kid!r}")
    payload = validate_payload(payload)
    if not verify_bytes(pub, canonical(payload), sig):
        raise DriverRefused("envelope signature does not verify: not from the driver")
    check_round(root, payload)
    from .backing import archive, pinned
    if pinned() is not None:
        archive(root, {"payload": payload, "signature": sig, "key_id": kid})   # records cite it by digest
    return {"payload": payload, "key_id": kid}


def rounds_path(root: str | Path) -> Path:
    return state_path(root, "driver-rounds.jsonl")      # decision class: a review reads the base's, beside its envelope


def consumed_rounds(root: str | Path) -> list[dict]:
    """The rounds read so far, ``[{round, digest, driver, at}]`` in file order. A malformed file refuses: losing
    it would reopen every older round."""
    p = rounds_path(root)
    if not p.is_file():
        return []
    out = []
    for n, line in enumerate(p.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            ok = isinstance(rec, dict) and isinstance(rec.get("round"), int) and \
                isinstance(rec.get("digest"), str) and isinstance(rec.get("driver"), str)
        except ValueError:
            ok = False
        if not ok:
            raise DriverRefused(f"{p} line {n} is not a {{round, digest, driver}} record: repair or restore it")
        out.append(rec)
    return out


def check_round(root: str | Path, payload: dict) -> None:
    """Refuse a verified payload that replays or forks the driver's rounds; record a new round on its first read.

    Refused once any round is recorded here: no round; another driver id; a round older than the newest
    recorded; the same round as a recorded one over a different payload. Accepted: the newest round re-read
    unchanged (one run reads ``driver.json`` many times), or a newer round, which is recorded. Nothing is
    written during a review's read of the base's decisions."""
    from ..layout import decisions_redirected
    from .backing import payload_digest
    driver = payload["driver"]
    did, rnd = str(driver["id"]), driver.get("round")
    rows = consumed_rounds(root)
    if not rows and rnd is None:
        return
    digest = payload_digest(payload)
    if rows:
        if rnd is None:
            raise DriverRefused("the envelope has no payload.driver.round, but rounds of this driver are recorded "
                                "here: sign each round with driver.round raised by one")
        drivers = sorted({r["driver"] for r in rows})
        if did not in drivers:
            raise DriverRefused(f"the envelope is from driver {did!r}, but this root's rounds are "
                                f"{', '.join(map(repr, drivers))}'s")
        top = max(r["round"] for r in rows)
        if rnd < top:
            raise DriverRefused(f"the envelope is round {rnd}, older than round {top} already read here: "
                                f"a replayed envelope; sign the current round")
        same = [r for r in rows if r["round"] == rnd]
        if same:
            if same[0]["digest"] != digest:
                raise DriverRefused(f"round {rnd} was already read here with another payload: two signed "
                                    f"payloads claim one round; sign the change as round {top + 1}")
            return
    if decisions_redirected(root):
        return
    p = rounds_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps({"round": rnd, "digest": digest, "driver": did, "at": time.time()},
                           sort_keys=True) + "\n")


def envelope_info(root: str | Path) -> dict:
    """Machine-readable envelope state for the framework loop. Never raises."""
    from .backing import audit, pinned
    try:
        mode = {"pinned": pinned() is not None, "unbacked": audit(root)}
    except (DriverRefused, OSError, ValueError, KeyError, TypeError) as exc:
        mode = {"pinned": None, "unbacked": None, "audit_error": str(exc)}
    from .channels import decision_channels
    mode["decisions"] = decision_channels(root)
    p = envelope_path(root)
    if not p.is_file():
        return {"present": False, **mode}
    try:
        env = load_envelope(root)
    except DriverRefused as exc:
        return {"present": True, "valid": False, "error": str(exc), **mode}
    payload = env["payload"]
    out = {"present": True, "valid": True, "key_id": env["key_id"], **mode,
           "round": payload["driver"].get("round"),
           "covers": {k: (len(v) if isinstance(v, (dict, list)) else 1)
                      for k, v in payload.items() if k != "driver" and v}}
    dep = deployment_reach(root, (payload.get("answers") or {}).get("deployment"))
    if dep is not None:
        out["deployment"] = dep
    return out


def deployment_reach(root: str | Path, dep: dict | None) -> dict | None:
    """Which stored deployment models the envelope's deployment answers reach: the model under the profile
    they name, and any proposal that profile corrects. A ``note`` when models are stored and none is reached,
    so a driver's answers that miss say so instead of looking accepted. Never raises."""
    if not isinstance(dep, dict) or not dep.get("profile"):
        return None
    try:
        from ..deploy.model import canonical_profile
        from ..deploy.store import DeploymentStore, file_profile
        prof = canonical_profile(str(dep["profile"]))
        st = DeploymentStore(root)
        services = [str(dep["service"])] if dep.get("service") else \
            sorted(p.name for p in st.dir.iterdir() if p.is_dir()) if st.dir.is_dir() else []
        stored, reached = [], []
        for svc in services:
            for q in st.profiles(svc):
                stored.append(f"{svc}/{q}")
                fix = file_profile(root, svc, q)
                if canonical_profile(q) == prof or (fix is not None and fix["profile"] == prof):
                    reached.append(f"{svc}/{q}")
        out = {"profile": prof, "stored": stored, "reaches": reached}
        if stored and not reached:
            out["note"] = (f"the deployment answers are for profile {prof!r}, and no stored model takes them "
                           f"(stored: {', '.join(stored)}): they fill nothing until a model under {prof!r} is "
                           f"proposed or the envelope names a stored profile")
        return out
    except Exception as exc:                                    # info only: never break the framework loop
        return {"profile": str(dep.get("profile")), "error": str(exc)}


def union_subjects(root: str | Path, file_answers: dict | None) -> tuple[dict, dict]:
    """Typed subjects from answers.yaml merged with the verified envelope's.

    Returns (subjects, sources); sources maps each envelope-given subject to
    its driver provenance. The same subject answered differently in both
    refuses — neither source silently wins.
    """
    if not file_answers:
        yaml_sub = {}
    else:
        try:
            yaml_sub = file_subjects(file_answers)
        except Exception as exc:
            raise DriverRefused(f"answers file subjects are malformed: {exc}")
    env = load_envelope(root)
    if env is None:
        return yaml_sub, {}
    payload = env["payload"]
    from ..deploy.answers import validate
    from ..errors import Refusal
    try:
        env_sub = file_subjects(payload.get("answers", {}))
    except Exception as exc:
        raise DriverRefused(f"envelope answers are malformed: {exc}")
    for subject, value in env_sub.items():
        try:
            validate(subject, value)
        except Refusal as exc:
            raise DriverRefused(f"envelope answers {subject}: {exc}")
    for subject, value in env_sub.items():
        if subject in yaml_sub and yaml_sub[subject] != value:
            raise DriverRefused(f"driver and answers.yaml disagree on {subject}: "
                                f"driver says {value!r}, file says {yaml_sub[subject]!r}")
    prov = driver_provenance(root)
    merged, sources = dict(yaml_sub), {}
    for subject, value in env_sub.items():
        merged[subject] = value
        sources[subject] = prov
    return merged, sources


def driver_provenance(root: str | Path) -> dict | None:
    """Elicitation-shaped provenance for answers the envelope gives, or None."""
    env = load_envelope(root)
    if env is None:
        return None
    payload = env["payload"]
    who = f"driver:{payload['driver']['id']}"
    full = hashlib.sha256(canonical(payload)).hexdigest()
    digest = full[:12]
    try:
        at = envelope_path(root).stat().st_mtime
    except OSError:
        at = time.time()
    return {"action": "accept", "via": "driver-envelope", "key_id": env["key_id"],
            "driver": payload["driver"]["id"], "client": who, "at": at,
            "request_id": f"driver-envelope:{digest}", "envelope": full,
            "file": str(envelope_path(root))}


def union_answers(root: str | Path, file_answers: dict | None) -> tuple[dict, dict]:
    """Merge answers.yaml answers with the verified envelope's. Returns
    (merged af-shaped dict, sources); sources maps each envelope-given
    subject — typed subjects plus ``profile``, ``dimension:<name>``,
    ``confirm``, ``evidence``, ``judge`` and ``sharing:<owner>`` — to its driver
    provenance. Same subject, different value refuses; deployment answers
    must name one profile."""
    _, sources = union_subjects(root, file_answers)
    env = load_envelope(root)
    if env is None:
        return dict(file_answers or {}), {}
    prov = driver_provenance(root)
    env_answers = {k: v for k, v in env["payload"].get("answers", {}).items() if k != "decided_by"}
    merged = _deep_merge(dict(file_answers or {}), env_answers)
    dep_y = (file_answers or {}).get("deployment") or {}
    dep_e = env_answers.get("deployment") or {}
    if dep_y and dep_e and str(dep_y.get("profile", "")) != str(dep_e.get("profile", "")):
        raise DriverRefused("answers.yaml and the envelope name different deployment profiles")
    if dep_e.get("profile"):
        sources["profile"] = prov
    for dim, value in (dep_e.get("dimensions") or {}).items():
        yv = (dep_y.get("dimensions") or {}).get(dim)
        if yv is not None and str(yv).strip() != str(value).strip():
            raise DriverRefused(f"driver and answers.yaml disagree on deployment dimension {dim}")
        sources[f"dimension:{dim}"] = prov
    if dep_e.get("confirm") is True:
        sources["confirm"] = prov
    ev_y, ev_e = (file_answers or {}).get("evidence"), env_answers.get("evidence")
    if ev_y is not None and ev_e is not None and ev_y != ev_e:
        raise DriverRefused("driver and answers.yaml disagree on the evidence policy")
    if ev_e is not None:
        sources["evidence"] = prov
    from ..deploy.answers import yes_no
    ju_y, ju_e = (file_answers or {}).get("judge"), env_answers.get("judge")
    if ju_y is not None and ju_e is not None:
        yn, ye = dict(ju_y), dict(ju_e)
        if "enabled" in yn:                       # quoted yes/no reads as the bool it means
            yn["enabled"] = yes_no(yn["enabled"])
        if "enabled" in ye:
            ye["enabled"] = yes_no(ye["enabled"])
        if yn != ye:
            raise DriverRefused("driver and answers.yaml disagree on the judge choice")
    if ju_e is not None:
        sources["judge"] = prov
    from ..deploy.answers import yes_no_unknown
    for owner, value in (env_answers.get("sharing") or {}).items():
        if yes_no_unknown(value) is None:
            raise DriverRefused(f"envelope answers sharing.{owner} must be yes, no or unknown, got {value!r}")
        yv = (file_answers or {}).get("sharing", {}).get(owner)
        if yv is not None and yes_no_unknown(yv) != yes_no_unknown(value):
            raise DriverRefused(f"driver and answers.yaml disagree on sharing for {owner}")
        sources[f"sharing:{owner}"] = prov
    return merged, sources


def _deep_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out

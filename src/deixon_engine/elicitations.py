"""Questions code mode asked the person by elicitation, and which of them are still open.

Every tool that asks the person (``ask_deployment_question``, ``confirm_deployment_model``,
``answer_sharing_question``, ``choose_evidence_policy``) records the question here when it is
asked — before it knows whether the question can reach the person. A question refused because
no elicitation was possible (a client without MCP elicitation, or a headless caller,
which refuses every elicitation tool) is recorded at the time of the refusal, with the
reason, so it is never lost: ``open_questions`` lists it until the answer is stored.

Append-only JSON lines in ``.deixon/asked.jsonl``. A record says only that a question was
asked; whether it is answered is read from where the answer lives, never from this log:

    deployment, library   the dimension is answered in the stored model (``DeploymentStore``)
    confirm-deployment    the stored model is confirmed
    sharing               ``SharingAnswers`` holds an answer about the class or module
    evidence-policy       the evidence policy is chosen (``survey/policy.py``)
    judge-mode            the judge choice is recorded (``survey/policy.py``)
    accept-stub           the stub is accepted or dropped (``workflow/recover.py``)
    drop-stub             the stub is accepted or dropped (``workflow/recover.py``)
    waive-property        a fresh waiver covers the property (``workflow/waivers.py``)
    promote-waive         the client tree records the recheck waiver (``workflow/waivers.py``)
    question              ``deploy.answers.QuestionAnswers`` holds an answer for the subject (QP/QL start method,
                          target and lock, the project loop's question, F1 options, F2 usage and lifecycle)
    withdraw-finding      the finding is withdrawn (the person said yes), or the person said to keep it
    scan-policy           each weaker first-look setting is backed by the person's yes, or no longer asked for
    golden-drop           each guard property drop is logged with the person's yes, or they said keep it
    golden-moved-set      the store records the person's acceptance of a slice set that moved with its input
                          unchanged
    golden-cleared        each flipped verdict is logged with the person's yes
    golden-accept         every presented property is accepted in the golden store
    issue-file            the bundle manifest records the filed issue
    intent-accept         the intent item carries the person's yes, or they blocked it
    override-block        no asked BLOCK stands (overridden, or PASSed since); a gate waiver
                          is answered once waived or gated
    override-regen        no unmarked deltas remain, or this exact state is waived
    refreeze              the answers file counts again (re-frozen by the person's yes, or restored to
                          the frozen bytes), or it was removed: nothing is left to re-freeze

No answer is ever taken from this log: answers still arrive only by elicitation, through the
stores above.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from .layout import state_path

KINDS = ("deployment", "library", "confirm-deployment", "sharing", "evidence-policy", "question", "withdraw-finding",
         "scan-policy", "golden-drop", "golden-moved-set", "golden-cleared", "golden-accept", "issue-file",
         "intent-accept", "judge-mode",
         "accept-stub", "drop-stub", "waive-property", "promote-waive", "override-block",
         "override-regen", "refreeze")

# the tool that asks each kind, for the person's agent to call once elicitation is possible
TOOL = {"deployment": "ask_deployment_question", "library": "ask_deployment_question",
        "confirm-deployment": "confirm_deployment_model", "sharing": "answer_sharing_question",
        "evidence-policy": "choose_evidence_policy", "question": "answer_question",
        "withdraw-finding": "withdraw_finding", "scan-policy": "set_scan_policy",
        "golden-drop": "golden_approve", "golden-moved-set": "golden_approve",
        "golden-cleared": "golden_approve", "golden-accept": "golden_review",
        "issue-file": "file_issue", "intent-accept": "accept_intent_item",
        "judge-mode": "choose_judge", "accept-stub": "accept_recovered",
        "drop-stub": "drop_recovered", "waive-property": "waive_property",
        "promote-waive": "promote_interface", "override-block": "override_block",
        "override-regen": "override_regen", "refreeze": "begin_run"}


def _path(root: str | Path) -> Path:
    return state_path(root, "asked.jsonl")


def _named(root: str | Path, p: Path) -> str:
    """A path as a refusal names it: relative to the tree it lives in, never a machine path."""
    try:
        return p.relative_to(Path(root)).as_posix()
    except ValueError:
        return p.name


def _key(kind: str, about: dict) -> str:
    return kind + ":" + json.dumps(about, sort_keys=True)


def record_asked(root: str | Path, kind: str, about: dict, question: str, *, outcome: str = "asked",
                 reason: str | None = None) -> None:
    """Record that ``question`` (of ``kind``, about ``about``) was asked: ``outcome`` is ``asked``
    (sent to the person), ``refused`` (no elicitation was possible: ``reason`` says why) or
    ``declined`` (the person declined or cancelled)."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")
    p = _path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps({"kind": kind, "about": about, "question": question, "outcome": outcome,
                            "reason": reason, "at": time.time()}, sort_keys=True) + "\n")


def asked(root: str | Path) -> list[dict]:
    """Every question asked, once each (its latest record), in the order first asked.

    A line that is not JSON is refused, naming the file and the line: a question that was asked and
    cannot be read would read as never having been asked, and the log is what says which questions
    are still owed."""
    from .errors import Refusal
    p = _path(root)
    if not p.exists():
        return []
    out: dict[str, dict] = {}
    for n, line in enumerate(p.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError as exc:
            raise Refusal(f"{_named(root, p)} line {n} is not JSON ({exc}): a question asked must not "
                          "vanish from the record") from exc
        k = _key(r.get("kind", ""), r.get("about") or {})
        first = out.get(k, {}).get("first_asked", r.get("at"))
        attempts = out.get(k, {}).get("attempts", 0) + 1
        out[k] = {**r, "first_asked": first, "attempts": attempts}
    return list(out.values())


def is_answered(root: str | Path, kind: str, about: dict) -> bool:
    """Whether the answer to a recorded question is stored where answers live."""
    from .errors import Refusal
    try:
        if kind in ("deployment", "library", "confirm-deployment"):
            from .deploy.store import DeploymentStore
            store = DeploymentStore(root)
            service, profile = about.get("service", ""), about.get("profile", "")
            if not store.path(service, profile).exists():
                return False
            m = store.load(service, profile)
            if kind == "confirm-deployment":
                return m.confirmed
            dim = about.get("dimension", "")
            return dim in m.values and dim not in m.unknown()
        if kind == "sharing":
            from .sharing import SharingAnswers
            return SharingAnswers(root).get(about.get("owner", "")) is not None
        if kind == "question":                # a typed question (``deploy/answers.py``), by its subject
            from .deploy.answers import QuestionAnswers
            return QuestionAnswers(root).get(about.get("subject", "")) is not None
        if kind == "withdraw-finding":        # the person withdrew it, or said to keep it
            from .repro import PERSON_KEPT, FindingLog
            log = FindingLog(root)
            i = int(about.get("finding", -1))
            return i in log._withdrawals() or (log.proposals().get(i) or {}).get("outcome") == PERSON_KEPT
        if kind == "scan-policy":             # each setting is backed by the person's yes, or no longer asked for
            import yaml
            from .survey.policy import backed
            p = state_path(root, "policy.yaml")
            fl = ((yaml.safe_load(p.read_text()) or {}).get("first_look") or {}) if p.exists() else {}
            recs = fl.get("decided_by") or {}
            return all(fl.get(k) != v or (backed(recs.get(k)) and recs[k].get("value") == v)
                       for k, v in (about.get("settings") or {}).items())
        if kind == "intent-accept":           # the item carries the person's yes, or they blocked it
            from .survey.intent import person_accepted
            ip = Path(about.get("intent", ""))
            rec = json.loads(ip.read_text()) if ip.is_file() else {}
            it = next((x for x in rec.get("items") or [] if x.get("id") == about.get("item")), None)
            return it is not None and (person_accepted(it) or it.get("status") == "blocked")
        if kind == "golden-drop":             # each drop is logged with the person's yes, or they said keep it
            sp = Path(about.get("store", ""))
            data = json.loads(sp.read_text()) if sp.is_file() else {}
            done = {f"{d['spec']}:{d['cfg']}:{d.get('lang', 'tla')}" for d in data.get("dropped") or []}
            done |= set(data.get("kept_by_person") or [])
            return all(x in done for x in about.get("drops") or [])
        if kind == "golden-moved-set":        # the person accepted a moved set, and the store says so
            sp = Path(about.get("store", ""))
            data = json.loads(sp.read_text()) if sp.is_file() else {}
            return any(a.get("derivation") == about.get("derivation")
                       for a in data.get("accepted_moved") or [])
        if kind == "golden-cleared":            # each flipped verdict is logged with the person's yes
            sp = Path(about.get("store", ""))
            data = json.loads(sp.read_text()) if sp.is_file() else {}
            done = {f"{c.get('spec')}:{c.get('cfg')}:{c.get('lang', 'tla')}"
                    for c in data.get("cleared") or []}
            return all(f"{f.get('spec')}:{f.get('cfg')}:{f.get('lang', 'tla')}" in done
                       for f in about.get("flips") or [])
        if kind == "golden-accept":
            sp = Path(about.get("store", ""))
            data = json.loads(sp.read_text()) if sp.is_file() else {}
            have = {f"{p.get('spec')}:{p.get('cfg')}:{p.get('lang', 'tla')}"
                    for p in data.get("properties", [])}
            return all(x in have for x in about.get("properties") or [])
        if kind == "issue-file":
            mp = Path(about.get("bundle", "")) / "manifest.json"
            data = json.loads(mp.read_text()) if mp.is_file() else {}
            return bool(data.get("filed"))
        if kind == "evidence-policy":
            from .survey.policy import load_policy
            return load_policy(root).evidence.chosen
        if kind == "judge-mode":
            from .survey.policy import load_policy
            return load_policy(root).judge.chosen
        if kind in ("accept-stub", "drop-stub"):   # a decided stub closes both: re-disposing asks anew
            from .workflow.recover import load_recovered
            want = str((about or {}).get("stub", ""))
            return any(st.get("id") == want and st.get("status") in ("accepted", "dropped")
                       for st in load_recovered(root).get("stubs", {}).values())
        if kind == "waive-property":
            from .workflow.active import content_sha, load_active, read_waivers
            from .workflow.carry import specs_r_obligations
            from .workflow.waivers import waiver_covers
            active = load_active(root)
            if active is None:
                return False
            name = str((about or {}).get("property", "")).split(".")[-1]
            obligations = specs_r_obligations(active["module"], active["cfg"], active.get("alloy"))
            if name not in obligations:
                return False
            lang = obligations[name].get("lang")
            if lang == "alloy" and not active.get("alloy"):
                return False
            want = content_sha(active["alloy"]) if lang == "alloy" else content_sha(active["module"])
            return any(waiver_covers(w, name, lang, want) for w in read_waivers(root))
        if kind == "promote-waive":                 # same predicate as the promotion re-check — keep in sync
            from .workflow.active import read_waivers
            tree = (about or {}).get("tree")
            if not tree:
                return False
            return any(r.get("subject") == "recheck" and r.get("provider") == (about or {}).get("provider")
                       and r.get("version") == (about or {}).get("version")
                       for r in read_waivers(Path(tree)))
        if kind == "override-block":      # none of the asked BLOCKs stands (overridden, or PASSed since)
            from .workflow.blocks import gate_waived, has_verdicts, standing
            if (about or {}).get("waive_gate"):
                return gate_waived(root) or has_verdicts(root)
            held = {h.get("diff_sha", "") for h in standing(root)}
            asked = set((about or {}).get("shas") or [])
            return bool(asked) and not (held & asked)
        if kind == "refreeze":          # the file counts again (re-frozen, or restored), or is gone
            from .refine.frozen import file_counts, file_sha
            return file_counts(root) or file_sha(root) is None
        if kind == "override-regen":      # no unmarked deltas remain, or this state is waived
            import hashlib
            from .skeleton.regen import deltas, waived
            spec = Path((about or {}).get("path") or "")
            try:
                current = spec.read_text()
            except OSError:
                return True                       # spec gone: nothing to destroy
            if not deltas(root, spec, current):
                return True
            return waived(root, spec, hashlib.sha256(current.encode()).hexdigest())
    except (Refusal, OSError, ValueError, KeyError):
        return False
    return False


def open_questions(root: str | Path) -> list[dict]:
    """Every question asked by elicitation that has no stored answer, including those refused because
    no elicitation was possible: kind, what it is about, the question, the tool that asks it, and the
    reason it is not answered."""
    out = []
    for r in asked(root):
        if is_answered(root, r["kind"], r["about"]):
            continue
        why = r.get("reason") or ("the person declined" if r.get("outcome") == "declined" else
                                  "asked; no answer recorded")
        out.append({"kind": r["kind"], "about": r["about"], "question": r["question"], "tool": TOOL[r["kind"]],
                    "status": r.get("outcome", "asked"), "reason": why, "attempts": r["attempts"],
                    "first_asked": r["first_asked"]})
    return out


def has_open_library_questions(root: str | Path, service: str | None = None) -> bool:
    """A library question (profile ``library`` or ``none``) was asked for ``service`` (any, when None) and
    is still open."""
    return any(q["kind"] == "library" and (service is None or q["about"].get("service") == service)
               for q in open_questions(root))

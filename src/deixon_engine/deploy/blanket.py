"""Upfront worst-case blanket approval (preview + one elicitation + bulk record).

The rule: one approval records the worst case for every open question that accepts "unknown"
and confirms the covered deployment models. It never overwrites an
existing answer (elicited, file, or envelope) and always enumerates fresh.
Labels and close semantics are those of an "unknown" answer (``assumed (person unsure)``).

Excluded (each with its reason in ``_excluded_static``): F1 options (no worst-case mapping),
``process_target`` (a dotted name, no worst case), scope (no enumerable
candidates; unanswered already keeps the code), greenfield dims (the NFR
``deferred`` convention), scan policy, and golden review/accept (intent).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ..errors import Refusal
from ..layout import state_path
from .answers import UNKNOWN, QuestionAnswers, load_answers_file

BLANKET_FILE = "blanket.json"

#: Deployment dims whose worst case is 'unknown' (their documented token); every other
#: service/library dim takes the free-text 'worst case' literal.
UNKNOWN_TOKENS = frozenset({"python_runtime", "gil_specialisation", "java_runtime", "go_runtime",
                            "node_runtime"})

#: Typed subject kinds the blanket covers (``process_target``/``option`` excluded: no worst case).
COVERED_KINDS = ("usage", "lifecycle", "loop_thread", "progress", "failure", "start_method",
                 "process_lock", "loop")


def worst_case_token(dimension: str) -> str:
    """The blanket's recorded value for a deployment dimension."""
    return UNKNOWN if dimension in UNKNOWN_TOKENS else "worst case"


def _inputs(root: str):
    """(index, facts, language, families) through the same inputs the question tools read:
    extractor facts with their families on Java/Go/Node, else the Python pipeline (raw by
    default, native under DEIXON_NATIVE_PYTHON), mirroring the MCP server's routing."""
    from ..index.go import is_go_tree
    from ..index.java import is_java_tree
    from ..index.lean import is_lean_tree
    from ..index.node import is_node_tree
    if is_java_tree(root):
        from ..facts.raw import inputs_from_raw
        from ..index.java import extract
        from .java_usage import java_families
        java = inputs_from_raw(extract(root), root)
        return java.index, java.facts, "java", java_families(root, facts=java.facts)
    if is_go_tree(root):
        from ..index.go import go_inputs
        from .go_usage import go_families
        go = go_inputs(root)
        return go.index, go.facts, "go", go_families(root, facts=go.facts)
    if is_node_tree(root):
        from ..deploy.node_usage import node_families
        from ..index.node import node_inputs
        node = node_inputs(root)
        return node.index, node.facts, "node", node_families(root, facts=node.facts)
    if is_lean_tree(root):
        from ..index.lean import lean_inputs
        lean = lean_inputs(root)
        return lean.index, lean.facts, "lean", None
    import os
    if os.environ.get("DEIXON_NATIVE_PYTHON"):
        from ..index.concurrency import concurrency_facts
        from ..index.python import build_index
        index = build_index(root)
        return index, concurrency_facts(index), "python", None
    from ..facts.pyemit import inputs as _py_inputs
    got = _py_inputs(root)
    return got.index, got.facts, "python", None


def _usage_part(facts, fams, qa: dict) -> tuple[list[dict], list[str]]:
    """(unanswered F2 subjects with questions, residual sharing owners), from ``usage_questions``."""
    from .usage import usage_questions
    try:
        out = usage_questions(facts, fams) if fams is not None else usage_questions(facts)
    except Refusal:
        return [], []
    subjects = []
    for o in out.get("objects") or []:
        for q in o.get("questions") or []:
            if q["subject"] not in qa:
                subjects.append({"subject": q["subject"], "kind": q["kind"], "question": q["text"],
                                 "worst_case": UNKNOWN})
    owner = {q.id: q.about for q in getattr(facts, "questions", []) or []}
    residual = sorted({owner[qid] for qid in out.get("residual") or [] if qid in owner})
    return subjects, residual


def _temporal_part(index, qa: dict) -> tuple[list[str], list[str]]:
    """(unanswered F4 op names, unanswered F5 kinds)."""
    from .temporal import FAILURES, progress_candidates, progress_for
    try:
        cands = progress_candidates(index)
    except Refusal:
        cands = []
    temporal = {k: v for k, v in qa.items() if k.startswith(("progress:", "failure:"))}
    ops = [c["op"] for c in cands if progress_for(c["op"], temporal) is None]
    fails = [kind for kind in FAILURES if f"failure:{kind}" not in qa]
    return ops, fails


def _envelope_sharing(root: str) -> dict:
    """The driver envelope's sharing answers ({} without one); a bad envelope refuses inside
    ``load_envelope``, as elsewhere (its payload validation guarantees the shape below)."""
    from ..driver.envelope import load_envelope
    env = load_envelope(root)
    if env is None:
        return {}
    return env["payload"].get("answers", {}).get("sharing") or {}


def collect(root: str | Path, service: str) -> dict:
    """The blanket plan for ``service``: deployment unknowns with tokens, typed/sharing
    subjects with questions, already-answered, and exclusions. Ensures the deployment
    proposal first (idempotent: answers survive re-inference)."""
    from ..driver import DriverRefused
    from ..refine.begin import has_code
    from ..sharing import SharingAnswers
    from .answers import _question_text, loop_question, resolve_typed
    from .infer import propose
    from .store import DeploymentStore
    from ..index.python import build_index
    root = str(root)
    if not has_code(root):
        raise Refusal(f"{root} holds no code: the blanket is code-mode (greenfield uses nfr_questions)")
    store = DeploymentStore(root)
    for prof, m in propose(root, service, index=build_index(root)).items():
        store.save_proposal(m)
    try:
        qa = QuestionAnswers(root).all()
    except DriverRefused:
        raise
    except Refusal:
        qa = {}
    try:
        af = load_answers_file(root)
    except Refusal:
        af = None
    file_sharing = (af.get("sharing") or {}) if af else {}
    env_sharing = _envelope_sharing(root)
    sa = SharingAnswers(root)
    try:
        index, facts, _lang, fams = _inputs(root)
    except Refusal as exc:
        return {"service": service, "deployment": _deployment_part(store, service), "subjects": [],
                "already_answered": sorted(k for k in qa if _covered_kind(k)),
                "excluded": _excluded_static(),
                "unavailable": f"the code facts could not be built ({exc}); only deployment is covered",
                "counts": {}}
    subjects: list[dict] = []
    already: list[str] = []
    f2, residual = _usage_part(facts, fams, qa)
    subjects.extend(f2)
    for own in residual:
        if sa.get(own) is None and own not in file_sharing and own not in env_sharing:
            q = next((x for x in facts.questions if x.about == own), None)
            subjects.append({"subject": f"sharing:{own}", "kind": "sharing",
                             "question": q.question if q is not None else f"Is one `{own}` shared?",
                             "worst_case": UNKNOWN})
        else:
            already.append(f"sharing:{own}")
    ops, fails = _temporal_part(index, qa)
    for op in ops:
        subjects.append({"subject": f"progress:{op}", "kind": "progress",
                         "question": _question_text("progress", op), "worst_case": UNKNOWN})
    for kind in fails:
        subjects.append({"subject": f"failure:{kind}", "kind": "failure",
                         "question": _question_text("failure", kind), "worst_case": UNKNOWN})
    for qid, (kind, subject) in sorted((getattr(facts, "_question_subjects", None) or {}).items()):
        if kind == "process_target" or subject in qa:
            if subject in qa:
                already.append(subject)
            continue
        try:
            _, _, text = resolve_typed(facts, qid)
        except Refusal:
            continue
        subjects.append({"subject": subject, "kind": kind, "question": text, "worst_case": UNKNOWN})
    for cid in sorted(k for k in (getattr(facts, "project_loops", None) or {}) if k.startswith("loop:")):
        if cid in qa:
            already.append(cid)
            continue
        try:
            _, text = loop_question(facts, cid)
        except Refusal:
            continue
        subjects.append({"subject": cid, "kind": "loop", "question": text, "worst_case": UNKNOWN})
    deployment = _deployment_part(store, service)
    excluded = _excluded_static(service_has_models=bool(store.profiles(service)))
    for _qid, (kind, subject) in sorted((getattr(facts, "_question_subjects", None) or {}).items()):
        if kind == "process_target" and subject not in qa:
            excluded.append({"family": "process_target", "subject": subject,
                             "reason": "a dotted function name, no worst case: stays open"})
    plan = {"service": service, "deployment": deployment, "subjects": subjects,
            "already_answered": sorted(set(already) | {k for k in qa if _covered_kind(k)}),
            "excluded": excluded}
    plan["counts"] = _counts(plan)
    return plan


def _covered_kind(subject: str) -> bool:
    return subject.split(":", 1)[0] in COVERED_KINDS


def _deployment_part(store, service: str) -> list[dict]:
    """Stored models' unknown dims with tokens; the pure-library case (nothing stored)."""
    from .model import canonical_profile, library_dimensions
    out = []
    for prof in store.profiles(service):
        m = store.load(service, prof)
        if m.kind == "greenfield":
            continue
        unknowns = m.unknown()
        if unknowns:
            out.append({"service": service, "profile": canonical_profile(prof),
                        "dims": [{"dimension": d, "worst_case": worst_case_token(d)} for d in unknowns]})
    if not out and not store.profiles(service):
        root = store.dir.parent.parent
        out.append({"service": service, "profile": "library", "stored": False,
                    "dims": [{"dimension": d, "worst_case": worst_case_token(d)}
                             for d in library_dimensions(root)]})
    return out


def _excluded_static(*, service_has_models: bool = True) -> list[dict]:
    excluded = [
        {"family": "options",
         "reason": "F1 has no worst-case mapping: answer per option, or leave unanswered (code default)"},
        {"family": "scope",
         "reason": "no enumerable candidates; unanswered already keeps the code"},
    ]
    if service_has_models:
        excluded.append({
            "family": "library",
            "reason": "the library reading, when a service model is stored: answer its dims separately if used as one",
        })
    excluded.append({"family": "process_target",
                     "reason": "a dotted function name, no worst case: stays open"})
    return excluded


def _counts(plan: dict) -> dict:
    fams: dict[str, int] = {}
    for s in plan["subjects"]:
        fam = {"usage": "usage", "lifecycle": "usage", "loop_thread": "usage"}.get(s["kind"], s["kind"])
        fams[fam] = fams.get(fam, 0) + 1
    for entry in plan["deployment"]:
        fams["deployment"] = fams.get("deployment", 0) + len(entry["dims"])
    return {"subjects": len(plan["subjects"]) + sum(len(e["dims"]) for e in plan["deployment"]),
            "models": len(plan["deployment"]), "families": fams}


def approval_message(plan: dict) -> str:
    """The one elicitation form's message: counts only (the table is in chat), within FORM_LIMIT."""
    counts = plan.get("counts", {})
    n, models = counts.get("subjects", 0), counts.get("models", 0)
    top = ", ".join(f"{k} {v}" for k, v in sorted(counts.get("families", {}).items())[:4])
    return (f"Assume worst case for {n} open questions ({top}) and confirm {models} "
            f"deployment model(s)? Full table in chat.")


def record_approval(root: str | Path, plan: dict, elicitation: dict) -> dict:
    """Record every covered worst case with one elicitation record, confirm the covered
    models, and append the blanket audit record. Re-runnable: already-answered subjects
    keep their answers (a fresh collect skips them next time)."""
    from ..sharing import SharingAnswers
    from .answers import QuestionAnswers
    from .store import DeploymentStore
    root = str(root)
    store, qa, sa = DeploymentStore(root), QuestionAnswers(root), SharingAnswers(root)
    recorded: dict[str, str] = {}
    for entry in plan.get("deployment", []):
        for dim in entry["dims"]:
            store.record_answer(entry["service"], entry["profile"], dim["dimension"], dim["worst_case"],
                                via="elicitation", elicitation=elicitation)
            recorded[f"deployment:{entry['service']}/{entry['profile']}/{dim['dimension']}"] = dim["worst_case"]
    for s in plan.get("subjects", []):
        if s["kind"] == "sharing":
            sa.record(s["subject"][len("sharing:"):], s["question"], s["worst_case"], "",
                      via="elicitation", elicitation=elicitation)
        else:
            qa.record(s["subject"], s["question"], s["worst_case"], "",
                      via="elicitation", elicitation=elicitation)
        recorded[s["subject"]] = s["worst_case"]
    confirmed = []
    for entry in plan.get("deployment", []):
        m = store.load_stored(entry["service"], entry["profile"])
        store.confirm(entry["service"], entry["profile"], shown=m.text_for_confirmation(),
                      via="elicitation", elicitation=elicitation)
        confirmed.append(entry["profile"])
    blanket = {"request_id": elicitation.get("request_id"), "service": plan.get("service"),
               "subjects": recorded,
               "models": [f"{e['service']}/{e['profile']}" for e in plan.get("deployment", [])],
               "client": elicitation.get("client"), "at": time.time()}
    path = state_path(root, BLANKET_FILE)
    try:
        data = json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        data = {}
    data.setdefault("approvals", []).append(blanket)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return {"status": "assumed", "recorded": len(recorded), "subjects": sorted(recorded),
            "confirmed": confirmed, "blanket": path.name}

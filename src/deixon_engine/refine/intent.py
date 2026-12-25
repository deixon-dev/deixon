"""Change-intent refinement: classify what a bug report / feature request is missing, then
ask the person typed questions and stop only once gaps and contradictions are settled.

Piece (a) of the intent-refinement design: a strict subset of the greenfield loop — classify the
report's statements into the change-intent categories, ask each as a typed question through the
existing ``ask_user``/``QuestionLog`` machinery, and gate completion on the stop rule. No feature
slicing, no NFR pass, no scenario contract, and no property is synthesized here (that is piece b).

Categories:

    gap            something the report leaves out (a symptom with no invariant, a feature with no bound)
    contradiction  two statements that cannot both hold
    already-true   a statement the base already satisfies — no model change is needed for it
    vacuous        a requirement the base guardrails can never violate — ask for the real path
    unformalizable the person stated something no checker can falsify

``gap``, ``contradiction`` and ``vacuous`` come from the greenfield Alloy analysis (``analyse_alloy``);
``already-true`` is a probe that the base (context) facts already imply the requirement's assert; and
``unformalizable`` is a status the intent record carries, never a property. The stop rule refuses
completion while an unanswered gap or contradiction stands, and while an ``unformalizable`` item has no
record of the person's yes.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from ..alloy.text import load_model
from ..checker.alloy import run_alloy_text
from ..errors import Refusal
from ..layout import state_path
from ..survey.intent import person_accepted, validate_intent
from .analysis import RefineFinding, _RULE, _formulas, _probe_scope, _sentences, analyse_alloy
from .questions import QuestionLog
from .requirements import load_requirements

#: The change-intent categories, as question kinds. ``gap``/``contradiction``/``vacuous`` are
#: checker-derived; ``already-true`` is a checker probe; ``unformalizable`` is agent-stated.
INTENT_KINDS = ("gap", "contradiction", "already-true", "vacuous", "unformalizable")

#: A finding the stop rule blocks on: an unanswered gap or contradiction blocks completion and is
#: never turned into an assumed spec. ``vacuous`` and ``already-true`` are asked, not blocked —
#: a vague answer turns them into ``unformalizable``, which blocks until the person says yes.
BLOCKING_KINDS = ("gap", "contradiction")


class IntentRefineRefused(Refusal):
    """A change-intent refinement call cannot run: bad intent, or a model without its requirements."""


class IntentUnrefined(Refusal):
    """A gate call names an intent with no ``refine_intent`` run on record for its current content."""


def load_intent(intent_path: str | Path) -> dict:
    """Read and schema-check an intent record; a bad or invalid one is a refusal, never a guess."""
    p = Path(intent_path)
    if not p.is_file():
        raise IntentRefineRefused(f"intent is not a file: {intent_path}")
    try:
        rec = json.loads(p.read_text())
    except json.JSONDecodeError as exc:
        raise IntentRefineRefused(f"cannot read intent {intent_path}: {exc}") from exc
    errors = validate_intent(rec)
    if errors:
        raise IntentRefineRefused("invalid intent: " + "; ".join(errors))
    return rec


def _assert_trigger_unsat(base: str, body: str, scope: str, timeout: float) -> bool:
    """True when the assert's rule-form trigger has no instance under the base (context) facts alone:
    the assert is vacuously true there, not already-true. An assert with no ``implies`` antecedent has
    no trigger to probe, so it is not vacuous in this sense."""
    for i, form in enumerate(_formulas(body)):
        m = _RULE.match(form)
        if not m:
            continue
        label = f"__already_true_trigger_{i}"
        probe = base + f"\nrun {label} {{ some {m.group('decls')} | {m.group('trigger')} }} for {scope}\n"
        try:
            run = run_alloy_text(probe, timeout=timeout)
        except Exception:
            return False
        cmd = next((c for c in run.commands if c.label == label), None)
        if cmd is not None and cmd.sat is False:
            return True
    return False


def _already_true(model, reqs, timeout: float) -> list[RefineFinding]:
    """A non-context requirement whose assert already holds against the base (context) facts alone:
    the base satisfies the statement, so no model change is needed for it. Probed at the model's own
    scope, like ``analyse_alloy``'s vacuity probe. A ``not{assert}`` that is unsat because the assert's
    trigger can never happen under the base facts is vacuous, not already-true: the two are reported
    separately, and a vacuous one is asked for the real path."""
    base_ids = {rid for rid, r in reqs.items.items() if r.context}
    base_facts = [p for p in model.paragraphs if p.kind in ("fact", "sigfact")
                  and p.tags.req and set(p.tags.req) <= base_ids]
    if not base_facts:
        return []
    keep = {(p.start, p.end) for p in model.paragraphs if p.kind in ("sig", "pred", "fun")}
    keep |= {(p.start, p.end) for p in base_facts}
    drop = [(p.start, p.end) for p in model.paragraphs if (p.start, p.end) not in keep]
    base = model.without(drop)
    scope = _probe_scope(model)
    found = []
    for a in model.of("assert"):
        ids = [r for r in a.tags.req if r in reqs.items and not reqs.items[r].context]
        if not ids:
            continue
        label = f"__already_true_{a.name or a.line}"
        probe = base + f"\nrun {label} {{ not {{ {a.body} }} }} for {scope}\n"
        try:
            run = run_alloy_text(probe, timeout=timeout)
        except Exception:
            continue
        cmd = next((c for c in run.commands if c.label == label), None)
        if cmd is None or cmd.sat is not False:
            continue
        if _assert_trigger_unsat(base, a.body, scope, timeout):
            found.append(RefineFinding(
                "vacuous", ids, _sentences(reqs, ids),
                f"the assert checks nothing: its trigger can never happen under the base facts, so it is "
                f"vacuous rather than already true — ask for the real path",
                element=f"assert {a.name or a.line}"))
            continue
        found.append(RefineFinding(
            "already-true", ids, _sentences(reqs, ids),
            f"the base already satisfies {', '.join(ids)}: no model change is needed for it",
            element=f"assert {a.name or a.line}"))
    return found


def classify_intent(intent_path: str | Path, model: str | Path | None = None,
                    requirements: str | Path | None = None, *, timeout: float = 120) -> list[RefineFinding]:
    """Classify a change's intent into the change-intent categories.

    ``intent_path`` is the intent record (prose + items); ``model`` and ``requirements`` are the delta
    requirements Alloy model and document, given together or not at all. The checker kinds (gap,
    contradiction, vacuous) come from ``analyse_alloy``, ``already-true`` from a probe against the base
    (context) facts, and ``unformalizable`` from intent items whose status says so. No property is
    synthesized anywhere here."""
    rec = load_intent(intent_path)
    if (model is None) != (requirements is None):
        raise IntentRefineRefused("model and requirements go together: pass both or neither")
    findings: list[RefineFinding] = []
    if model is not None and requirements is not None:
        m = load_model(model)
        report = analyse_alloy(model, requirements, timeout=timeout)
        findings += [f for f in report.findings if f.kind in ("gap", "contradiction", "vacuous")]
        findings += _already_true(m, load_requirements(requirements), timeout)
    for it in rec.get("items") or []:
        if it.get("status") == "unformalizable":
            findings.append(RefineFinding(
                "unformalizable", [], {},
                it.get("reason") or it.get("text") or "no checker can falsify this item",
                element=f"item {it.get('id')}"))
    return findings


def _collapse(text: str) -> str:
    """Whitespace-collapsed text, the ``content_sha`` property: formatting never voids a decision."""
    return re.sub(r"\s+", " ", text).strip()


def intent_key(record: dict) -> str:
    """The identity of an intent record for refine-run freshness: the kind, the prose, and each
    item's id and text, canonicalised (items sorted by id, JSON with sorted keys) and hashed.

    Everything a tool writes between refine and gate is excluded — ``status``, ``acceptance`` and
    ``reason`` (``accept_intent_item``), the ``property`` and ``requirements`` bindings, the asserted
    ``properties``, and ``grounding`` — so recording the person's yes or binding a property never
    re-opens the gate, while any wording edit (or kind flip) does."""
    items = [{"id": it.get("id"), "text": _collapse(it.get("text") or "")}
             for it in record.get("items") or [] if isinstance(it, dict)]
    projection = {"kind": record.get("kind"), "prose": _collapse(record.get("prose") or ""),
                  "items": sorted(items, key=lambda d: str(d["id"]))}
    return hashlib.sha256(json.dumps(projection, sort_keys=True).encode()).hexdigest()


def _refine_runs(root: str | Path) -> list[dict]:
    try:
        text = state_path(root, "intent-refined.jsonl").read_text()
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def record_refine_run(root: str | Path, record: dict, *, done: bool) -> dict:
    """Append a ``refine_intent`` run record for the intent's current content key. Any recorded run —
    done or not — satisfies the gate; completion-blocking gaps stay completion_reasons' job, and
    ``done`` is recorded so a later fix can tighten this."""
    path = state_path(root, "intent-refined.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"record": "refine", "intent_sha": intent_key(record), "done": done, "at": time.time()}
    with path.open("a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
    return rec


def has_refine_run(root: str | Path, intent_sha: str) -> bool:
    """Whether a ``refine_intent`` run is on record for this content key."""
    return any(r.get("record") == "refine" and r.get("intent_sha") == intent_sha
               for r in _refine_runs(root))


def require_refined(root: str | Path, intent_path: str | Path) -> str:
    """Refuse (``IntentUnrefined``) unless a ``refine_intent`` run is on record for the intent file's
    current content; return the content key. An intent that will not load is not this gate's error:
    the gate reports an unreadable file and BLOCKs an invalid one, as before."""
    try:
        rec = load_intent(intent_path)
    except IntentRefineRefused:
        return ""
    key = intent_key(rec)
    if not has_refine_run(root, key):
        raise IntentUnrefined(
            f"intent {intent_path} has no refine_intent run on record for its current content: "
            f"run refine_intent on it first (an edit since the last run re-opens the gate)")
    return key


def completion_reasons(root: str | Path, findings: list[RefineFinding],
                       intent_record: dict | None = None, *, model_given: bool = True) -> list[str]:
    """The change-intent stop rule. Blocks while a gap or contradiction stands unanswered, and while an
    ``unformalizable`` item carries no record of the person's yes. Without a delta model and requirements
    (``model_given`` False) the checker classifications never ran, so completion is never claimed. Never
    turns either into an assumed spec, and never synthesizes a property from them."""
    reasons = []
    if not model_given:
        reasons.append("no delta model/requirements: the gap, contradiction, vacuous and already-true "
                       "checks never ran, so the intent is not refined")
    for f in findings:
        if f.kind in BLOCKING_KINDS:
            reasons.append(f.key_text())
    for q in QuestionLog(root).open():
        if q.kind in BLOCKING_KINDS:
            reasons.append(f"{q.kind} question {q.id} is unanswered: {q.text}")
    for it in (intent_record or {}).get("items") or []:
        if it.get("status") == "unformalizable" and not person_accepted(it):
            reasons.append(f"item '{it.get('id')}' is unformalizable with no record of the person's yes")
    return reasons

"""Greenfield composition and regression: merge per-feature work back into one system.

Per-feature loops edit their own requirements files (refine step 6: edit the requirement, never the
spec), so composition merges the edited sentences back under their feature headings (``merge_edited``),
refusing duplicate ids across features. ``cross_tags`` finds requirements carried by two or more feature
models: the composition hotspots the merged analysis must confirm. Regression pins each done feature's
(model, requirements) pair (``pin_feature``) and re-runs its done-gate on demand (``check_pins``): a later
feature that breaks an earlier one fails the gate with the offending pair.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..errors import Refusal
from ..layout import state_path
from .requirements import _FEATURE, _REQ, read_requirements


def merge_edited(base_text: str, feature_texts: dict[str, str]) -> str:
    """The composed requirements document: ``base_text`` (with ``## Feature`` headings) with every edited
    sentence from the per-feature files merged under its feature. Refuses ids edited in two features and ids
    the base never defined (re-slice instead of inventing). New sentences keep their feature's requirements."""
    base = read_requirements(base_text)
    edited: dict[str, tuple[str, str]] = {}
    for feature, text in feature_texts.items():
        for rid, sentence in read_requirements(text).sentences().items():
            if rid in edited:
                raise Refusal(f"{rid} edited in two features ({edited[rid][0]}, {feature}): re-slice, "
                              "never model one requirement twice")
            edited[rid] = (feature, sentence)
    unknown = sorted(r for r in edited if r not in base.items)
    if unknown:
        raise Refusal(f"requirements {', '.join(unknown)} are not in the composed document: re-slice, "
                      "never invent ids in a feature file")
    out = []
    for line in base_text.splitlines():
        if m := _REQ.match(line):
            rid = m.group(1)
            if rid in edited:
                prefix = line[:m.start(2)]
                out.append(f"{prefix}{edited[rid][1]}")
                continue
        out.append(line)
    return "\n".join(out) + "\n"


def cross_tags(feature_models: dict[str, str]) -> dict[str, list[str]]:
    """Requirements carried by two or more feature models: ``{req: [features]}``, the composition hotspots.
    Reads ``@req`` tags from the model texts (no checker run)."""
    from ..alloy.text import read_model
    carrying: dict[str, set[str]] = {}
    for feature, text in feature_models.items():
        try:
            model = read_model(text)
        except Exception as exc:
            raise Refusal(f"feature {feature}'s model does not parse: {exc}") from None
        if not model.paragraphs:
            raise Refusal(f"feature {feature}'s model has no paragraphs: nothing is carried")
        for p in model.paragraphs:
            for r in p.tags.req:
                carrying.setdefault(r, set()).add(feature)
    return {r: sorted(fs) for r, fs in sorted(carrying.items()) if len(fs) > 1}


def _pins_path(root: str | Path) -> Path:
    return state_path(root, "greenfield_pins.json")


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _run_goal(root: str | Path) -> str | None:
    """The goal this root's run began with (the answered begin question mapped to entry choices), or None
    when no run began here. An unmapped answer fails open: pins outside any run keep working."""
    from .begin import entry_prompt, has_code
    from .questions import QuestionLog
    try:
        _, _, choices, goals = entry_prompt(has_code(root))
        log = QuestionLog(root).questions()
    except (OSError, ValueError):
        return None
    for q in log.values():
        if q.kind == "begin" and q.status == "answered" and q.answer in choices:
            return goals[list(choices).index(q.answer)]
    return None


def pin_feature(root: str | Path, feature: str, model: str | Path, requirements: str | Path) -> dict:
    """Pin a done feature's (model, requirements) pair as its regression golden. Refuses unless the pair is
    done now (the Alloy done-gate over the pair, with no open questions counted: pins are per-feature, while
    the question log is global). Re-pinning supersedes. On a feature run (FX-a), refuses files outside the
    feature's own folder."""
    from .analysis import analyse_alloy, done
    from .requirements import load_requirements
    report = analyse_alloy(model, requirements)
    reqs = load_requirements(requirements)
    assumed = {rid for rid, r in reqs.items.items() if r.context}
    ok, reasons = done(report, 0, assumed)
    if not ok:
        raise Refusal(f"feature {feature} is not done: {'; '.join(reasons)}")
    if _run_goal(root) == "feature":
        from .features import check_inside
        check_inside(root, feature, model, requirements)
    path = _pins_path(root)
    pins = json.loads(path.read_text()) if path.exists() else {}
    pins[feature] = {"model": str(model), "requirements": str(requirements),
                     "model_sha": _sha(model), "requirements_sha": _sha(requirements)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pins, indent=1, sort_keys=True))
    return {"feature": feature, "pinned": pins[feature]}


def check_pins(root: str | Path) -> dict:
    """Re-run every pinned feature's done-gate: ``{"ok": bool, "broken": [...], "checked": [...]}``. A pin
    whose files changed and still pass is reported under ``moved`` (re-pin to bless the new bytes)."""
    from .analysis import analyse_alloy, done
    from .requirements import load_requirements
    path = _pins_path(root)
    pins = json.loads(path.read_text()) if path.exists() else {}
    broken, moved, checked = [], [], []
    for feature in sorted(pins):
        pin = pins[feature]
        try:
            report = analyse_alloy(pin["model"], pin["requirements"])
            reqs = load_requirements(pin["requirements"])
        except Exception as exc:
            broken.append({"feature": feature, "reason": f"analysis failed: {exc}"})
            continue
        assumed = {rid for rid, r in reqs.items.items() if r.context}
        ok, reasons = done(report, 0, assumed)
        if not ok:
            broken.append({"feature": feature, "reason": "; ".join(reasons)})
            continue
        checked.append(feature)
        try:
            same = _sha(pin["model"]) == pin["model_sha"] and \
                _sha(pin["requirements"]) == pin["requirements_sha"]
        except OSError:
            same = False
        if not same:
            moved.append(feature)
    return {"ok": not broken, "checked": checked, "broken": broken, "moved": moved}

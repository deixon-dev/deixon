"""Version-to-version behaviour comparison inside a change review.

For a slice whose base and head specs both exist, this module asks one question the
per-property ``restores``/``breaks`` comparison cannot: is every trace the head spec
allows also allowed by the base spec (head traces ⊆ base traces)? A change can preserve
every property both specs declare and still change the trace set a slice allows — new
behaviours appearing — and ``review_diff`` would have read that as no change.

The check is TLC refinement (``compose.interfaces.check_version_equivalence``): the head
spec is the refining module and the base spec, renamed under a private name, is the
"interface" it must refine, under the identity mapping the two specs share. It is bounded
by the specs' own cfg constants, and every line carries those bounds. A clean result reads
"behaviour-preserving within bounds" — never unqualified "equivalent", which would claim
more than a bounded check over one mapping can show.

A diverging trace is model-level until it is confirmed statically against *both* versions'
code: the head spec's steps against the head tree, and the base spec against the base tree
(``review.diff`` supplies both confirmations). A trace either side cannot place in its
code is reported unconfirmed, never as a confirmed divergence. A pair whose specs do not
share the identity mapping (different variables, or a base spec with no ``Init /\\ [][Next]``
form) gets no line here at all: the review says so instead of passing or failing it.

This module owns the line's shape only; ``review_diff`` decides when to emit it, and
``review.bothsides.diff_check_slice`` reuses it on the drift-slice path so the two reviews
never give different answers about the same pair of specs.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from ..errors import Refusal, SpecError
from . import ReviewRefused

#: The verdicts a version comparison can end at. ``equivalent`` means only "no diverging
#: trace within bounds under the identity mapping"; the dict always carries the bounds.
EQUIV_STATUS = "equivalent"
DIVERGES_STATUS = "diverges"
UNCONFIRMED_STATUS = "diverges-unconfirmed"
OMITTED_STATUS = "omitted"
#: A confirmed divergence of the three-way check (head minus base ∪ delta): an unjustified new
#: behaviour, reported as a side-effect candidate, never as a plain divergence.
SIDE_EFFECT_STATUS = "side-effect-candidate"

#: The wording the design requires for a clean subset check. The bare word names the
#: outcome key; the human line always carries the bounds beside it.
CLEAN_WORDING = "behaviour-preserving within bounds"
#: The wording the design requires for a clean three-way check: bounded, and never the
#: unqualified "equivalent"/"side-effect-free".
THREE_WAY_WORDING = "no unjustified new behaviour within bounds"

#: The subset claim the rec1 line states, and the union claim the three-way line states.
BASE_PROPERTY = "HeadTracesWithinBase"
UNION_PROPERTY = "HeadTracesWithinBaseOrDelta"


def _bounds_text(bounds: dict) -> str:
    if not bounds:
        return "no cfg constants"
    return ", ".join(f"{k} = {v}" for k, v in sorted(bounds.items()))


def equivalent_line(spec_rel: str, bounds: dict) -> str:
    """The one line a behaviour-preserving pair gets in the review's plain words."""
    return (f"{spec_rel}: equivalent — behaviour-preserving within bounds "
            f"({_bounds_text(bounds)}); no head trace outside the base trace set was found")


def three_way_line(spec_rel: str, bounds: dict) -> str:
    """The one line a clean three-way pair gets: bounded, and never unqualified."""
    return (f"{spec_rel}: no unjustified new behaviour within bounds ({_bounds_text(bounds)}); "
            "every head behaviour outside the base trace set is justified by a delta requirement")


def _step_words(run) -> list[str]:
    """The diverging trace as ``action = value, ...`` lines, from the TLC run alone."""
    out = []
    for s in run.trace:
        vals = ", ".join(f"{k} = {v}" for k, v in s.values.items())
        out.append(f"{s.index}. {s.action}: {vals}" if vals else f"{s.index}. {s.action}")
    return out


def _scenario(run, prop: str) -> str:
    """Start / Steps / Result in plain words, from the diverging trace alone.

    Mirrors ``review.implications._scenario`` in shape, but built here so a divergence
    entry needs no property claim: the "property" is the base spec itself."""
    trace = list(run.trace or ())
    if not trace:
        return ""
    start = trace[0].values
    steps = [s.action for s in trace[1:] if s.action not in ("Init", "Stuttering")]
    last = {**start}
    for s in trace[1:]:
        last.update(s.values)
    changed = {k: v for k, v in last.items() if start.get(k) != v}
    shown = "; ".join(f"{k}: {v}" for k, v in sorted(changed.items()))
    lines = [f"Start: " + "; ".join(f"{k}: {v}" for k, v in sorted(start.items()))]
    if steps:
        lines.append("Steps: " + ", then ".join(steps))
    lines.append("Result: a head behaviour the base spec does not allow"
                 + (f" ({shown})" if shown else ""))
    return "\n".join(lines)


def diverging_entry(spec_rel: str, run, *, confirmed: bool, bounds: dict,
                    head_confirm: dict | None, base_confirm: dict | None,
                    reason: str | None = None) -> dict:
    """One ``implications``-shaped entry for a diverging pair.

    ``confirmed`` is the caller's two-sided verdict (both confirmations ``confirmed``);
    anything else reads unconfirmed, never as a confirmed divergence. The entry carries
    the first diverging trace, its bound, and where each side's confirmation landed."""
    prop = BASE_PROPERTY
    status = DIVERGES_STATUS if confirmed else UNCONFIRMED_STATUS
    entry = {
        "property": prop,
        "effect": "breaks" if confirmed else "diverges-unconfirmed",
        "spec": spec_rel,
        "origin": "introduced" if confirmed else None,
        "lang": "tla",
        "claim": ("every behaviour the head spec allows is allowed by the base spec "
                  "(head traces within the base trace set, within bounds)"),
        "claim_missing": False,
        "counterexample": {
            "side": "head",
            "steps": _step_words(run) if run is not None else [],
            "scenario": _scenario(run, prop) if run is not None else "",
        },
        "code": [],
        "test_outline": None,
        "test_outline_reason": ("the diverging trace is a subset failure, not a property "
                                "violation with a schedule_confirmed test outline"),
        "in_words_owed": ("one sentence in the person's domain words: what a user of the "
                          "system sees when the scenario happens, citing the scenario"),
        "equivalence": {
            "status": status,
            "bounds": dict(bounds),
            "head_confirmation": head_confirm,
            "base_confirmation": base_confirm,
        },
    }
    if reason:
        entry["equivalence"]["reason"] = reason
    if not confirmed:
        entry["equivalence"]["note"] = (
            "model-level only: the diverging trace was not confirmed against both "
            "versions' code, so it is not reported as a confirmed divergence")
    return entry


def side_effect_entry(spec_rel: str, run, *, confirmed: bool, bounds: dict,
                      head_confirm: dict | None, reason: str | None = None) -> dict:
    """One ``implications``-shaped entry for the three-way check's unjustified behaviour.

    A diverging trace of ``head minus base ∪ delta`` is confirmed against the **head** code only —
    the new behaviour exists in the head tree, and the base tree (pre-change) has no code to place
    it; the delta requirement model has no code at all. A confirmed trace is reported as a
    ``side-effect-candidate``; anything else stays unconfirmed, never a clean pass."""
    prop = UNION_PROPERTY
    status = SIDE_EFFECT_STATUS if confirmed else UNCONFIRMED_STATUS
    entry = {
        "property": prop,
        "effect": "breaks" if confirmed else "diverges-unconfirmed",
        "spec": spec_rel,
        "origin": "introduced" if confirmed else None,
        "lang": "tla",
        "claim": ("every behaviour the head spec allows is allowed by the base spec or justified "
                  "by a delta requirement (head traces within base ∪ delta, within bounds)"),
        "claim_missing": False,
        "counterexample": {
            "side": "head",
            "steps": _step_words(run) if run is not None else [],
            "scenario": _scenario(run, prop) if run is not None else "",
        },
        "code": [],
        "test_outline": None,
        "test_outline_reason": ("the side-effect candidate is a union-subset failure, not a property "
                                "violation with a schedule_confirmed test outline"),
        "in_words_owed": ("one sentence in the person's domain words: what a user of the system "
                          "sees when the scenario happens, citing the scenario"),
        "equivalence": {
            "status": status,
            "side_effect_candidate": confirmed,
            "bounds": dict(bounds),
            "head_confirmation": head_confirm,
        },
    }
    if reason:
        entry["equivalence"]["reason"] = reason
    if not confirmed:
        entry["equivalence"]["note"] = (
            "model-level only: the unjustified trace was not confirmed against the head code, "
            "so it is not reported as a confirmed side-effect candidate")
    return entry


def omitted_line(spec_rel: str, reason: str) -> dict:
    """The entry a pair gets when no subset question can be asked (no shared identity
    mapping, or a refusal on either side): named, never silently passed or failed."""
    return {
        "property": BASE_PROPERTY,
        "effect": OMITTED_STATUS,
        "spec": spec_rel,
        "origin": None,
        "lang": "tla",
        "claim": ("every behaviour the head spec allows is allowed by the base spec "
                  "(head traces within the base trace set, within bounds)"),
        "claim_missing": False,
        "counterexample": None,
        "code": [],
        "test_outline": None,
        "test_outline_reason": "no diverging trace: the subset check was not run",
        "in_words_owed": ("one sentence in the person's domain words: why no behaviour "
                          "comparison was made for this pair"),
        "equivalence": {"status": OMITTED_STATUS, "reason": reason, "bounds": {}},
    }


def three_way_omitted_line(spec_rel: str, reason: str) -> dict:
    """The entry a three-way pair gets when the union question cannot be asked (no shared
    identity mapping, a missing or unreadable delta, or a refusal): named, never passed."""
    return {
        "property": UNION_PROPERTY,
        "effect": OMITTED_STATUS,
        "spec": spec_rel,
        "origin": None,
        "lang": "tla",
        "claim": ("every behaviour the head spec allows is allowed by the base spec or justified "
                  "by a delta requirement (head traces within base ∪ delta, within bounds)"),
        "claim_missing": False,
        "counterexample": None,
        "code": [],
        "test_outline": None,
        "test_outline_reason": "no diverging trace: the union subset check was not run",
        "in_words_owed": ("one sentence in the person's domain words: why no behaviour "
                          "comparison was made for this pair"),
        "equivalence": {"status": OMITTED_STATUS, "reason": reason, "bounds": {}},
    }


def _staged_cfg(cfg: Path, td: Path) -> Path:
    """A scratch copy of ``cfg`` also declaring the wrapper property ``RefinesBase``.

    The equivalence run came from the generated ``<Head>_Eqv`` wrapper, whose cfg
    declares ``RefinesBase``; the side's own cfg declares only its own invariants and
    properties, and the confirmer refuses a run whose violated name its cfg does not
    declare. The staged copy adds that one declaration (the tree's cfg is never
    rewritten); confirmation then reads the side's spec and code as written."""
    staged = td / Path(cfg).name
    try:
        from ..tla.cfg import load_cfg
        text = Path(cfg).read_text(errors="replace")
        if "RefinesBase" not in load_cfg(cfg).properties:
            text = text.rstrip() + "\nPROPERTY RefinesBase\n"
    except Exception:
        return Path(cfg)
    staged.write_text(text)
    return staged


def _confirm_one(index, run, spec: Path, cfg: Path, label: str) -> dict:
    """Statically confirm one side's counterexample against its own tree's code.

    The equivalence run's violated name is TLC's action-property text, which the
    confirmer refuses; the wrapper property (``RefinesBase``) is what the wrapper cfg
    declares, so the run is rebound to it and confirmed under a staged cfg declaring
    it (see ``_staged_cfg``). The language's own confirmer is used
    (Python through ``confirm``, Java/Go/Node/Lean through their query interfaces);
    anything that refuses or cannot be built comes back as a named refusal, never a pass.
    """
    renamed = dataclasses.replace(run, violated="RefinesBase") if run.violated != "RefinesBase" else run
    root = Path(index.root)
    import tempfile
    _td = tempfile.TemporaryDirectory(prefix="dxe-eqvcfg-")
    cfg_eqv = _staged_cfg(Path(cfg), Path(_td.name))
    try:
        from ..index.go import is_go_tree
        from ..index.java import is_java_tree
        from ..index.node import is_node_tree
        from ..index.tree import tree_inputs
        if is_java_tree(root):
            from ..confirm_java import confirm_counterexample as _c
            from ..queries import JavaQueries
            conf = _c(JavaQueries(str(root)), renamed, spec, cfg_eqv)
        elif is_go_tree(root):
            from ..confirm_go import confirm_counterexample as _c
            from ..queries import GoQueries
            conf = _c(GoQueries(str(root)), renamed, spec, cfg_eqv)
        elif is_node_tree(root):
            from ..confirm_node import confirm_counterexample as _c
            from ..queries import NodeQueries
            conf = _c(NodeQueries(str(root)), renamed, spec, cfg_eqv)
        else:
            inputs = tree_inputs(root)
            if inputs is not None and getattr(inputs, "lang", "") == "lean":
                from ..confirm_lean import confirm_counterexample as _c
                from ..queries import LeanQueries
                conf = _c(LeanQueries(str(root), raw=inputs.raw), renamed, spec, cfg_eqv)
            else:
                from ..confirm import confirm_counterexample as _c
                from ..index.concurrency import concurrency_facts
                conf = _c(index, renamed, spec, cfg_eqv, runtime="unknown",
                          facts=concurrency_facts(index), library=[])
    except Refusal as exc:
        return {"side": label, "verdict": "refused", "reason": str(exc)}
    except Exception as exc:                       # a builder fault must not read as a pass
        return {"side": label, "verdict": "refused", "reason": f"{type(exc).__name__}: {exc}"}
    finally:
        _td.cleanup()
    return {"side": label, "verdict": conf.verdict, "confirmation_id": conf.id,
            "evidence": conf.evidence, "kind": conf.kind,
            "reasons": list(conf.reasons)[:3], "uncertain": list(conf.uncertain)[:3]}


def _variables(mod) -> set[str]:
    return set(mod.variables)


def shared_mapping(base_mod, head_mod) -> str | None:
    """Why the pair cannot share the identity mapping, or None when it can.

    The wrapper instantiates the base spec and reads its state by the head spec's
    variable names, so the check is meaningful only when both specs declare the same
    variables. A base variable the head lacks (or the reverse) makes every trace a
    "divergence" of naming, not of behaviour: no line, named instead."""
    b, h = _variables(base_mod), _variables(head_mod)
    if b - h:
        return (f"the base spec's variables {sorted(b - h)} are not variables of the head spec: "
                "the specs do not share the identity mapping the subset check assumes")
    if h - b:
        return (f"the head spec's variables {sorted(h - b)} are not variables of the base spec: "
                "the specs do not share the identity mapping the subset check assumes")
    return None


def check_pair(base_spec: Path, head_spec: Path, cfg: Path, *,
               base_index, head_index, profile: str = "none",
               lib: list[Path] | None = None, timeout: float = 300,
               delta_spec: Path | None = None) -> dict:
    """The equivalence line for one paired base/head TLA+ slice.

    Without ``delta_spec`` (rec1, a bug fix) the question is ``head ⊆ base``. With
    ``delta_spec`` (slice c, a feature) the question is ``head ⊆ base ∪ delta``: a behaviour
    outside the base trace set is justified only when the delta requirement model allows it.

    Returns one of:
    - ``{"status": "equivalent", ...}`` — TLC clean within ``bounds``; the line's wording
      is behaviour-preserving (no delta) or "no unjustified new behaviour within bounds" (delta);
    - ``{"status": "diverges", "entry": ..., "run": ...}`` — a trace outside the base,
      confirmed against both versions' code (the entry is ``breaks``-shaped,
      origin ``introduced``);
    - ``{"status": "side-effect-candidate", "entry": ...}`` — a trace outside ``base ∪ delta``,
      confirmed against the **head** code (an unjustified new behaviour, slice c);
    - ``{"status": "diverges-unconfirmed", "entry": ...}`` — a diverging trace the code could not
      confirm: model-level, never a confirmed divergence or side-effect candidate;
    - ``{"status": "omitted", "entry": ...}`` — no shared identity mapping, a missing
      side or delta, or a refusal: the review names why instead of passing or failing the pair.

    Confirmation for rec1 is two-sided: the head trace against the head tree (head spec + its
    cfg), and the same trace against the base tree (base spec + its cfg). A side that
    refuses to confirm leaves the pair unconfirmed. For the three-way check the trace is the new
    behaviour, which only the head code has, so it is confirmed against the head tree alone.

    ``lib`` is the TLC library for the head spec's own ``INSTANCE``s (the review passes
    its bundle library); the base spec is staged beside the head spec, renamed, so its
    own instances resolve from the same dirs.
    """
    from ..compose.interfaces import check_version_equivalence
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module

    spec_rel = Path(head_spec).name
    try:
        base_mod = load_module(base_spec)
        head_mod = load_module(head_spec)
    except Exception as exc:
        return {"status": OMITTED_STATUS, "entry": omitted_line(spec_rel, f"a spec could not be read: {exc}")}
    why = shared_mapping(base_mod, head_mod)
    if why:
        return {"status": OMITTED_STATUS, "entry": omitted_line(spec_rel, why)}
    if delta_spec is not None:
        if not Path(delta_spec).is_file():
            return {"status": OMITTED_STATUS,
                    "entry": three_way_omitted_line(spec_rel, f"no delta spec at {Path(delta_spec).name}")}
        try:
            delta_mod = load_module(delta_spec)
        except Exception as exc:
            return {"status": OMITTED_STATUS,
                    "entry": three_way_omitted_line(spec_rel, f"the delta spec could not be read: {exc}")}
        why_delta = shared_mapping(delta_mod, head_mod)
        if why_delta:
            return {"status": OMITTED_STATUS,
                    "entry": three_way_omitted_line(spec_rel, f"delta spec: {why_delta}")}
    if not Path(cfg).is_file():
        return {"status": OMITTED_STATUS,
                "entry": omitted_line(spec_rel, f"no cfg beside the head spec ({Path(cfg).name} missing)")}
    try:
        bounds = dict(load_cfg(cfg).constants)
    except Exception:
        bounds = {}
    try:
        verdict, run, _base_name = check_version_equivalence(
            base_spec, head_spec, cfg, profile=profile, lib=list(lib or []), timeout=timeout,
            delta_spec=delta_spec)
    except (SpecError, Refusal) as exc:
        entry = three_way_omitted_line(spec_rel, str(exc)) if delta_spec is not None \
            else omitted_line(spec_rel, str(exc))
        return {"status": OMITTED_STATUS, "entry": entry}
    except Exception as exc:
        entry = three_way_omitted_line(spec_rel, f"{type(exc).__name__}: {exc}") if delta_spec is not None \
            else omitted_line(spec_rel, f"{type(exc).__name__}: {exc}")
        return {"status": OMITTED_STATUS, "entry": entry}
    if verdict.outcome == "clean":
        out = {"status": EQUIV_STATUS, "bounds": bounds, "run": run,
               "line": three_way_line(spec_rel, bounds) if delta_spec is not None
               else equivalent_line(spec_rel, bounds),
               "detail": verdict.detail, "distinct_states": verdict.distinct_states}
        if delta_spec is not None:
            out["delta"] = True
        return out
    if verdict.outcome != "violated" or run is None or not run.trace:
        entry = three_way_omitted_line(spec_rel, f"the union subset check ended {verdict.outcome}: {verdict.detail}") \
            if delta_spec is not None else \
            omitted_line(spec_rel, f"the subset check ended {verdict.outcome}: {verdict.detail}")
        return {"status": OMITTED_STATUS, "entry": entry}
    # The three-way check confirms an unjustified new behaviour against the head code only;
    # rec1's divergence is confirmed against both versions' code before it may read as confirmed.
    head_cfg = Path(cfg)
    head_c = _confirm_one(head_index, run, Path(head_spec), head_cfg, "head")
    if delta_spec is not None:
        confirmed = head_c.get("verdict") == "confirmed"
        reason = None
        if not confirmed:
            reason = (f"not confirmed against the head code: {head_c.get('verdict')} "
                      f"({head_c.get('reason') or 'not confirmed'})")
        entry = side_effect_entry(spec_rel, run, confirmed=confirmed, bounds=bounds,
                                  head_confirm=head_c, reason=reason)
        return {"status": SIDE_EFFECT_STATUS if confirmed else UNCONFIRMED_STATUS,
                "entry": entry, "run": run, "bounds": bounds,
                "head_confirmation": head_c, "delta": True}
    base_cfg = Path(base_spec).with_suffix(".cfg")
    if base_cfg.is_file():
        base_c = _confirm_one(base_index, run, Path(base_spec), base_cfg, "base")
    else:
        base_c = {"side": "base", "verdict": "refused",
                  "reason": f"no cfg beside the base spec ({base_cfg.name} missing)"}
    confirmed = head_c.get("verdict") == "confirmed" and base_c.get("verdict") == "confirmed"
    reason = None
    if not confirmed:
        bits = []
        for side_c in (head_c, base_c):
            if side_c.get("verdict") != "confirmed":
                bits.append(f"{side_c['side']}: {side_c.get('verdict')} ({side_c.get('reason') or 'not confirmed'})")
        reason = "not confirmed against both versions' code: " + "; ".join(bits)
    entry = diverging_entry(spec_rel, run, confirmed=confirmed, bounds=bounds,
                            head_confirm=head_c, base_confirm=base_c, reason=reason)
    return {"status": DIVERGES_STATUS if confirmed else UNCONFIRMED_STATUS,
            "entry": entry, "run": run, "bounds": bounds,
            "head_confirmation": head_c, "base_confirmation": base_c}

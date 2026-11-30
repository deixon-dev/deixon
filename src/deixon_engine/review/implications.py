"""What each property a change breaks or restores means.

``review_diff`` names the properties a change breaks or restores. This turns each into what a person and a
developer can act on, from the spec, the checker's own run and the code index only, so it cannot drift from
the verdict:

- the property's **claim**: the English comment above its definition (TLA+) or ``assert`` (Alloy), read as the
  golden review reads it. None written: ``claim_missing``, never an invented one;
- the **counterexample** from the side that fails: the head for a break (what the change allows), the base for a
  restore (what the change stops). TLA+: each step with the ``@code`` its action cites, and a Start / Steps /
  Result scenario in plain words. Alloy: the instance's lines;
- the **code** the counterexample runs through, ``file:line`` in that side's tree;
- a **test outline** in the tree's own language, marked NOT EXECUTED (``outline.py``); Alloy says why
  there is none.

Domain wording stays the agent's (``render.py``): each entry carries ``in_words_owed``, the sentence the agent
owes the person.
"""

from __future__ import annotations

from pathlib import Path

from ..checker.alloy import render_instance as render_alloy_instance
from ..checker.tlc import TLCRun
from ..refine.scenarios import plain_step, plain_value
from ..guard.jit import alloy_claims, property_claims
from ..index.node import NODE_SOURCE_SUFFIXES
from ..outline import outline_test
from ..render import render_trace
from ..tla.text import read_module
from ..tla.values import parse_value

IN_WORDS_OWED = ("one sentence in the person's domain words: what a user of this system sees when the scenario "
                 "happens, citing the scenario")

OUTLINE_SCOPE = ("Found by model checking during a change review; the counterexample is the model's and is not "
                 "confirmed against the code here (confirm_counterexample does that). Whether to run it is the "
                 "developer's call.")

DEADLOCK_CLAIM = "the system never reaches a state where no step can happen (TLC's deadlock check)"

_LANG = {".py": "python", ".java": "java", ".go": "go", ".lean": "lean",
        **{s: "node" for s in NODE_SOURCE_SUFFIXES}}


def _plain(text: str) -> str:
    try:
        return plain_value(parse_value(text))
    except Exception:                     # a value the parser does not read stays as TLC wrote it
        return text


def _label(action: str, args) -> str:
    return f"{action}({', '.join(args)})" if args else action


def _step_words(action: str, args) -> str:
    try:
        return plain_step(_label(action, args))
    except Exception:
        return _label(action, args).replace("(", " ").replace(")", "")


def _scenario(run: TLCRun, prop: str) -> str:
    """Start / Steps / Result in plain words, from the trace alone."""
    trace = list(run.trace)
    if not trace:
        return ""
    start = trace[0].values
    steps = [_step_words(s.action, s.args) for s in trace[1:] if s.action not in ("Init", "Stuttering")]
    last = {**start}
    for s in trace[1:]:
        last.update(s.values)
    changed = {k: v for k, v in last.items() if start.get(k) != v}
    if run.outcome == "deadlock":
        result = "no step can happen any more (deadlock)"
    elif run.back_to_state:
        result = f"the steps from step {run.back_to_state} repeat forever, so {prop} never comes true"
    else:
        result = f"{prop} is broken"
    shown = "; ".join(f"{k}: {_plain(v)}" for k, v in sorted(changed.items()))
    return "\n".join([
        "Start: " + "; ".join(f"{k}: {_plain(v)}" for k, v in sorted(start.items())),
        "Steps: " + (", then ".join(steps) if steps else "none"),
        "Result: " + result + (f" ({shown})" if shown else ""),
    ])


def _code_sites(run: TLCRun, mod, index) -> tuple[list[dict], dict[str, dict]]:
    """Each ``@code`` symbol the trace's actions cite, in trace order, resolved in ``index``; and, per action, the
    first resolved site (the outline's step locations)."""
    seen, sites, per_action = set(), [], {}
    for s in run.trace:
        d = mod.definition(s.action) if mod else None
        if not d or not d.tags.code:
            continue
        for ref in d.tags.code:
            sym = index.resolve(ref) if index is not None else None
            site = {"symbol": sym.name if sym else ref, "file": sym.file if sym else None,
                    "line": sym.start if sym else None}
            if sym is not None and s.action not in per_action:
                per_action[s.action] = {"file": sym.file, "line": sym.start, "function": sym.name.rsplit(".", 1)[-1]}
            if site["symbol"] not in seen:
                seen.add(site["symbol"])
                sites.append(site)
    return sites, per_action


def _language(sites: list[dict], index) -> str | None:
    """The tree's language for the outline, from the files its code lives in: python, java, go, or None (Node,
    or nothing resolved)."""
    files = [s["file"] for s in sites if s.get("file")]
    if not files and index is not None:
        files = [sym.file for sym in list(getattr(index, "symbols", {}).values())[:50]]
    for f in files:
        lang = _LANG.get(Path(f).suffix)
        if lang:
            return lang
    return None


def _claim(claims: list[dict], prop: str) -> str:
    return next((c["claim"] for c in claims if c["name"] == prop), "")


def _var_kind(name: str, ghosts: set[str], declared: set[str]) -> str:
    """The outline's kind for a trace variable: the program counter, a ``@ghost`` scratch variable,
    a value the spec never declares (instance internals), or real state."""
    if name == "pc":
        return "program-counter"
    if name in ghosts:
        return "ghost"
    if name not in declared:
        return "model-only"
    return "state"


def tla_entry(prop: str, effect: str, spec_rel: str, origin: str | None, run: TLCRun | None,
              spec: Path, index) -> dict:
    """One TLA+ property's implications. ``run`` is the failing side's run; ``spec`` that side's file."""
    cfg = spec.with_suffix(".cfg")
    claim = DEADLOCK_CLAIM if prop == "deadlock-freedom" else _claim(property_claims(spec, cfg), prop)
    entry = {"property": prop, "effect": effect, "spec": spec_rel, "origin": origin, "lang": "tla",
             "claim": claim, "claim_missing": not claim,
             "counterexample": None, "code": [], "test_outline": None, "test_outline_reason": None,
             "in_words_owed": IN_WORDS_OWED}
    if run is None or not run.trace:
        entry["test_outline_reason"] = "the checker returned no trace for this property"
        return entry
    mod = read_module(spec.read_text(errors="replace"), spec)
    sites, per_action = _code_sites(run, mod, index)
    entry["counterexample"] = {"side": "head" if effect == "breaks" else "base",
                               "steps": render_trace(run, mod), "scenario": _scenario(run, prop)}
    entry["code"] = sites
    lang = _language(sites, index)
    if lang is None:
        entry["test_outline_reason"] = ("no outline renderer for this tree's language "
                                        "(Python, Java, Go and Node have one)")
        return entry
    schedule = [[(s.args[0] if s.args else "main"), s.action] for s in run.trace
                if s.action not in ("Init", "Stuttering")]
    ghosts, declared = mod.ghosts(), set(mod.variables)
    conf = {"id": f"{Path(spec_rel).stem}-{prop}", "subject": Path(spec_rel).stem, "violated": prop,
            "source": "review counterexample", "scope": OUTLINE_SCOPE,
            "schedule": schedule, "locations": per_action,
            "variables": [{"name": k, "kind": _var_kind(k, ghosts, declared), "tags": []}
                          for k in sorted(run.trace[0].values)]}
    entry["test_outline"] = outline_test(conf, lang)
    entry["test_outline_language"] = lang
    return entry


def _alloy_code(model: Path, index) -> list[dict]:
    """Each ``@code`` symbol the model cites, in order, resolved in ``index``: an Alloy instance has no steps to
    tie to actions, so the model's operations stand for the code the snapshot comes from."""
    seen, sites = set(), []
    for line in model.read_text(errors="replace").splitlines():
        s = line.strip()
        if not s.startswith("--") or "@code" not in s:
            continue
        for ref in s.split("@code", 1)[1].split():
            sym = index.resolve(ref) if index is not None else None
            name = sym.name if sym else ref
            if name not in seen:
                seen.add(name)
                sites.append({"symbol": name, "file": sym.file if sym else None, "line": sym.start if sym else None})
    return sites


def _alloy_scenario(cmd, assertion: str) -> str:
    """State / Result in plain words, from the instance alone (mirrors ``_scenario``)."""
    if cmd is None or not cmd.instance:
        return ""
    return "\n".join(["State: " + "; ".join(render_alloy_instance(cmd.instance)),
                      f"Result: {assertion} is broken"])


def alloy_entry(assertion: str, effect: str, model_rel: str, commands: list | None, model: Path,
                index=None) -> dict:
    """One Alloy assertion's implications: its claim, the failing side's instance, and the code the model cites."""
    claim = _claim(alloy_claims(model, assertion), assertion)
    cmd = next((c for c in commands or [] if getattr(c, "label", None) == assertion and c.counterexample), None)
    return {"property": assertion, "effect": effect, "spec": model_rel,
            "origin": "introduced" if effect == "breaks" else "resolved", "lang": "alloy",
            "claim": claim, "claim_missing": not claim,
            "counterexample": {"side": "head" if effect == "breaks" else "base",
                               "steps": render_alloy_instance(cmd.instance) if cmd is not None else [],
                               "scenario": _alloy_scenario(cmd, assertion)},
            "code": _alloy_code(model, index), "test_outline": None,
            "test_outline_reason": "an Alloy counterexample is a snapshot, not a schedule: no test outline",
            "in_words_owed": IN_WORDS_OWED}


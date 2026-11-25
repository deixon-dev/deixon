"""Lints for agent-written Alloy models.

Static lints read the model text. Solver lints run variants of the model through Alloy:
the facts-removed control (rule 8) and the satisfiable-witness rule (rule 7). The unsat
core and the circularity check live in ``alloy/core.py``.
"""

from __future__ import annotations

import re

from ..alloy.text import AlloyModel, normalise
from ..checker.alloy import run_alloy_text
from ..trace.tags import code_ref_uses_line_number
from .findings import Finding

_SET_ARITH = re.compile(r"(#\s*[\w.$]+|\.\s*\w+)\s*[-+]\s*\d+\b|\b\d+\s*[-+]\s*#")
_INT_WIDTH = re.compile(r"\b(\d+)\s+Int\b")


def _bitwidth(model: AlloyModel) -> int:
    widths = [int(w) for p in model.paragraphs if p.kind in ("run", "check") for w in _INT_WIDTH.findall(p.body)]
    return min(widths) if widths else 4


def lint_witness_present(model: AlloyModel) -> list[Finding]:
    if not model.of("run"):
        return [Finding("ALS-NO-WITNESS", "the model has no run command, so nothing shows its facts are "
                        "satisfiable (Alloy authoring rule 7)")]
    return []


def lint_int_operators(model: AlloyModel) -> list[Finding]:
    found = []
    limit = 2 ** (_bitwidth(model) - 1) - 1
    for p in model.paragraphs:
        if p.kind in ("run", "check", "sig"):
            continue
        if m := _SET_ARITH.search(p.body):
            found.append(Finding("ALS-SET-ARITH", f"{p.kind} {p.name or '(anonymous)'} uses '{m.group(0).strip()}': "
                                 "+ and - are set operators in Alloy; use plus[] / minus[]", f"line {p.line}"))
        for lit in re.findall(r"(?<![\w.$])(\d+)(?![\w.])", p.body):
            if int(lit) > limit:
                found.append(Finding("ALS-INT-RANGE", f"literal {lit} exceeds the Int range at bitwidth "
                                     f"{_bitwidth(model)} (max {limit}); it wraps", f"line {p.line}"))
                break
    return found


MODES = {
    "code": "code",
    "requirements": "requirements", "deixon": "requirements",
}


def alloy_mode(mode: str) -> str:
    """``"code"`` or ``"requirements"`` for any accepted name; an unknown one is refused, never read as either."""
    if mode not in MODES:
        from ..errors import UnknownMode
        raise UnknownMode(f"unknown Alloy mode {mode!r}: use 'code' or 'requirements' "
                          f"('deixon' is read as 'requirements')")
    return MODES[mode]


def lint_fact_sources(model: AlloyModel, *, mode: str) -> list[Finding]:
    """Code mode: every fact cites the code that enforces it (Alloy authoring rule 1)."""
    if alloy_mode(mode) != "code":
        return []
    found = []
    for p in model.of("fact"):
        if not p.tags.code:
            found.append(Finding("ALS-FACT-UNSOURCED", f"fact {p.name or '(anonymous)'} cites no enforcing source; "
                                 "add '@code <symbol>' or make it an assert", f"line {p.line}"))
    return found


def lint_restated_facts(model: AlloyModel) -> list[Finding]:
    facts = [normalise(f.body) for f in model.of("fact") + model.of("sigfact")]
    fact_parts = set(facts) | {normalise(line) for f in model.of("fact") for line in f.body.splitlines() if line.strip()}
    found = []
    for a in model.of("assert"):
        if normalise(a.body) in fact_parts:
            found.append(Finding("ALS-RESTATES-FACT", f"assert {a.name} restates a fact, so its check cannot fail "
                                 "(Alloy authoring rule 8)", f"line {a.line}"))
    return found


def lint_tags(model: AlloyModel, *, requirement_ids: set[str] | None = None,
              code_symbols: set[str] | None = None) -> list[Finding]:
    checked = {p.target for p in model.of("check") if p.target}
    found = []
    for p in model.paragraphs:
        for req in p.tags.req:
            if requirement_ids is not None and req not in requirement_ids:
                found.append(Finding("TAG-REQ-UNKNOWN", f"{p.kind} {p.name} carries @req {req}, which the "
                                     "requirements document does not define", f"line {p.line}"))
            if p.kind == "assert" and p.name not in checked:
                found.append(Finding("TAG-REQ-UNDECLARED", f"assert {p.name} carries @req {req} but no check runs it",
                                     f"line {p.line}"))
        for ref in p.tags.code:
            if code_ref_uses_line_number(ref):
                found.append(Finding("TAG-CODE-LINE", f"{p.kind} {p.name} cites code by line ({ref}); cite the "
                                     "symbol", f"line {p.line}"))
            elif code_symbols is not None and ref not in code_symbols and "/" not in ref and "#" not in ref:
                found.append(Finding("TAG-CODE-UNKNOWN", f"{p.kind} {p.name} cites {ref}, which the code index does "
                                     "not contain", f"line {p.line}"))
    return found


def lint_static(model: AlloyModel, *, mode: str = "requirements", requirement_ids=None,
                code_symbols=None) -> list[Finding]:
    return (lint_witness_present(model) + lint_int_operators(model) + lint_fact_sources(model, mode=mode)
            + lint_restated_facts(model) + lint_tags(model, requirement_ids=requirement_ids,
                                                     code_symbols=code_symbols))


def facts_removed_text(model: AlloyModel) -> str:
    spans = [(p.start, p.end) for p in model.paragraphs if p.kind in ("fact", "sigfact")]
    return model.without(spans)


def lint_asserts_can_fail(model: AlloyModel, *, timeout: float = 120) -> list[Finding]:
    """Facts-removed control: an assert still unrefutable with no facts holds by declarations alone."""
    if not model.of("check"):
        return []
    run = run_alloy_text(facts_removed_text(model), timeout=timeout)
    found = []
    for c in run.commands:
        if c.check and c.sat is False:
            found.append(Finding("ALS-DECLARATIONS-ONLY", f"check {c.label} has no counterexample even with every "
                                 "fact removed, so it holds by the declarations alone and tests nothing "
                                 "(Alloy authoring rule 8)"))
    return found


def lint_witnesses_satisfiable(model: AlloyModel, *, timeout: float = 120) -> list[Finding]:
    """Every run command must be satisfiable; the unsat core is attached by the caller."""
    if not model.of("run"):
        return []
    run = run_alloy_text(model.text, timeout=timeout)
    return [Finding("ALS-WITNESS-UNSAT", f"run {c.label} has no instance: the model is overconstrained "
                    "(its facts contradict each other)") for c in run.commands if not c.check and c.sat is False]

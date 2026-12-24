"""Lints for agent-written Alloy models.

Static lints read the model text. Solver lints run variants of the model through Alloy:
the facts-removed control (rule 8) and the satisfiable-witness rule (rule 7). The unsat
core and the circularity check live in ``alloy/core.py``.
"""

from __future__ import annotations

import re

from ..alloy.seeded import SeedReading, seed_reading
from ..alloy.text import AlloyModel, Paragraph, normalise
from ..checker.alloy import run_alloy_text
from ..trace.tags import code_ref_uses_line_number
from .findings import Finding

_SET_ARITH = re.compile(r"(#\s*[\w.$]+|\.\s*\w+)\s*[-+]\s*\d+\b|\b\d+\s*[-+]\s*#")
_INT_WIDTH = re.compile(r"\b(\d+)\s+Int\b")
_TAG_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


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
        if p.tags.seeded_for and p.kind != "check":
            found.append(Finding("ALS-SEEDED-TAG-PLACEMENT", f"{p.kind} {p.name or '(anonymous)'} carries "
                                 "@seeded-for; the tag belongs on the check that seeds the assert, not on the "
                                 "paragraph it names", f"line {p.line}"))
        for ref in p.tags.code:
            if code_ref_uses_line_number(ref):
                found.append(Finding("TAG-CODE-LINE", f"{p.kind} {p.name} cites code by line ({ref}); cite the "
                                     "symbol", f"line {p.line}"))
            elif code_symbols is not None and ref not in code_symbols and "/" not in ref and "#" not in ref:
                found.append(Finding("TAG-CODE-UNKNOWN", f"{p.kind} {p.name} cites {ref}, which the code index does "
                                     "not contain", f"line {p.line}"))
    return found


def lint_choice_tags(model: AlloyModel) -> list[Finding]:
    """``@choice name: words`` goes on a paragraph carrying ``@req``, with a one-word name unique in the model
    and the choice it settles in the person's words (no spec syntax, at most ``DESCRIPTION_LIMIT`` characters, so
    the question's form fits). One choice named on several paragraphs carries the same words on each."""
    from ..refine.inputs import DESCRIPTION_LIMIT
    from ..refine.questions import spec_syntax
    found, seen = [], {}
    for p in model.paragraphs:
        label, where = f"{p.kind} {p.name or '@' + str(p.line)}", f"line {p.line}"
        for n, words in p.tags.choice:
            if not _TAG_NAME.fullmatch(n):
                found.append(Finding("TAG-CHOICE-NAME", f"{label}'s @choice names {n!r}: write '@choice <one-word "
                                     "name>: <what the model settles that no requirement states, in the person's "
                                     "words>'", where))
                continue
            if n in seen and seen[n][1] != words:
                found.append(Finding("TAG-CHOICE-DUPLICATE", f"@choice {n} on {seen[n][0]} and {label} says different "
                                     "things; one choice has one description (the same words on every element it "
                                     "is named on), or give each choice its own name", where))
            seen.setdefault(n, (label, words))
            if not p.tags.req:
                found.append(Finding("TAG-CHOICE-NO-REQ", f"{label} carries @choice {n} but no @req: tag the "
                                     "requirement the choice sits beside", where))
            if not words:
                found.append(Finding("TAG-CHOICE-WORDS", f"@choice {n} on {label} says nothing: write what the model "
                                     "settles after the colon, e.g. '@choice retries: the desk retries twice'",
                                     where))
            elif len(words) > DESCRIPTION_LIMIT or spec_syntax(words):
                found.append(Finding("TAG-CHOICE-WORDS", f"@choice {n}'s words must be the person's words in at most "
                                     f"{DESCRIPTION_LIMIT} characters, with no spec syntax: {words!r}", where))
    return found


_CALL = re.compile(r"\b([A-Za-z_][\w]*)\s*\[")


def _calls(p) -> set[str]:
    return set(_CALL.findall(p.body)) if p is not None else set()


def _check_label(p) -> str:
    """The label the solver reports for a check paragraph: the name of the assert it runs."""
    return p.target or p.name


def _readings(model: AlloyModel, p) -> list[SeedReading]:
    """How each assert a tagged check names reads against the derivation rule (``alloy.seeded``)."""
    return [seed_reading(model, p, name) for name in p.tags.seeded_for]


def seed_reasons(model: AlloyModel) -> dict[str, str]:
    """assert name -> why a ``@seeded-for`` tag naming it is not honoured, in plain words."""
    reasons: dict[str, str] = {}
    for p in model.of("check"):
        for r in _readings(model, p):
            if r.real and not r.honoured:
                reasons.setdefault(r.real, r.reason)
    return reasons


def lint_seeded_arrangement(model: AlloyModel) -> list[Finding]:
    """The ``@seeded-for`` arrangement (P1 r9 B2), read from the text.

    A tag may stand in for the facts-removed control only when the check, the assert it seeds
    and the check's own assert share one model file, the two asserts differ, the seeded assert
    is the file's only check of its assert, the named assert calls a predicate, and the seed's
    body calls the assert's transform (``ALS-SEEDED-NO-TRANSFORM``; the identity knockout's
    failure, made mechanical).

    That is the arrangement. The derivation is not a refusal here but the condition of the
    tag's effect: a seeded command counts only when it is the assert's own formula by
    construction -- its body is the assert's body with the one transform call replaced by
    ``Seeded<F>T[h, h2]``, that predicate is ``some h1: History | T[h, h1] and Break<F>[h1, h2]``,
    and ``Break<F>`` is the engine's edit for a family the conclusion uses
    (``alloy.seeded.seed_reading``). A tag that fails the derivation is not honoured: the check
    is an ordinary check, and the facts-removed control runs for the assert -- which is why an
    unrelated but measured seed can no longer buy a clean verdict, and why
    ``lint_asserts_can_fail`` names the reason beside the finding it makes. ``seeded_evidence``
    is the other half: a seed must also be measured to find its counterexample before it
    covers anything.
    """
    found: list[Finding] = []
    every_check = model.of("check")
    for p in every_check:
        for real_name in p.tags.seeded_for:
            label = p.name or p.target or "(anonymous check)"
            if model.named("assert", real_name) is None:
                found.append(Finding("ALS-SEEDED-ARRANGEMENT",
                                     f"check {label} is tagged @seeded-for {real_name}, but {real_name} is not in "
                                     "this model file; the seeded check and its assert must share one model file"))
                continue
            seeded = model.named("assert", p.target) if p.target else None
            if seeded is None:
                found.append(Finding("ALS-SEEDED-ARRANGEMENT",
                                     f"check {label} is tagged @seeded-for {real_name}, but its own assert "
                                     f"{p.target or '(unnamed)'} is not in this model file; the seeded check and "
                                     "its assert must share one model file"))
                continue
            if sum(1 for q in every_check if _check_label(q) == _check_label(p)) > 1:
                found.append(Finding("ALS-SEEDED-ARRANGEMENT",
                                     f"{_check_label(p)} is checked more than once in this model file, so a "
                                     f"@seeded-for tag on one of those checks cannot say which one seeds "
                                     f"{real_name}; keep one check per assert"))
                continue
            if seeded.name == real_name:
                found.append(Finding("ALS-SEEDED-ARRANGEMENT",
                                     f"check {label} is tagged @seeded-for {real_name}, which is its own assert; a "
                                     "check that seeds itself measures nothing, so the tag covers no check and "
                                     "the facts-removed control still applies to both"))
                continue
            real = model.named("assert", real_name)
            if not _calls(real):
                found.append(Finding("ALS-SEEDED-ARRANGEMENT",
                                     f"check {label} is tagged @seeded-for {real_name}, which calls no predicate: an "
                                     "assert that calls nothing is exactly what the facts-removed control refuses, "
                                     "and a seeded check cannot stand in for that"))
                continue
            reading = seed_reading(model, p, real_name)
            if reading.transform and not reading.calls_transform:
                found.append(Finding("ALS-SEEDED-NO-TRANSFORM",
                                     f"seeded check {label} does not call the assert's transform "
                                     f"({reading.transform}); a seeded check that skips the real transform can "
                                     "never show the assert able to fail"))
    return found


_NAMED_KINDS = ("sig", "assert", "pred", "fun")


def lint_duplicate_names(model: AlloyModel) -> list[Finding]:
    """A signature, assert, predicate or function declared twice is refused, never last-wins.

    ``alloy/text.py`` keeps both paragraphs, and ``named`` returns the first — so a name read twice by
    last-wins would otherwise be two sources that drift. This mirrors ``DuplicateRequirement`` (requirements
    ids refuse loudly rather than last-wins)."""
    found = []
    by_name: dict[tuple[str, str], list[Paragraph]] = {}
    for p in model.paragraphs:
        if p.kind not in _NAMED_KINDS or not p.name:
            continue
        by_name.setdefault((p.kind, p.name), []).append(p)
    for (kind, name), paras in by_name.items():
        if len(paras) > 1:
            lines = ", ".join(str(p.line) for p in paras)
            found.append(Finding("ALS-DUPLICATE-NAME", f"{kind} {name} is declared more than once; rename one — "
                                 "a name read twice by last-wins is a second source that will drift", f"lines {lines}"))
    return found


def lint_claims(model: AlloyModel) -> list[Finding]:
    """A checked assert's English claim must clear the quality floor (``claim_quality``):
    one plain sentence stating what must hold, in the reader's terms, not boilerplate and
    not a restatement of the formula. Only asserts a check runs are judged, and only when
    a claim is written: a missing claim is the review's refusal, never this lint's."""
    from .claim_quality import claim_above, vague_reasons
    checked = {p.target for p in model.of("check") if p.target}
    lines = model.text.splitlines()
    found = []
    for target in sorted(checked):
        a = model.named("assert", target)
        if a is None:
            continue
        claim = claim_above(lines, a.line - 1, "--")
        if not claim:
            continue
        reasons = vague_reasons(claim, a.body, target)
        if reasons:
            found.append(Finding("CLAIM-VAGUE", f"assert {target}'s English claim "
                                 f"{'; '.join(reasons)}: {claim[:100]!r}; state what must hold in "
                                 "the reader's terms, not the formula", f"line {a.line}"))
    return found


def lint_static(model: AlloyModel, *, mode: str = "requirements", requirement_ids=None,
                code_symbols=None) -> list[Finding]:
    return (lint_witness_present(model) + lint_int_operators(model) + lint_fact_sources(model, mode=mode)
            + lint_restated_facts(model) + lint_duplicate_names(model)
            + lint_tags(model, requirement_ids=requirement_ids, code_symbols=code_symbols)
            + lint_choice_tags(model)
            + lint_claims(model)
            + lint_seeded_arrangement(model))


def facts_removed_text(model: AlloyModel, extra=()) -> str:
    spans = [(p.start, p.end) for p in model.paragraphs if p.kind in ("fact", "sigfact")]
    spans += [(p.start, p.end) for p in extra]
    return model.without(spans)


def _seeded_pair(model: AlloyModel, *, evidence: set[str] | None = None) -> tuple[set, set]:
    """(spans of the checks a measured seed covers, the real asserts it seeds).

    A ``-- @seeded-for <assert>`` check covers itself and the check of the assert it names, but
    only once two conditions hold: the tag is a derived seed (``alloy.seeded.seed_reading`` --
    the seeded command is the assert's own formula by construction) and its counterexample has
    been measured (``evidence``). With ``evidence=None`` nothing is measured, and a tag that is
    not derived covers nothing: the facts-removed control runs for all of them.
    """
    checks, asserts = set(), set()
    for p in model.of("check"):
        if not p.tags.seeded_for or evidence is None or _check_label(p) not in evidence:
            continue
        honoured = {r.real for r in _readings(model, p) if r.honoured}
        if honoured:
            checks.add((p.start, p.end))
            asserts.update(honoured)
    for p in model.of("check"):
        if p.target in asserts:
            checks.add((p.start, p.end))
    return checks, asserts


def seeded_evidence(model: AlloyModel, *, run=None, timeout: float = 120) -> tuple[set[str], list[Finding]]:
    """Measure every ``@seeded-for`` check: did it find the counterexample it claims?

    Returns the labels of the tagged checks whose counterexample was found, and a finding for
    each tagged check that found none: a seed with no counterexample is no evidence the assert
    can fail, so it may not take that assert out of the facts-removed control. A check whose
    assert the file checks more than once is never evidence: the label cannot say which of
    them the solver answered (``lint_seeded_arrangement`` refuses the tag outright).

    A tag whose seed is not derived from its assert is not measured at all: it is no seed, so
    the check is an ordinary check and the control speaks for the assert
    (``seed_reasons`` gives the plain-words why).
    """
    tagged = [p for p in model.of("check") if p.tags.seeded_for]
    if not tagged:
        return set(), []
    if run is None:
        run = run_alloy_text(model.text, timeout=timeout)
    checked = [_check_label(p) for p in model.of("check")]
    evidence: set[str] = set()
    found: list[Finding] = []
    for p in tagged:
        label = _check_label(p)
        if checked.count(label) > 1:
            continue
        if not any(r.honoured for r in _readings(model, p)):
            continue
        command = next((c for c in run.commands if c.label == label), None)
        if command is not None and command.sat is True:
            evidence.add(label)
            continue
        found.append(Finding("ALS-SEEDED-NO-COUNTEREXAMPLE",
                             f"check {p.name or label or '(anonymous check)'} is tagged @seeded-for "
                             f"{' '.join(p.tags.seeded_for)} but finds no counterexample, so the assert is not "
                             "shown able to fail through it, and the facts-removed control still applies to it"))
    return evidence, found


def lint_asserts_can_fail(model: AlloyModel, *, timeout: float = 120,
                          evidence: set[str] | None = None) -> list[Finding]:
    """Facts-removed control: an assert still unrefutable with no facts holds by declarations alone.

    A check carrying ``@seeded-for``, and the check of the assert it names, are left out only
    when that check's counterexample has been measured -- passed in as ``evidence``, or measured
    here when the caller has not run the model -- and only when the seed is derived from the
    assert. A tag that is unmeasured, finds no counterexample, or is not a derived seed changes
    nothing: the control still runs for it, and the finding says why the tag did not count.
    """
    if not model.of("check"):
        return []
    found: list[Finding] = []
    if evidence is None and any(p.tags.seeded_for for p in model.of("check")):
        evidence, unmeasured = seeded_evidence(model, timeout=timeout)
        found.extend(unmeasured)
    ignored = seed_reasons(model)
    checks, _ = _seeded_pair(model, evidence=evidence)
    skip = [p for p in model.of("check") if (p.start, p.end) in checks]
    run = run_alloy_text(facts_removed_text(model, extra=skip), timeout=timeout)
    for c in run.commands:
        if c.check and c.sat is False:
            hint = ""
            if c.label in ignored:
                hint = (f"; a @seeded-for tag names it, but the seed is not derived from the assert "
                        f"({ignored[c.label]}), so the tag is not honoured")
            found.append(Finding("ALS-DECLARATIONS-ONLY", f"check {c.label} has no counterexample even with every "
                                 f"fact removed, so it holds by the declarations alone and tests nothing{hint} "
                                 "(Alloy authoring rule 8)"))
    return found


def lint_witnesses_satisfiable(model: AlloyModel, *, timeout: float = 120) -> list[Finding]:
    """Every run command must be satisfiable; the unsat core is attached by the caller."""
    if not model.of("run"):
        return []
    run = run_alloy_text(model.text, timeout=timeout)
    return [Finding("ALS-WITNESS-UNSAT", f"run {c.label} has no instance: the model is overconstrained "
                    "(its facts contradict each other)") for c in run.commands if not c.check and c.sat is False]

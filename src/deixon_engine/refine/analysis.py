"""deixon analysis of an Alloy model of a requirements document.

Findings become questions for a person, in the agent's domain words; this module produces
their facts — which requirements, which situation — never the phrasing.

    contradiction   a witness has no instance; the unsat core names the conflicting requirements
    allowed         an @question run has an instance: is this situation allowed?
    ruled-out       an @question run has no instance: the requirements already say no
    never-applies   a rule's trigger cannot happen under the other requirements
    consequence     an assert tagged @req has a counterexample: the requirements do not imply it
    uncovered       a requirement no fact, assert or pred carries
    vacuous         a requirement carried only by facts that exclude nothing the others allow
    lint            the model breaks an authoring rule
    deferred        checks postponed until contradictions are resolved
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..alloy.core import all_cores
from ..alloy.names import refusal_message as name_refusal
from ..alloy.names import sites as name_sites
from ..alloy.text import AlloyModel, Paragraph, load_model, read_model
from ..checker.alloy import command_error_message, command_errors, run_alloy_text
from ..errors import AlloyNameRefused
from ..lints import alloy as alloy_lints
from ..render import render_instance
from .requirements import Requirements, load_requirements

_RULE = re.compile(r"^\s*all\s+(?P<decls>[^|]+?)\s*\|\s*(?P<trigger>.+?)\s+(?:implies|=>)\s+(?P<then>.+)$", re.S)
_FOR = re.compile(r"\bfor\s+(\d+)")
_BITS = re.compile(r"\b(\d+)\s+Int\b")


@dataclass
class RefineFinding:
    kind: str
    requirement_ids: list[str]
    sentences: dict[str, str]
    detail: str
    scenario: list[str] = field(default_factory=list)
    element: str = ""
    reason: str = ""           # sub-reason within shared kinds (e.g. which gap shape)

    def key_text(self) -> str:
        return f"{self.kind}: {self.element}: {self.detail}" if self.element else f"{self.kind}: {self.detail}"


@dataclass
class RefineReport:
    findings: list[RefineFinding]
    coverage: dict[str, list[str]]  # requirement id -> elements carrying it
    assert_covered: set[str] = field(default_factory=set)  # ids an assert carries (falsifiability's scope)
    alloy_falsified: set[str] = field(default_factory=set)  # ids an assert showed able to fail

    def of(self, kind: str) -> list[RefineFinding]:
        return [f for f in self.findings if f.kind == kind]


def _sentences(reqs: Requirements, ids) -> dict[str, str]:
    return {i: reqs.items[i].sentence for i in ids if i in reqs.items}


def _coverage(model: AlloyModel) -> dict[str, list[str]]:
    cov: dict[str, list[str]] = {}
    for p in model.paragraphs:
        for r in p.tags.req:
            cov.setdefault(r, []).append(f"{p.kind} {p.name or '@' + str(p.line)}")
    return cov


_CONT_END = re.compile(r"(\||\band|\bor|=>|\bimplies|\belse|&&|\|\||\biff|<=>|,|\+|-|&|\.|\bin|=|<|>|\bnot)$")
_CONT_START = re.compile(r"^(\||and\b|or\b|=>|implies\b|else\b|&&|\|\||iff\b|<=>|,|\+|&|\.|in\b|=)")


def _formulas(body: str) -> list[str]:
    """The top-level formulas of a fact or assert body. In an Alloy block, formulas on separate lines are
    conjoined, so a new one starts at each line at bracket depth 0, unless the previous line ends with a
    connective or this one starts with one (a formula continued over several lines)."""
    out: list[list[str]] = []
    depth, prev = 0, ""
    for ln in body.splitlines():
        t = ln.strip()
        if not t:
            continue
        if not out or (depth == 0 and not _CONT_END.search(prev) and not _CONT_START.match(t)):
            out.append([])
        out[-1].append(ln)
        depth += sum(t.count(c) for c in "({[") - sum(t.count(c) for c in ")}]")
        prev = t
    return ["\n".join(f).strip() for f in out]


def _probe_scope(model: AlloyModel) -> str:
    """The scope the model's own commands use, at its largest (``for N``, ``k Int``), so a probe sees what they
    see; ``3`` when no command names one."""
    cmds = [p.body for p in model.paragraphs if p.kind in ("run", "check")]
    n = max((int(x) for c in cmds for x in _FOR.findall(c)), default=3)
    bits = max((int(x) for c in cmds for x in _BITS.findall(c)), default=0)
    return f"{n} but {bits} Int" if bits else str(n)


_CORE_CAP = 10                  # at most this many extra unsat-core runs per pass; the rest keep never-applies


def _trigger_core(probe: str, label: str, timeout: float) -> list:
    """The first unsat core of a trigger probe (``all_cores(limit=1)``): the facts the
    trigger's impossibility is blamed on. Empty when the probe cannot be classified
    (declarations-only, or a solver hiccup — callers keep ``never-applies``)."""
    try:
        cores = all_cores(read_model(probe), label, timeout=timeout, limit=1)
    except Exception:
        return []
    return cores[0] if cores else []


GAP = "gap"
GAP_UNDEFINED_TRIGGER = "undefined-trigger"


def _decl_bound(decls: str) -> set[str]:
    """Variables a quantifier binds: the identifiers before each ``:`` (``disj`` skipped)."""
    bound = set()
    for part in decls.split(","):
        head = part.split(":")[0]
        bound.update(w for w in re.findall(r"[A-Za-z_]\w*", head) if w != "disj")
    return bound


def _model_entities(model: AlloyModel) -> set[str]:
    """Sig and field names declared in the model (built-ins excluded by construction)."""
    names = set()
    for p in model.of("sig"):
        names.add(p.name)
        for group in re.findall(r"([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*:", p.body):
            names.update(w.strip() for w in group.split(","))
    return names


def _undefined_triggers(model: AlloyModel, reqs: Requirements) -> list[RefineFinding]:
    """Rules whose trigger nothing else causes: for each fact rule, the trigger's sigs/fields; when
    every fact constraining one is tagged only with the rule's own ids (or untagged), nothing in the
    requirements says when the trigger happens. Syntactic: writers are facts mentioning the entity."""
    found = []
    entities = _model_entities(model)
    carriers = [p for p in model.paragraphs if p.kind in ("fact", "sigfact")]
    for p in model.of("fact"):
        for i, form in enumerate(_formulas(p.body)):
            m = _RULE.match(form.strip())
            if not m:
                continue
            reads = set(re.findall(r"[A-Za-z_]\w*", m.group("trigger"))) - _decl_bound(m.group("decls"))
            reads &= entities
            if not reads:
                continue
            element = f"fact {p.name}" + (f" (formula {i + 1})" if len(_formulas(p.body)) > 1 else "")
            caused = False
            for q in carriers:
                if q is p:
                    continue
                if reads & set(re.findall(r"[A-Za-z_]\w*", q.body)) and set(q.tags.req) - set(p.tags.req):
                    caused = True
                    break
            if not caused:
                trigger = m.group("trigger").strip()
                found.append(RefineFinding(GAP, list(p.tags.req), _sentences(reqs, list(p.tags.req)),
                                          f"nothing in the requirements says when {trigger} happens",
                                          reason=GAP_UNDEFINED_TRIGGER, element=element))
    return found


def _never_applies(model: AlloyModel, reqs: Requirements, timeout: float,
                   skip: frozenset = frozenset()) -> list[RefineFinding]:
    """A rule ``all x: S | A implies B`` whose trigger ``some x: S | A`` has no instance: each top-level formula
    of a fact, and of an assert, which then holds only because its trigger can never happen.
    Paragraphs named in ``skip`` are not probed (dedup against known contradiction cores)."""
    found = []
    cores_used = 0
    scope = _probe_scope(model)
    # each probe reads only its own run: the model's own commands would re-solve for
    # nothing, so they are stripped (per-probe invocations stay: one timeout each).
    bare = model.without([(p.start, p.end) for p in model.paragraphs
                          if p.kind in ("run", "check")])
    for p in model.of("fact") + model.of("assert"):
        if p.name in skip:
            continue
        forms = _formulas(p.body)
        for i, body in enumerate(forms):
            m = _RULE.match(body)
            if not m:
                continue
            label = f"__trigger_{p.line}_{i}"
            probe = bare + f"\nrun {label} {{ some {m.group('decls')} | {m.group('trigger')} }} for {scope}\n"
            try:
                run = run_alloy_text(probe, timeout=timeout)
            except Exception:
                continue
            cmd = next((c for c in run.commands if c.label == label), None)
            if cmd is None or cmd.sat is not False:
                continue
            trigger = m.group("trigger").strip()
            element = f"{p.kind} {p.name}" + (f" (formula {i + 1})" if len(forms) > 1 else "")
            if cores_used < _CORE_CAP:
                core = _trigger_core(probe, label, timeout)
                cores_used += 1
            else:
                core = []                     # over the cap: keep never-applies, like a hiccup
            if core:
                core_reqs = sorted({r for f in core for r in f.req})
                others = [r for r in core_reqs if r not in p.tags.req]
                ids = sorted(set(p.tags.req) | set(core_reqs))
                if others and len(ids) >= 2:
                    if len(ids) == 2:
                        detail = f"{ids[0]} and {ids[1]} cannot both hold whenever {trigger}"
                    else:
                        detail = f"{', '.join(ids[:-1])} and {ids[-1]} cannot all hold whenever {trigger}"
                    found.append(RefineFinding("contradiction", ids, _sentences(reqs, ids), detail,
                                              element=element))
                    continue
            if p.kind == "assert":
                detail = (f"the assert holds only because its trigger ({trigger}) can never happen under the "
                          "requirements: it checks nothing")
            else:
                detail = f"the rule's trigger ({trigger}) can never happen under the other requirements"
            found.append(RefineFinding("never-applies", list(p.tags.req), _sentences(reqs, p.tags.req), detail,
                                      element=element))
    return found


def _fact_is_vacuous(model: AlloyModel, f: Paragraph, timeout: float) -> bool:
    """True when, without the fact, nothing violates it: it excludes nothing. Probed at the model's own
    scope (a fact violable only above scope 3 is not vacuous)."""
    spans = [(f.start, f.end)] + [(p.start, p.end) for p in model.paragraphs
                                       if p.kind in ("run", "check")]
    text = model.without(spans) + f"\nrun __vacuity {{ not {{ {f.body} }} }} for {_probe_scope(model)}\n"
    run = run_alloy_text(text, timeout=timeout)
    cmd = next(c for c in run.commands if c.label == "__vacuity")
    return cmd.sat is False


def analyse_alloy(model_path: str | Path, requirements_path: str | Path, *, timeout: float = 120,
                  falsify: bool = True, root: str | Path | None = None) -> RefineReport:
    """``root``: the run's root, whose question log answers the ``@choice`` questions; without it every
    ``@choice`` is asked."""
    model = load_model(model_path)
    # A keyword used as a name is a parse error Alloy reports as a brace, so name it here, with the
    # author's file and line, before anything runs: the name is theirs to change.
    if (found := name_sites(model.text)):
        raise AlloyNameRefused(name_refusal(found, model.path.name if model.path else "the model"))
    reqs = load_requirements(requirements_path)
    findings: list[RefineFinding] = []

    for lint in alloy_lints.lint_static(model, mode="deixon", requirement_ids=reqs.ids):
        findings.append(RefineFinding("lint", [], {}, str(lint)))
    from .choices import alloy_choices, confirm_findings as choice_confirm_findings
    findings += choice_confirm_findings(alloy_choices(model), reqs, root)
    # what alloy_check also refuses, so done_check never passes a model the checker rejects
    for lint in alloy_lints.lint_asserts_can_fail(model, timeout=timeout):
        findings.append(RefineFinding("lint", [], {}, str(lint)))

    run = run_alloy_text(model.text, timeout=timeout)
    # a command Alloy could not analyse has no verdict; done_check must not pass the model
    for label, msg in command_errors(run):
        findings.append(RefineFinding("lint", [], {}, command_error_message([(label, msg)], model.path.name
                                                                           if model.path else "the model")))
    questions = {p.name: p for p in model.of("run") if p.tags.question}

    # Contradictions first: every distinct minimal conflict behind every unsatisfiable witness,
    # each reported once however many witnesses it blocks.
    seen_cores: set[frozenset] = set()
    dropped: dict[str, int] = {}       # one fact line per distinct core (first-in-file member)
    for c in run.commands:
        if c.check or c.label in questions or c.sat is not False:
            continue
        for core in all_cores(model, c.label, timeout=timeout):
            key = frozenset(f.name for f in core)
            if key in seen_cores:
                continue
            seen_cores.add(key)
            first = min(core, key=lambda f: f.line)
            dropped[first.name] = first.line
            ids = sorted({r for f in core for r in f.req})
            names = ", ".join(f.name for f in core) or "the declarations alone"
            findings.append(RefineFinding("contradiction", ids, _sentences(reqs, ids),
                                         f"no situation satisfies all of: {names}", element=f"run {c.label}"))
    contradicted = bool(seen_cores)

    for c in run.commands:
        if not c.check and c.label in questions:
            q = questions[c.label]
            if c.sat:
                findings.append(RefineFinding("allowed", list(q.tags.req), _sentences(reqs, q.tags.req),
                                             q.tags.question, render_instance(c.instance or {}), f"run {c.label}"))
            elif not contradicted:
                # The requirements already answer this question: no. Shown to the person as
                # information, so a "not allowed" answer is not lost; under a contradiction
                # every run is unsatisfiable, so nothing would be learned.
                findings.append(RefineFinding("ruled-out", list(q.tags.req), _sentences(reqs, q.tags.req),
                                             q.tags.question, element=f"run {c.label}"))
        elif c.check and c.sat:
            a = model.named("assert", c.label)
            ids = list(a.tags.req) if a else []
            findings.append(RefineFinding("consequence", ids, _sentences(reqs, ids),
                                         f"the requirements do not imply {c.label}",
                                         render_instance(c.instance or {}), f"check {c.label}"))

    assumed = {rid for rid, r in reqs.items.items() if r.context}
    cov = _coverage(model)
    for rid in sorted(reqs.ids - set(cov) - assumed):
        findings.append(RefineFinding("uncovered", [rid], _sentences(reqs, [rid]),
                                     "no fact, assert or predicate carries this requirement"))
    if contradicted:
        # Unmasked: never-applies and vacuity run against the model with one fact of each
        # found core removed (mirroring all_cores' removal), so genuine findings outside the
        # cores surface. Findings on the cores' own facts would re-report known conflicts:
        # suppressed (dedup by core; unnamed facts match no name and stay visible).
        gone = set(dropped.values())
        spans = [(p.start, p.end) for p in model.paragraphs
                 if p.kind in ("fact", "sigfact") and p.line in gone]
        probe = read_model(model.without(spans)) if spans else model
        suppressed = set().union(*seen_cores)
        findings += _never_applies(probe, reqs, timeout, skip=suppressed)
        pcov = _coverage(probe)
        for rid in sorted((set(pcov) & reqs.ids) - assumed):
            facts = [p for p in probe.of("fact") if rid in p.tags.req and p.name not in suppressed]
            others = [p for p in probe.paragraphs if rid in p.tags.req and p.kind != "fact"]
            if facts and not others and all(_fact_is_vacuous(probe, f, timeout) for f in facts):
                findings.append(RefineFinding("vacuous", [rid], _sentences(reqs, [rid]),
                                             "the facts carrying this requirement exclude nothing the other "
                                             "requirements allow: it adds nothing as written",
                                             element=", ".join(f"fact {f.name}" for f in facts)))
    else:
        findings += _never_applies(model, reqs, timeout)
        for rid in sorted((set(cov) & reqs.ids) - assumed):
            facts = [p for p in model.of("fact") if rid in p.tags.req]
            others = [p for p in model.paragraphs if rid in p.tags.req and p.kind != "fact"]
            if facts and not others and all(_fact_is_vacuous(model, f, timeout) for f in facts):
                findings.append(RefineFinding("vacuous", [rid], _sentences(reqs, [rid]),
                                             "the facts carrying this requirement exclude nothing the other "
                                             "requirements allow: it adds nothing as written",
                                             element=", ".join(f"fact {f.name}" for f in facts)))
    findings += _undefined_triggers(model, reqs)
    assert_covered = {r for p in model.of("assert") for r in p.tags.req}
    falsified: set[str] = set()
    if falsify and assert_covered:
        from ..falsify import alloy_falsified_reqs
        falsified = alloy_falsified_reqs(model, timeout=min(timeout, 60))
    return RefineReport(findings, cov, assert_covered, falsified)


QUESTION_KINDS = ("contradiction", "allowed", "never-applies", "consequence", "uncovered", "vacuous",
                  "can-get-stuck", "never-served", "interaction", "unstated-guard", "begin", "unknown-input",
                  "inputs-confirm", "choices-unconfirmed", "reading-differs", "unclear", "story-unclear",
                  "requirement-removed", "drift", "not-implemented", "unbound-behaviour", "gap", "already-true",
                  "unformalizable", "readers-unproven")

#: Where each question's finding came from (like the review's origin labels): a checker's verdict, a fresh reader's
#: (EGM's Goldfish), or the agent's own. Derived from the kind, so a question cannot be mislabelled.
ORIGINS = {**{k: "checker" for k in ("contradiction", "allowed", "never-applies", "consequence", "uncovered",
                                      "vacuous", "can-get-stuck", "never-served", "interaction", "unstated-guard",
                                      "unknown-input", "gap", "already-true")},
           "reading-differs": "fresh reader, judged by Alloy", "unclear": "fresh reader (advisory)",
           "story-unclear": "fresh reader (advisory)", "begin": "agent", "custom": "agent",
           "unformalizable": "agent", "readers-unproven": "agent",
           "requirement-removed": "requirements ledger",
           "drift": "drift check (S3)", "not-implemented": "drift check (S3)",
           "unbound-behaviour": "drift check (S3)"}


def origin_of(kind: str) -> str:
    return ORIGINS.get(kind, "agent")


def done(report: RefineReport, open_questions: int, assumed: set[str] | None = None) -> tuple[bool, list[str]]:
    """deixon's done condition, with the reasons it is not met."""
    reasons = [f.key_text() for f in report.findings
               if f.kind in ("lint", "contradiction", "consequence", "uncovered", "vacuous",
                             "choices-unconfirmed")]
    covered = getattr(report, "assert_covered", set()) or set()
    shown = getattr(report, "alloy_falsified", set()) or set()
    for rid in sorted(covered - (assumed or set())):
        if rid not in shown:
            reasons.append(f"{rid}: its Alloy asserts were not shown able to fail")
    if open_questions:
        reasons.append(f"{open_questions} question(s) still open")
    return not reasons, reasons

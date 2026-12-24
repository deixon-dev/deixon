"""deixon's behavioural findings from a TLA+ spec of the requirements.

Each obligation is checked on its own (TLC stops at the first violation, so one run per
obligation finds every one), and the deadlock check runs once with no obligation:

    can-get-stuck    the requirements allow a state with no way forward (deadlock)
    never-served     a liveness property fails: a request may never be served
    interaction      an invariant fails: the requirements on the path interact badly
    unstated-guard   an action's guard that no checked property depends on: dropping it
                     breaks nothing, so either the spec forbids something the requirements
                     do not, or a requirement lacks its property. Either way it is a
                     question for a person, shown with the step the guard forbids

Every finding carries the requirement IDs of the violated obligation and of each action
on the trace, and the trace as a story. Falsification then records which requirements
are carried by an obligation shown able to fail — deixon's done condition.
"""

from __future__ import annotations

import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..checker.tlc import run_tlc
from ..errors import BudgetExhausted
from ..falsify import falsify_tla
from ..lints.tla import lint_static, next_actions
from ..render import render_trace
from ..tla.cfg import TlcConfig, load_cfg
from ..tla.text import identifiers, load_module, primed_variables, top_level_conjuncts
from .analysis import GAP, GAP_UNDEFINED_TRIGGER, RefineFinding, _sentences
from .requirements import Requirements


@dataclass
class BehaviourReport:
    findings: list[RefineFinding]
    coverage: dict[str, list[str]]                       # requirement -> TLA+ elements carrying it
    falsifiable: dict[str, list[str]] = field(default_factory=dict)   # requirement -> obligations shown able to fail
    unrefuted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)     # obligations/guards never started: the budget ran out
    inputs: dict = field(default_factory=dict)           # the spec's outside inputs, or its "none" (inputs.summary)


def _trace_reqs(run, mod) -> list[str]:
    out = []
    for s in run.trace:
        d = mod.definitions.get(s.action)
        for r in (d.tags.req if d else []):
            if r not in out:
                out.append(r)
    return out


def _run(mod, cfg: TlcConfig, *, deadlock: bool, library, timeout):
    with tempfile.TemporaryDirectory(prefix="dxe-beh-") as d:
        dpath = Path(d)
        for f in mod.path.parent.glob("*.tla"):
            (dpath / f.name).write_text(f.read_text())
        (dpath / f"{mod.name}.cfg").write_text(cfg.render())
        return run_tlc(dpath / f"{mod.name}.tla", dpath / f"{mod.name}.cfg", timeout=timeout, deadlock=deadlock,
                       library=library)


def batched_invariant_runs(invariants, types, explore):
    """Runs plus ``(invariant, run)`` hits over non-type invariants: one exploration over
    all of them, then re-runs each without the violated ones (total runs = violations + 1).
    Type violations are removed silently, as today. On timeout/error the remainder falls back
    to one exploration each (legacy behavior). Hits return in config order."""
    runs, hits, excluded = [], [], []
    while True:
        current = [i for i in invariants if i not in excluded]
        run = explore(current)
        runs.append(run)
        if run.outcome != "invariant" or run.violated is None or run.violated in excluded:
            if run.outcome in ("timeout", "error"):
                done = {h for h, _ in hits}
                for inv in invariants:
                    if inv in types or inv in excluded or inv in done:
                        continue
                    r = explore(list(types) + [inv])
                    runs.append(r)
                    if r.outcome == "invariant" and r.violated == inv:
                        hits.append((inv, r))
            break
        excluded.append(run.violated)
        if run.violated not in types:
            hits.append((run.violated, run))
    order = {name: i for i, name in enumerate(invariants)}
    hits.sort(key=lambda h: order.get(h[0], len(order)))
    return runs, hits


def _gap_steps(mod, cfg) -> list[str]:
    """Next actions in Next's order, tagged or not (untagged steps draw findings with no ids)."""
    out = []
    for a in next_actions(mod, cfg):
        for i in identifiers(a):
            if mod.definitions.get(i) is not None and i not in out:
                out.append(i)
    return out


def _undefined_triggers(mod, cfg, reqs) -> list[RefineFinding]:
    """Steps whose trigger nothing else causes: for each Next action, the variables its enabling
    condition (prime-free conjuncts except ``UNCHANGED``) reads; when every action writing one is
    tagged only with the step's own ids (or untagged), nothing in the requirements says when the
    trigger happens. Syntactic: writers are definitions priming the variable."""
    found = []
    variables = set(mod.variables)
    writers: dict[str, list] = {}
    for aname, d in mod.definitions.items():
        for v in primed_variables(d.body):
            if v in variables:
                writers.setdefault(v, []).append(list(d.tags.req))
    for a in _gap_steps(mod, cfg):
        d = mod.definitions[a]
        guards = [c for c in top_level_conjuncts(d.body)
                  if "'" not in c and not c.strip().startswith("UNCHANGED")]
        reads = set()
        for g in guards:
            reads |= identifiers(g) & variables
        if not reads:
            continue
        own = set(d.tags.req)
        if any(set(wreq) - own for v in reads for wreq in writers.get(v, [])):
            continue
        trigger = ", ".join(g.strip() for g in guards)
        found.append(RefineFinding(GAP, sorted(own), _sentences(reqs, sorted(own)),
                                  f"nothing in the requirements says when {trigger} happens",
                                  reason=GAP_UNDEFINED_TRIGGER, element=f"action {a}"))
    return found


def analyse_tla(module: str | Path, cfg: str | Path, reqs: Requirements, *, library: list | None = None,
                timeout: float = 120, falsify: bool = True, guards: bool = True,
                root: str | Path | None = None, budget: float = 600) -> BehaviourReport:
    """``root``: the run's root, whose question log answers the ``@input`` questions; without it every
    ``@input`` is asked. ``budget`` bounds the whole analysis in wall-clock seconds: the
    mutant loops stop starting new checks past it and the unstarted ones land in
    ``report.skipped`` (and hold ``done`` with an actionable reason) instead of hanging
    the caller. Per-call ``timeout``s alone cannot bound the sum: 18 obligations x 40
    mutants x 30s can exhaust any run budget."""
    mod, conf = load_module(module), load_cfg(cfg)
    runs = []
    findings: list[RefineFinding] = [RefineFinding("lint", [], {}, str(f))
                                    for f in lint_static(mod, conf, requirement_ids=reqs.ids, library=library)]
    base = dict(specification=conf.specification, init=conf.init, next=conf.next, constants=dict(conf.constants))
    types = [n for n in conf.invariants if n.lower().startswith("typeok") or n.lower().endswith("typeok")]

    stuck = _run(mod, TlcConfig(**base, invariants=list(types)), deadlock=True, library=library, timeout=timeout)
    runs.append(stuck)
    if stuck.outcome == "deadlock":
        ids = _trace_reqs(stuck, mod)
        findings.append(RefineFinding("can-get-stuck", ids, _sentences(reqs, ids),
                                     "the requirements allow a state from which nothing can happen",
                                     render_trace(stuck, mod), "deadlock"))
    def explore(invs):
        return _run(mod, TlcConfig(**base, invariants=list(invs)), deadlock=False, library=library,
                    timeout=timeout)

    inv_runs, inv_hits = batched_invariant_runs(conf.invariants, types, explore)
    runs.extend(inv_runs)
    for inv, run in inv_hits:
        d = mod.definitions.get(inv)
        ids = list(d.tags.req if d else []) + [r for r in _trace_reqs(run, mod) if r not in (d.tags.req if d else [])]
        findings.append(RefineFinding("interaction", ids, _sentences(reqs, ids),
                                     f"{inv} fails after the steps below: the requirements on this path "
                                     "interact badly", render_trace(run, mod), f"invariant {inv}"))
    for prop in conf.properties:
        run = _run(mod, TlcConfig(**base, invariants=list(types), properties=[prop]), deadlock=False,
                   library=library, timeout=timeout)
        runs.append(run)
        if run.outcome == "property":
            d = mod.definitions.get(prop)
            ids = list(d.tags.req if d else []) + [r for r in _trace_reqs(run, mod) if r not in (d.tags.req if d else [])]
            findings.append(RefineFinding("never-served", ids, _sentences(reqs, ids),
                                         f"{prop} can fail: something requested may never happen",
                                         render_trace(run, mod), f"property {prop}"))
    from .inputs import (actor_confirm_finding, clock_question, confirm_finding, findings as input_findings,
                         inputs as tagged_inputs, local_confirm_findings, summary as input_summary,
                         undeclared)
    if tagged_inputs(mod):
        findings += input_findings(mod, reqs, root, lambda action: fires(runs, action))
    if (k := clock_question(mod, reqs, root)) is not None:
        findings.append(k)
    if (u := undeclared(mod, conf, reqs)) is not None:
        findings.append(u)
    if (c := confirm_finding(mod, conf, reqs, root)) is not None:
        findings.append(c)
    findings += local_confirm_findings(mod, conf, reqs, root)
    if (a := actor_confirm_finding(mod, conf, reqs, root)) is not None:
        findings.append(a)
    from .choices import confirm_findings as choice_confirm_findings, tla_choices
    findings += choice_confirm_findings(tla_choices(mod), reqs, root)
    findings += _undefined_triggers(mod, conf, reqs)
    coverage: dict[str, list[str]] = {}
    for n, d in mod.definitions.items():
        for r in d.tags.req:
            coverage.setdefault(r, []).append(n)
    report = BehaviourReport(findings, coverage, inputs=input_summary(mod, root, conf))
    deadline = time.monotonic() + budget
    # Unmasked (F1): guards run even with interactions, within the existing budget.
    if guards:
        known = frozenset(r.violated for r in runs if r.violated)
        try:
            findings += unstated_guards(module, cfg, reqs, library=library, timeout=timeout,
                                        deadline=deadline, known_violated=known)
        except BudgetExhausted as exc:
            findings += exc.partial
            report.skipped.extend(exc.skipped)
    if falsify and not any(f.kind in ("interaction", "never-served") for f in findings):
        try:
            results = falsify_tla(mod, conf, timeout=min(timeout, 30), library=library,
                                  deadline=deadline)
        except BudgetExhausted as exc:
            results = exc.partial
            report.skipped.extend(exc.skipped)
        for r in results:
            d = mod.definitions.get(r.obligation)
            if r.refuted:
                for req in (d.tags.req if d else []):
                    report.falsifiable.setdefault(req, []).append(r.obligation)
            else:
                report.unrefuted.append(r.obligation)
    return report


def _edge_keys(g) -> set[tuple[str, str]]:
    return {(g.text[s], label) for s, es in g.edges.items() for label, d in es if d != s}


def fires(runs, action: str) -> bool | None:
    """Whether a complete checked run fired ``action`` (TLC's coverage); None when no complete run counted it."""
    seen = None
    for r in runs:
        cov = r.coverage.get(action) if r.complete else None
        if cov is None:
            continue
        if cov[1] > 0:
            return True
        seen = False
    return seen


def guarded_actions(mod) -> dict[str, list[str]]:
    """The actions whose guards ``unstated_guards`` checks, each with the requirement ids its finding names.

    An action tagged ``@req`` names its own ids. An untagged action is checked too when
    it writes a variable that some ``@req``-tagged definition reads (an invariant, a property, a helper), and its
    finding names those definitions' ids; so removing, or never writing, an action's ``@req`` no longer hides its
    guards. Actions that write nothing any tagged definition reads are not checked: no requirement could say
    whether the step is allowed."""
    import re
    words = lambda text: set(re.findall(r"[A-Za-z_]\w*", text))          # noqa: E731
    readers = {n: d for n, d in mod.definitions.items() if d.tags.req and "'" not in d.body}
    out: dict[str, list[str]] = {}
    for n, d in mod.definitions.items():
        if d.tags.req:
            out[n] = list(d.tags.req)
            continue
        if "'" not in d.body or d.tags.saturation:
            continue
        written = {v for v in mod.variables if re.search(rf"\b{re.escape(v)}'", d.body)}
        ids: list[str] = []
        for r in readers.values():
            if written & words(r.body):
                ids.extend(i for i in r.tags.req if i not in ids)
        if ids:
            out[n] = ids
    return out


def unstated_guards(module: str | Path, cfg: str | Path, reqs: Requirements, *, library: list | None = None,
                    timeout: float = 60, deadline: float | None = None,
                    known_violated: frozenset = frozenset()) -> list[RefineFinding]:
    """Guards of requirement-carrying actions that no checked obligation depends on.

    For each guard (a conjunct with no prime) of an action tagged ``@req``: drop it, check
    every declared obligation. If all still hold and the reachable behaviour changed, the
    guard forbids a step no requirement's property forbids. The finding's scenario is the
    shortest behaviour ending with such a step: the situation to put to a person,
    "is this allowed?". A guard whose removal changes nothing is redundant, not a question.

    ``known_violated`` (violations the caller's own runs already found): a mutant that
    re-violates only those is judged by its behaviour, not skipped — otherwise no mutant
    could ever run clean beside an interaction and unmasking would be vacuous. A mutant
    with a new violation, a timeout or an error is skipped (stated or unjudgeable).

    ``deadline`` (a ``time.monotonic`` mark): no new mutant check starts past it;
    the unstarted guards raise ``BudgetExhausted`` with the findings so far.
    """
    import re
    from ..checker.graph import state_graph
    from ..falsify import tla_mutants
    from ..tla.text import top_level_conjuncts

    def spent() -> bool:
        return deadline is not None and time.monotonic() > deadline

    mod, conf = load_module(module), load_cfg(cfg)
    checked = guarded_actions(mod)
    mutants = [m for m in tla_mutants(mod, conf)
               if m.description.partition(": drop guard ")[0] in checked
               and m.description.partition(": drop guard ")[2]]
    if spent():
        raise BudgetExhausted(partial=[], skipped=[m.description for m in mutants])
    base = state_graph(module, conf, library=library, timeout=timeout)
    base_edges = _edge_keys(base)
    found = []
    for i, m in enumerate(mutants):
        action, _, rest = m.description.partition(": drop guard ")
        guard = rest.strip("'")
        with tempfile.TemporaryDirectory(prefix="dxe-guard-") as d:
            dpath = Path(d)
            for f in mod.path.parent.glob("*.tla"):
                (dpath / f.name).write_text(f.read_text())
            (dpath / f"{mod.name}.tla").write_text(m.text)
            (dpath / f"{mod.name}.cfg").write_text(conf.render())
            if spent():
                raise BudgetExhausted(partial=found,
                                      skipped=[x.description for x in mutants[i:]])
            run = run_tlc(dpath / f"{mod.name}.tla", dpath / f"{mod.name}.cfg", timeout=timeout,
                          deadlock=False, library=library)
            if run.outcome in ("timeout", "error"):
                continue                      # unjudgeable: skip (miss, safe)
            if run.outcome != "clean" and run.violated not in known_violated:
                continue                      # a new violation depends on this guard: it is stated
            if spent():
                raise BudgetExhausted(partial=found,
                                      skipped=[x.description for x in mutants[i:]])
            g = state_graph(dpath / f"{mod.name}.tla", conf, library=library, timeout=timeout)
        new = [(s, label, dst) for s, es in g.edges.items() for label, dst in es
               if dst != s and (g.text[s], label) not in base_edges and label.split("(")[0] == action]
        if not new:
            continue                          # redundant guard: nothing new becomes possible
        tree = g.bfs_tree()
        s, label, dst = min(new, key=lambda e: (len(g.path_to(e[0], tree)), g.text[e[0]], e[1]))
        steps = [l for _, l, _ in g.path_to(s, tree)] + [label]
        from .scenarios import format_value
        ghosts = mod.ghosts()
        after = {k: format_value(v) for k, v in g.states[dst].items()
                 if g.states[s].get(k) != v and k not in ghosts}
        ids = checked[action]
        story = [f"{i}. {l}" for i, l in enumerate(steps, 1)] + \
                ["   then: " + ", ".join(f"{k} = {v}" for k, v in sorted(after.items()))]
        found.append(RefineFinding(
            "unstated-guard", ids, _sentences(reqs, ids),
            f"the spec forbids {label} here ({action} requires {re.sub(r'\\s+', ' ', guard)}), but no requirement's "
            "property depends on that: is this step allowed? If not, which requirement says so?",
            story, f"guard of {action}"))
    return found


def requirements_done(reqs: Requirements, behaviour: BehaviourReport, *, open_questions: int,
                      unaccepted_scenarios: int, alloy_falsifiable: set[str] = frozenset()) -> tuple[bool, list[str]]:
    """deixon's done condition across the TLA+ side."""
    reasons = [f.key_text() for f in behaviour.findings
               if f.kind in ("lint", "can-get-stuck", "never-served", "interaction", "unstated-guard",
                             "unknown-input", "inputs-undeclared", "inputs-confirm", "choices-unconfirmed")]
    for rid in sorted(reqs.ids):
        if reqs.items[rid].context:
            continue  # FX-a: context is assumed, listed in the report, never a reason to block
        if rid not in behaviour.falsifiable and rid not in alloy_falsifiable:
            reasons.append(f"{rid}: no @req tag on a property shown able to fail")
    if reqs.features() and reqs.unsliced():
        reasons.append(f"{', '.join(sorted(reqs.unsliced()))}: in no feature slice")
    if open_questions:
        reasons.append(f"{open_questions} question(s) still open")
    if unaccepted_scenarios:
        reasons.append(f"{unaccepted_scenarios} scenario(s) not yet accepted by a person")
    skipped = getattr(behaviour, "skipped", []) or []
    if skipped:
        reasons.append(f"analysis over budget: {len(skipped)} checks skipped "
                       f"({', '.join(skipped[:3])}"
                       f"{', ...' if len(skipped) > 3 else ''}); "
                       f"shrink the model or constants and retry")
    return not reasons, reasons

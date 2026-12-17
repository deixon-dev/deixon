"""Falsification: show each obligation can fail.

TLA+: mutate the model's mechanism — drop a guard, flip a comparison, reverse an
update — and look for a mutant under which TLC reports the obligation violated. Each
obligation is checked alone, because TLC names only the first violation it finds.

Alloy: drop one fact (or one fact conjunct) at a time and look for a variant under
which the assert gets a counterexample.

An obligation no mutant refutes is reported as unrefuted, with the mutants tried. That
is a measurement, not a proof of vacuity: the budget may simply have run out.
"""

from __future__ import annotations

import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .alloy.text import AlloyModel, load_model
from .checker.alloy import run_alloy_text
from .checker.tlc import run_tlc
from .errors import BudgetExhausted, SpecError
from .lints.tla import instance_text, next_relation_definitions
from .tla.cfg import TlcConfig
from .tla.text import TlaModule, top_level_conjuncts

_FLIPS = [(" <= ", " < "), (" < ", " <= "), (" >= ", " > "), (" > ", " >= "),
          (" = ", " # "), (" # ", " = "), (" \\in ", " \\notin "), (" \\notin ", " \\in ")]


@dataclass(frozen=True)
class Mutant:
    description: str
    text: str


@dataclass
class Refutation:
    obligation: str
    refuted: bool
    by: str | None = None
    tried: list[str] = field(default_factory=list)


def _writes(mod: TlaModule, text: str, library: list | None) -> bool:
    """Does ``text`` assign a next state, itself or through an instantiated operator (``H!Put``)?"""
    return "'" in text or "'" in instance_text(mod, text, library)


def tla_mutants(mod: TlaModule, cfg: TlcConfig, library: list | None = None) -> list[Mutant]:
    """Mutants of the mechanism, interleaved across actions.

    Per action: drop a guard, flip a comparison, reverse an arithmetic update, and freeze an
    update (``v' = e`` becomes ``UNCHANGED v``). An action whose own text has no prime (it
    writes only through interface operators, ``ready /\\ H!Dispatch``) gets its guards
    dropped and flipped, and is also disabled outright. The list takes each action's first
    mutant, then each one's second, and so on, so a budget that cuts the list still reaches
    every action — rather than spending it all on whichever action sorts first.
    """
    actions = [n for n in next_relation_definitions(mod, cfg)
               if not mod.definitions[n].tags.saturation and not mod.definitions[n].body.startswith("INSTANCE")
               and _writes(mod, mod.definitions[n].body, library)]
    per_action: list[list[Mutant]] = []
    for name in sorted(actions):
        out: list[Mutant] = []
        d = mod.definitions[name]
        body = mod.text[d.body_start:d.body_end]
        for part in top_level_conjuncts(d.body):
            if part not in body:
                continue
            if not part.startswith("UNCHANGED") and not _writes(mod, part, library):
                new_body = body.replace(part, "TRUE", 1)
                out.append(Mutant(f"{name}: drop guard '{part}'", _splice(mod, d, new_body)))
                for a, b in _FLIPS:
                    if a in f" {part} ":
                        new_body = body.replace(part, f" {part} ".replace(a, b, 1).strip(), 1)
                        out.append(Mutant(f"{name}: '{part}' -> '{a.strip()}'→'{b.strip()}'", _splice(mod, d, new_body)))
                        break
            elif "'" in part:
                for a, b in ((" + ", " - "), (" - ", " + ")):
                    if a in part:
                        new_body = body.replace(part, part.replace(a, b, 1), 1)
                        out.append(Mutant(f"{name}: '{part}' with '{a.strip()}' reversed", _splice(mod, d, new_body)))
                        break
                m = re.match(r"^(\w+)'\s*=(?!=)", part.strip())
                if m:
                    new_body = body.replace(part, f"UNCHANGED {m.group(1)}", 1)
                    out.append(Mutant(f"{name}: freeze update of {m.group(1)}", _splice(mod, d, new_body)))
        if "'" not in d.body:
            out.append(Mutant(f"{name}: disable the action", _splice(mod, d, "FALSE")))
        per_action.append(out)
    interleaved: list[Mutant] = []
    for i in range(max((len(x) for x in per_action), default=0)):
        interleaved += [x[i] for x in per_action if i < len(x)]
    return interleaved


def _splice(mod: TlaModule, d, new_body: str) -> str:
    return mod.text[:d.body_start] + new_body + mod.text[d.body_end:]


def type_invariants(mod: TlaModule, cfg: TlcConfig) -> list[str]:
    """Declared invariants that only bound variables' types (they keep a mutant's run finite).

    Every top-level conjunct must be ``v \\in S`` / ``v \\subseteq S`` for a variable ``v``
    (possibly ``Len(v) <= n``), or an instantiated module's own type invariant
    (``Db!DbTypeOK``). An invariant that merely quantifies (``\\A c \\in Copies : ...``) is a
    property, not a type: keeping it in every mutant run would hide the violation of the
    obligation under test behind its own.
    """
    import re as _re
    out = []
    for n in cfg.invariants:
        d = mod.definition(n)
        if not d:
            continue
        parts = top_level_conjuncts(d.body)
        ok = bool(parts)
        for part in parts:
            p = part.strip()
            m = _re.match(r"^(\w+)\s*(\\in|\\subseteq)\s", p)
            if m and m.group(1) in mod.variables:
                continue
            if _re.match(r"^Len\(\s*(\w+)\s*\)\s*(<=|<|\\leq)", p):
                continue
            if _re.match(r"^\w+!\w*TypeOK\w*$", p):
                continue
            ok = False
            break
        if ok:
            out.append(n)
    return out


def _isolated(cfg: TlcConfig, obligation: str, guards: list[str]) -> TlcConfig:
    """A cfg checking obligation alone, plus the type invariants that bound the run."""
    c = TlcConfig(specification=cfg.specification, init=cfg.init, next=cfg.next,
                  constants=dict(cfg.constants), symmetry=cfg.symmetry)
    if obligation in cfg.invariants:
        c.invariants = [obligation] + [g for g in guards if g != obligation]
    else:
        c.invariants = list(guards)
        c.properties = [obligation]
    return c


def run_variant(mod: TlaModule, module_text: str, cfg: TlcConfig, *, timeout: float, deadlock: bool = False,
                library: list | None = None):
    """Run TLC on a variant of ``mod`` in a private copy of its directory."""
    src_dir = mod.path.parent if mod.path else None
    with tempfile.TemporaryDirectory(prefix="dxe-var-") as d:
        dpath = Path(d)
        if src_dir:
            for f in src_dir.glob("*.tla"):
                if f.name != f"{mod.name}.tla":
                    (dpath / f.name).write_text(f.read_text())
        (dpath / f"{mod.name}.tla").write_text(module_text)
        (dpath / f"{mod.name}.cfg").write_text(cfg.render())
        return run_tlc(dpath / f"{mod.name}.tla", dpath / f"{mod.name}.cfg", timeout=timeout, deadlock=deadlock,
                       library=library)


def _is(run, obligation: str, iso: TlcConfig) -> bool:
    """Did this run violate ``obligation``? TLC names a violated invariant or temporal property,
    but reports an action property (``[][A]_v``) only by its location; in an isolated run that
    declares exactly one property, the violation is that property's."""
    if run.violated == obligation:
        return True
    return (run.outcome == "property" and (run.violated or "").startswith("action property")
            and iso.properties == [obligation])


def falsify_tla(mod: TlaModule, cfg: TlcConfig, *, timeout: float = 30, budget: int = 40,
                library: list | None = None, deadline: float | None = None) -> list[Refutation]:
    """Find, per obligation, a mutant under which TLC reports that obligation violated.

    The spec's type invariants stay declared in every mutant run, so a mutant that lets a
    variable escape its bound is stopped at once (and does not count as a refutation of a
    different obligation) instead of exploring an unbounded state space.

    ``deadline`` (a ``time.monotonic`` mark): no new mutant check starts past it;
    the spent obligations raise ``BudgetExhausted`` with what completed and what
    never started. Without it each check still has its own ``timeout`` but their
    sum is unbounded (18 obligations x 40 mutants x 30s voided a run, 2026-11-18).
    """
    mutants = tla_mutants(mod, cfg, library)[:budget]
    guards = type_invariants(mod, cfg)
    results = []
    pending = list(cfg.declared())
    while pending:
        ob = pending.pop(0)
        r = Refutation(ob, False)
        iso = _isolated(cfg, ob, guards)
        for m in mutants:
            if deadline is not None and time.monotonic() > deadline:
                raise BudgetExhausted(partial=results, skipped=[ob, *pending])
            r.tried.append(m.description)
            run = run_variant(mod, m.text, iso, timeout=timeout, deadlock=False, library=library)
            if run.outcome in ("invariant", "property") and _is(run, ob, iso):
                r.refuted, r.by = True, m.description
                break
        results.append(r)
    return results


def alloy_variants(model: AlloyModel) -> list[Mutant]:
    out = []
    for p in model.paragraphs:
        if p.kind not in ("fact", "sigfact"):
            continue
        out.append(Mutant(f"drop {p.kind} {p.name or '@' + str(p.line)}", model.without([(p.start, p.end)])))
        lines = [l for l in model.text[p.start:p.end].splitlines()[1:-1] if l.strip()]
        if len(lines) > 1:
            base = p.start + model.text[p.start:p.end].find("\n") + 1
            for l in lines:
                s = model.text.find(l, base, p.end)
                if s >= 0:
                    out.append(Mutant(f"{p.kind} {p.name}: drop '{l.strip()}'", model.without([(s, s + len(l))])))
    return out


def falsify_alloy(model: AlloyModel, *, timeout: float = 60, budget: int = 40,
                  deadline: float | None = None) -> list[Refutation]:
    checks = [c for c in model.of("check") if c.target]
    results = {c.target: Refutation(c.target, False) for c in checks}
    # runs never refute a check and refuted checks need no re-run: strip both from each
    # variant (coordinates survive: without() blanks in place). Same questions, fewer
    # commands; refuted/by/tried are unchanged (tried only grows while unrefuted).
    noisy = [(p.start, p.end) for p in model.paragraphs
             if p.kind == "run" or (p.kind == "check" and not p.target)]
    for m in alloy_variants(model)[:budget]:
        if all(r.refuted for r in results.values()):
            break
        if deadline is not None and time.monotonic() > deadline:
            raise BudgetExhausted(partial=list(results.values()),
                                  skipped=[t for t, r in results.items() if not r.refuted])
        drop = noisy + [(p.start, p.end) for p in model.of("check")
                        if p.target and results[p.target].refuted]
        chars = list(m.text)
        for s, e in drop:
            for k in range(s, e):
                if chars[k] != "\n":
                    chars[k] = " "
        try:
            run = run_alloy_text("".join(chars), timeout=timeout)
        except SpecError:
            continue          # dropping a binder's line leaves its body unbound; that is no model, so no try
        for c in run.commands:
            r = results.get(c.label)
            if r and not r.refuted:
                r.tried.append(m.description)
                if c.check and c.sat:
                    r.refuted, r.by = True, m.description
    return list(results.values())


def alloy_falsified_reqs(model: AlloyModel | str | Path, *, timeout: float = 60,
                         budget: int = 40, deadline: float | None = None) -> set[str]:
    """Requirement ids whose Alloy assert was shown able to fail: every ``check``ed
    assert a fact-dropping variant refutes, mapped through its ``@req`` tags.
    ``deadline`` bounds the variant loop (mirroring the TLA side); exhaustion
    propagates as ``BudgetExhausted`` for the caller to report."""
    if not isinstance(model, AlloyModel):
        model = load_model(model)
    refuted = {r.obligation for r in falsify_alloy(model, timeout=timeout, budget=budget,
                                                   deadline=deadline) if r.refuted}
    wants = {p.name: p for p in model.of("assert")}
    out = set()
    for name in refuted:
        p = wants.get(name)
        if p is not None:
            out.update(p.tags.req)
    return out


@dataclass(frozen=True)
class BoundProbe:
    constant: str
    variables: tuple[str, ...]
    reached: bool | None
    verdict_changes_when_raised: bool | None
    detail: str


def _probe_text(mod: TlaModule, name: str, formula: str) -> str:
    end = re.search(r"^={4,}", mod.text, re.M)
    cut = end.start() if end else len(mod.text)
    return mod.text[:cut] + f"\n{name} == {formula}\n" + mod.text[cut:]


def probe_bounds(mod: TlaModule, cfg: TlcConfig, *, timeout: float = 120) -> list[BoundProbe]:
    """For each @bound constant: is the bound reached, and does raising it by one change the verdict?"""
    from .lints.tla import _bound_constants
    base = run_variant(mod, mod.text, cfg, timeout=timeout, deadlock=True)
    out = []
    for const, (_d, vars_) in _bound_constants(mod).items():
        reached = None
        for v in vars_:
            seq = re.search(rf"\b{re.escape(v)}\s*\\in\s*Seq\b", mod.code)
            formula = f"Len({v}) < {const}" if seq else f"{v} < {const}"
            iso = TlcConfig(specification=cfg.specification, init=cfg.init, next=cfg.next,
                            constants=dict(cfg.constants), symmetry=cfg.symmetry, invariants=["__ProbeReached"])
            r = run_variant(mod, _probe_text(mod, "__ProbeReached", formula), iso, timeout=timeout, deadlock=False)
            reached = (reached or False) or (r.outcome == "invariant")
        changed = None
        if const in cfg.constants and cfg.constants[const].isdigit():
            raised = TlcConfig(**{**cfg.__dict__, "constants": {**cfg.constants, const: str(int(cfg.constants[const]) + 1)},
                                  "invariants": list(cfg.invariants), "properties": list(cfg.properties)})
            r2 = run_variant(mod, mod.text, raised, timeout=timeout, deadlock=True)
            changed = (r2.outcome, r2.violated) != (base.outcome, base.violated)
        detail = ("bound reached" if reached else "bound NEVER reached: it is dead") + \
            ("; verdict CHANGES when raised by one — it rests on the bound" if changed else
             "; verdict unchanged when raised by one" if changed is False else "")
        out.append(BoundProbe(const, tuple(vars_), reached, changed, detail))
    return out


@dataclass(frozen=True)
class MinimisedBounds:
    """The lowest numeric cfg bounds at which a violation still reproduces, and how that was settled.

    ``bounds`` maps every numeric constant in the cfg to the smallest value at which the checker still
    reports the base run's violation (the same outcome and the same violated obligation), found by
    lowering each bound one step at a time and re-running the checker at every step. ``status`` is
    ``minimal`` only when the search completed: at ``bounds`` the violation reproduced, and lowering
    any one bound by a further step (with the others at ``bounds``) was re-run and did not reproduce
    it. ``unchanged`` means there was nothing to search (no numeric bounds, or the base run is no
    violation). ``budget-stopped`` and ``incomplete`` mean the search did not finish, and ``bounds``
    is then the original configuration, never a runner-up dressed as minimal. ``shortened`` is
    ``bounds != original`` (only a completed search can shorten)."""

    bounds: dict[str, str]
    original: dict[str, str]
    status: str            # minimal | unchanged | budget-stopped | incomplete
    shortened: bool
    runs: int              # checker runs the search spent (the base run is not counted)
    note: str


def minimise_bounds(mod: TlaModule, cfg: TlcConfig, base_run, *, timeout: float = 120, budget: int = 20,
                    library: list | None = None, deadline: float | None = None) -> MinimisedBounds:
    """Find the smallest numeric bounds at which ``base_run``'s violation still reproduces.

    The downward dual of ``probe_bounds``: each numeric constant in ``cfg`` (a non-negative decimal
    value; model values and negative values are not bounds to shrink) is lowered one step at a time,
    in sorted order, re-running the checker through ``run_variant`` at every step and keeping the
    last value at which the same violation (same outcome, same violated obligation) still occurs.
    The search is per bound, with the others held at the values already found, so ``bounds`` is
    minimal in that coordinate sense, and the note says so. It stops at the first lowered value at
    which the violation no longer occurs; that step must hold cleanly, or minimality is unproven.

    Only constants the cfg assigns a number to are searched, and only down to 0. The verdict never
    changes: this weakening buys a smaller reported configuration, reported beside the trace. The
    search spends at most ``budget`` checker runs (and starts none past ``deadline``, a
    ``time.monotonic`` mark); a search the budget stops reports the original bounds and says so in
    ``note``, as does one a checker error or timeout leaves inconclusive.
    """
    from dataclasses import replace

    original = dict(cfg.constants)
    numeric = {k: int(v) for k, v in sorted(cfg.constants.items()) if re.fullmatch(r"\d+", v or "")}
    if base_run is None or base_run.outcome not in ("invariant", "property", "deadlock"):
        outcome = None if base_run is None else base_run.outcome
        return MinimisedBounds(bounds=dict(original), original=dict(original), status="unchanged",
                               shortened=False, runs=0,
                               note=f"the base run is not a violation (outcome: {outcome}); nothing to minimise")
    if not numeric:
        return MinimisedBounds(bounds=dict(original), original=dict(original), status="unchanged",
                               shortened=False, runs=0,
                               note="no numeric bounds in the cfg to minimise; the original bounds are reported")
    violated = base_run.violated or base_run.outcome

    def probe(values: dict[str, int]):
        """True: the same violation at these values. False: the checker holds cleanly. None: inconclusive."""
        trial = replace(cfg, constants={**cfg.constants, **{k: str(v) for k, v in values.items()}})
        try:
            run = run_variant(mod, mod.text, trial, timeout=timeout, deadlock=True, library=library)
        except Exception:
            return None
        if (run.outcome, run.violated) == (base_run.outcome, base_run.violated):
            return True
        return False if run.outcome == "clean" else None

    current = dict(numeric)
    runs = 0
    for name in sorted(numeric):
        value = current[name]
        while value > 0:
            if runs >= budget or (deadline is not None and time.monotonic() > deadline):
                return MinimisedBounds(bounds=dict(original), original=dict(original),
                                       status="budget-stopped", shortened=False, runs=runs,
                                       note=(f"bound search stopped after {runs} checker run(s) (budget {budget}): "
                                             "the original bounds are reported, not minimised"))
            runs += 1
            verdict = probe({**current, name: value - 1})
            if verdict is None:
                return MinimisedBounds(bounds=dict(original), original=dict(original), status="incomplete",
                                       shortened=False, runs=runs,
                                       note=(f"bound search stopped inconclusive at {name}={value - 1}: the checker "
                                             "neither reproduced the violation nor held cleanly there, so no "
                                             "smaller bound is reported; the original bounds stand, not minimised"))
            if verdict is False:
                break
            value -= 1
        current[name] = value  # lowest reproducing value for this bound, given the others at theirs
    bounds = {**original, **{k: str(v) for k, v in sorted(current.items())}}
    lowered = [f"{k} {int(original[k])} -> {current[k]}" for k in sorted(current) if current[k] != numeric[k]]
    if lowered:
        note = (f"lowered one step at a time, re-running the checker at each step, until lowering a bound "
                f"further loses the {violated} violation: {', '.join(lowered)}; every other numeric bound was "
                "already minimal with the rest at these values")
    else:
        note = (f"every numeric bound is already the lowest at which the {violated} violation occurs: lowering "
                "any one by a step (with the rest at these values) loses it")
    return MinimisedBounds(bounds=bounds, original=dict(original), status="minimal",
                           shortened=bounds != original, runs=runs, note=note)

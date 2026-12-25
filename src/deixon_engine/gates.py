"""The only path from a spec to a verdict.

``check_tla`` and ``check_alloy`` run the static lints first and refuse on any finding,
run the real checker, apply the run lints, and return a Verdict that carries its bounds,
profile and neighbours (GOVERNANCE.md Rule 4). They never return a verdict for a spec a
lint rejected, and a checker that cannot run is an error, never a pass (Rule 5).
"""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Mapping

from .alloy.core import CoreFact, unsat_core
from .alloy.text import AlloyModel, load_model
from .checker import apalache as apalache_checker
from .checker.alloy import command_error_message, command_errors, run_alloy
from .checker.tlc import TLCRun, run_tlc
from .errors import LintRejected, SpecError
from .lints import alloy as alloy_lints
from .lints import tla as tla_lints
from .lints.findings import Finding
from .tla.cfg import TlcConfig, load_cfg
from .tla.text import TlaModule, load_module
from .verdict import Verdict

#: The largest spec/cfg a checker gate will read into memory. The checker subprocess itself is bounded by
#: ``checker/process.run``'s timeout, but the pure-Python readers and lints that run *before* it are not; a
#: spec this size would otherwise grind the caller in the lint phase before any timeout could apply. Legitimate
#: generated specs are a few tens of kilobytes, so these leave two orders of magnitude of headroom.
MAX_SPEC_BYTES = 1024 * 1024
MAX_CFG_BYTES = 256 * 1024


def _refuse_oversized(module: str | Path, cfg: str | Path | None) -> None:
    """Refuse a spec or cfg over its size bound before any reader or checker is asked to parse it.

    The refusal names the file and the numbers, and is a ``SpecError`` so the MCP floor maps it to a typed
    ``{"refused": ...}`` body, never a traceback. ``cfg`` may be None (an Alloy model has one file)."""
    for path, what, bound in ((Path(module), "spec", MAX_SPEC_BYTES),
                              (Path(cfg), "cfg", MAX_CFG_BYTES) if cfg is not None else (None, "", 0)):
        if path is None:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > bound:
            raise SpecError(f"{what} {path.name} is {size} bytes, over the {bound}-byte bound for one check; "
                            "split the spec into smaller modules (or shrink the cfg) before checking it")


def ends_in_saturation(run: TLCRun, mod: TlaModule) -> bool:
    """Could a liveness counterexample be resting in the @saturation stutter?

    A cheap pre-filter only. TLC prints a step of the saturation action — which changes
    no variable — as "Stuttering", so the trace cannot name it; the decisive test is the
    raised-bound re-run in ``saturation_artefact``.
    """
    if run.outcome != "property" or not run.trace:
        return False
    saturating = {n for n, d in mod.definitions.items() if d.tags.saturation}
    tail = run.trace[(run.back_to_state - 1):] if run.back_to_state else run.trace[-2:]
    return bool(saturating) and any(s.action in saturating or s.action == "Stuttering" for s in tail) \
        or (bool(saturating) and run.back_to_state is not None)


def saturation_artefact(run: TLCRun, mod: TlaModule, cfg: TlcConfig, *, timeout: float = 120,
                        library: list | None = None) -> str | None:
    """Label a liveness counterexample a bound artefact only when raising the bounds removes it.

    Ending in the saturation stutter is necessary but not sufficient: a missing fairness
    condition ends there too, and that is a real bug. So every @bound constant is raised by
    one and the property re-checked; only if it then holds is the counterexample an artefact.
    """
    if not ends_in_saturation(run, mod):
        return None
    from .falsify import run_variant
    from .lints.tla import _bound_constants
    raised = dict(cfg.constants)
    for const in _bound_constants(mod):
        if raised.get(const, "").isdigit():
            raised[const] = str(int(raised[const]) + 1)
    if raised == cfg.constants:
        return None
    iso = TlcConfig(specification=cfg.specification, init=cfg.init, next=cfg.next, constants=raised,
                    symmetry=cfg.symmetry, properties=[run.violated] if run.violated else list(cfg.properties))
    again = run_variant(mod, mod.text, iso, timeout=timeout, deadlock=True, library=library)
    if again.outcome == "clean":
        return (f"bound artefact: the counterexample to {run.violated or 'the property'} ends in the saturation step, "
                f"and with the bounds raised by one ({', '.join(f'{k}={v}' for k, v in raised.items() if cfg.constants.get(k) != v)}) "
                "the property holds — the bound stopped the run before the eventuality; not a bug")
    return None


def _apalache_eligible(mod: TlaModule, conf: TlcConfig) -> str | None:
    """None when the Apalache path can run; else the reason it cannot."""
    if not apalache_checker.has_apalache_annotations(mod.text):
        return "no Snowcat type annotations"
    if conf.properties:
        return "temporal properties are out of scope for the apalache path"
    if apalache_checker.init_next_of(mod, conf) is None:
        return "no Init/Next operators found (cfg INIT/NEXT or canonical Spec shape)"
    if not conf.invariants:
        return "no invariants to check"
    return None


def _run_apalache_path(module: Path, mod: TlaModule, conf: TlcConfig, neighbours: Mapping[str, str],
                       profile: str, library: list | None, length: int,
                       timeout: float) -> tuple[Verdict, TLCRun]:
    """One Apalache pass over the cfg's invariants (first violation wins),
    staged in a temp dir (module text + sibling and library neighbours +
    generated CInit; the real tree is only read). May raise
    BackendUnavailable (missing binary/solver) or SpecError (unstageable)."""
    from .errors import BackendUnavailable
    init, next = apalache_checker.init_next_of(mod, conf)
    with tempfile.TemporaryDirectory(prefix="dxe-apalache-") as d:
        dpath = Path(d)
        (dpath / module.name).write_text(mod.text)
        for f in sorted(module.parent.glob("*.tla")):
            if f.name != module.name:
                shutil.copyfile(f, dpath / f.name)
        cinit = apalache_checker.stage_for_apalache(dpath, mod, conf, library, invs=conf.invariants)
        staged = dpath / module.name
        # The inductive check first (the eligibility test above already requires
        # Snowcat annotations): if the conjunction of the cfg's invariants is
        # inductive, the clean verdict below is graded `inductive` and the
        # bounded loop is skipped. Any failure, error or timeout falls through
        # to the bounded path and its label -- never to `violated`.
        try:
            ind = apalache_checker.run_apalache_inductive(staged, mod, init=init, next=next,
                                                          invs=conf.invariants, cinit=cinit,
                                                          timeout=timeout)
        except BackendUnavailable:
            ind = None
        if ind is not None and ind.outcome == "clean":
            run = TLCRun("clean", None, 0, None, None, None, (), None, {}, False,
                         "no error: the invariants are inductive", None)
            return (Verdict(tool="apalache", outcome="clean", subject=mod.name,
                            bounds={k: str(v) for k, v in conf.constants.items()},
                            profile=profile, neighbours=dict(neighbours), violated=None,
                            detail="apalache: inductive check passed (Init and one Next step "
                                   "preserve every invariant)",
                            distinct_states=None, artefacts=(), falsified={},
                            unrefuted=tuple(conf.invariants), grade=apalache_checker.INDUCTIVE),
                    run)
        first_error: str | None = None
        for inv in conf.invariants:
            try:
                arun = apalache_checker.run_apalache(staged, mod, init=init, next=next, inv=inv,
                                                    cinit=cinit, length=length, timeout=timeout)
            except BackendUnavailable:
                raise
            if arun.outcome == "violated":
                run = TLCRun("invariant", inv, arun.exit_code, None, None, len(arun.trace) - 1,
                             arun.trace, None, {}, False, arun.message, arun.raw)
                verdict = Verdict(tool="apalache", outcome="violated", subject=mod.name,
                                  bounds={**{k: str(v) for k, v in conf.constants.items()},
                                          "length": str(length)},
                                  profile=profile, neighbours=dict(neighbours), violated=inv,
                                  detail=arun.message, distinct_states=None,
                                  artefacts=(), falsified={}, unrefuted=())
                return verdict, run
            if arun.outcome == "error" and first_error is None:
                first_error = arun.message
            if arun.outcome == "timeout":
                run = TLCRun("timeout", None, arun.exit_code, None, None, None, (), None, {}, False,
                             "Apalache was stopped by the timeout", arun.raw)
                return (Verdict(tool="apalache", outcome="timeout", subject=mod.name,
                                bounds={**{k: str(v) for k, v in conf.constants.items()},
                                        "length": str(length)},
                                profile=profile, neighbours=dict(neighbours), violated=None,
                                detail="Apalache was stopped by the timeout", distinct_states=None,
                                artefacts=(), falsified={}, unrefuted=()),
                        run)
        if first_error is not None:
            run = TLCRun("error", None, None, None, None, None, (), None, {}, False, first_error, None)
            return (Verdict(tool="apalache", outcome="error", subject=mod.name,
                            bounds={k: str(v) for k, v in conf.constants.items()},
                            profile=profile, neighbours=dict(neighbours), violated=None,
                            detail=first_error, distinct_states=None,
                            artefacts=(), falsified={}, unrefuted=()),
                    run)
        grade = apalache_checker.BOUNDED_HOLD
        run = TLCRun("clean", None, 0, None, None, None, (), None, {}, False,
                     f"no error to depth {length}", None)
        return (Verdict(tool="apalache", outcome="clean", subject=mod.name,
                        bounds={**{k: str(v) for k, v in conf.constants.items()}, "length": str(length)},
                        profile=profile, neighbours=dict(neighbours), violated=None,
                        detail=f"apalache: no error to depth {length} (bounded hold, not exhaustive)",
                        distinct_states=None, artefacts=(), falsified={},
                        unrefuted=tuple(conf.invariants), grade=grade),
                run)


def _try_apalache_escalation(module: Path, mod: TlaModule, conf: TlcConfig,
                             neighbours: Mapping[str, str], profile: str, library: list | None,
                             run: TLCRun, length: int, timeout: float,
                             ) -> tuple[Verdict, TLCRun] | None:
    """Best-effort second backend after a TLC timeout. Returns an adopted
    verdict, or None to keep the timeout (unannotated specs stay silent:
    no annotations, no opt-in). Only violations are adopted; anything else
    keeps the timeout with a note, so a bounded hold can never flow
    downstream dressed as exhaustive."""
    from .errors import BackendUnavailable
    if not apalache_checker.has_apalache_annotations(mod.text):
        return None
    reason = _apalache_eligible(mod, conf)
    if reason is not None:
        verdict = Verdict(tool="tlc", outcome="timeout", subject=mod.name, bounds=dict(conf.constants),
                          profile=profile, neighbours=dict(neighbours), violated=None,
                          detail=f"{run.message} (apalache not attempted: {reason})",
                          distinct_states=run.distinct_states, artefacts=(), falsified={}, unrefuted=())
        return verdict, run
    try:
        averdict, arun = _run_apalache_path(module, mod, conf, neighbours, profile, library, length, timeout)
    except BackendUnavailable as exc:
        verdict = Verdict(tool="tlc", outcome="timeout", subject=mod.name, bounds=dict(conf.constants),
                          profile=profile, neighbours=dict(neighbours), violated=None,
                          detail=f"{run.message} (apalache unavailable: {exc})",
                          distinct_states=run.distinct_states, artefacts=(), falsified={}, unrefuted=())
        return verdict, run
    except SpecError as exc:
        verdict = Verdict(tool="tlc", outcome="timeout", subject=mod.name, bounds=dict(conf.constants),
                          profile=profile, neighbours=dict(neighbours), violated=None,
                          detail=f"{run.message} (apalache could not stage: {exc})",
                          distinct_states=run.distinct_states, artefacts=(), falsified={}, unrefuted=())
        return verdict, run
    if averdict.outcome == "violated":
        return averdict, arun
    note = (f"apalache found no error to depth {length}" if averdict.outcome == "clean"
            else f"apalache: {averdict.detail[:200]}")
    verdict = Verdict(tool="tlc", outcome="timeout", subject=mod.name, bounds=dict(conf.constants),
                      profile=profile, neighbours=dict(neighbours), violated=None,
                      detail=f"{run.message} ({note})", distinct_states=run.distinct_states,
                      artefacts=(f"apalache: {note}",), falsified={}, unrefuted=())
    return verdict, run


def check_tla(module: str | Path, cfg: str | Path, **kw) -> tuple[Verdict, TLCRun]:  # signature: _check_tla
    """``_check_tla``, with the spec's placeholder census (``survey.coverage.placeholder_census``) on the verdict
    of every exit. It reports and refuses nothing: the refusal (``skeleton.tla.require_agent_action``) is placed
    at the surfaces that finalise a clean verdict, never here, because ``tla_check`` and the other callers share
    this function."""
    verdict, run = _check_tla(module, cfg, **kw)
    from dataclasses import replace

    from .survey.coverage import placeholder_census
    try:
        census = placeholder_census(Path(module).read_text()).to_dict()
    except (OSError, UnicodeDecodeError):
        census = None
    return replace(verdict, placeholders=census), run


def _check_tla(module: str | Path, cfg: str | Path, *, profile: str, neighbours: Mapping[str, str],
               requirement_ids: set[str] | None = None, code_symbols: set[str] | None = None,
               sentences: dict[str, str] | None = None, timeout: float = 300,
               falsify: bool = True, library: list | None = None,
               code_root: str | Path | None = None, code_index=None,
               backend: str = "auto", apalache_length: int = 10,
               apalache_timeout: float | None = None) -> tuple[Verdict, TLCRun]:
    if backend not in ("auto", "tlc", "apalache"):
        raise ValueError(f"backend must be 'auto', 'tlc' or 'apalache', got {backend!r}")
    _refuse_oversized(module, cfg)
    mod: TlaModule = load_module(module)
    conf: TlcConfig = load_cfg(cfg)
    findings = tla_lints.lint_static(mod, conf, requirement_ids=requirement_ids,
                                     code_symbols=code_symbols, sentences=sentences, library=library,
                                     code_root=code_root, code_index=code_index)
    if findings:
        raise LintRejected(findings)
    if backend == "apalache":
        reason = _apalache_eligible(mod, conf)
        if reason is not None:
            raise SpecError(f"apalache backend refused {mod.name}: {reason}")
        budget = apalache_timeout if apalache_timeout is not None else min(timeout, 120)
        return _run_apalache_path(Path(module), mod, conf, neighbours, profile, library,
                                  apalache_length, budget)
    run = run_tlc(module, cfg, timeout=timeout, library=library)
    if run.outcome == "error":
        raise SpecError(f"TLC could not check {mod.name}: {run.message}")
    run_findings = tla_lints.lint_run(run, mod, conf)
    if run_findings:
        raise LintRejected(run_findings)
    artefact = saturation_artefact(run, mod, conf, timeout=timeout, library=library)
    outcome = {"clean": "clean", "invariant": "violated", "property": "violated",
               "deadlock": "deadlock", "timeout": "timeout"}[run.outcome]
    if backend == "auto" and outcome == "timeout":
        budget = apalache_timeout if apalache_timeout is not None else min(timeout, 120)
        adopted = _try_apalache_escalation(Path(module), mod, conf, neighbours, profile, library,
                                           run, apalache_length, budget)
        if adopted is not None:
            return adopted
    falsified, unrefuted = {}, ()
    if falsify and outcome == "clean":
        from .falsify import falsify_tla
        results = falsify_tla(mod, conf, timeout=min(timeout, 30), library=library)
        falsified = {r.obligation: r.by for r in results if r.refuted}
        unrefuted = tuple(r.obligation for r in results if not r.refuted)
    verdict = Verdict(tool="tlc", outcome=outcome, subject=mod.name, bounds=dict(conf.constants),
                      profile=profile, neighbours=dict(neighbours), violated=run.violated,
                      detail=run.message, distinct_states=run.distinct_states,
                      artefacts=(artefact,) if artefact else (), falsified=falsified, unrefuted=unrefuted)
    return verdict, run


class OverconstrainedModel(LintRejected):
    """A witness run is unsatisfiable; ``core`` names the facts that cannot hold together."""

    def __init__(self, findings: list[Finding], core: dict[str, list[CoreFact]]):
        self.core = core
        super().__init__(findings)


def _scope(command: str) -> str:
    m = re.search(r"\bfor\b.*$", command)
    return m.group(0) if m else "default scope (3)"


def check_alloy(model: str | Path, *, profile: str, neighbours: Mapping[str, str], mode: str = "requirements",
                requirement_ids: set[str] | None = None, code_symbols: set[str] | None = None,
                timeout: float = 300, falsify: bool = True) -> tuple[Verdict, list]:
    _refuse_oversized(model, None)
    m: AlloyModel = load_model(model)
    findings = alloy_lints.lint_static(m, mode=mode, requirement_ids=requirement_ids, code_symbols=code_symbols)
    if findings:
        raise LintRejected(findings)
    run = run_alloy(model, timeout=timeout)
    if run.timed_out:
        raise SpecError(f"Alloy timed out on {m.path}")
    errors = command_errors(run)              # no verdict is not a pass
    if errors:
        raise SpecError(command_error_message(errors, m.path.name if m.path else "the model"))
    bad_witness = [c for c in run.commands if not c.check and c.sat is False]
    if bad_witness:
        core = {c.label: unsat_core(m, c.label, timeout=timeout) for c in bad_witness}
        msgs = []
        for label, facts in core.items():
            names = ", ".join(f"{f.name} (line {f.line}{'; @req ' + ' '.join(f.req) if f.req else ''})" for f in facts)
            msgs.append(Finding("ALS-WITNESS-UNSAT", f"run {label} has no instance; these facts cannot hold "
                                f"together: {names or 'the declarations alone'}"))
        raise OverconstrainedModel(msgs, core)
    # A @seeded-for check is evidence, not an obligation: its intended counterexample must not
    # read as a violation, and it covers the facts-removed control only once it is measured to
    # find that counterexample and only when it is the assert's own formula by construction
    # (lints/alloy.py, alloy/seeded.py) -- an unrelated seed covers nothing.
    seeded, unmeasured = alloy_lints.seeded_evidence(m, run=run, timeout=timeout)
    if unmeasured:
        raise LintRejected(unmeasured)
    decl_only = alloy_lints.lint_asserts_can_fail(m, timeout=timeout, evidence=seeded)
    if decl_only:
        raise LintRejected(decl_only)
    violated = [c.label for c in run.commands if c.counterexample and c.label not in seeded]
    bounds = {c.label: _scope(c.command) for c in run.commands}
    falsified, unrefuted = {}, ()
    if falsify:
        from .falsify import falsify_alloy
        results = [r for r in falsify_alloy(m, timeout=min(timeout, 120))
                   if r.obligation not in violated and r.obligation not in seeded]
        falsified = {r.obligation: r.by for r in results if r.refuted}
        unrefuted = tuple(r.obligation for r in results if not r.refuted)
    verdict = Verdict(tool="alloy", outcome="violated" if violated else "clean", subject=m.path.stem if m.path else "",
                      bounds=bounds, profile=profile, neighbours=dict(neighbours),
                      violated=", ".join(violated) or None,
                      detail=f"{len(run.commands)} command(s) run", falsified=falsified, unrefuted=unrefuted)
    return verdict, list(run.commands)

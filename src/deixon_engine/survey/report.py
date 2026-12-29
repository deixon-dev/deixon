"""The first-look report and the periodic budgeted sweep.

``first_look`` runs the three layers cheapest first and reports in a fixed order:

1. **bugs** — only findings the bug gate accepted (each cites a reproduction or a confirmed
   static confirmation), deterministic and structural defects among them, labelled;
2. **model-level findings** — those recorded with ``report_finding`` as model-level (wherever
   their spec lives: the finding log is read, not the bundle's spec directory), each labelled by
   the evidence it reached (a reproduction on the code is never labelled "not reproduced"), and
   counterexamples from layer 3 that nothing recorded explains, labelled as not reproduced on
   the real code. A counterexample to a property a bug or deterministic or structural defect already reports
   is never listed here again as "possibly an abstraction artefact"; one that matches a recorded
   model-level finding is attached to it (``rechecked``); one that a reproduction reproduced but
   no finding records says so. A TLC deadlock is a counterexample like a violation: its obligation is
   ``deadlock``, which a finding's property matches when it names a deadlock ("deadlock", "deadlock
   freedom", "no deadlock", ...; ``obligation``), on the spec's subject or through the reproduction or
   confirmation the finding cites. A violation or deadlock under a cfg marked ``\\* @control <reason>`` is a
   control's expected one, never unexplained. Every check of a control is listed under
   ``depth.controls``: a cfg marked ``@control``, and a control spec (``<Spec>Control.tla`` beside
   ``<Spec>.tla``, or a spec whose cfgs are all control cfgs; ``is_control_spec``);
3. **structural weaknesses** — the census (layer 1) and the data-model check (layer 2);
4. **coverage map** — every module once, in three states, unexamined areas by risk; each file the index could
   not parse (even through its Python 2 rewrite) in a row of its own, ``not indexed (unparsed)``.
   ``4_coverage_summary`` counts the files, the unparsed ones (with their parse errors) and those parsed only
   through the Python 2 rewrite (``coverage.parse_summary``); ``depth.parse`` repeats it, since an unparsed
   file is code no depth check can reach (its functions are in no spec's ``@code`` index).

Layer 3 spends at most the policy's budget: the top ``depth_slices`` modules of the risk
ranking that have a module spec with a cfg beside it are checked, until
``checker_seconds`` is spent; the rest are listed as not reached within budget, and a check
whose last recorded cost exceeds what remains is not started. One check (a TLC run with its
falsification) cannot be interrupted, so the report states any overrun. Every cfg of a spec is
checked: ``<Spec>.cfg``, ``<Spec>_<suffix>.cfg``, a cfg whose ``\\* @spec <Spec>`` marker names it
(``tla.cfg.cfg_owner``: the longest exact module name, never a bare prefix), and any other cfg
beside it whose operator names only that spec defines (finding, confirmation and reproduction
records name no cfg, so this is how a freely named one is found); a cfg none of these pair is
listed under ``depth.unpaired_cfgs``. A skeleton placeholder (``Init == FALSE``, or a spec from a
skeleton in which no action is the agent's: ``coverage.is_unwritten``) is not a spec yet and is skipped.

**Re-checks are cached.** A spec and cfg are re-checked only when their content, the other specs
and cfgs beside them, the published interfaces they read, the source of the code their ``@code``
tags cite, or the profile changed since the last recorded check
(``.deixon/first_look_checks.json``, keyed by a content hash); otherwise the recorded verdict
is reused, marked ``cached``, and costs no budget. A top-ranked module with no spec is listed
as a depth slice owed — writing that spec is the agent's work (``deixon_engine/skills/model-slice.md``). When the
budget is already spent (``choose_slices`` recorded ``depth_slices`` slots or more, or the checker
seconds are used up) it is marked ``beyond_budget`` and owed to the next sweep, not a gap in this look.

``profile`` picks the deployment profile the depth checks run under, as the other tools take it
(``library`` with no stored model is the unconfirmed library model); ``service`` defaults to the root
directory's name.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from dataclasses import asdict
from pathlib import Path

from .. import progress
from ..compose.check import check_module_spec
from ..deploy.infer import propose
from ..deploy.store import DeploymentStore
from ..errors import Refusal
from ..index.python import CodeIndex, build_index
from ..repro import DETERMINISTIC, DETERMINISTIC_STATUS, GIL_UNREACHABLE, STRUCTURAL_LABEL, STRUCTURAL_STATUS, FindingLog
from .census import census, load_shared
from ..lints.claim_quality import MAX_TREND_SESSIONS, session_aggregate, spec_indicators, trend_inputs, trend_line
from ..lints.tla import run_warnings
from ..tla.cfg import cfg_owner, load_cfg
from ..tla.text import load_module
from .coverage import coverage_map, is_skeleton_placeholder, module_specs, parse_summary
from .policy import Policy, load_policy
from ..layout import state_path


CHECKER_SECONDS_COVERS = (
    "wall time of the checks run inside this first_look call only: the layer-2 data-model check "
    "(Alloy, with its can-fail lint) and the layer-3 depth checks (TLC, with falsification). The "
    "layer-3 part is what the policy's checker_seconds budgets. Checks run through other tools "
    "(tla_check, module_check, composition_check, refinement_check, reproduce_counterexample, ...) "
    "are not counted here.")


def _models(root: Path, service: str, index: CodeIndex):
    store = DeploymentStore(root)
    if not store.profiles(service):
        for m in propose(root, service, index=index).values():
            store.save_proposal(m)
    return [store.load(service, p) for p in store.profiles(service)]


def _depth_profile(models):
    """Layer 3 checks under the production-like profile when there is one."""
    by = {m.profile: m for m in models}
    return by.get("prod") or by.get("production") or (models[0] if models else None)


def _cfg_names(cfg: Path) -> set[str]:
    """The names a cfg beside a spec declares: none when it is not a TLC cfg this reader accepts.

    A cfg nothing can read, or one that is another tool's own file sitting in the folder, declares no
    obligation of this tree's. A cfg the caller names is still refused where it is named
    (``load_cfg`` says which file and line)."""
    try:
        c = load_cfg(cfg)
    except (OSError, UnicodeDecodeError, Refusal):
        return set()
    return {n for n in [c.specification, c.init, c.next] + c.invariants + c.properties if n}


def pair_cfgs(specs: list[Path]) -> tuple[dict[Path, list[Path]], list[Path]]:
    """``spec_cfgs``, and the cfgs beside the specs that no module owns (not run).

    A cfg beside a spec that is not a TLC cfg -- another tool's ``setup.cfg`` in the same folder, or
    one the reader refuses -- is not paired and not reported as unpaired: it declares nothing about
    this tree's modules, so the walk passes over it, as it passes over one it cannot read."""
    out: dict[Path, list[Path]] = {s: [] for s in specs}
    unpaired: list[Path] = []
    dirs = sorted({s.parent for s in specs})
    defined: dict[Path, set[str]] = {}
    for d in dirs:
        here = [s for s in specs if s.parent == d]
        modules = {m.stem: m for m in sorted(d.glob("*.tla"))}
        for cfg in sorted(d.glob("*.cfg")):
            try:
                conf = load_cfg(cfg)
            except (OSError, UnicodeDecodeError, Refusal):
                continue
            owner = cfg_owner(cfg.name, modules, conf.spec)
            if owner is not None or conf.spec:
                if owner is not None and modules[owner] in out:
                    out[modules[owner]].append(cfg)
                elif owner is None:
                    unpaired.append(cfg)           # its @spec names a module that is not there
                continue
            names = {n for n in [conf.specification, conf.init, conf.next] + conf.invariants + conf.properties if n}
            if not names:
                unpaired.append(cfg)
                continue
            for s in here:
                if s not in defined:
                    try:
                        defined[s] = set(load_module(s).definitions)
                    except (OSError, UnicodeDecodeError):
                        defined[s] = set()
            owners = [s for s in here if names <= defined[s]]
            if len(owners) == 1:
                out[owners[0]].append(cfg)
            else:
                unpaired.append(cfg)
    return out, unpaired


def spec_cfgs(specs: list[Path]) -> dict[Path, list[Path]]:
    """Each spec's cfgs, from the directories its specs live in. A cfg belongs to the module (spec
    or skipped skeleton) its ``\\* @spec <Module>`` marker names, else to the module with the longest
    name ``M`` such that it is ``M.cfg`` or ``M_<suffix>.cfg`` (``tla.cfg.cfg_owner``; never a bare
    prefix: ``TsCloseControl.cfg`` is TsCloseControl's, not TsClose's). Any other cfg (a control or
    probe cfg named freely) belongs to the one spec that defines every operator it names
    (SPECIFICATION, INIT, NEXT, invariants, properties), when exactly one does; otherwise it is not
    run."""
    return pair_cfgs(specs)[0]


DEADLOCK = "deadlock"


def obligation(name: str | None, outcome: str | None = None) -> str | None:
    """The obligation a finding, reproduction, confirmation or check names, as the report matches them: a
    TLC deadlock (outcome ``deadlock``, which names no property) and any property name that says deadlock
    ("deadlock", "deadlock freedom", "no deadlock", "DeadlockFree", ...) are all ``deadlock``."""
    if outcome == DEADLOCK or (name and DEADLOCK in name.lower()):
        return DEADLOCK
    return name


def _record_obligation(r: dict) -> str | None:
    """A reproduction's or confirmation's obligation (a confirmation of a deadlock records no ``violated``)."""
    return obligation(r.get("violated"), r.get("outcome"))


def _explained(log: FindingLog) -> tuple[dict, list[dict], dict]:
    """What the finding log already says about counterexamples:

    - the (subject, property) keys a bug or deterministic or structural defect reports (with the
      subject and violated property of the reproduction or confirmation it cites), each mapped to
      the finding's status;
    - the recorded model-level findings no bug supersedes (a bug citing the same confirmation or
      reproduction);
    - the (subject, property) keys of reproductions that reproduced (or failed deterministically)
      but that no finding cites, mapped to the reproduction id."""
    findings = log.findings()
    reps = {r["id"]: r for r in log._read("reproductions.jsonl")}
    confs = {c["id"]: c for c in log._read("confirmations.jsonl")}
    bugs = [f for f in findings if f["status"] in ("bug", DETERMINISTIC_STATUS, STRUCTURAL_STATUS)]
    keys: dict = {}
    cited = set()
    for f in bugs:
        keys.setdefault((f["subject"], obligation(f["property"])), f["status"])
        for rid, table in ((f.get("reproduction"), reps), (f.get("confirmation"), confs)):
            if rid:
                cited.add(rid)
                if rid in table:
                    keys.setdefault((table[rid]["subject"], _record_obligation(table[rid])), f["status"])
    model_level = [f for f in findings if f["status"] == "model-level finding"
                   and not ({f.get("reproduction"), f.get("confirmation")} - {None}) & cited]
    any_cited = cited | {f.get("reproduction") for f in findings if f.get("reproduction")}
    unreported = {(r["subject"], _record_obligation(r)): rid for rid, r in reps.items()
                  if (r.get("reproduced") or r.get("deterministic")) and rid not in any_cited}
    return keys, model_level, unreported


def _recorded_entry(f: dict) -> dict:
    ev = f.get("evidence") or "model-level"
    if ev == "statically confirmed":
        how = "statically confirmed, not reproduced on the real code"
    elif ev in ("model-level",):
        how = "not reproduced on the real code; possibly an abstraction artefact"
    else:
        how = f"{ev}, recorded as a model-level finding (not reported as a bug)"
    return {**f, "source": "report_finding", "label": f"model-level finding: {how}", "rechecked": []}


def _record_keys(f: dict, log: FindingLog) -> set:
    keys = {(f["subject"], obligation(f["property"]))}
    conf = log.confirmation(f["confirmation"]) if f.get("confirmation") else None
    rep = log.reproduction(f["reproduction"]) if f.get("reproduction") else None
    for r in (conf, rep):
        if r:
            keys.add((r["subject"], _record_obligation(r)))
    return keys


# -- the check cache -----------------------------------------------------------------------

CACHE_VERSION = "1"
_NOT_CACHED_REFUSALS = ("BackendUnavailable",)


def _cache_path(root: Path) -> Path:
    return state_path(root, "first_look_checks.json")


def _load_cache(root: Path) -> dict:
    p = _cache_path(root)
    try:
        data = json.loads(p.read_text()) if p.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) and data.get("version") == CACHE_VERSION else {}


def _save_cache(root: Path, cache: dict) -> None:
    p = _cache_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({**cache, "version": CACHE_VERSION}, indent=1, sort_keys=True))


def check_key(index: CodeIndex, bundle: tuple[str, ...], spec: Path, cfg: Path, profile_label: str) -> str:
    """The content hash a recorded check is reused under: the spec, the cfg, every other spec and cfg
    beside them (the lints and INSTANCEs read them), the published interfaces the bundle reads, the
    source digest of every symbol the spec's ``@code`` tags cite, and the profile."""
    from ..compose.interfaces import library
    from .coverage import spec_code_refs
    h = hashlib.sha256()

    def add(label: str, data: bytes) -> None:
        h.update(label.encode() + b"\0" + hashlib.sha256(data).digest())

    add("version", CACHE_VERSION.encode())
    add("profile", profile_label.encode())
    add("spec", spec.read_bytes())
    add("cfg", cfg.read_bytes())
    for f in sorted(list(spec.parent.glob("*.tla")) + list(spec.parent.glob("*.cfg"))):
        if f not in (spec, cfg):
            add("beside:" + f.name, f.read_bytes())
    try:
        dirs = library(index, bundle)
    except Exception:              # noqa: BLE001 — a library that cannot be listed just keys nothing
        dirs = []
    for d in dirs:
        for f in sorted(Path(d).glob("*.tla")):
            add("lib:" + f.as_posix(), f.read_bytes())
    for ref in sorted(set(spec_code_refs(spec))):
        sym = index.resolve(ref)
        add("code:" + ref, (sym.digest if sym is not None else "unresolved").encode())
    return h.hexdigest()[:32]


def _profile_label(profile) -> str:
    return profile.label() if profile is not None else "none"


def _named_profile(root: Path, service: str, models, profile: str):
    """The deployment model a ``profile`` argument names: a stored model of that profile, else for a library
    profile (``library``, or its alias ``none``) the unstored, unconfirmed library model, as the other tools
    bind it (``mcp.server._model``). Refused when it names neither."""
    from ..deploy.model import LIBRARY_PROFILES, DeploymentModel, canonical_profile
    by = {m.profile: m for m in models}
    hit = by.get(profile) or by.get(canonical_profile(profile))
    if hit is not None:
        return hit
    if profile in LIBRARY_PROFILES:
        return DeploymentModel.library(service, root)      # of the tree's language
    raise Refusal(f"no deployment model {service}/{profile}: stored profiles are "
                  f"{', '.join(sorted(by)) or 'none'}; pass one of them, 'library', or no profile")


def _slots_chosen(root: Path) -> int | None:
    """How many depth slots the latest ``choose_slices`` record spends (``.deixon/slices/choices.jsonl``),
    or None when nothing was chosen."""
    p = state_path(root, "slices", "choices.jsonl")
    try:
        lines = [ln for ln in p.read_text().splitlines() if ln.strip()] if p.exists() else []
        rec = json.loads(lines[-1]) if lines else None
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(rec, dict):
        return None
    slots = (rec.get("budget") or {}).get("slots") if isinstance(rec.get("budget"), dict) else None
    if isinstance(slots, int):
        return slots
    return len(rec.get("chosen") or []) + int(rec.get("own_slices") or 0) - len(rec.get("companions") or [])


def is_control_spec(spec: Path, cfgs: list[Path]) -> str | None:
    """Why ``spec`` is a control spec (deixon_engine/skills/model-slice.md, section 4), or None: it is ``<Spec>Control.tla``
    beside ``<Spec>.tla`` (a copy with the defect removed), or every cfg it has is marked ``@control <reason>``."""
    stem = spec.stem
    if stem.endswith("Control") and len(stem) > len("Control") and \
            (spec.parent / f"{stem[:-len('Control')]}.tla").exists():
        return f"control spec of {stem[:-len('Control')]}.tla"
    reasons = []
    for c in cfgs:
        try:
            reasons.append(load_cfg(c).control)
        except (OSError, UnicodeDecodeError):
            reasons.append(None)
    if reasons and all(reasons):
        return "every cfg of this spec is a control cfg"
    return None


def real_verdict(entry: dict) -> tuple[bool, str]:
    """Whether a check's result is a real verdict (a violation or deadlock, or clean with at least one
    property shown able to fail), and when not, why, for the owed line."""
    name = str(entry.get("cfg", "")).rsplit("/", 1)[-1]
    if entry.get("refused"):
        return False, f"{name}: refused ({str(entry['refused']).splitlines()[0][:160]})"
    outcome = entry.get("outcome")
    if outcome in ("violated", DEADLOCK):
        return True, ""
    if outcome == "clean":
        if entry.get("shown_able_to_fail"):
            return True, ""
        return False, f"{name}: clean, but no property was shown able to fail"
    return False, f"{name}: {outcome or 'no verdict'}"


def real_check_beside(spec: Path, cfgs: dict) -> bool:
    """Whether a cfg that is not a control checks ``spec`` or the spec it is the control of
    (``<Spec>.tla`` beside ``<Spec>Control.tla``), so a control cfg's failure is an expected one."""
    def real(cs) -> bool:
        for c in cs or ():
            try:
                if load_cfg(c).control is None:
                    return True
            except (OSError, UnicodeDecodeError):
                continue
        return False
    if real(cfgs.get(spec)):
        return True
    stem = spec.stem
    if stem.endswith("Control") and len(stem) > len("Control"):
        base = spec.parent / f"{stem[:-len('Control')]}.tla"
        return real(cfgs.get(base))
    return False


@progress.tracked("first_look_report", progress.first_look_stages)
def first_look(root: str | Path, service: str | None = None, *, profile: str | None = None,
               policy: Policy | None = None, timeout: float = 300) -> dict:
    """The first look (module docstring). ``service`` defaults to the root directory's name. ``profile`` names
    the deployment profile layer 3 checks under, as the other tools take it (``library`` for a library with
    no stored model); without it, the production-like profile when there is one."""
    root = Path(root).resolve()
    service = service or root.name
    policy = policy or load_policy(root)
    from ..index.go import is_go_tree
    from ..index.java import is_java_tree
    from ..index.node import is_node_tree
    java = is_java_tree(root)
    go = not java and is_go_tree(root)
    node = not java and not go and is_node_tree(root)
    if java or go or node:
        # a Java/Go tree's index and census come from the extractor (as census_report and
        # propose_slices read it), so the depth stage finds its specs and the coverage map counts its files;
        # the data model reads the schema, as before, through the Python index
        from ..facts.raw import go_census, java_census, node_census
        if java:
            from ..index.java import extract, java_inputs
            index = java_inputs(root).index
            models = _models(root, service, index)
            c = java_census(extract(root), root)
        elif go:
            from ..index.go import extract, go_inputs
            index = go_inputs(root).index
            models = _models(root, service, index)
            c = go_census(extract(root), root)
        else:
            from ..index.node import extract, node_inputs
            index = node_inputs(root).index
            models = _models(root, service, index)
            c = node_census(extract(root), root)
    else:
        index = build_index(root)
        models = _models(root, service, index)
        c = census(index, models, load_shared(root))
    progress.complete_stage("inputs")

    data_model_spent = time.monotonic()
    try:
        from ..datamodel.model import check_data_model
        dm = check_data_model(build_index(root) if java else index)
        data_model = {"model": dm.model_path, "tables": dm.tables, "facts": dm.facts,
                      "unresolved_sources": dm.unresolved_sources, "findings": [asdict(f) for f in dm.findings],
                      "warnings": dm.warnings, "unmodelled": dm.unmodelled}
    except Refusal as exc:
        data_model = {"not_run": str(exc)}
    data_model_spent = time.monotonic() - data_model_spent
    progress.complete_stage("data-model")

    profile = _named_profile(root, service, models, profile) if profile else _depth_profile(models)
    if profile is None:
        from ..elicitations import has_open_library_questions
        if has_open_library_questions(root, service):
            # library questions asked and unanswered: checked as a library, labelled unconfirmed
            from ..deploy.model import DeploymentModel
            profile = DeploymentModel.library(service, root)
    profile_label = _profile_label(profile)
    log = FindingLog(root)
    explained, recorded, unreported = _explained(log)
    recorded = [(_recorded_entry(f), _record_keys(f, log)) for f in recorded]
    cache = _load_cache(root)
    checks = cache.setdefault("checks", {})
    last_cost = cache.setdefault("last_seconds", {})
    spent, checked, model_level, owed, not_reached, controls, unpaired = 0.0, [], [], [], [], [], []
    seen_pairs: dict[str, dict] = {}   # spec/cfg pair -> its checked entry (a shared spec folds bundles in)
    rechecked, reused = 0, 0
    quality_inputs: list[str | None] = []   # the check key of each pair the claim trend reads
    slices: list[tuple[str, ...]] = []
    ranked = [r["module"] for r in c.risk if r["structural_score"] > 0]
    slots = _slots_chosen(root)
    for _i, name in enumerate(ranked):
        progress.fraction("depth", _i, len(ranked))
        bundle = index.bundle_of(name)
        if bundle in slices or any(name == o["module"] for o in owed):
            continue
        cfgs, lone = pair_cfgs([p for p in module_specs(index, bundle)
                                if p.suffix == ".tla" and not is_skeleton_placeholder(p)])
        specs = [p for p, cs in cfgs.items() if cs]
        if len(slices) >= policy.depth_slices:
            not_reached.append(name)
            continue
        if specs:
            slices.append(bundle)
            unpaired += [{"cfg": p.relative_to(root).as_posix(),
                          "reason": "no module owns it: name it <Spec>.cfg or <Spec>_<suffix>.cfg, or add "
                                    "'\\* @spec <Spec>' to it"} for p in lone]
        if not specs:
            spent_why = []
            if slots is not None and slots >= policy.depth_slices:
                spent_why.append(f"choose_slices spent {slots} of depth_slices = {policy.depth_slices} slot(s)")
            if spent >= policy.checker_seconds:
                spent_why.append(f"{spent:.1f} s of checker_seconds = {policy.checker_seconds} spent")
            if spent_why:
                owed.append({"module": name, "beyond_budget": True,
                             "reason": "no module spec yet: owed to the next sweep (budget spent: "
                                       + "; ".join(spent_why) + "), not a gap in this first look"})
            else:
                owed.append({"module": name, "beyond_budget": False,
                             "reason": "no module spec yet: a depth slice is owed within this first look's budget "
                                       "(deixon_engine/skills/model-slice.md)"})
            continue
        control_specs = {s: why for s in specs if (why := is_control_spec(s, cfgs[s]))}
        verdicts: list[tuple[bool, str]] = []      # (a real verdict?, why not) per pair checked
        for spec, cfg in ((s, c) for s in specs for c in cfgs[s]):
            where = {"bundle": list(bundle), "spec": spec.relative_to(root).as_posix(),
                     "cfg": cfg.relative_to(root).as_posix()}
            pair = f"{where['spec']} | {where['cfg']}"
            if pair in seen_pairs:
                # one state folder serves every module beside it, so a shared spec is visited under each
                # bundle it touches (otherwise a spec is listed once per bundle, and a recorded finding's
                # rechecks multiply too): fold the bundle into the one entry, in place
                # (the entry, the finding rechecks and the section-2 rows share its bundle list)
                prev = seen_pairs[pair]
                for b in where["bundle"]:
                    if b not in prev["bundle"]:
                        prev["bundle"].append(b)
                verdicts.append(real_verdict(prev))
                continue
            try:
                key = check_key(index, bundle, spec, cfg, profile_label)
            except OSError:
                key = None
            hit = checks.get(key) if key else None
            if hit is not None and (hit.get("result") or {}).get("outcome") == "clean" and \
                    "shown_able_to_fail" not in hit["result"]:
                hit = None          # a clean verdict recorded before falsification counts were kept: re-check
            remaining = policy.checker_seconds - spent
            if hit is None:
                if remaining <= 0:
                    not_reached.append(f"{name} ({spec.name}, {cfg.name}): checker budget spent")
                    continue
                if last_cost.get(pair, 0) > remaining:
                    not_reached.append(f"{name} ({spec.name}, {cfg.name}): its last check took "
                                       f"{last_cost[pair]:.1f} s and {remaining:.1f} s of the budget remain")
                    continue
                start = time.monotonic()
                try:
                    v, run, notes = check_module_spec(index, bundle, spec, cfg, profile,
                                                      timeout=min(timeout, max(1, remaining)))
                    result = {"outcome": v.outcome, "strength": v.strength(), "violated": v.violated,
                              "notes": notes, "subject": v.subject,
                              "shown_able_to_fail": sorted(v.falsified),
                              "unrefuted": sorted(v.unrefuted)}
                    warnings = run_warnings(run, load_module(spec), load_cfg(cfg))
                    if warnings:
                        result["warnings"] = [str(w) for w in warnings]
                    keep = v.outcome != "timeout"
                except Refusal as exc:
                    result = {"refused": str(exc)}
                    keep = type(exc).__name__ not in _NOT_CACHED_REFUSALS
                took = time.monotonic() - start
                spent += took
                rechecked += 1
                last_cost[pair] = round(took, 1)
                if key and keep:
                    for old in [k for k, r in checks.items() if r.get("pair") == pair]:
                        del checks[old]      # one recorded check per spec/cfg pair: the latest
                    checks[key] = {"result": result, "seconds": round(took, 1), "at": time.time(), "pair": pair}
                entry = {**where, **{k: v for k, v in result.items() if k != "subject"}, "seconds": round(took, 1)}
            else:
                result = hit["result"]
                reused += 1
                entry = {**where, **{k: v for k, v in result.items() if k != "subject"}, "cached": True,
                         "checked_at": dt.datetime.fromtimestamp(hit["at"]).isoformat(timespec="seconds")}
            unrefuted = result.get("unrefuted")
            entry["claim_quality"] = {**spec_indicators(spec, cfg),
                                      "unrefuted": len(unrefuted) if isinstance(unrefuted, list) else None}
            quality_inputs.append(key)
            try:
                control = load_cfg(cfg).control
            except (OSError, UnicodeDecodeError):
                control = None
            # a control marker explains a failure only when a real check sits beside it
            lone_ctl = control is not None and not real_check_beside(spec, cfgs)
            if control is not None:
                entry["control"] = control or "(no reason given)"
                if lone_ctl:
                    entry["lone_control"] = True
            if spec in control_specs:
                entry["control_spec"] = control_specs[spec]
            outcome = result.get("outcome")
            if control or spec in control_specs:
                controls.append({**where, "outcome": outcome, "violated": result.get("violated"),
                                 **({"lone_control": True} if lone_ctl else {}),
                                 "control": control or control_specs[spec],
                                 **({"control_spec": control_specs[spec]} if spec in control_specs else {})})
            if outcome in ("violated", DEADLOCK):
                k = (result.get("subject"), obligation(result.get("violated"), outcome))
                matches = [e for e, keys in recorded if k in keys]
                if control and not lone_ctl:
                    entry["explained_by"] = (f"a control cfg (@control {control}): an expected "
                                             f"{'deadlock' if outcome == DEADLOCK else 'violation'}")
                elif k in explained:
                    entry["explained_by"] = f"a recorded {explained[k]} (section 1)"
                elif matches:
                    for e in matches:
                        e["rechecked"].append(where)
                    entry["explained_by"] = "a recorded model-level finding (section 2)"
                elif k in unreported:
                    entry["explained_by"] = (f"reproduction {unreported[k]} reproduced it on the code; no finding "
                                             "records it yet (report_finding)")
                    model_level.append({**entry, "source": "depth check",
                                        "label": "model-level finding: reproduced on the code (reproduction "
                                                 f"{unreported[k]}), not yet reported"})
                elif lone_ctl:
                    model_level.append({**entry, "source": "depth check",
                                        "label": f"model-level finding: marked as a control ({control}), but no "
                                                 "real check sits beside it, so it is not an expected failure; "
                                                 "not reproduced on the real code"})
                else:
                    model_level.append({**entry, "source": "depth check",
                                        "label": "model-level finding: not reproduced on the real code; "
                                                 "possibly an abstraction artefact"})
            checked.append(entry)
            seen_pairs[pair] = entry
            verdicts.append(real_verdict(entry))
        if verdicts and not any(ok for ok, _ in verdicts):
            # a spec exists, but none of its checks gave a real verdict: the slice is still owed
            owed.append({"module": name, "beyond_budget": False,
                         "reason": "a spec exists, but no check of it gave a real verdict (a property shown able "
                                   "to fail, or a violation): " + "; ".join(why for _, why in verdicts)})
    record_examined(root, sorted({m for e in checked for m in e["bundle"]}))
    pairs = [e["claim_quality"] for e in checked if isinstance(e.get("claim_quality"), dict)]
    aggregate = session_aggregate(pairs)
    history = [s for s in cache.get("claim_quality_sessions", []) if isinstance(s, dict)]
    inputs = trend_inputs(quality_inputs)
    rerun = bool(pairs) and inputs is not None and bool(history) and history[-1].get("inputs") == inputs
    if pairs:
        # a session is a change of inputs: a rerun over the same check keys refreshes the last
        # session's figures instead of counting as another one
        record = {"at": time.time(), "inputs": inputs, **aggregate}
        history = [*(history[:-1] if rerun else history), record][-MAX_TREND_SESSIONS:]
        cache["claim_quality_sessions"] = history
    if rechecked or pairs:
        _save_cache(root, cache)
    overrun = max(0.0, spent - policy.checker_seconds)
    parsed = parse_summary(index)
    progress.complete_stage("assembly")

    proposals = log.proposals()                # protected findings the agent proposed to withdraw
    out = {
        "service": service,
        "scope": c.boundary.denominator,
        "claim_quality_trend": {"sessions": len(history), "line": trend_line(history),
                                "this_session": aggregate, "rerun": rerun},
        "budget": {"policy": asdict(policy),
                   "checker_seconds_spent": round(data_model_spent + spent, 1),
                   "checker_seconds_by_layer": {"2_data_model": round(data_model_spent, 1), "3_depth": round(spent, 1)},
                   "depth_budget_seconds": policy.checker_seconds,
                   "depth_within_budget": overrun == 0,
                   **({"depth_overrun_seconds": round(overrun, 1),
                       "overrun_note": "the last check started within the budget and ran past it: one TLC run "
                                       "with its falsification cannot be interrupted"} if overrun else {}),
                   "rechecked": rechecked, "reused_from_cache": reused,
                   "cache_note": (f"{reused} spec/cfg pair(s) unchanged since their last recorded check (content, "
                                  "specs and cfgs beside them, interfaces, cited code and profile) were not re-run; "
                                  "their recorded verdicts are marked 'cached' and cost no budget"
                                  if reused else "every pair was checked in this call"),
                   "checker_seconds_covers": CHECKER_SECONDS_COVERS},
        "evidence_policy": {**asdict(policy.evidence), "chosen": policy.evidence.chosen},
        "approvals_open": _approvals_open(root, models, policy),
        "answers_file": answers_file_summary(root),
        "withdrawn_findings": withdrawn_findings(log),
        "sections": {
            # deterministic defects fail on the real code too, so they are listed with the bugs, labelled;
            # structural defects likewise: confirmed against the code, just not by a schedule
            "1_bugs": [_proposed(bug_entry(f), proposals) for f in log.findings()
                       if f["status"] in ("bug", DETERMINISTIC_STATUS, STRUCTURAL_STATUS)],
            "2_model_level_findings": [_proposed(e, proposals) for e, _ in recorded] + model_level,
            "3_structural_weaknesses": {"census": json.loads(c.to_json()), "data_model": data_model},
            "4_coverage_map": [asdict(r) for r in coverage_map(index, c)],
            "4_coverage_summary": parsed,
        },
        "depth": {"checked": checked, "controls": controls, "owed": owed, "not_reached_within_budget": not_reached,
                  "unpaired_cfgs": unpaired,
                  "parse": {**parsed, "depth_note": (
                      f"{parsed['unparsed']} unparsed file(s) are outside every depth check: no spec can cite their "
                      "code and the risk ranking sees none of their signals" if parsed["unparsed"] else
                      "every file was indexed")
                      + (f"; {parsed['py2_rewritten']} file(s) were indexed from their Python 2 rewrite (same "
                         "lines; the switch-point rules assumed are CPython 3's)" if parsed["py2_rewritten"] else "")}},
    }
    from ..cost import summary as cost_summary
    out["cost"] = cost_summary(root)
    return out


def _approvals_open(root: Path, models, policy: Policy) -> list[str]:
    """What still needs the person: unconfirmed or unanswered deployment models, the evidence policy, and
    every question asked by elicitation that has no answer (``elicitations.open_questions``)."""
    from ..elicitations import open_questions
    out = ([f"deployment model {m.profile} is unconfirmed" for m in models if not m.confirmed]
           + [f"{m.profile}: unanswered {d}" for m in models for d in m.unknown()])
    if not out and not models:
        out = ["no deployment configuration found: checked as a single process; ask the person whether it is a "
               "library or how it is deployed (ask_deployment_question with profile 'library')"]
    # a weaker scan setting nobody backed is not in force: say which, and that the default is used
    default = Policy()
    for k, v in getattr(policy, "unbacked", ()) or ():
        out.append(f"scan setting first_look.{k} = {v} is not in force: a setting that reads less than the default "
                   f"needs the person's yes (set_scan_policy asks); the default {getattr(default, k)} is used")
    # a present answers file the run did not begin with is not read: say so, beside the questions it leaves open
    from ..refine.frozen import recovery, why_not
    why = why_not(root)
    if why:
        out.append(f"answers file not read: {why}; recover: {recovery(root)}")
    # no evidence-policy line: static-only has no choice to ask for, and the line would point at a retired tool
    for q in open_questions(root):
        line = f"open question ({q['kind']}, {q['tool']}): {q['question']}"
        if q["status"] == "refused":
            line += f" [could not reach the person: {q['reason']}]"
        if line not in out:
            out.append(line)
    return out


def answers_file_summary(root: Path) -> dict:
    """Whether the answers file was read and, when it was, every answer it gave with its client, so the person
    sees which answers they were never asked for."""
    from ..deploy.answers import AnswersFileError, load_answers_file
    from ..refine.frozen import file_sha, recovery, why_not
    if file_sha(root) is None:
        return {"present": False}
    why = why_not(root)
    if why:
        return {"present": True, "read": False, "why_not": why, "recover": recovery(root)}
    try:
        af = load_answers_file(root)
    except AnswersFileError as exc:
        return {"present": True, "read": False, "why_not": f"malformed, so none of it is read: {exc}",
                "recover": "fix the file so it parses and validates; if its bytes then differ from the frozen "
                           "ones, begin_run fresh=true asks the person to re-freeze it"}
    if af is None:                                     # pinned driver mode: answers come from the envelope only
        return {"present": True, "read": False, "why_not": "pinned driver mode: answers come from the envelope"}
    answers = []
    for sec, v in af.items():
        if sec.startswith("_") or sec == "decided_by":
            continue
        if sec == "deployment" and isinstance(v, dict):
            where = f"deployment {v.get('profile', '?')}"
            answers += [f"{where}: {d} = {x}" for d, x in (v.get("dimensions") or {}).items()]
            if v.get("confirm") is True:
                answers.append(f"{where}: the model is confirmed")
        elif isinstance(v, dict):
            answers += [f"{sec}: {k} = {x}" for k, x in v.items()]
        else:
            answers.append(f"{sec}: {v}")
    return {"present": True, "read": True, "client": str(af["decided_by"]["client"]), "answers": answers,
            "note": "each answer here came from the answers file, frozen when the run began, not from a question "
                    "asked in this run"}


def _proposed(entry: dict, proposals: dict) -> dict:
    """A finding the agent proposed to withdraw, still in force until the person says yes, marked with the
    proposal (its reason and why it was not withdrawn)."""
    p = proposals.get(entry.get("index"))
    if p is None:
        return entry
    return {**entry, "withdrawal_proposed": {"reason": p["reason"], "outcome": p["outcome"], "why": p.get("why")}}


def withdrawn_findings(log: FindingLog) -> list[dict]:
    """Every withdrawn or superseded finding, with its reason, what replaced it, and who withdrew it (the
    person, by elicitation, or the agent, for an unprotected finding)."""
    out = []
    for f in log.findings(include_withdrawn=True):
        w = f.get("withdrawn")
        if not w:
            continue
        out.append({"index": f["index"], "title": f.get("title"), "status": f.get("status"),
                    "evidence": f.get("evidence"), "reason": w.get("reason"),
                    **({"superseded_by": w["superseded_by"]} if w.get("superseded_by") is not None else {}),
                    "withdrawn_by": "the person" if w.get("decided_by") else "the agent"})
    return out


def _open_items(f: dict) -> list[str]:
    """The finding's undischarged questions: its open ``depends_on`` plus assumptions that record an
    unanswered question (worst-case-by-default: "assumed yes"). Modelling assumptions (switch points,
    the model's shared state) are inherent to static confirmation, not open questions, so they stay
    unlabelled."""
    return list(f.get("depends_on") or []) + [a for a in (f.get("assumptions") or []) if "unanswered" in a]


def bug_entry(f: dict) -> dict:
    """A finding as section 1 lists it, with the evidence it reached: a deterministic defect labelled
    as such, a structural defect labelled as such; a bug whose reproduction needs a switch GIL CPython
    cannot make labelled free-threaded only; a finding with undischarged questions labelled conditional
    (worst-case-by-default is honest only when the assumption reaches the person reading the bug)."""
    f = {**f, "evidence": f.get("evidence", "reproduced on the code")}   # records from before evidence levels
    if f["status"] == STRUCTURAL_STATUS:
        out = {**f, "label": STRUCTURAL_LABEL}
    elif f["status"] != "bug":
        out = {**f, "label": DETERMINISTIC}
    elif f.get("gil_reachable") is False:
        out = {**f, "label": f"free-threaded only: {GIL_UNREACHABLE}"}
    elif "gil_reachable" in f and f["gil_reachable"] is None:
        if f.get("gil_note"):          # the trace needs a switch the GIL cannot make; the finding does not
            out = {**f, "label": f"uncertain (GIL): {f['gil_note']}"}
        else:
            out = {**f, "label": "GIL reachability uncertain: some forced pause of the reproduction could not be "
                                 "judged (see its gil entries)"}
    else:
        out = f
    items = _open_items(f)
    if items:
        cond = "conditional: " + "; ".join(items)
        out = {**out, "label": cond if "label" not in out else f"{cond} ({out['label']})"}
    return out


# -- the periodic sweep --------------------------------------------------------------------

def _sweep_path(root: Path) -> Path:
    return state_path(root, "sweep.json")


def record_examined(root: str | Path, modules: list[str], *, on: dt.date | None = None) -> None:
    p = _sweep_path(Path(root))
    state = json.loads(p.read_text()) if p.exists() else {}
    day = (on or dt.date.today()).isoformat()
    for m in modules:
        state[m] = day
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=1, sort_keys=True))


def next_sweep(root: str | Path, *, today: dt.date | None = None, policy: Policy | None = None,
               index: CodeIndex | None = None, ranking: list[dict] | None = None) -> list[dict]:
    """The modules the next sweep should examine: down the risk ranking, skipping any examined
    within ``every_days``, at most ``modules_per_sweep``. A module never examined is due."""
    root = Path(root)
    policy = policy or load_policy(root)
    today = today or dt.date.today()
    index = index or build_index(root)
    ranking = ranking or census(index).risk
    p = _sweep_path(root)
    state = json.loads(p.read_text()) if p.exists() else {}
    due = []
    for r in ranking:
        last = state.get(r["module"])
        age = (today - dt.date.fromisoformat(last)).days if last else None
        if age is None or age >= policy.every_days:
            due.append({"module": r["module"], "risk": r["score"],
                        "last_examined": last, "why": "never examined" if last is None else f"{age} days ago"})
    return due[:policy.modules_per_sweep]

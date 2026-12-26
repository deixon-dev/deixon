"""Carry-over of @req properties into specs-I, and the S5 approve gate .

Every @req property of specs-R (TLA+ invariants and properties, Alloy asserts and
facts carrying @req) must be carried into specs-I — a definition tagged @req and
@carried-from naming it — where the server runs the check (TLC/Alloy) and the
falsification. Carried means holds and falsifiable; unrefuted counts as not carried.
Waivers (the person's yes, recorded with freshness) excuse individual properties.
``golden_approve`` is refused while any @req property is missing; on pass it records
the workflow approval receipt that ``archive_specs_r`` consumes.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..errors import Refusal
from ..layout import STATE

_SKIP_DIRS = {".git", "__pycache__", "node_modules"}
_SKIP_STATE = {"archive", "handoff", "issues"}


class CarryRefused(Refusal):
    """The carry check was refused: a missing input, or an ambiguous obligation name."""


def _platform_lib() -> list[str]:
    lib = Path(__file__).resolve().parent.parent / "platform"
    return [str(lib)] if lib.is_dir() else []


def specs_r_obligations(module: str | Path, cfg: str | Path,
                        alloy_model: str | Path | None = None) -> dict[str, dict]:
    """Every @req obligation of specs-R by bare name: TLA+ invariants and properties
    carrying @req, Alloy asserts and facts carrying @req. A bare name claimed on both
    sides is refused as ambiguous."""
    from ..alloy.text import load_model as load_alloy
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module
    out: dict[str, dict] = {}
    mod, conf = load_module(module), load_cfg(cfg)
    for name in list(conf.invariants) + list(conf.properties):
        d = mod.definitions.get(name)
        if d is not None and d.tags.req:
            out[name] = {"kind": "invariant" if name in conf.invariants else "property",
                         "req": list(d.tags.req), "module": str(module), "lang": "tla"}
    if alloy_model is not None:
        amod = load_alloy(alloy_model)
        for p in amod.paragraphs:
            if p.kind in ("assert", "fact") and p.tags.req:
                if p.name in out:
                    raise CarryRefused(f"ambiguous obligation {p.name!r}: a TLA+ and an "
                                       f"Alloy obligation share the name; rename one")
                out[p.name] = {"kind": p.kind, "req": list(p.tags.req),
                               "module": str(alloy_model), "lang": "alloy"}
    return out


def _wanted(path: Path, root: Path, skip: set[str]) -> bool:
    if path.resolve() in skip:
        return False
    try:
        rel = path.relative_to(root)
    except ValueError:
        return True
    if any(part in _SKIP_DIRS for part in rel.parts):
        return False
    for i, part in enumerate(rel.parts):
        if part == STATE and i + 1 < len(rel.parts) and rel.parts[i + 1] in _SKIP_STATE:
            return False
    return True


def scan_specs_i(specs_i_root: str | Path, exclude: set[str] | None = None) -> list[dict]:
    """Every @carried-from element under the specs-I root: TLA+ definitions and Alloy
    paragraphs, with their tags. Archived, handed-off and issue trees are skipped, as
    are the specs-R files themselves."""
    from ..alloy.text import load_model as load_alloy
    from ..tla.text import load_module
    root = Path(specs_i_root)
    skip = {str(Path(p).resolve()) for p in (exclude or set())}
    out = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in (".tla", ".als"):
            continue
        if not _wanted(path, root, skip):
            continue
        if path.suffix == ".tla":
            mod = load_module(path)
            for name, d in mod.definitions.items():
                if d.tags.carried_from:
                    out.append({"module": str(path), "lang": "tla", "def": name,
                                "params": d.params, "req": list(d.tags.req),
                                "carried_from": list(d.tags.carried_from)})
        else:
            for p in load_alloy(path).paragraphs:
                if p.tags.carried_from:
                    out.append({"module": str(path), "lang": "alloy", "def": p.name,
                                "kind": p.kind, "req": list(p.tags.req),
                                "carried_from": list(p.tags.carried_from)})
    return out


_TEMPORAL_TOKENS = ("[]", "<>", "~>", "-+->")


def _carrier_temporal(module: str, name: str) -> str | None:
    """The temporal/action marker in a carrier's body, or None when it reads as a state predicate.

    Strings are stripped first (an apostrophe inside a string literal is not a prime).
    """
    from ..tla.text import load_module
    d = load_module(module).definitions.get(name)
    if d is None:
        return None
    body = re.sub(r'"(?:[^"\\]|\\.)*"', '""', d.body)
    for tok in _TEMPORAL_TOKENS:
        if tok in body:
            return tok
    if re.search(r"\w'", body):
        return "prime"
    return None


def _tla_holds(module: str, cfg: str, name: str) -> tuple[bool | None, str]:
    """Does the carried definition hold on specs-I (TLC, bounds of its own cfg)?"""
    from ..refine.behaviour import _run
    from ..tla.cfg import TlcConfig, load_cfg
    from ..tla.text import load_module
    mod, conf = load_module(module), load_cfg(cfg)
    base = dict(specification=conf.specification, init=conf.init, next=conf.next,
                constants=dict(conf.constants))
    run = _run(mod, TlcConfig(**base, invariants=[name]), deadlock=False,
               library=_platform_lib(), timeout=120)
    if run.outcome == "clean":
        return True, f"holds within {conf.specification or 'the spec'}"
    if run.outcome == "invariant" and run.violated == name:
        return False, f"violated: {name} fails on specs-I"
    return None, f"unjudged: TLC reports {run.outcome}"


def _tla_falsifiable(module: str, cfg: str, name: str) -> tuple[bool, str]:
    from ..falsify import falsify_tla
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module
    mod, conf = load_module(module), load_cfg(cfg)
    if name not in list(conf.invariants) + list(conf.properties):
        return False, f"{name} is not among {Path(cfg).name}'s obligations: list it there"
    for r in falsify_tla(mod, conf, timeout=30):
        if r.obligation == name:
            return (True, f"refuted by {r.by}") if r.refuted else \
                (False, f"unrefuted: no mutant breaks {name}")
    return False, f"unrefuted: no mutant breaks {name}"


def _alloy_holds(model: str, name: str) -> tuple[bool | None, str]:
    from ..checker.alloy import SpecError, run_alloy
    try:
        run = run_alloy(model, timeout=120)
    except SpecError as exc:
        return None, f"unjudged: {exc}"
    for c in run.commands:
        if c.label == name and c.check:
            return (not c.counterexample,
                    f"{'holds' if not c.counterexample else 'violated'}: check {name}")
    return None, f"unjudged: no check command for {name}"


def _alloy_falsifiable(model: str, name: str) -> tuple[bool, str]:
    from ..alloy.text import load_model
    from ..falsify import falsify_alloy
    for r in falsify_alloy(load_model(model), timeout=60):
        if r.obligation == name:
            return (True, f"refuted by {r.by}") if r.refuted else \
                (False, f"unrefuted: no mutant breaks {name}")
    return False, f"unrefuted: no mutant breaks {name}"


def _cfg_for(module: str) -> str | None:
    cand = Path(module).with_suffix(".cfg")
    return str(cand) if cand.is_file() else None


def carry_status(root: str | Path, specs_r_module: str | Path, specs_r_cfg: str | Path,
                 specs_i_root: str | Path, alloy_model: str | Path | None = None) -> dict:
    """Status per @req obligation of specs-R: carried (holds and falsifiable), waived
    (fresh person decision), failing (a carrier breaks it), unrefuted (no carrier can
    fail, which counts as not carried), missing (no carrier), or error (unchecked).
    Unknown @carried-from names and malformed carriers are listed invalid."""
    from .active import content_sha, read_waivers
    root = Path(root)
    obligations = specs_r_obligations(specs_r_module, specs_r_cfg, alloy_model)
    mod_sha = content_sha(specs_r_module)
    alloy_sha = content_sha(alloy_model) if alloy_model else None
    waived: dict[str, dict] = {}
    stale = []
    from .waivers import waiver_covers
    for w in read_waivers(root):
        name = str(w.get("property", "")).split(".")[-1]
        if name not in obligations:
            continue
        lang = obligations[name].get("lang")
        want = alloy_sha if lang == "alloy" else mod_sha
        if waiver_covers(w, name, lang, want):
            waived[name] = w
        else:
            stale.append({"property": name, "reason": "waived for older specs-R text"})
    carriers = scan_specs_i(specs_i_root, {str(specs_r_module), str(specs_r_cfg),
                                           str(alloy_model or "")})
    by_obligation: dict[str, list] = {name: [] for name in obligations}
    invalid = []
    for c in carriers:
        for ref in c["carried_from"]:
            name = ref.split(".")[-1]
            if name not in obligations:
                invalid.append({"module": c["module"], "def": c["def"],
                                "reason": f"cites unknown specs-R element {ref}"})
                continue
            if not c["req"]:
                invalid.append({"module": c["module"], "def": c["def"],
                                "reason": f"carries {name} but keeps no @req tag"})
                continue
            by_obligation[name].append(c)
    props = []
    for name in sorted(obligations):
        ob = obligations[name]
        if name in waived:
            props.append({"property": name, "req": ob["req"], "status": "waived",
                          "waived_by": waived[name].get("decided_by"), "carriers": []})
            continue
        results = []
        for c in by_obligation[name]:
            if c["lang"] == "tla":
                if c["params"]:
                    invalid.append({"module": c["module"], "def": c["def"],
                                    "reason": "takes parameters: carried invariants must be closed"})
                    continue
                tmp = _carrier_temporal(c["module"], c["def"])
                if tmp is not None:
                    invalid.append({"module": c["module"], "def": c["def"],
                                    "reason": f"temporal/action formula ({tmp}): only state predicates "
                                              f"can be carried; liveness is never judged, so waive "
                                              f"with person approval or restate as an invariant"})
                    continue
                cfg = _cfg_for(c["module"])
                if cfg is None:
                    results.append({"carrier": c, "holds": None, "falsifiable": False,
                                    "note": "no cfg beside the module"})
                    continue
                holds, why = _tla_holds(c["module"], cfg, c["def"])
                fals, fwhy = (False, "unchecked: does not hold") if holds is not True \
                    else _tla_falsifiable(c["module"], cfg, c["def"])
                results.append({"carrier": c, "holds": holds, "falsifiable": fals,
                                "note": f"{why}; {fwhy}"})
            else:
                if c.get("kind") != "assert":
                    invalid.append({"module": c["module"], "def": c["def"],
                                    "reason": f"a {c.get('kind')} cannot be checked: translate "
                                              f"to an assert"})
                    continue
                holds, why = _alloy_holds(c["module"], c["def"])
                fals, fwhy = (False, "unchecked: does not hold") if holds is not True \
                    else _alloy_falsifiable(c["module"], c["def"])
                results.append({"carrier": c, "holds": holds, "falsifiable": fals,
                                "note": f"{why}; {fwhy}"})
        if any(r["holds"] and r["falsifiable"] for r in results):
            status = "carried"
        elif any(r["holds"] is False for r in results):
            status = "failing"
        elif any(r["holds"] is None for r in results):
            status = "error"
        elif results:
            status = "unrefuted"
        else:
            status = "missing"
        props.append({"property": name, "req": ob["req"], "status": status,
                      "carriers": [{"module": r["carrier"]["module"], "def": r["carrier"]["def"],
                                    "holds": r["holds"], "falsifiable": r["falsifiable"],
                                    "note": r["note"]} for r in results]})
    missing = [p["property"] for p in props if p["status"] in ("missing", "unrefuted", "error")]
    return {"properties": props, "missing": missing,
            "waived": sorted(waived), "stale_waivers": stale, "invalid": invalid}


def carry_properties(root: str | Path, specs_r_module: str | Path, specs_r_cfg: str | Path,
                     specs_i_root: str | Path,
                     alloy_model: str | Path | None = None) -> dict:
    """List every @req property of specs-R with its carry status (S5's input)."""
    for label, p in (("specs-R module", Path(specs_r_module)),
                     ("specs-R cfg", Path(specs_r_cfg))):
        if not p.is_file():
            raise CarryRefused(f"{label} is not a file: {p}")
    if not Path(specs_i_root).is_dir():
        raise CarryRefused(f"specs-I root is not a directory: {specs_i_root}")
    if alloy_model is not None and not Path(alloy_model).is_file():
        raise CarryRefused(f"specs-R Alloy model is not a file: {alloy_model}")
    return carry_status(root, specs_r_module, specs_r_cfg, specs_i_root, alloy_model)


def _e0_gate(findings_root: str | Path, kept: list[tuple]) -> None:
    """The E0 approve path (no active specs-R): every recovered stub must be disposed
    (accepted or dropped, the person's yes), and every accepted stub must be guarded
    by its confirming spec:cfg among the kept golden pairs. With no recovered record
    and no confirmed findings there are no stubs to bind (triage ran clean or never
    ran: the gate binds recovered stubs, not triage completeness). On every path,
    the never-recovered one included, every finding in force must have a covering
    draft pass (``_drafts_gate``): a model-level finding reaches the person too."""
    from .recover import CONFIRMED, StubRefused, _finding_rows, load_recovered, recovered_path, stub_proof
    findings_root = Path(findings_root)
    if not recovered_path(findings_root).is_file():
        live, _ = _finding_rows(findings_root)
        if any(r.get("status") in CONFIRMED for _, _, _, r in live):
            raise ValueError("golden_approve refused: E0 stubs were never recovered: run "
                             "recover_requirements at the run root, then dispose every stub through "
                             "accept_recovered/drop_recovered")
        _drafts_gate(findings_root)
        return
    try:
        rec = load_recovered(findings_root)
    except StubRefused as exc:
        raise ValueError(f"golden_approve refused: {exc}") from None
    stubs = [s for s in rec.get("stubs", {}).values() if not s.get("stale")]
    undisposed = sorted(s["id"] for s in stubs if s.get("status") not in ("accepted", "dropped"))
    if undisposed:
        raise ValueError(f"golden_approve refused: E0 stubs undisposed ({', '.join(undisposed)}): "
                         f"accept or drop each through accept_recovered/drop_recovered")
    kept_tla = {(s, c) for s, c, lang in kept if lang == "tla"}
    bad = []
    for s in sorted([x for x in stubs if x.get("status") == "accepted"], key=lambda x: x["id"]):
        proof, note = stub_proof(findings_root, s)
        if proof is None:
            bad.append(f"{s['id']} ({note})")
        elif proof not in kept_tla:
            bad.append(f"{s['id']} (proved by {proof[0]}:{proof[1]}, which is not among "
                       f"the approved pairs)")
    if bad:
        raise ValueError(f"golden_approve refused: accepted E0 stubs not guarded: {'; '.join(bad)}")
    _drafts_gate(findings_root)


def _drafts_gate(findings_root: Path) -> None:
    """The E0 report binding: refuse while a finding in force has no covering draft pass."""
    from ..review.prose import drafts_unsubmitted
    missing = drafts_unsubmitted(findings_root)
    if missing:
        names = "; ".join(f"#{m['index']} {m['title']} ({m['status']})" for m in missing)
        raise ValueError(f"golden_approve refused: E0 findings with no covering draft pass ({names}): "
                         f"quote each in a check_report_draft draft and pass it")


def carry_gate(pkgroot: str | Path, findings_root: str | Path, kept: list[tuple]) -> dict | None:
    """S5's approve gate: ``carry_check`` and then its write. With an active specs-R, every @req property must
    be carried or waived, or ``golden_approve`` is refused; on pass the workflow approval receipt is written
    for ``archive_specs_r``. Without an active specs-R (code mode, E0), every recovered stub must be disposed
    and every accepted stub guarded (``_e0_gate``). Raises ValueError, as the golden gates do.

    ``approve`` calls ``carry_check`` and writes the receipt itself, last, so no later refusal leaves one
    behind; this wrapper stays for the call sites that want both in one step."""
    rec = carry_check(pkgroot, findings_root, kept)
    if rec is None:
        return None
    from .active import write_approved
    return write_approved(Path(pkgroot), rec)


def carry_check(pkgroot: str | Path, findings_root: str | Path, kept: list[tuple]) -> dict | None:
    """``carry_gate``'s refusals **without** its write: the record the receipt would carry, or None when there
    is no active specs-R. It is cheap enough to run before the derivation, so the carry gate refuses before
    anything expensive or anything durable has happened."""
    from .active import content_sha, load_active
    pkgroot = Path(pkgroot)
    active = load_active(pkgroot)
    if active is None:
        _e0_gate(findings_root, kept)
        return None
    alloy = active.get("alloy")
    st = carry_status(pkgroot, active["module"], active["cfg"], pkgroot, alloy)
    if st["missing"]:
        detail = "; ".join(f"{p['property']} ({p['status']})"
                           for p in st["properties"] if p["property"] in st["missing"])
        raise ValueError(f"golden_approve refused: @req properties uncarried: {detail}")
    carried = [p["property"] for p in st["properties"] if p["status"] == "carried"]
    rec = {"module": active["module"], "cfg": active["cfg"], "alloy": alloy,
           "module_sha": content_sha(active["module"]),
           "alloy_sha": content_sha(alloy) if alloy else None,
           "carried": carried, "waived": st["waived"]}
    import time
    rec["at"] = time.time()
    return rec
